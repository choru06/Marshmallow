// SPDX-License-Identifier: MIT
//! The proxy setting of the active wired NetworkManager profile.
//!
//! `--helper wired-proxy read` prints the profile's `proxy` setting (method,
//! scheme and host of the PAC address, browser-only) and, read only, the
//! GNOME desktop proxy mode from gsettings.
//!
//! `--helper wired-proxy apply REQUEST --confirm` sets the profile's proxy to
//! "none" or to "auto" with a PAC address, as `wired-settings apply` does for
//! IPv4: the PAC file is fetched first, the change is written with Update2 *in
//! memory only*, the device takes it with Reapply (or a reactivation), the
//! profile is read back, the connection is checked again, and a `confirm`
//! line waits for `keep` or `revert` on stdin. Only `keep` saves the profile;
//! a failed check, `revert`, silence or a closed pipe restores the previous
//! profile and reads it back.
//!
//! Only NetworkManager's own `proxy` setting is touched: never /etc/environment,
//! session variables or desktop settings. NetworkManager has no manual
//! (host:port) proxy, so none is offered. A PAC address must be https (or a
//! regular file inside the home folder) and may not carry a user name or
//! password; replies show only its scheme and host.
use super::shell_helpers::{connectivity, hidden, home, name_resolution, runtime_lock, tool, which};
use super::wired::rank;
use super::wired_settings::{activate, bool_of, connection_text, device_state, done, get_path, get_u32, interactive, line, locate,
    owned, owner, plain, profile_refusal, profile_settings, runtime_for_helper, text_of, update, valid_interface, valid_uuid,
    watch_stdin, wired_device, Decision, Limits, Properties, Settings, Target, ACTIVE, ACTIVE_ACTIVATED, DEVICE, DEVICE_ACTIVATED,
    DEVICE_FAILED, LIMITS, PROFILE, READ_LIMIT, REQUEST_LIMIT, UPDATE_IN_MEMORY, UPDATE_TO_DISK};
use serde_json::{json, Value};
use std::{fs::{self, OpenOptions}, io::{self, Read}, net::Ipv6Addr, os::unix::fs::OpenOptionsExt, path::{Path, PathBuf}, thread,
          time::{Duration, Instant}};
use tokio::{sync::mpsc, time::timeout};
use zbus::{zvariant::{OwnedObjectPath, Value as Variant}, Connection};

// NMSettingProxyMethod.
pub(crate) const METHOD_NONE: i32 = 0;
pub(crate) const METHOD_AUTO: i32 = 1;
pub(crate) const MAX_PAC_URL: usize = 2048;
/// The largest PAC file read; NetworkManager allows the same for a PAC script.
pub(crate) const MAX_PAC: usize = 1 << 20;
const MAX_PAC_TEXT: &str = "1048576";
const PAC_FUNCTION: &[u8] = b"FindProxyForURL";
const PAC_LIMIT: Duration = Duration::from_secs(15);
const LOCK: &str = "marshmallow-wired-proxy.lock";

// ---- the request (pure) --------------------------------------------------------

/// Where the PAC file comes from, already checked for form.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) enum PacSource { Https, File { path: PathBuf } }

/// A PAC address as written to the profile.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct PacUrl { pub(crate) text: String, pub(crate) source: PacSource }

/// A DNS name or IPv4 literal; labels of letters, digits and inner hyphens.
fn valid_host(host: &str) -> bool {
    !host.is_empty() && host.len() <= 253 && host.split('.').all(|label| !label.is_empty() && label.len() <= 63
        && !label.starts_with('-') && !label.ends_with('-') && label.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-'))
}

/// `host`, `host:port` or `[IPv6]:port`, with the port in 1..=65535.
fn valid_authority(authority: &str) -> bool {
    let (host_ok, port) = match authority.strip_prefix('[') {
        Some(inside) => match inside.split_once(']') {
            Some((address, after)) => (address.parse::<Ipv6Addr>().is_ok(), match after {
                "" => None,
                after => match after.strip_prefix(':') { Some(port) => Some(port), None => return false },
            }),
            None => return false,
        },
        None => match authority.split_once(':') {
            Some((host, port)) => (valid_host(host), Some(port)),
            None => (valid_host(authority), None),
        },
    };
    host_ok && port.map_or(true, |port| (1..=5).contains(&port.len()) && port.bytes().all(|b| b.is_ascii_digit())
        && port.parse::<u32>().is_ok_and(|port| (1..=65_535).contains(&port)))
}

/// `file:///absolute/path`: no host, escapes, query or dot segments.
fn file_url(rest: &str) -> Result<PacUrl, &'static str> {
    if !rest.starts_with('/') || rest.contains(['%', '?', '#', '\\']) { return Err("pac-invalid"); }
    if rest[1..].split('/').any(|part| part.is_empty() || part == "." || part == "..") { return Err("pac-invalid"); }
    Ok(PacUrl { text: format!("file://{rest}"), source: PacSource::File { path: PathBuf::from(rest) } })
}

