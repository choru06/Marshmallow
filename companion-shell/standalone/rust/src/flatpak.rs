// SPDX-License-Identifier: MIT
//! App managers and Flatpak, read only:
//! `--helper apps-store-status`, `--helper flatpak-apps [--online]` and
//! `--helper flatpak-permissions APP_ID [user|system]`.
//! Nothing is installed, updated, removed or launched, and no GUI is started.
//! `flatpak` runs with a fixed argv (no shell), stdin closed, stderr dropped and
//! a bounded time and output. Only `flatpak-apps --online` may contact a
//! remote, to refresh what Flatpak knows about available updates.
//! Installing and removing, each only on a confirmed request, are in
//! `flatpak_install.rs`.
use super::shell_helpers::{hidden, home, refusal, run_tool, which, Refusal, Reply};
use crate::auto_lock::boottime;
use serde_json::{json, Map, Value};
use std::{collections::{BTreeSet, HashSet}, env, fs::File, io::Read, path::{Path, PathBuf}, process::{Command, Stdio}, time::Duration};

const SCHEMA: u32 = 1;
const LIST_LIMIT: Duration = Duration::from_secs(10);
const REMOTES_LIMIT: Duration = Duration::from_secs(6);
const HELP_LIMIT: Duration = Duration::from_secs(4);
const CACHED_LIMIT: Duration = Duration::from_secs(15);
/// Downloading each remote's summary. With the list first, a request stays
/// within the shell's 45 s bridge timeout (10 + 30, or 10 + 4 + 15 cached).
const ONLINE_LIMIT: Duration = Duration::from_secs(30);
const INFO_LIMIT: Duration = Duration::from_secs(8);
const MAX_OUTPUT: usize = 1 << 20;
const MAX_APPS: usize = 1000;
const MAX_REMOTES: usize = 64;
const MAX_ENTRY: u64 = 1 << 20;
/// The largest integer JavaScript represents exactly.
const SAFE_INTEGER: u64 = (1 << 53) - 1;

const MISSING: Refusal = refusal("flatpak-missing", "Flatpak이 설치되어 있지 않습니다.");
const TIMEOUT: Refusal = refusal("flatpak-timeout", "Flatpak 응답이 늦습니다. 잠시 후 다시 확인하세요.");
const FAILED: Refusal = refusal("flatpak-failed", "Flatpak 정보를 읽지 못했습니다. 앱이 설치되어 있는지 확인하고 다시 시도하세요.");
const BAD_APP: Refusal = refusal("flatpak-app-invalid", "앱 ID가 올바르지 않습니다.");
const BAD_OPTION: Refusal = refusal("flatpak-option-invalid", "지원하지 않는 Flatpak 조회 방식입니다.");

pub(super) fn dispatch(args: &[&str]) -> Option<Reply<Value>> {
    Some(match args {
        ["apps-store-status"] => Ok(store_status()),
        ["flatpak-apps"] => apps(false),
        ["flatpak-apps", "--online"] => apps(true),
        ["flatpak-apps", ..] => Err(BAD_OPTION),
        ["flatpak-permissions", app] => permissions(app, None),
        ["flatpak-permissions", app, scope] => permissions(app, Some(scope)),
        ["flatpak-install-plan" | "flatpak-install" | "flatpak-remove", ..] => return install::dispatch(args),
        _ => return None,
    })
}

// ---- running flatpak -----------------------------------------------------------

#[derive(Debug)]
enum Outcome { Done(Vec<u8>), Missing, Timeout, Failed }

impl Outcome {
    fn state(&self) -> &'static str {
        match self { Self::Done(_) => "ok", Self::Missing => "flatpak-missing", Self::Timeout => "timeout", Self::Failed => "failed" }
    }
}

fn flatpak(args: &[&str], limit: Duration) -> Outcome {
    let Some(path) = which("flatpak") else { return Outcome::Missing };
    let mut command = Command::new(path);
    // C.UTF-8 keeps untranslated text and a '.' decimal point; plain C would
    // turn every non-ASCII letter of a name into '?'. Never the fancy table.
    command.args(args).stdin(Stdio::null()).env("LC_ALL", "C.UTF-8").env("FLATPAK_FANCY_OUTPUT", "0");
    let started = boottime();
    match run_tool(command, limit, MAX_OUTPUT) {
        Some((0, raw)) => Outcome::Done(raw),
        Some(_) => Outcome::Failed,
        None if boottime().saturating_sub(started) >= limit => Outcome::Timeout,
        None => Outcome::Failed,
    }
}