/// Check a PAC address. https only; plain http is refused because anyone on
/// the path could change which proxy the machine uses.
pub(crate) fn parse_pac_url(text: &str) -> Result<PacUrl, &'static str> {
    if text.is_empty() { return Err("pac-required"); }
    if text.len() > MAX_PAC_URL || !text.bytes().all(|b| b.is_ascii_graphic()) { return Err("pac-invalid"); }
    let (scheme, rest) = text.split_once("://").ok_or("pac-invalid")?;
    // A user name or password is never written, shown or passed on.
    if rest.contains('@') { return Err("pac-credentials"); }
    match scheme.to_ascii_lowercase().as_str() {
        "https" => (),
        "http" => return Err("pac-insecure"),
        "file" => return file_url(rest),
        _ => return Err("pac-scheme"),
    }
    // No query or fragment: they may carry a token that would then show in process lists.
    if rest.contains(['?', '#', '\\']) { return Err("pac-invalid"); }
    let authority = rest.split('/').next().unwrap_or("");
    if !valid_authority(authority) { return Err("pac-invalid"); }
    Ok(PacUrl { text: format!("https://{rest}"), source: PacSource::Https })
}

/// One requested change, already validated.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct ProxyRequest {
    pub(crate) interface: String,
    pub(crate) uuid: String,
    /// None for method "none".
    pub(crate) pac: Option<PacUrl>,
    pub(crate) browser_only: bool,
}

impl ProxyRequest {
    /// Exactly the five fields the shell sends; anything else is refused.
    pub(crate) fn parse(value: &Value) -> Result<Self, &'static str> {
        let fields = value.as_object().ok_or("invalid-request")?;
        // NetworkManager has no host:port proxy; say so rather than invent one.
        if fields.get("method").and_then(Value::as_str) == Some("manual") { return Err("manual-unsupported"); }
        const KEYS: [&str; 5] = ["interface", "uuid", "method", "pacUrl", "browserOnly"];
        if fields.len() != KEYS.len() || !KEYS.iter().all(|key| fields.contains_key(*key)) { return Err("invalid-request"); }
        let interface = fields["interface"].as_str().filter(|name| valid_interface(name)).ok_or("invalid-request")?;
        let uuid = fields["uuid"].as_str().filter(|uuid| valid_uuid(uuid)).ok_or("invalid-request")?;
        let pac_url = fields["pacUrl"].as_str().ok_or("invalid-request")?;
        let browser_only = fields["browserOnly"].as_bool().ok_or("invalid-request")?;
        let pac = match fields["method"].as_str() {
            Some("none") if pac_url.is_empty() && !browser_only => None,
            // Automatic discovery (WPAD) without an address is not offered.
            Some("auto") if pac_url.is_empty() => return Err("pac-required"),
            Some("auto") => Some(parse_pac_url(pac_url)?),
            _ => return Err("invalid-request"),
        };
        Ok(Self { interface: interface.into(), uuid: uuid.to_ascii_lowercase(), pac, browser_only })
    }

    pub(crate) fn config(&self) -> ProxyConfig {
        ProxyConfig {
            method: if self.pac.is_some() { METHOD_AUTO } else { METHOD_NONE },
            pac_url: self.pac.as_ref().map(|pac| pac.text.clone()),
            browser_only: self.browser_only,
            pac_script: false,
        }
    }
}

// ---- settings values -------------------------------------------------------------

/// The profile's "proxy" group as this helper reads and writes it.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub(crate) struct ProxyConfig {
    pub(crate) method: i32,
    pub(crate) pac_url: Option<String>,
    pub(crate) browser_only: bool,
    /// An inline PAC script, which this helper never rewrites.
    pub(crate) pac_script: bool,
}

fn i32_of(value: &Variant<'_>) -> Option<i32> {
    match plain(value) { Variant::I32(number) => Some(*number), _ => None }
}

/// NetworkManager leaves out values at their default: no group is method "none".
pub(crate) fn read_proxy(settings: &Settings) -> ProxyConfig {
    let Some(group) = settings.get("proxy") else { return ProxyConfig::default() };
    ProxyConfig {
        method: group.get("method").and_then(|v| i32_of(v)).unwrap_or(METHOD_NONE),
        pac_url: group.get("pac-url").and_then(|v| text_of(v)).filter(|url| !url.is_empty()),
        browser_only: group.get("browser-only").and_then(|v| bool_of(v)).unwrap_or(false),
        pac_script: group.get("pac-script").and_then(|v| text_of(v)).is_some_and(|script| !script.is_empty()),
    }
}

/// Replace the group's keys. NetworkManager refuses a PAC address with
/// method "none", so it is dropped there.
pub(crate) fn write_proxy(group: &mut Properties, config: &ProxyConfig) -> Result<(), &'static str> {
    for key in ["method", "pac-url", "pac-script", "browser-only"] {
        group.remove(key);
    }
    group.insert("method".into(), owned(Variant::from(config.method))?);
    group.insert("browser-only".into(), owned(Variant::from(config.browser_only))?);
    if let (METHOD_AUTO, Some(url)) = (config.method, config.pac_url.as_deref()) {
        group.insert("pac-url".into(), owned(Variant::from(url))?);
    }
    Ok(())
}

/// Why this proxy setting cannot be changed here, if it cannot.
pub(crate) fn proxy_refusal(config: &ProxyConfig) -> Option<&'static str> {
    (config.pac_script || !matches!(config.method, METHOD_NONE | METHOD_AUTO)).then_some("unsupported-proxy")
}

/// Scheme and host of an address; never its user name, password, port or path.
pub(crate) fn origin(text: &str) -> Option<(String, Option<String>)> {
    let (scheme, rest) = text.trim().split_once("://")?;
    let scheme = scheme.to_ascii_lowercase();
    if !scheme.as_bytes().first().is_some_and(u8::is_ascii_alphabetic) || scheme.len() > 16
        || !scheme.bytes().all(|b| b.is_ascii_alphanumeric() || b"+-.".contains(&b)) { return None; }
    // Drop everything up to the last '@', even a '/' inside a password.
    let rest = rest.rsplit('@').next().unwrap_or("");
    let authority = rest.split(['/', '?', '#']).next().unwrap_or("");
    let host = match authority.strip_prefix('[') {
        Some(inside) => format!("[{}]", inside.split(']').next().unwrap_or("")),
        None => authority.split(':').next().unwrap_or("").to_owned(),
    };
    if host.is_empty() { return Some((scheme, None)); }
    if host.len() > 255 || !host.bytes().all(|b| b.is_ascii_alphanumeric() || b".-_:[]".contains(&b)) { return None; }
    Some((scheme, Some(host.to_ascii_lowercase())))
}

fn origin_json(text: &str) -> Value {
    match origin(text) {
        Some((scheme, host)) => json!({"scheme": scheme, "host": host}),
        None => json!({"scheme": null, "host": null}),
    }
}

fn proxy_json(config: &ProxyConfig) -> Value {
    let method = match config.method { METHOD_NONE => "none", METHOD_AUTO => "auto", _ => "other" };
    json!({"method": method, "pac": config.pac_url.as_deref().map(origin_json), "browserOnly": config.browser_only,
           "pacScript": config.pac_script})
}

/// A gsettings string as printed by `gsettings get`; anything escaped is not shown.
pub(crate) fn gvariant_string(text: &str) -> Option<String> {
    let inner = text.strip_suffix('\n').unwrap_or(text).strip_prefix('\'')?.strip_suffix('\'')?;
    if inner.contains(['\'', '\\']) || inner.chars().any(hidden) || inner.len() > MAX_PAC_URL { return None; }
    Some(inner.to_owned())
}

// ---- checks ----------------------------------------------------------------------

/// The host's connection, as `network-connectivity-check` reports it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) struct Network { pub(crate) connectivity: &'static str, pub(crate) resolution: &'static str }

impl Network {
    fn value(&self) -> Value { json!({"connectivity": self.connectivity, "resolution": self.resolution}) }
}