fn refused(outcome: Outcome) -> Reply<Vec<u8>> {
    match outcome {
        Outcome::Done(raw) => Ok(raw),
        Outcome::Missing => Err(MISSING),
        Outcome::Timeout => Err(TIMEOUT),
        Outcome::Failed => Err(FAILED),
    }
}

// ---- values --------------------------------------------------------------------

/// Flatpak's rule for an application ID: reverse DNS with at least three
/// elements of `[A-Za-z0-9_]`, none starting with a digit; `-` only in the last.
pub(super) fn app_id(id: &str) -> bool {
    let parts: Vec<&str> = id.split('.').collect();
    id.len() <= 255 && parts.len() >= 3 && parts.iter().enumerate().all(|(index, part)| {
        let last = index + 1 == parts.len();
        !part.is_empty() && !part.starts_with(|c: char| c.is_ascii_digit())
            && part.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || (last && b == b'-'))
    })
}

fn remote_name(name: &str) -> bool {
    (1..=128).contains(&name.len()) && !name.starts_with(['-', '.'])
        && name.bytes().all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
}

/// Displayable text, or None.
fn label(text: &str, max: usize) -> Option<String> {
    let text = text.trim();
    (!text.is_empty() && text.chars().count() <= max && !text.chars().any(hidden)).then(|| text.to_string())
}

/// "user", "system" or "system (ID)"; an administrator's ID is never echoed.
fn installation(text: &str) -> Option<&'static str> {
    match text {
        "user" => Some("user"),
        "system" => Some("system"),
        other if other.strip_prefix("system (").and_then(|id| id.strip_suffix(')')).is_some_and(remote_name) => Some("other"),
        _ => None,
    }
}

/// GLib's `g_format_size` text ("1.2 GB", "512 bytes") as approximate bytes.
fn approx_bytes(text: &str) -> Option<u64> {
    const SPACES: [char; 3] = [' ', '\u{a0}', '\u{202f}'];
    let text = text.trim();
    let (number, unit) = text.split_once(SPACES)?;
    let unit = unit.trim_start_matches(SPACES);
    let scale: u64 = match unit {
        "byte" | "bytes" => 1,
        "kB" => 1000, "MB" => 1000_u64.pow(2), "GB" => 1000_u64.pow(3), "TB" => 1000_u64.pow(4), "PB" => 1000_u64.pow(5),
        "KiB" => 1 << 10, "MiB" => 1 << 20, "GiB" => 1 << 30, "TiB" => 1 << 40, "PiB" => 1 << 50,
        _ => return None,
    };
    let (whole, fraction) = number.split_once('.').unwrap_or((number, ""));
    let digits = |part: &str, max: usize| part.len() <= max && part.bytes().all(|b| b.is_ascii_digit());
    if whole.is_empty() || !digits(whole, 7) || !digits(fraction, 3) || (scale == 1 && !fraction.is_empty()) { return None; }
    let tenths = 10_u64.pow(fraction.len() as u32);
    let exact = whole.parse::<u64>().ok()?.checked_mul(scale)?
        .checked_add(fraction.parse::<u64>().unwrap_or(0).checked_mul(scale)? / tenths)?;
    (exact <= SAFE_INTEGER).then_some(exact)
}

// ---- tables --------------------------------------------------------------------

#[derive(Debug, PartialEq, Eq)]
struct Rows<T> { rows: Vec<T>, skipped: usize, truncated: bool }