const UNKNOWN: Network = Network { connectivity: "unknown", resolution: "unknown" };

/// What a change broke: each check that passed before must pass again.
pub(crate) fn regressions(before: &Network, after: &Network) -> Vec<&'static str> {
    let mut failed = Vec::new();
    if let Some(was) = rank(before.connectivity) {
        if !rank(after.connectivity).is_some_and(|now| now >= was) { failed.push("connectivity"); }
    }
    if before.resolution == "resolved" && after.resolution != "resolved" { failed.push("resolution"); }
    failed
}

pub(crate) fn pac_body(raw: &[u8]) -> bool {
    raw.len() <= MAX_PAC && raw.windows(PAC_FUNCTION.len()).any(|window| window == PAC_FUNCTION)
}

/// A regular file (not a link) inside the home folder that holds a PAC function.
pub(crate) fn check_pac_file(path: &Path, home: &Path) -> Result<(), &'static str> {
    let home = fs::canonicalize(home).map_err(|_| "pac-check-unavailable")?;
    let info = fs::symlink_metadata(path).map_err(|_| "pac-unreachable")?;
    let real = fs::canonicalize(path).map_err(|_| "pac-unreachable")?;
    if real == home || !real.starts_with(&home) { return Err("pac-file-outside-home"); }
    if !info.is_file() { return Err("pac-file-invalid"); }
    let file = OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(&real)
        .map_err(|_| "pac-unreachable")?;
    if !file.metadata().is_ok_and(|opened| opened.is_file()) { return Err("pac-file-invalid"); }
    let mut raw = Vec::new();
    file.take(MAX_PAC as u64 + 1).read_to_end(&mut raw).map_err(|_| "pac-unreachable")?;
    if pac_body(&raw) { Ok(()) } else { Err("pac-not-pac") }
}

/// Fetch the PAC file once, directly and over https only.
fn fetch_pac(url: &PacUrl) -> Result<(), &'static str> {
    match &url.source {
        PacSource::File { path } => check_pac_file(path, &home().ok_or("pac-check-unavailable")?),
        PacSource::Https => {
            if which("curl").is_none() { return Err("pac-check-unavailable"); }
            // -q first: no ~/.curlrc. No proxy, redirects or URL globbing; bounded size and time.
            let args = ["-q", "--silent", "--fail", "--globoff", "--noproxy", "*", "--proto", "=https",
                        "--connect-timeout", "5", "--max-time", "10", "--max-filesize", MAX_PAC_TEXT,
                        "--output", "-", "--url", url.text.as_str()];
            match tool("curl", &args, PAC_LIMIT, MAX_PAC) {
                Some((0, raw)) if pac_body(&raw) => Ok(()),
                Some((0, _)) => Err("pac-not-pac"),
                _ => Err("pac-unreachable"),
            }
        }
    }
}

fn network_check() -> Network {
    thread::scope(|scope| {
        let resolution = scope.spawn(name_resolution);
        let connectivity = connectivity();
        Network { connectivity, resolution: resolution.join().unwrap_or("unknown") }
    })
}

/// The checks that leave the bus. Tests replace them.
#[derive(Clone, Copy)]
pub(crate) struct Checks {
    pub(crate) network: fn() -> Network,
    pub(crate) pac: fn(&PacUrl) -> Result<(), &'static str>,
}
pub(crate) const CHECKS: Checks = Checks { network: network_check, pac: fetch_pac };

async fn network(checks: &Checks) -> Network {
    tokio::task::spawn_blocking(checks.network).await.unwrap_or(UNKNOWN)
}

/// Check until nothing regressed or the time runs out.
async fn recheck(before: &Network, checks: &Checks, limits: &Limits) -> (Network, Vec<&'static str>) {
    let deadline = Instant::now() + limits.verify;
    loop {
        let after = network(checks).await;
        let failed = regressions(before, &after);
        let now = Instant::now();
        if failed.is_empty() || now >= deadline { return (after, failed); }
        tokio::time::sleep(limits.poll.min(deadline - now)).await;
    }
}

// ---- NetworkManager --------------------------------------------------------------

/// The shell's view of the wired profile's proxy. Err only if the bus cannot answer.
pub(crate) async fn read(conn: &Connection) -> Result<Value, &'static str> {
    let Some(owner) = owner(conn).await? else {
        return Ok(json!({"networkManager": false, "device": null, "profile": null, "proxy": null, "editable": false,
                         "reason": "no-network-manager"}));
    };
    let Some(device) = wired_device(conn, &owner).await? else {
        return Ok(json!({"networkManager": true, "device": null, "profile": null, "proxy": null, "editable": false,
                         "reason": "no-wired-device"}));
    };
    let mut reply = json!({
        "networkManager": true, "device": {"interface": device.interface, "state": device_state(device.state)},
        "profile": null, "proxy": null, "editable": false, "reason": "not-connected",
    });
    let Some(active) = device.active.as_ref() else { return Ok(reply); };
    let profile = get_path(conn, &owner, active.as_str(), ACTIVE, "Connection").await?;
    let settings = profile_settings(conn, &owner, &profile).await?;
    let uuid = connection_text(&settings, "uuid").filter(|u| valid_uuid(u)).unwrap_or_default();
    let name = connection_text(&settings, "id").unwrap_or_default();
    let config = read_proxy(&settings);
    let blocked = profile_refusal(&settings).or(if uuid.is_empty() { Some("unsupported-profile") } else { None })
        .or(proxy_refusal(&config));
    let up = device.state == DEVICE_ACTIVATED;
    reply["profile"] = json!({"uuid": uuid.to_ascii_lowercase(), "name": name});
    reply["proxy"] = proxy_json(&config);
    reply["editable"] = json!(blocked.is_none() && up);
    reply["reason"] = json!(match (blocked, up) {
        (Some(reason), _) => reason,
        (None, false) => "not-connected",
        (None, true) => "",
    });
    Ok(reply)
}

/// The GNOME desktop proxy mode, read only; null without gsettings or the schema.
fn desktop_proxy() -> Value {
    if which("gsettings").is_none() { return Value::Null; }
    let get = |key: &str| match tool("gsettings", &["get", "org.gnome.system.proxy", key], Duration::from_secs(3), 8192) {
        Some((0, raw)) => String::from_utf8(raw).ok().and_then(|text| gvariant_string(&text)),
        _ => None,
    };
    let Some(mode) = get("mode") else { return Value::Null };
    let mode = match mode.as_str() { "none" => "none", "manual" => "manual", "auto" => "auto", _ => "other" };
    let pac = if mode == "auto" { get("autoconfig-url").filter(|url| !url.is_empty()).map(|url| origin_json(&url)) } else { None };
    json!({"gnome": {"mode": mode, "pac": pac}})
}

/// Have the device take the profile's current settings: Reapply, or a
/// reactivation where this NetworkManager cannot reapply a proxy change.
async fn bring_up(conn: &Connection, owner: &str, target: &Target, limits: &Limits) -> Result<OwnedObjectPath, &'static str> {
    let current = Settings::new();
    let reapplied: Result<(), &'static str> = interactive(conn, owner, target.device.as_str(), DEVICE, "Reapply",
        &(current, 0u64, 0u32), limits.auth).await;
    match reapplied {
        Ok(()) => get_path(conn, owner, target.device.as_str(), DEVICE, "ActiveConnection").await.map_err(|_| "activation-failed"),
        Err("denied" | "cancelled") => Err("activation-denied"),
        Err("auth-timeout") => Err("activation-failed"),
        Err(_) => match activate(conn, owner, &target.profile, &target.device, limits.auth).await {
            Ok(active) => Ok(active),
            Err("denied" | "cancelled") => Err("activation-denied"),
            Err(_) => Err("activation-failed"),
        },
    }
}

/// Wait until the device is activated with this profile again.
async fn settled(conn: &Connection, owner: &str, target: &Target, active: &OwnedObjectPath, limits: &Limits)
    -> Result<(), &'static str> {
    let deadline = Instant::now() + limits.verify;
    loop {
        let state = get_u32(conn, owner, active.as_str(), ACTIVE, "State").await.map_err(|_| "activation-failed")?;
        if state > ACTIVE_ACTIVATED { return Err("activation-failed"); }
        let device_state = get_u32(conn, owner, target.device.as_str(), DEVICE, "State").await?;
        if device_state == DEVICE_FAILED { return Err("activation-failed"); }
        if state == ACTIVE_ACTIVATED && device_state == DEVICE_ACTIVATED
            && get_path(conn, owner, active.as_str(), ACTIVE, "Connection").await.ok().as_ref() == Some(&target.profile) {
            return Ok(());
        }
        let now = Instant::now();
        if now >= deadline { return Err("activation-failed"); }
        tokio::time::sleep(limits.poll.min(deadline - now)).await;
    }
}