/// Flatpak's plain table: one row per line, cells separated by tabs. Each
/// row is right-trimmed, so empty trailing cells vanish. A title row is only
/// printed to a terminal; one is tolerated anyway.
fn table<T>(text: &str, count: usize, title: &str, limit: usize, parse: impl Fn(&[&str]) -> Option<T>) -> Rows<T> {
    let mut rows = Rows { rows: Vec::new(), skipped: 0, truncated: false };
    for (index, line) in text.lines().filter(|line| !line.trim().is_empty()).enumerate() {
        let mut cells: Vec<&str> = line.split('\t').collect();
        if index == 0 && cells[0] == title { continue; }
        cells.resize(cells.len().max(count), "");
        match (cells.len() == count).then(|| parse(&cells)).flatten() {
            Some(_) if rows.rows.len() >= limit => { rows.truncated = true; break; }
            Some(row) => rows.rows.push(row),
            None => rows.skipped += 1,
        }
    }
    rows
}

const INSTALLED_COLUMNS: &str = "--columns=application,name,version,origin,installation,size";

#[derive(Debug, PartialEq, Eq)]
struct Installed { app_id: String, name: Option<String>, version: Option<String>, origin: Option<String>,
                   installation: Option<&'static str>, bytes: Option<u64> }

fn installed(row: &[&str]) -> Option<Installed> {
    let [id, name, version, origin, place, size] = row else { return None };
    app_id(id).then(|| Installed {
        app_id: id.to_string(), name: label(name, 256), version: label(version, 128),
        origin: remote_name(origin).then(|| origin.to_string()), installation: installation(place), bytes: approx_bytes(size),
    })
}

fn parse_installed(text: &str) -> Rows<Installed> { table(text, 6, "Application ID", MAX_APPS, installed) }

/// No name or version column: either makes remote-ls refresh AppStream data,
/// which for a system installation writes to it, even when only reading.
const UPDATE_COLUMNS: &str = "--columns=application,origin,download-size,installed-size";

#[derive(Debug, PartialEq, Eq)]
struct Update { app_id: String, origin: Option<String>, download: Option<u64>, installed: Option<u64> }

fn update(row: &[&str]) -> Option<Update> {
    let [id, origin, download, size] = row else { return None };
    app_id(id).then(|| Update {
        app_id: id.to_string(), origin: remote_name(origin).then(|| origin.to_string()),
        download: approx_bytes(download), installed: approx_bytes(size),
    })
}

fn parse_updates(text: &str) -> Rows<Update> { table(text, 4, "Application ID", MAX_APPS, update) }

const REMOTE_COLUMNS: &str = "--columns=name,options,url";

#[derive(Clone, Debug, PartialEq, Eq)]
struct Remote { name: String, installation: Option<&'static str>, disabled: bool, gpg_verify: bool, transport: &'static str,
                host: Option<String> }

/// The scheme and host of a remote's URL: never its user, password, port or path.
fn url_host(url: &str) -> (&'static str, Option<String>) {
    let Some((scheme, rest)) = url.trim().split_once("://") else { return ("other", None) };
    let transport = match scheme.to_ascii_lowercase().as_str() {
        "https" => "https", "http" => "http", "file" => "file", "oci+https" => "oci+https", "oci+http" => "oci+http",
        _ => return ("other", None),
    };
    let authority = rest.split(['/', '?', '#']).next().unwrap_or("");
    let address = authority.rsplit_once('@').map_or(authority, |(_, address)| address);
    let host = match address.strip_prefix('[') {
        Some(inside) => inside.split_once(']').map(|(inside, _)| inside)
            .filter(|inside| inside.contains(':') && inside.bytes().all(|b| b.is_ascii_hexdigit() || b":.".contains(&b)))
            .map(|inside| format!("[{inside}]")),
        None => Some(address.split(':').next().unwrap_or(""))
            .filter(|host| host.bytes().all(|b| b.is_ascii_alphanumeric() || b"-.".contains(&b)) && !host.starts_with(['-', '.']))
            .map(str::to_string),
    };
    (transport, host.filter(|host| (1..=253).contains(&host.len()) && transport != "file").map(|host| host.to_ascii_lowercase()))
}

fn remote(row: &[&str]) -> Option<Remote> {
    let [name, options, url] = row else { return None };
    if !remote_name(name) { return None; }
    let options: Vec<&str> = options.split(',').map(str::trim).collect();
    // With more than one installation the first option names it.
    let place = options.first().and_then(|first| installation(first));
    let (transport, host) = url_host(url);
    Some(Remote { name: name.to_string(), installation: place, disabled: options.contains(&"disabled"),
                  gpg_verify: !options.contains(&"no-gpg-verify"), transport, host })
}

fn parse_remotes(text: &str) -> Rows<Remote> { table(text, 3, "Name", MAX_REMOTES, remote) }

// ---- app managers --------------------------------------------------------------

/// Graphical app managers: an id, its programs and its desktop entries.
const MANAGERS: [(&str, &[&str], &[&str]); 9] = [
    ("gnome-software", &["gnome-software"], &["org.gnome.Software.desktop"]),
    ("plasma-discover", &["plasma-discover"], &["org.kde.discover.desktop"]),
    ("cosmic-store", &["cosmic-store"], &["com.system76.CosmicStore.desktop"]),
    ("elementary-appcenter", &["io.elementary.appcenter"], &["io.elementary.appcenter.desktop"]),
    ("mintinstall", &["mintinstall"], &["mintinstall.desktop"]),
    ("snap-store", &["snap-store"], &["snap-store_snap-store.desktop"]),
    ("pamac", &["pamac-manager"], &["org.manjaro.pamac.manager.desktop"]),
    // Flatpak-only stores have no program on PATH.
    ("bazaar", &[], &["io.github.kolunmi.Bazaar.desktop"]),
    ("warehouse", &[], &["io.github.flattool.Warehouse.desktop"]),
];

/// The manager each desktop ships, if it is there to open.
fn preferred(desktops: &str, openable: &[&'static str]) -> Option<&'static str> {
    let native = desktops.split(':').find_map(|desktop| match desktop.to_ascii_lowercase().as_str() {
        "kde" => Some("plasma-discover"),
        "gnome" => Some("gnome-software"),
        "cosmic" => Some("cosmic-store"),
        "pantheon" => Some("elementary-appcenter"),
        "x-cinnamon" | "cinnamon" => Some("mintinstall"),
        _ => None,
    });
    native.and_then(|id| openable.iter().copied().find(|candidate| *candidate == id)).or_else(|| openable.first().copied())
}

/// `Hidden=true` in the `[Desktop Entry]` group deletes the entry.
fn entry_hidden(text: &str) -> bool {
    let mut group = false;
    for line in text.lines().map(str::trim) {
        if line.starts_with('[') { group = line == "[Desktop Entry]"; continue; }
        if let Some((key, value)) = line.split_once('=') {
            if group && key.trim() == "Hidden" && value.trim() == "true" { return true; }
        }
    }
    false
}

/// XDG data directories in lookup order, plus Flatpak and snap exports that a
/// session started without their profile scripts would miss.
fn data_dirs(home: Option<&Path>, data_home: Option<&str>, data_dirs: Option<&str>) -> Vec<PathBuf> {
    let mut dirs: Vec<PathBuf> = Vec::new();
    dirs.extend(data_home.map(PathBuf::from).filter(|path| path.is_absolute()).or_else(|| home.map(|home| home.join(".local/share"))));
    let shared = data_dirs.filter(|dirs| !dirs.is_empty()).unwrap_or("/usr/local/share:/usr/share");
    dirs.extend(shared.split(':').map(PathBuf::from).filter(|path| path.is_absolute()));
    dirs.extend(home.map(|home| home.join(".local/share/flatpak/exports/share")));
    dirs.extend(["/var/lib/flatpak/exports/share", "/var/lib/snapd/desktop"].map(PathBuf::from));
    let mut seen = HashSet::new();
    dirs.retain(|dir| seen.insert(dir.clone()));
    dirs
}

/// The first entry with this ID wins, and a hidden one masks the rest.
fn desktop_entry(dirs: &[PathBuf], id: &str) -> bool {
    for dir in dirs {
        let Ok(mut file) = File::open(dir.join("applications").join(id)) else { continue };
        let mut text = String::new();
        let regular = file.metadata().is_ok_and(|info| info.is_file() && info.len() <= MAX_ENTRY);
        if !regular || file.by_ref().take(MAX_ENTRY).read_to_string(&mut text).is_err() { return false; }
        return !entry_hidden(&text);
    }
    false
}

fn store_status() -> Value {
    let home = home();
    let dirs = data_dirs(home.as_deref(), env::var("XDG_DATA_HOME").ok().as_deref(), env::var("XDG_DATA_DIRS").ok().as_deref());
    let (mut managers, mut openable) = (Vec::new(), Vec::new());
    for (id, programs, entries) in MANAGERS {
        let program = programs.iter().any(|program| which(program).is_some());
        let entry = entries.iter().copied().find(|entry| desktop_entry(&dirs, entry));
        if !program && entry.is_none() { continue; }
        if entry.is_some() { openable.push(id); }
        managers.push(json!({"id": id, "desktopId": entry, "executable": program, "openable": entry.is_some()}));
    }
    let preferred = preferred(&env::var("XDG_CURRENT_DESKTOP").unwrap_or_default(), &openable);
    let flatpak = match flatpak(&["remotes", "--show-disabled", REMOTE_COLUMNS], REMOTES_LIMIT) {
        Outcome::Done(raw) => {
            let remotes = parse_remotes(&String::from_utf8_lossy(&raw));
            json!({"state": "ok", "remotes": remotes.rows.iter().map(|remote| json!({
                "name": remote.name, "installation": remote.installation, "disabled": remote.disabled,
                "transport": remote.transport, "host": remote.host,
            })).collect::<Vec<_>>(), "skipped": remotes.skipped, "truncated": remotes.truncated})
        }
        other => json!({"state": other.state()}),
    };
    json!({"schemaVersion": SCHEMA, "managers": managers, "preferred": preferred, "flatpak": flatpak})
}

// ---- installed apps and updates ------------------------------------------------

/// Updates as Flatpak knows them. Without `online` only its cached remote
/// metadata is read; a flatpak without `--cached` is not asked at all.
fn updates(online: bool) -> Result<Rows<Update>, &'static str> {
    if !online {
        match flatpak(&["remote-ls", "--help"], HELP_LIMIT) {
            Outcome::Done(raw) if String::from_utf8_lossy(&raw).contains("--cached") => (),
            Outcome::Done(_) => return Err("unsupported"),
            other => return Err(other.state()),
        }
    }
    let mut args = vec!["remote-ls", "--updates", "--app"];
    if !online { args.push("--cached"); }
    args.push(UPDATE_COLUMNS);
    match flatpak(&args, if online { ONLINE_LIMIT } else { CACHED_LIMIT }) {
        Outcome::Done(raw) => Ok(parse_updates(&String::from_utf8_lossy(&raw))),
        other => Err(other.state()),
    }
}

/// An update is matched by app ID and remote; Flatpak does not say which
/// installation it is for, so a copy in each installation is marked.
fn merge(installed: Rows<Installed>, updates: Result<Rows<Update>, &'static str>, online: bool) -> Value {
    let source = if online { "network" } else { "cache" };
    let (known, state) = match &updates {
        Ok(found) => (Some(&found.rows), json!({"state": "ok", "source": source, "count": found.rows.len()})),
        Err(state) => (None, json!({"state": state, "source": source})),
    };
    let apps: Vec<Value> = installed.rows.iter().map(|app| {
        let found = known.and_then(|rows| rows.iter().find(|row| row.app_id == app.app_id
            && (row.origin.is_none() || app.origin.is_none() || row.origin == app.origin)));
        json!({
            "appId": app.app_id, "name": app.name, "version": app.version, "origin": app.origin,
            "installation": app.installation, "installedBytes": app.bytes,
            "updateAvailable": known.map(|_| found.is_some()),
            "update": found.map(|row| json!({"downloadBytes": row.download, "installedBytes": row.installed})),
        })
    }).collect();
    json!({"schemaVersion": SCHEMA, "apps": apps, "skipped": installed.skipped, "truncated": installed.truncated, "updates": state})
}

fn apps(online: bool) -> Reply<Value> {
    let raw = refused(flatpak(&["list", "--app", INSTALLED_COLUMNS], LIST_LIMIT))?;
    let installed = parse_installed(&String::from_utf8_lossy(&raw));
    Ok(merge(installed, updates(online), online))
}

// ---- permissions ---------------------------------------------------------------

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
enum Access { ReadOnly, ReadWrite }

impl Access {
    fn name(self) -> &'static str { match self { Self::ReadOnly => "ro", Self::ReadWrite => "rw" } }
}

/// Flatpak's names and the reply's.
const SHARED: [(&str, &str); 2] = [("network", "network"), ("ipc", "ipc")];
const SOCKETS: [(&str, &str); 11] = [
    ("x11", "x11"), ("fallback-x11", "fallbackX11"), ("wayland", "wayland"), ("pulseaudio", "pulseaudio"),
    ("session-bus", "sessionBus"), ("system-bus", "systemBus"), ("ssh-auth", "sshAuth"), ("pcsc", "pcsc"),
    ("cups", "cups"), ("gpg-agent", "gpgAgent"), ("inherit-wayland-socket", "inheritWaylandSocket"),
];
const DEVICES: [(&str, &str); 6] = [("all", "all"), ("dri", "gpu"), ("input", "input"), ("usb", "usb"), ("kvm", "kvm"), ("shm", "shm")];
const FEATURES: [(&str, &str); 5] = [("devel", "devel"), ("multiarch", "multiarch"), ("bluetooth", "bluetooth"), ("canbus", "canbus"),
                                     ("per-app-dev-shm", "perAppDevShm")];

#[derive(Debug, Default, PartialEq, Eq)]
struct Permissions {
    host: Option<Access>, host_system: Option<Access>, home: Option<Access>, home_folders: usize, other_paths: usize,
    granted: BTreeSet<&'static str>, session_talk: usize, session_own: usize, system_talk: usize, system_own: usize, unknown: usize,
}

/// A key file string list: `;`-separated with backslash escapes.
fn items(value: &str) -> Vec<String> {
    let (mut items, mut item, mut chars) = (Vec::new(), String::new(), value.chars());
    while let Some(c) = chars.next() {
        match c {
            '\\' => item.extend(chars.next()),
            ';' => items.push(std::mem::take(&mut item)),
            _ => item.push(c),
        }
    }
    items.push(item);
    items.retain(|item| !item.trim().is_empty());
    items
}

impl Permissions {
    /// One `shared`, `sockets`, `devices` or `features` value; `!` revokes it.
    fn flag(&mut self, known: &[(&'static str, &str)], value: &str) {
        // "if:NAME:CONDITION" follows a plain "NAME" kept for older flatpak.
        if value.starts_with("if:") { return; }
        let (revoked, name) = value.strip_prefix('!').map_or((false, value), |name| (true, name));
        match known.iter().find(|(flatpak, _)| *flatpak == name) {
            Some((flatpak, _)) if revoked => { self.granted.remove(flatpak); }
            Some((flatpak, _)) => { self.granted.insert(*flatpak); }
            None => self.unknown += 1,
        }
    }

    fn filesystem(&mut self, value: &str) {
        if value == "!host:reset" { return; }
        let (revoked, value) = value.strip_prefix('!').map_or((false, value), |value| (true, value));
        let (path, access) = match value.rsplit_once(':') {
            Some((path, "ro")) => (path, Access::ReadOnly),
            Some((path, "rw" | "create")) => (path, Access::ReadWrite),
            _ => (value, Access::ReadWrite),
        };
        let slot = match path {
            "host" | "host-root" => &mut self.host,
            "host-os" | "host-etc" => &mut self.host_system,
            "home" | "~" => &mut self.home,
            _ => {
                let counter = if path.starts_with("~/") || path.starts_with("home/") || (path.starts_with("xdg-") && !path.starts_with("xdg-run")) {
                    &mut self.home_folders
                } else if path.starts_with('/') || path.starts_with("xdg-run/") {
                    &mut self.other_paths
                } else {
                    &mut self.unknown
                };
                if !revoked { *counter += 1; }
                return;
            }
        };
        *slot = if revoked { None } else { (*slot).max(Some(access)) };
    }

    fn has(&self, name: &str) -> bool { self.granted.contains(name) }

    fn value(&self, app: &str, place: Option<&str>) -> Value {
        let mut value = self.summary();
        value["schemaVersion"] = json!(SCHEMA);
        value["appId"] = json!(app);
        value["installation"] = json!(place);
        value
    }

    /// The categories alone, for an installed app or an install plan.
    fn summary(&self) -> Value {
        let flags = |known: &[(&str, &str)]| known.iter().map(|(flatpak, reply)| ((*reply).to_string(), json!(self.has(flatpak)))).collect::<Map<_, _>>();
        let mut highlights = Vec::new();
        for (on, code) in [(self.host.is_some(), "host-files"), (self.home.is_some(), "home-files"), (self.has("all"), "all-devices"),
                           (self.has("session-bus"), "session-bus"), (self.has("system-bus"), "system-bus"),
                           (self.has("x11"), "x11"), (self.has("devel"), "devel")] {
            if on { highlights.push(code); }
        }
        json!({
            "filesystems": {"host": self.host.map(Access::name), "hostSystem": self.host_system.map(Access::name),
                            "home": self.home.map(Access::name), "homeFolders": self.home_folders, "otherPaths": self.other_paths},
            "network": self.has("network"), "ipc": self.has("ipc"),
            "sockets": flags(&SOCKETS[..]), "devices": flags(&DEVICES[..]), "features": flags(&FEATURES[..]),
            "dbus": {"sessionTalk": self.session_talk, "sessionOwn": self.session_own,
                     "systemTalk": self.system_talk, "systemOwn": self.system_own},
            "unknown": self.unknown, "highlights": highlights,
        })
    }
}

/// `flatpak info --show-permissions`: the `[Context]` group and the two bus
/// policies of a key file. None for text that is not a key file.
fn parse_permissions(text: &str) -> Option<Permissions> {
    #[derive(PartialEq)]
    enum Group { Context, Session, System, Other }
    let (mut found, mut group) = (Permissions::default(), Group::Other);
    for line in text.lines().map(str::trim) {
        if line.is_empty() || line.starts_with('#') { continue; }
        if let Some(name) = line.strip_prefix('[') {
            group = match name.strip_suffix(']')? {
                "Context" => Group::Context,
                "Session Bus Policy" => Group::Session,
                "System Bus Policy" => Group::System,
                _ => Group::Other,
            };
            continue;
        }
        let (key, value) = line.split_once('=')?;
        let (key, value) = (key.trim(), value.trim());
        match group {
            Group::Context => {
                let known: &[(&str, &str)] = match key {
                    "shared" => &SHARED,
                    "sockets" => &SOCKETS,
                    "devices" => &DEVICES,
                    "features" => &FEATURES,
                    "filesystems" => { items(value).iter().for_each(|item| found.filesystem(item.trim())); continue; }
                    _ => continue,
                };
                items(value).iter().for_each(|item| found.flag(known, item.trim()));
            }
            Group::Session | Group::System => {
                let system = group == Group::System;
                match value {
                    "talk" if system => found.system_talk += 1,
                    "talk" => found.session_talk += 1,
                    "own" if system => found.system_own += 1,
                    "own" => found.session_own += 1,
                    "see" | "none" => (),
                    _ => found.unknown += 1,
                }
            }
            Group::Other => (),
        }
    }
    Some(found)
}

fn permissions(app: &str, scope: Option<&str>) -> Reply<Value> {
    if !app_id(app) { return Err(BAD_APP); }
    let place = match scope {
        None => None,
        Some(scope @ ("user" | "system")) => Some(scope),
        Some(_) => return Err(BAD_OPTION),
    };
    let flag = place.map(|place| if place == "user" { "--user" } else { "--system" });
    let args: Vec<&str> = ["info"].into_iter().chain(flag).chain(["--show-permissions", app]).collect();
    let raw = refused(flatpak(&args, INFO_LIMIT))?;
    let found = std::str::from_utf8(&raw).ok().and_then(parse_permissions).ok_or(FAILED)?;
    Ok(found.value(app, place))
}

#[path = "flatpak_install.rs"]
mod install;

#[cfg(test)]
#[path = "flatpak_tests.rs"]
mod tests;