/// Put the previous profile back, have the device take it, and read it back.
/// A profile that was saved before is rewritten to disk, which also clears
/// the unsaved change.
async fn restore(conn: &Connection, owner: &str, target: &Target, limits: &Limits) -> Result<(), &'static str> {
    let flags = if target.unsaved { UPDATE_IN_MEMORY } else { UPDATE_TO_DISK };
    update(conn, owner, &target.profile, &target.previous, flags, limits.auth).await?;
    // The settings are back even if the device does not take them now.
    if let Ok(active) = bring_up(conn, owner, target, limits).await {
        let _ = settled(conn, owner, target, &active, limits).await;
    }
    match profile_settings(conn, owner, &target.profile).await {
        Ok(now) if read_proxy(&now) == read_proxy(&target.previous) => Ok(()),
        _ => Err("revert-unconfirmed"),
    }
}

/// The read reply with the connection checks added.
async fn view(conn: &Connection, check: &Value) -> Option<Value> {
    let mut value = read(conn).await.ok()?;
    value["check"] = check.clone();
    Some(value)
}

/// The whole change: check, write, verify, confirm, keep or restore. Every
/// line goes to `report`; the last one (phase "done") is also returned.
pub(crate) async fn apply(conn: &Connection, request: &ProxyRequest, limits: &Limits, checks: &Checks,
                          decisions: &mut mpsc::Receiver<Decision>, report: &mut dyn FnMut(&Value)) -> Value {
    let owner = match owner(conn).await {
        Ok(Some(owner)) => owner,
        Ok(None) => return done(report, false, "unchanged", "no-network-manager", None),
        Err(error) => return done(report, false, "unchanged", error, None),
    };
    let target = match locate(conn, &owner, &request.interface, &request.uuid).await {
        Ok(target) => target,
        Err(error) => return done(report, false, "unchanged", error, read(conn).await.ok()),
    };
    let previous = read_proxy(&target.previous);
    if let Some(reason) = proxy_refusal(&previous) {
        return done(report, false, "unchanged", reason, read(conn).await.ok());
    }
    let wanted = request.config();
    if previous == wanted {
        return done(report, true, "unchanged", "", read(conn).await.ok());
    }
    report(&line("checking", true, "", "", None));
    // A PAC file that cannot be fetched now is never written.
    if let Some(url) = request.pac.clone() {
        let fetch = checks.pac;
        let fetched = tokio::task::spawn_blocking(move || fetch(&url)).await.unwrap_or(Err("pac-unreachable"));
        if let Err(error) = fetched {
            return done(report, false, "unchanged", error, read(conn).await.ok());
        }
    }
    let before = network(checks).await;
    // A second copy to edit: OwnedValue cannot be cloned infallibly.
    let mut next = match profile_settings(conn, &owner, &target.profile).await {
        Ok(next) => next,
        Err(error) => return done(report, false, "unchanged", error, None),
    };
    if let Err(error) = write_proxy(next.entry("proxy".into()).or_default(), &wanted) {
        return done(report, false, "unchanged", error, None);
    }
    report(&line("authorizing", true, "", "", None));
    // In memory only: the saved profile changes only after "keep".
    if let Err(error) = update(conn, &owner, &target.profile, &next, UPDATE_IN_MEMORY, limits.auth).await {
        // Denied, cancelled or refused: NetworkManager changed nothing. A
        // timed-out request might still land, so restore it to be sure.
        if error == "auth-timeout" {
            let restored = restore(conn, &owner, &target, limits).await;
            return done(report, false, if restored.is_ok() { "reverted" } else { "revert-failed" }, error, read(conn).await.ok());
        }
        return done(report, false, "unchanged", error, read(conn).await.ok());
    }
    report(&line("verifying", true, "", "", None));
    let mut failure = match bring_up(conn, &owner, &target, limits).await {
        Ok(active) => settled(conn, &owner, &target, &active, limits).await.err(),
        Err(error) => Some(error),
    };
    if failure.is_none() {
        // What NetworkManager holds now must be what was asked for.
        let held = profile_settings(conn, &owner, &target.profile).await.ok().map(|now| read_proxy(&now));
        if held.as_ref() != Some(&wanted) { failure = Some("not-applied"); }
    }
    let checked = if failure.is_none() { Some(recheck(&before, checks, limits).await) } else { None };
    let check = json!({"before": before.value(), "after": checked.as_ref().map(|(after, _)| after.value()),
                       "failed": checked.as_ref().map(|(_, failed)| failed.clone()).unwrap_or_default()});
    if checked.is_some_and(|(_, failed)| !failed.is_empty()) { failure = Some("check-failed"); }
    if let Some(error) = failure {
        let restored = restore(conn, &owner, &target, limits).await;
        return done(report, false, if restored.is_ok() { "reverted" } else { "revert-failed" }, error, view(conn, &check).await);
    }
    // A line written before the question is not an answer to it, but a
    // closed pipe still means nobody is there to answer.
    let mut closed = false;
    while let Ok(decision) = decisions.try_recv() {
        if decision == Decision::Closed { closed = true; }
    }
    let (decision, reason) = if closed { (Decision::Closed, "closed") } else {
        report(&json!({"phase": "confirm", "ok": true, "result": "", "error": "",
            "seconds": limits.confirm.as_secs(), "value": view(conn, &check).await}));
        match timeout(limits.confirm, decisions.recv()).await {
            Ok(Some(Decision::Closed) | None) => (Decision::Closed, "closed"),
            Ok(Some(decision)) => (decision, ""),
            // Nobody answered in time: the change was not confirmed.
            Err(_) => (Decision::Revert, "timeout"),
        }
    };
    if decision == Decision::Keep {
        let saved: Result<(), &'static str> = interactive(conn, &owner, target.profile.as_str(), PROFILE, "Save", &(), limits.auth).await;
        return match saved {
            Ok(()) => done(report, true, "kept", "", view(conn, &check).await),
            // Still applied, but only until NetworkManager restarts.
            Err(error) => done(report, false, "kept-unsaved", error, view(conn, &check).await),
        };
    }
    match restore(conn, &owner, &target, limits).await {
        Ok(()) => done(report, true, "reverted", reason, read(conn).await.ok()),
        Err(error) => done(report, false, "revert-failed", error, read(conn).await.ok()),
    }
}

// ---- process entry ---------------------------------------------------------------

pub(super) fn run(args: &[&str], emit: fn(&Value) -> io::Result<()>) -> io::Result<u8> {
    match *args {
        ["read"] => {
            let runtime = runtime_for_helper()?;
            let result = runtime.block_on(async {
                let conn = timeout(READ_LIMIT, Connection::system()).await.map_err(|_| "unavailable")?.map_err(|_| "unavailable")?;
                read(&conn).await
            });
            match result {
                Ok(mut value) => {
                    value["desktop"] = desktop_proxy();
                    emit(&json!({"ok": true, "value": value})).map(|()| 0)
                }
                Err(error) => emit(&json!({"ok": false, "error": error})).map(|()| 1),
            }
        }
        ["apply", request, "--confirm"] => {
            let parsed = if request.len() > REQUEST_LIMIT { Err("invalid-request") } else {
                serde_json::from_str::<Value>(request).map_err(|_| "invalid-request").and_then(|v| ProxyRequest::parse(&v))
            };
            let request = match parsed {
                Ok(request) => request,
                Err(error) => return emit(&line("done", false, "unchanged", error, None)).map(|()| 1),
            };
            // One proxy change at a time; the lock is released on exit.
            let Some(_lock) = runtime_lock(LOCK) else {
                return emit(&line("done", false, "unchanged", "busy", None)).map(|()| 1);
            };
            let runtime = runtime_for_helper()?;
            let (sender, mut decisions) = mpsc::channel(8);
            watch_stdin(sender);
            let mut report = |value: &Value| { let _ = emit(value); };
            let last = runtime.block_on(async {
                match timeout(READ_LIMIT, Connection::system()).await {
                    Ok(Ok(conn)) => apply(&conn, &request, &LIMITS, &CHECKS, &mut decisions, &mut report).await,
                    _ => done(&mut report, false, "unchanged", "unavailable", None),
                }
            });
            Ok(if last["ok"] == true { 0 } else { 1 })
        }
        // A change is never made without an explicit --confirm.
        ["apply", ..] => emit(&line("done", false, "unchanged", "confirm-required", None)).map(|()| 1),
        _ => Ok(2),
    }
}

#[cfg(test)]
#[path = "wired_proxy_tests.rs"]
mod tests;
