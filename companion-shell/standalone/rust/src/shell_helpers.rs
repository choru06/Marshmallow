// SPDX-License-Identifier: MIT
//! One-shot shell helpers: `--helper VERB ARGS...` prints one JSON reply.
//! Verbs and replies match bridge.py (and recording_result.py, session_extras.py)
//! which they replace in the standalone session. See BridgeRequestLogic.js.
use super::{accounts, app_icons, app_permissions, default_apps, desktop_apps, device_status, disk_health,
            favorite_folders, file_preview, hangul_input, hotspot, keyring, locale_time, media_privacy,
            power_thermal, printer_control, recent_files, session_actions, session_diagnostics, snap_zones,
            storage, system_update_details, system_updates, unique_owner, vpn_helpers, wifi_hotspot,
            wifi_nearby, wifi_portal, wired, wired_settings, NM, NM_PATH};
use crate::{auto_lock::boottime, capture::{file_uri, hand_off, resolve, wait_child, which_in, Waited}};
use serde_json::{json, Value};
use std::{collections::{BTreeSet, HashMap}, env, fs::{self, File, OpenOptions}, future::Future, io::{self, Read},
          net::IpAddr, os::{fd::AsRawFd, unix::{ffi::OsStrExt, fs::{FileExt, MetadataExt, OpenOptionsExt}, process::CommandExt}},
          path::{Path, PathBuf}, process::{Child, Command, Stdio}, thread, time::{Duration, Instant, SystemTime}};
use tokio::time::timeout;
use zbus::{Connection, Proxy, zvariant::OwnedValue};

/// A stable code, a message for the user and sometimes the observed state.
#[derive(Debug)]
pub(super) struct Refusal { pub(super) code: &'static str, pub(super) message: &'static str, pub(super) value: Option<Value> }
pub(super) type Reply<T> = Result<T, Refusal>;

pub(super) const fn refusal(code: &'static str, message: &'static str) -> Refusal {
    Refusal { code, message, value: None }
}

/// Run a bus request to completion, or None after `limit`.
pub(super) fn on_bus<T>(limit: Duration, work: impl Future<Output = zbus::Result<T>>) -> Option<T> {
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().ok()?;
    runtime.block_on(async { timeout(limit, work).await.ok()?.ok() })
}

/// Like `on_bus`, but keeps the bus error for the caller to explain.
/// Err(None) when the deadline passed or no runtime could start.
pub(super) fn on_bus_error<T>(limit: Duration, work: impl Future<Output = zbus::Result<T>>) -> Result<T, Option<zbus::Error>> {
    let Ok(runtime) = tokio::runtime::Builder::new_current_thread().enable_all().build() else { return Err(None) };
    runtime.block_on(async {
        match timeout(limit, work).await {
            Ok(result) => result.map_err(Some),
            Err(_) => Err(None),
        }
    })
}

// ---- tools ---------------------------------------------------------------------

/// Everything the child writes before the deadline, or None.
fn collect(child: &mut Child, deadline: Duration, max: usize) -> io::Result<Option<(i32, Vec<u8>)>> {
    let Some(mut stdout) = child.stdout.take() else { return Ok(None) };
    let (mut raw, mut chunk) = (Vec::new(), [0; 4096]);
    loop {
        let remaining = deadline.saturating_sub(boottime());
        if remaining.is_zero() || raw.len() > max { return Ok(None); }
        // poll may pause in suspend: recheck the boot-time deadline regularly.
        let millis = remaining.min(Duration::from_millis(249)).as_millis() as libc::c_int + 1;
        let mut polled = libc::pollfd { fd: stdout.as_raw_fd(), events: libc::POLLIN, revents: 0 };
        // SAFETY: one valid pollfd for the duration of the call.
        let ready = unsafe { libc::poll(&mut polled, 1, millis) };
        if ready < 0 {
            let error = io::Error::last_os_error();
            if error.kind() != io::ErrorKind::Interrupted { return Err(error); }
        }
        if ready <= 0 { continue; }
        match stdout.read(&mut chunk)? {
            0 => break,
            count => raw.extend_from_slice(&chunk[..count]),
        }
    }
    Ok(collect_exit(child, deadline, boottime)?.map(|code| (code, raw)))
}

/// EOF is not child completion. Keep the boot-time deadline through the
/// final wait, even if the machine suspends after the pipe is closed.
fn collect_exit(child: &mut Child, deadline: Duration, mut clock: impl FnMut() -> Duration) -> io::Result<Option<i32>> {
    loop {
        let remaining = deadline.saturating_sub(clock());
        if remaining.is_zero() { return Ok(None); }
        let slice = remaining.min(Duration::from_millis(50));
        match wait_child(child, Instant::now() + slice, false)? {
            Waited::Exited(code) => return Ok((clock() < deadline).then_some(code)),
            Waited::Expired => continue,
            Waited::Cancelled => return Ok(None),
        }
    }
}

/// The exit code and whole output, or None if it did not finish in time.
pub(super) fn run_tool(command: Command, limit: Duration, max: usize) -> Option<(i32, Vec<u8>)> {
    run_tool_in(command, limit, max, "C")
}

/// As run_tool, in another fixed locale (such as C.UTF-8 for UTF-8 text with C messages).
pub(super) fn run_tool_in(mut command: Command, limit: Duration, max: usize, locale: &str) -> Option<(i32, Vec<u8>)> {
    if limit.is_zero() { return None; }
    let deadline = boottime() + limit;
    // Use the requested locale unless the caller set LC_ALL itself (for example C.UTF-8).
    if command.get_envs().all(|(key, _)| key != "LC_ALL") { command.env("LC_ALL", locale); }
    let mut child = command.stdout(Stdio::piped()).stderr(Stdio::null()).spawn().ok()?;
    let result = collect(&mut child, deadline, max).ok().flatten();
    if result.is_none() {
        let _ = child.kill();
        // A killed task can still be stuck in the kernel: never wait for long.
        let _ = wait_child(&mut child, Instant::now() + Duration::from_millis(200), false);
    }
    result
}

pub(super) fn which(name: &str) -> Option<PathBuf> { which_in(env::var_os("PATH").as_deref(), name) }

pub(super) fn tool(name: &str, args: &[&str], limit: Duration, max: usize) -> Option<(i32, Vec<u8>)> {
    let mut command = Command::new(which(name)?);
    command.args(args).stdin(Stdio::null());
    run_tool(command, limit, max)
}

pub(super) fn home() -> Option<PathBuf> {
    env::var_os("HOME").map(PathBuf::from).filter(|home| home.is_absolute())
}

/// Control, invisible format and bidi characters.
pub(super) fn hidden(c: char) -> bool {
    c.is_control() || matches!(c as u32, 0xad | 0x600..=0x605 | 0x61c | 0x6dd | 0x70f | 0x890 | 0x891 | 0x8e2 | 0x180e
        | 0x200b..=0x200f | 0x2028..=0x202e | 0x2060..=0x206f | 0xfeff | 0xfff9..=0xfffb | 0x110bd | 0x110cd
        | 0x13430..=0x1343f | 0x1bca0..=0x1bca3 | 0x1d173..=0x1d17a | 0xe0000..=0xe007f)
}

// ---- opening folders -----------------------------------------------------------

pub(super) const NO_FILE_MANAGER: Refusal = refusal("file-manager-unavailable", "파일 관리자를 열 수 없습니다. 기본 파일 관리자를 확인하세요.");

/// Hand one fixed URI to the file manager; never execute the target itself.
pub(super) fn launch_file_manager(kio_uri: &str, gio_uri: &str, unavailable: Refusal, failed: Refusal) -> Reply<Value> {
    let desktop = env::var("XDG_CURRENT_DESKTOP").unwrap_or_default().to_lowercase();
    let gio = which("gio");
    let kio = which("kioclient6").or_else(|| which("kioclient"))
        .filter(|_| gio.is_none() || desktop.split(':').any(|name| name == "kde"));
    // Never try a second launcher after a failed or possibly accepted request.
    let argv = match (kio, gio) {
        (Some(kio), _) => [kio.to_string_lossy().into_owned(), "exec".into(), kio_uri.into()],
        (None, Some(gio)) => [gio.to_string_lossy().into_owned(), "open".into(), gio_uri.into()],
        _ => return Err(unavailable),
    };
    hand_off(&argv).map_err(|_| failed)?;
    Ok(json!({"requested": true}))
}

fn open_trash() -> Reply<Value> {
    launch_file_manager("trash:/", "trash:///",
        refusal("trash-unavailable", "휴지통을 열 수 없습니다. 파일 관리자의 휴지통을 확인하세요."),
        refusal("trash-open-failed", "휴지통 열기 요청에 실패했습니다. 파일 관리자에서 다시 시도하세요."))
}

fn open_file_manager() -> Reply<Value> {
    let home = home().filter(|home| home.is_dir()).ok_or(NO_FILE_MANAGER)?;
    let uri = file_uri(&home);
    launch_file_manager(&uri, &uri, NO_FILE_MANAGER,
        refusal("file-manager-open-failed", "파일 관리자를 열지 못했습니다. 기본 파일 관리자를 확인하세요."))
}

const NO_PLACE: Refusal = refusal("place-unavailable", "이 폴더를 찾지 못했습니다. 파일 관리자에서 위치를 확인하세요.");

/// `xdg-user-dir KEY`, or None for an unreadable or relative one.
fn user_dir(key: &str) -> Option<PathBuf> {
    let (0, raw) = tool("xdg-user-dir", &[key], Duration::from_secs(4), 8192)? else { return None };
    let text = String::from_utf8(raw).ok()?;
    Some(PathBuf::from(text.trim_end_matches('\n'))).filter(|path| path.is_absolute())
}

/// Resolve one explicitly chosen user directory without scanning files.
fn file_place(place: &str) -> Reply<Value> {
    let key = match place {
        "home" => "", "downloads" => "DOWNLOAD", "documents" => "DOCUMENTS", "pictures" => "PICTURES",
        "desktop" => "DESKTOP", "music" => "MUSIC", "videos" => "VIDEOS",
        _ => return Err(refusal("place-invalid", "지원하지 않는 파일 위치입니다.")),
    };
    let home = home().and_then(|home| home.canonicalize().ok()).filter(|home| home.is_dir()).ok_or(NO_PLACE)?;
    if key.is_empty() { return Ok(json!({"url": file_uri(&home)})); }
    // XDG disables a special directory by pointing it at HOME; only hand off a folder inside it.
    let folder = user_dir(key).and_then(|path| path.canonicalize().ok())
        .filter(|path| *path != home && path.starts_with(&home) && path.is_dir()).ok_or(NO_PLACE)?;
    Ok(json!({"url": file_uri(&folder)}))
}

/// Resolve an explicitly entered literal directory confined to HOME.
fn file_folder(value: &str) -> Reply<Value> {
    if value.is_empty() || value.chars().count() > 4096 || !(value.starts_with("~/") || value.starts_with('/'))
        || value.contains("//") || value.contains('\\') || value.split('/').any(|part| part == "..") || value.chars().any(hidden) {
        return Err(refusal("place-invalid", "홈 안의 폴더 경로를 입력하세요."));
    }
    let home = home().and_then(|home| home.canonicalize().ok()).filter(|home| home.is_dir()).ok_or(NO_PLACE)?;
    let target = value.strip_prefix("~/").map_or_else(|| PathBuf::from(value), |rest| home.join(rest));
    let folder = target.canonicalize().ok()
        .filter(|path| path.starts_with(&home) && path.is_dir() && readable_dir(path)).ok_or(NO_PLACE)?;
    Ok(json!({"url": file_uri(&folder)}))
}

pub(super) fn readable_dir(path: &Path) -> bool {
    std::ffi::CString::new(path.as_os_str().as_bytes())
        // SAFETY: a valid C string.
        .is_ok_and(|path| unsafe { libc::access(path.as_ptr(), libc::R_OK | libc::X_OK) } == 0)
}

// ---- network -------------------------------------------------------------------

fn device_name(value: &Value) -> Option<&str> {
    value.as_str().filter(|name| (1..=128).contains(&name.chars().count()) && !name.chars().any(hidden))
}

fn unusable(address: &IpAddr) -> bool { address.is_unspecified() || address.is_multicast() }

/// Main-table defaults, not the policy route selected for a destination.
fn parse_routes(raw: &[u8], ipv6: bool) -> Option<Vec<Value>> {
    let routes: Vec<Value> = serde_json::from_slice(raw).ok()?;
    if routes.len() > 32 { return None; }
    let mut rows = Vec::new();
    for route in &routes {
        if !matches!(route["dst"].as_str(), Some("default" | "0.0.0.0/0" | "::/0")) { return None; }
        if !route["type"].is_null() && route["type"] != "unicast" { return None; }
        if !route["metric"].is_null() && !route["metric"].as_u64().is_some_and(|metric| metric <= u32::MAX.into()) { return None; }
        let hops = match &route["nexthops"] {
            Value::Null => std::slice::from_ref(route),
            hops => hops.as_array()?.as_slice(),
        };
        if hops.is_empty() || rows.len() + hops.len() > 32 { return None; }
        for hop in hops {
            let hop = hop.as_object()?;
            if hop.contains_key("via") || hop.contains_key("encap") { return None; }
            let device = device_name(hop.get("dev")?)?;
            let gateway = match hop.get("gateway") {
                None | Some(Value::Null) if hop.contains_key("nhid") || !route["nhid"].is_null() => return None,
                None | Some(Value::Null) => None,
                Some(gateway) => {
                    let address: IpAddr = gateway.as_str()?.parse().ok()?;
                    if address.is_ipv6() != ipv6 || unusable(&address) || address.is_loopback() { return None; }
                    Some(address.to_string())
                }
            };
            let row = json!({"device": device, "gateway": gateway, "metric": route["metric"]});
            if !rows.contains(&row) { rows.push(row); }
        }
    }
    Some(rows)
}

fn default_routes(family: &str) -> Value {
    let args = ["-j", family, "route", "show", "table", "main", "default"];
    match tool("ip", &args, Duration::from_secs(2), 262_144) {
        Some((0, raw)) => parse_routes(&raw, family == "-6").map_or(Value::Null, Value::from),
        _ => Value::Null,
    }
}

/// Configured nameservers only, including a possible local resolver stub.
fn parse_dns(text: &str) -> Option<Vec<String>> {
    let mut servers: Vec<String> = Vec::new();
    for line in text.lines() {
        let mut fields = line.split(['#', ';']).next().unwrap_or("").split_whitespace();
        if fields.next() != Some("nameserver") { continue; }
        let (server, None) = (fields.next()?, fields.next()) else { return None };
        if server.len() > 64 { return None; }
        let (host, zone) = match server.split_once('%') { Some((host, zone)) => (host, Some(zone)), None => (server, None) };
        let address: IpAddr = host.parse().ok()?;
        if unusable(&address) { return None; }
        let mut name = address.to_string();
        if let Some(zone) = zone {
            let valid = (1..=15).contains(&zone.len()) && zone.bytes().all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b));
            if !address.is_ipv6() || !valid { return None; }
            name = format!("{name}%{zone}");
        }
        if !servers.contains(&name) { servers.push(name); }
        if servers.len() > 16 { return None; }
    }
    Some(servers)
}

fn dns_servers() -> Option<Vec<String>> {
    let file = OpenOptions::new().read(true).custom_flags(libc::O_NONBLOCK).open("/etc/resolv.conf").ok()?;
    if !file.metadata().ok()?.is_file() { return None; }
    let mut text = String::new();
    file.take(65_537).read_to_string(&mut text).ok()?;
    if text.len() > 65_536 { None } else { parse_dns(&text) }
}

fn network_routing() -> Value {
    thread::scope(|scope| {
        let ipv4 = scope.spawn(|| default_routes("-4"));
        let ipv6 = scope.spawn(|| default_routes("-6"));
        json!({"ipv4": ipv4.join().unwrap_or(Value::Null), "ipv6": ipv6.join().unwrap_or(Value::Null), "dns": dns_servers()})
    })
}

/// Assigned addresses, not Internet reachability or connection secrets.
fn parse_addresses(raw: &[u8]) -> Option<Value> {
    let devices: Vec<Value> = serde_json::from_slice(raw).ok()?;
    if devices.len() > 64 { return None; }
    let (mut rows, mut names, mut count) = (Vec::new(), BTreeSet::new(), 0);
    for device in &devices {
        let flags: Vec<&str> = device["flags"].as_array()?.iter().map(Value::as_str).collect::<Option<_>>()?;
        if flags.contains(&"LOOPBACK") || !flags.contains(&"UP") { continue; }
        let name = device_name(&device["ifname"])?;
        if !names.insert(name) { return None; }
        let entries = device["addr_info"].as_array()?;
        if entries.len() > 32 { return None; }
        let mut addresses = BTreeSet::new();
        for entry in entries {
            let (family, longest) = match entry["family"].as_str()? { "inet" => (4, 32), "inet6" => (6, 128), _ => continue };
            if !matches!(entry["scope"].as_str()?, "global" | "link") || entry["tentative"] == true || entry["dadfailed"] == true { continue; }
            let address: IpAddr = entry["local"].as_str()?.parse().ok()?;
            let prefix = entry["prefixlen"].as_u64().filter(|prefix| *prefix <= longest)?;
            if address.is_ipv6() != (family == 6) { return None; }
            if unusable(&address) || address.is_loopback() { continue; }
            addresses.insert((family, address.to_string(), prefix));
        }
        count += addresses.len();
        if count > 128 { return None; }
        // Virtual interfaces often report UNKNOWN even when they work.
        let link = match device["operstate"].as_str() {
            Some("UP") => "up",
            Some("DOWN" | "LOWERLAYERDOWN" | "NOTPRESENT") => "down",
            Some("DORMANT" | "TESTING") => "pending",
            _ => "unknown",
        };
        let addresses: Vec<Value> = addresses.into_iter()
            .map(|(family, address, prefix)| json!({"family": family, "address": address, "prefix": prefix})).collect();
        rows.push((name, json!({"name": name, "linkState": link, "addresses": addresses})));
    }
    rows.sort_by(|a, b| a.0.cmp(b.0));
    Some(json!({"interfaces": rows.into_iter().map(|(_, row)| row).collect::<Vec<_>>()}))
}

fn network_addresses() -> Reply<Value> {
    if which("ip").is_none() {
        return Err(refusal("network-unavailable", "네트워크 정보를 확인할 도구가 없습니다."));
    }
    match tool("ip", &["-j", "address", "show", "up"], Duration::from_secs(3), 524_288) {
        Some((0, raw)) => parse_addresses(&raw),
        _ => None,
    }.ok_or(refusal("network-unconfirmed", "네트워크 정보를 확인하지 못했습니다. 다시 확인하세요."))
}

pub(super) fn connectivity() -> &'static str {
    let checked = on_bus(Duration::from_secs(9), async {
        let conn = Connection::system().await?;
        let Some(owner) = unique_owner(&conn, NM).await? else { return Ok(None) };
        Ok(Some(Proxy::new(&conn, owner, NM_PATH, NM).await?.call::<_, _, u32>("CheckConnectivity", &()).await?))
    });
    match checked {
        None => "unknown",
        Some(None) => "unavailable",
        Some(Some(state)) => match state { 1 => "none", 2 => "portal", 3 => "limited", 4 => "full", _ => "unknown" },
    }
}

pub(super) fn name_resolution() -> &'static str {
    if which("getent").is_none() { return "unavailable"; }
    match tool("getent", &["ahosts", "example.com."], Duration::from_secs(5), 65_536) {
        Some((0, raw)) => {
            let found = String::from_utf8_lossy(&raw).lines().any(|line| {
                let mut fields = line.split_whitespace();
                let address = fields.next().and_then(|field| field.parse::<IpAddr>().ok());
                matches!(fields.next(), Some("STREAM" | "DGRAM" | "RAW")) && address.is_some_and(|address| !unusable(&address))
            });
            if found { "resolved" } else { "unknown" }
        }
        Some((2, _)) => "unresolved",
        _ => "unknown",
    }
}

/// Explicit user action only; no fixed third-party HTTP probe or result logging.
fn connectivity_check() -> Value {
    thread::scope(|scope| {
        let resolution = scope.spawn(name_resolution);
        json!({"connectivity": connectivity(), "resolution": resolution.join().unwrap_or("unknown")})
    })
}

// ---- date and time -------------------------------------------------------------

pub(super) const TIMEDATE: &str = "org.freedesktop.timedate1";
pub(super) const TIMEDATE_PATH: &str = "/org/freedesktop/timedate1";
const TIME_CHOICE: Refusal = refusal("time-choice", "이 시간 설정을 사용할 수 없습니다.");
/// Shared with bridge.py and `set-timezone`/`set-ntp`: one time write at a time.
pub(super) const TIME_LOCK: &str = "marshmallow-time-settings.lock";
const NO_TIME: Refusal = refusal("time-unavailable", "시간 설정을 확인하지 못했습니다. 시스템 서비스와 권한을 확인한 뒤 새로 고침하세요.");
const NO_TIMEDATED: Refusal = refusal("time-missing",
    "이 시스템에는 날짜·시간 서비스(systemd-timedated)가 없어 여기서 바꿀 수 없습니다.");
/// Long enough for a person to type a password into the session's polkit agent.
const TIME_AUTH_LIMIT: Duration = Duration::from_secs(120);
const TIME_READ_LIMIT: Duration = Duration::from_secs(4);
const TIME_VALUE: Refusal = refusal("time-value",
    "날짜는 2020년부터 2100년 사이의 실제 날짜로, 시각은 24시간 형식(시:분)으로 입력하세요.");
const TIME_NTP_ACTIVE: Refusal = refusal("time-ntp-active",
    "자동 시간 동기화가 켜져 있어 날짜와 시각을 직접 바꿀 수 없습니다. 자동 맞춤을 끈 뒤 다시 시도하세요.");
const TIME_SKIPPED: Refusal = refusal("time-skipped",
    "그 시각은 일광 절약 시간 전환으로 건너뛰는 시각이라 설정할 수 없습니다. 다른 시각을 입력하세요.");
const TIME_ZONE_RULES: Refusal = refusal("time-zone-rules",
    "현재 시간대의 시각 규칙을 읽지 못해 날짜와 시각을 직접 바꿀 수 없습니다.");

pub(super) fn valid_zone(zone: &str) -> bool {
    let first = |byte: u8| byte.is_ascii_alphanumeric() || byte == b'_';
    zone.len() <= 128 && zone.split('/').count() <= 8 && zone.split('/').all(|part| {
        part.bytes().next().is_some_and(first) && part.bytes().all(|byte| first(byte) || b"+.-".contains(&byte))
    })
}

/// A locale name such as `ko_KR.UTF-8` or `C`; anything else is not shown.
fn locale_name(value: Option<&str>) -> Option<&str> {
    value.filter(|name| !name.is_empty() && name.len() <= 64
        && name.bytes().all(|byte| byte.is_ascii_alphanumeric() || b"_.@-".contains(&byte)))
}

/// The session's language and time format, read-only and as the shell inherited them.
fn session_locale(lang: Option<&str>, all: Option<&str>, time: Option<&str>) -> Value {
    let lang = locale_name(lang);
    // LC_ALL overrides LC_TIME, which overrides LANG (POSIX precedence).
    let time = locale_name(all).or(locale_name(time)).or(lang);
    json!({"lang": lang, "time": time})
}

fn environment_locale() -> Value {
    let read = |name: &str| env::var(name).ok();
    let (lang, all, time) = (read("LANG"), read("LC_ALL"), read("LC_TIME"));
    session_locale(lang.as_deref(), all.as_deref(), time.as_deref())
}

/// `now_usec` is the service's TimeUSec, or this process's clock when absent.
#[derive(Clone, Debug, PartialEq)]
struct Clock { zone: String, can_ntp: bool, ntp: bool, synchronized: bool, local_rtc: Option<bool>, zones: Vec<String>, now_usec: u64 }

impl Clock {
    /// `manualNow` is the current minute in the system zone for prefilling a
    /// hand-set time; null when the zone's rules could not be read.
    fn value(&self) -> Value {
        json!({"zone": self.zone, "canNtp": self.can_ntp, "ntp": self.ntp, "synchronized": self.synchronized,
               "localRtc": self.local_rtc, "zones": self.zones, "locale": environment_locale(),
               "manualNow": manual_time::local_now(&self.zone, self.now_usec)})
    }
    fn current(&self, kind: &str) -> &str {
        if kind == "zone" { &self.zone } else if self.ntp { "on" } else { "off" }
    }
}

fn error_name(error: &zbus::Error) -> Option<&str> {
    match error {
        zbus::Error::MethodError(name, _, _) => Some(name.as_str()),
        zbus::Error::FDO(error) => match **error {
            zbus::fdo::Error::ServiceUnknown(_) => Some("org.freedesktop.DBus.Error.ServiceUnknown"),
            zbus::fdo::Error::NameHasNoOwner(_) => Some("org.freedesktop.DBus.Error.NameHasNoOwner"),
            zbus::fdo::Error::AccessDenied(_) => Some("org.freedesktop.DBus.Error.AccessDenied"),
            _ => None,
        },
        _ => None,
    }
}

/// No timedate1 owner and none activatable: the controls cannot work here.
fn missing_service(error: &zbus::Error) -> bool {
    matches!(error_name(error), Some("org.freedesktop.DBus.Error.ServiceUnknown" | "org.freedesktop.DBus.Error.NameHasNoOwner"))
}

/// What polkit decided, as timedated reports it. A cancelled dialog usually
/// reaches the caller as AccessDenied, so that message names both outcomes.
fn auth_refusal(name: &str) -> Option<Refusal> {
    Some(match name {
        "org.freedesktop.DBus.Error.InteractiveAuthorizationRequired" => refusal("time-auth-required",
            "관리자 인증이 필요합니다. 인증 창을 열 수 없어 변경하지 않았습니다. 인증 에이전트를 확인하세요."),
        "org.freedesktop.PolicyKit1.Error.Cancelled" => refusal("time-auth-cancelled",
            "관리자 인증이 취소되어 변경하지 않았습니다."),
        "org.freedesktop.DBus.Error.AccessDenied" | "org.freedesktop.PolicyKit1.Error.NotAuthorized" => refusal("time-auth-denied",
            "관리자 인증이 거부되었거나 취소되어 변경하지 않았습니다."),
        _ => return None,
    })
}

async fn clock(conn: &Connection) -> zbus::Result<Clock> {
    // Plain calls, never cached properties: each snapshot is a fresh observation.
    let properties = Proxy::new(conn, TIMEDATE, TIMEDATE_PATH, "org.freedesktop.DBus.Properties").await?;
    let service = Proxy::new(conn, TIMEDATE, TIMEDATE_PATH, TIMEDATE).await?;
    let arguments = (TIMEDATE,);
    let (mut fields, zones): (HashMap<String, OwnedValue>, Vec<String>) =
        tokio::try_join!(properties.call("GetAll", &arguments), service.call("ListTimezones", &()))?;
    let invalid = || zbus::Error::Failure("invalid timedate state".into());
    let mut flag = |key: &str| fields.remove(key).and_then(|value| bool::try_from(value).ok()).ok_or_else(invalid);
    let (can_ntp, ntp, synchronized) = (flag("CanNTP")?, flag("NTP")?, flag("NTPSynchronized")?);
    // Only a warning is derived from it, so an old service without it still works.
    let local_rtc = fields.remove("LocalRTC").and_then(|value| bool::try_from(value).ok());
    let now_usec = fields.remove("TimeUSec").and_then(|value| u64::try_from(value).ok()).unwrap_or_else(|| {
        SystemTime::now().duration_since(SystemTime::UNIX_EPOCH).map_or(0, |since| since.as_micros() as u64)
    });
    let zone = fields.remove("Timezone").and_then(|value| String::try_from(value).ok())
        .filter(|zone| valid_zone(zone)).ok_or_else(invalid)?;
    if zones.is_empty() || zones.len() > 1024 || !zones.iter().all(|zone| valid_zone(zone)) { return Err(invalid()); }
    let zones = zones.into_iter().collect::<BTreeSet<_>>().into_iter().collect();
    Ok(Clock { zone, can_ntp, ntp, synchronized, local_rtc, zones, now_usec })
}

async fn read_clock(conn: &Connection) -> Reply<Clock> {
    match timeout(TIME_READ_LIMIT, clock(conn)).await {
        Ok(Ok(clock)) => Ok(clock),
        Ok(Err(error)) if missing_service(&error) => Err(NO_TIMEDATED),
        _ => Err(NO_TIME),
    }
}

async fn clock_soon(conn: &Connection) -> Option<Clock> { read_clock(conn).await.ok() }

/// How a write that reached timedated ended; None when it succeeded.
fn write_refusal<E>(written: Result<zbus::Result<()>, E>) -> Option<Refusal> {
    match written {
        Ok(Ok(())) => None,
        Ok(Err(error)) => Some(match error_name(&error) {
            // timedated refuses SetTime while NTP is on.
            Some("org.freedesktop.timedate1.AutomaticTimeSyncEnabled") => TIME_NTP_ACTIVE,
            name => name.and_then(auth_refusal)
                .unwrap_or(refusal("time-write", "시간 설정을 변경하지 못했습니다. 시스템 권한과 서비스 상태를 확인하세요.")),
        }),
        Err(_) => Some(refusal("time-write-timeout", "관리자 인증 또는 변경 응답을 기다리다 중단했습니다. 새로 고침해 결과를 확인하세요.")),
    }
}

/// Set the clock to `typed` (`YYYY-MM-DDTHH:MM`) in the system zone, which must
/// still be `expected_zone`. Refused while NTP is on, as timedated would.
async fn set_time(conn: &Connection, typed: &str, expected_zone: &str) -> Reply<Value> {
    let typed = manual_time::Civil::parse(typed).ok_or(TIME_VALUE)?;
    let before = read_clock(conn).await?;
    let observed = |failure: Refusal, clock: &Clock| Refusal { value: Some(clock.value()), ..failure };
    if before.zone != expected_zone {
        return Err(observed(refusal("time-changed", "시간대가 바뀌었습니다. 날짜와 시각을 다시 확인하세요."), &before));
    }
    if before.ntp { return Err(observed(TIME_NTP_ACTIVE, &before)); }
    let zone = manual_time::Zone::load(&before.zone).ok_or_else(|| observed(TIME_ZONE_RULES, &before))?;
    let usec = manual_time::requested_usec(&zone, typed).map_err(|_| observed(TIME_SKIPPED, &before))?;
    let started = Instant::now();
    let write = async {
        let service = Proxy::new(conn, TIMEDATE, TIMEDATE_PATH, TIMEDATE).await?;
        // relative=false, interactive=true: polkit may ask through the session's
        // own agent. One request per explicit press; a refusal is never retried.
        service.call::<_, _, ()>("SetTime", &(usec, false, true)).await
    };
    let written = timeout(TIME_AUTH_LIMIT, write).await;
    let waited = i128::try_from(started.elapsed().as_micros()).unwrap_or(i128::MAX / 2);
    let after = clock_soon(conn).await;
    if let Some(failure) = write_refusal(written) {
        return Err(Refusal { value: after.map(|clock| clock.value()), ..failure });
    }
    let after = after.ok_or(NO_TIME)?;
    // timedated adds the time spent at the authentication dialog to the value.
    let (target, now, slack) = (i128::from(usec), i128::from(after.now_usec), 5_000_000);
    if now < target - slack || now > target + waited + slack {
        return Err(observed(refusal("time-unconfirmed", "변경 결과를 확인하지 못했습니다. 새로 고침하세요."), &after));
    }
    Ok(after.value())
}

async fn set_clock(conn: &Connection, kind: &str, target: &str, expected: &str) -> Reply<Value> {
    if kind == "time" { return set_time(conn, target, expected).await; }
    let before = read_clock(conn).await?;
    if before.current(kind) != expected {
        return Err(Refusal { value: Some(before.value()), ..refusal("time-changed", "시간 설정이 바뀌었습니다. 다시 선택하세요.") });
    }
    let offered = if kind == "zone" { before.zones.iter().any(|zone| zone == target) } else { before.can_ntp };
    if !offered { return Err(Refusal { value: Some(before.value()), ..TIME_CHOICE }); }
    if target == expected { return Ok(before.value()); }
    let write = async {
        let service = Proxy::new(conn, TIMEDATE, TIMEDATE_PATH, TIMEDATE).await?;
        // interactive=true: polkit may ask through the session's own agent.
        // One request per explicit press; a refusal is never retried here.
        if kind == "zone" { service.call::<_, _, ()>("SetTimezone", &(target, true)).await }
        else { service.call::<_, _, ()>("SetNTP", &(target == "on", true)).await }
    };
    let written = timeout(TIME_AUTH_LIMIT, write).await;
    let after = clock_soon(conn).await;
    if let Some(failure) = write_refusal(written) {
        return Err(Refusal { value: after.map(|clock| clock.value()), ..failure });
    }
    let after = after.ok_or(NO_TIME)?;
    if after.current(kind) != target {
        return Err(Refusal { value: Some(after.value()), ..refusal("time-unconfirmed", "변경 결과를 확인하지 못했습니다. 새로 고침하세요.") });
    }
    Ok(after.value())
}

/// One write of a kind at a time; the lock is released when dropped.
pub(super) fn runtime_lock(name: &str) -> Option<File> {
    let runtime = env::var_os("XDG_RUNTIME_DIR").map(PathBuf::from).filter(|path| path.is_absolute())?;
    // SAFETY: no arguments.
    let uid = unsafe { libc::getuid() };
    let info = fs::symlink_metadata(&runtime).ok()?;
    if !info.is_dir() || info.uid() != uid || info.mode() & 0o077 != 0 { return None; }
    let lock = OpenOptions::new().read(true).write(true).create(true).truncate(false).mode(0o600)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(runtime.join(name)).ok()?;
    let info = lock.metadata().ok()?;
    if !info.is_file() || info.uid() != uid || info.nlink() != 1 || info.mode() & 0o077 != 0 { return None; }
    // SAFETY: an owned descriptor.
    (unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } == 0).then_some(lock)
}

fn time_settings(change: Option<(&str, &str, &str)>) -> Reply<Value> {
    if let Some((kind, target, expected)) = change {
        let choice = |value: &str| matches!(value, "on" | "off");
        match kind {
            "zone" if valid_zone(target) && valid_zone(expected) => (),
            "zone" => return Err(refusal("time-choice", "시간대를 다시 선택하세요.")),
            "ntp" if choice(target) && choice(expected) => (),
            "ntp" => return Err(refusal("time-choice", "자동 시간 동기화 상태를 다시 확인하세요.")),
            "time" if manual_time::Civil::parse(target).is_some() && valid_zone(expected) => (),
            "time" => return Err(TIME_VALUE),
            _ => return Err(refusal("time-choice", "지원하지 않는 시간 설정입니다.")),
        }
    }
    let _lock = match change { Some(_) => Some(runtime_lock(TIME_LOCK).ok_or(NO_TIME)?), None => None };
    // A write may wait for the person at the authentication dialog.
    let limit = if change.is_some() { TIME_AUTH_LIMIT + Duration::from_secs(15) } else { Duration::from_secs(25) };
    on_bus(limit, async {
        let conn = Connection::system().await?;
        Ok(match change {
            Some((kind, target, expected)) => set_clock(&conn, kind, target, expected).await,
            None => read_clock(&conn).await.map(|clock| clock.value()),
        })
    }).unwrap_or(Err(NO_TIME))
}

// ---- saved recordings ----------------------------------------------------------

const BAD_RECORDING: Refusal = refusal("recording", "녹화 파일 또는 기본 재생기를 확인하세요.");
const MAX_RECORDING: u64 = 2 * 1024 * 1024 * 1024;

/// `marshmallow-<date>-<time>-<32 hex>.webm` or `marshmallow-native-<s>-<ns>-<pid>-<n>.webm`
fn recording_name(name: &str) -> bool {
    let Some(stem) = name.strip_prefix("marshmallow-").and_then(|name| name.strip_suffix(".webm")) else { return false };
    let digits = |text: &str, least: usize, most: usize| (least..=most).contains(&text.len()) && text.bytes().all(|b| b.is_ascii_digit());
    match stem.split('-').collect::<Vec<_>>()[..] {
        [date, time, id] => digits(date, 8, 8) && digits(time, 6, 6) && id.len() == 32
            && id.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)),
        ["native", seconds, nanos, pid, count] => digits(seconds, 1, 20) && digits(nanos, 9, 9) && digits(pid, 1, 10) && digits(count, 1, 20),
        _ => false,
    }
}

fn recording_folders() -> Option<[PathBuf; 2]> {
    let home = home()?;
    let videos = user_dir("VIDEOS").filter(|path| *path != home).unwrap_or_else(|| home.join("Videos"));
    Some([resolve(&videos.join("Recordings")), resolve(&home.join("Videos/Recordings"))])
}

#[derive(Debug)]
struct Recording { path: PathBuf, directory: File, file: File, info: fs::Metadata }

fn same_file(a: &fs::Metadata, b: &fs::Metadata) -> bool {
    let signature = |info: &fs::Metadata| (info.dev(), info.ino(), info.mode(), info.uid(), info.nlink(), info.size(),
        (info.mtime(), info.mtime_nsec()), (info.ctime(), info.ctime_nsec()));
    signature(a) == signature(b)
}

impl Recording {
    /// Pin the file's metadata before reading, so a device, FIFO or symlink is never opened for I/O.
    fn open(path: &str, folders: &[PathBuf]) -> io::Result<Self> {
        let invalid = || io::Error::from(io::ErrorKind::InvalidData);
        let target = Path::new(path);
        if path.len() > 4096 || !path.starts_with('/') || path.chars().any(|c| c.is_ascii_control())
            || path[1..].split('/').any(|part| matches!(part, "" | "." | "..")) { return Err(invalid()); }
        let (Some(parent), Some(name)) = (target.parent(), target.file_name().and_then(|name| name.to_str())) else { return Err(invalid()) };
        if !recording_name(name) || parent.file_name() != Some("Recordings".as_ref()) || !folders.iter().any(|folder| folder == parent) {
            return Err(invalid());
        }
        let directory = OpenOptions::new().read(true).custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW).open(parent)?;
        let inside = format!("/proc/self/fd/{}/{name}", directory.as_raw_fd());
        let pinned = OpenOptions::new().read(true).custom_flags(libc::O_PATH | libc::O_NOFOLLOW).open(inside)?;
        let info = pinned.metadata()?;
        // SAFETY: no arguments.
        let uid = unsafe { libc::getuid() };
        if !info.is_file() || info.uid() != uid || info.nlink() != 1 || info.mode() & 0o7177 != 0
            || info.size() <= 4 || info.size() > MAX_RECORDING { return Err(invalid()); }
        let file = OpenOptions::new().read(true).custom_flags(libc::O_NONBLOCK).open(format!("/proc/self/fd/{}", pinned.as_raw_fd()))?;
        let recording = Self { path: target.to_path_buf(), directory, file, info };
        recording.recheck()?;
        let mut magic = [0; 4];
        recording.file.read_exact_at(&mut magic, 0)?;
        if magic != *b"\x1a\x45\xdf\xa3" { return Err(invalid()); }
        recording.recheck()?;
        Ok(recording)
    }

    fn recheck(&self) -> io::Result<()> {
        let name = self.path.file_name().unwrap_or_default();
        let current = fs::symlink_metadata(Path::new(&format!("/proc/self/fd/{}", self.directory.as_raw_fd())).join(name))?;
        let (opened, actual) = (self.directory.metadata()?, fs::symlink_metadata(self.path.parent().unwrap_or(Path::new("/")))?);
        if same_file(&self.info, &current) && same_file(&self.info, &self.file.metadata()?)
            && (opened.dev(), opened.ino()) == (actual.dev(), actual.ino()) { Ok(()) } else { Err(io::ErrorKind::InvalidData.into()) }
    }

    fn duration(&self) -> Option<f64> {
        let mut probe = Command::new(which("ffprobe")?);
        probe.args(["-v", "error", "-max_alloc", "67108864", "-probesize", "1048576", "-analyzeduration", "1000000",
                    "-protocol_whitelist", "file", "-f", "matroska", "-show_entries", "format=duration",
                    "-of", "default=nw=1:nk=1", "/proc/self/fd/0"]).stdin(Stdio::from(self.file.try_clone().ok()?));
        let (0, raw) = run_tool(probe, Duration::from_secs(3), 4096)? else { return None };
        let seconds: f64 = std::str::from_utf8(&raw).ok()?.trim().parse().ok()?;
        (seconds > 0.0 && seconds <= 1801.0).then_some(seconds)
    }
}

fn recording(kind: &str, path: &str) -> Reply<Value> {
    let opened = recording_folders().and_then(|folders| Recording::open(path, &folders).ok()).ok_or(BAD_RECORDING)?;
    if kind == "inspect" {
        let seconds = opened.duration();
        opened.recheck().map_err(|_| BAD_RECORDING)?;
        return Ok(json!({"path": path, "bytes": opened.info.size(), "duration": seconds}));
    }
    let opener = which("xdg-open").ok_or(BAD_RECORDING)?;
    opened.recheck().map_err(|_| BAD_RECORDING)?;
    // The external player reopens the path. This is not a pinned playback descriptor.
    hand_off(&[opener.to_string_lossy().into_owned(), path.into()]).map_err(|_| BAD_RECORDING)?;
    Ok(json!({"path": path, "requested": true}))
}

// ---- pasting -------------------------------------------------------------------

const NO_PASTE: Refusal = refusal("unavailable", "");

fn window_uuid(key: &str) -> bool {
    let key = key.strip_prefix('{').unwrap_or(key);
    let key = key.strip_suffix('}').unwrap_or(key);
    key.len() == 36 && key.bytes().enumerate().all(|(at, byte)|
        if matches!(at, 8 | 13 | 18 | 23) { byte == b'-' } else { byte.is_ascii_hexdigit() })
}

/// The shell's two-second focus lease, in wall and boot time, so a suspend cannot revive it.
struct Lease { issued: u64, boot_deadline: Duration }

impl Lease {
    const MILLIS: u64 = 2000;
    fn new(issued: &str, wall: u64, boot: Duration) -> Option<Self> {
        if issued.is_empty() || issued.len() > 16 || issued.starts_with('0') || !issued.bytes().all(|b| b.is_ascii_digit()) { return None; }
        let issued: u64 = issued.parse().ok()?;
        let left = (issued + Self::MILLIS).checked_sub(wall).filter(|left| *left > 0 && wall >= issued)?;
        Some(Self { issued, boot_deadline: boot + Duration::from_millis(left) })
    }
    fn remaining(&self, wall: u64, boot: Duration) -> Option<Duration> {
        if wall < self.issued { return None; }
        let left = Duration::from_millis((self.issued + Self::MILLIS).saturating_sub(wall))
            .min(self.boot_deadline.saturating_sub(boot)).min(Duration::from_secs(1));
        (!left.is_zero()).then_some(left)
    }
}

fn wall_millis() -> u64 {
    SystemTime::now().duration_since(SystemTime::UNIX_EPOCH).map_or(0, |time| time.as_millis() as u64)
}

/// No clipboard text is passed here, and no input service is started.
fn paste(key: &str, issued: &str) -> Reply<Value> {
    let lease = Lease::new(issued, wall_millis(), boottime()).ok_or(NO_PASTE)?;
    let run = |name: &str, args: &[&str]| -> Reply<Vec<u8>> {
        let left = lease.remaining(wall_millis(), boottime()).ok_or(NO_PASTE)?;
        match tool(name, args, left, 4096) { Some((0, raw)) => Ok(raw), _ => Err(NO_PASTE) }
    };
    if env::var("XDG_SESSION_TYPE").is_ok_and(|kind| kind.eq_ignore_ascii_case("x11")) {
        let expected = match key.strip_prefix("0x") {
            Some(hex) if hex.bytes().all(|b| b.is_ascii_hexdigit()) => u64::from_str_radix(hex, 16).ok(),
            None if key.bytes().all(|b| b.is_ascii_digit()) => key.parse().ok(),
            _ => None,
        }.ok_or(NO_PASTE)?;
        let focused = run("xdotool", &["getwindowfocus"])?;
        if String::from_utf8_lossy(&focused).trim().parse() != Ok(expected) { return Err(NO_PASTE); }
        run("xdotool", &["key", "--window", &expected.to_string(), "ctrl+v"])?;
    } else if env::var_os("WAYLAND_DISPLAY").is_some_and(|name| !name.is_empty()) && window_uuid(key) {
        // ydotool cannot target a window atomically: the shell's gate is fail-closed, but a race remains possible.
        run("ydotool", &["key", "29:1", "47:1", "47:0", "29:0"])?;
    } else {
        return Err(NO_PASTE);
    }
    Ok(json!({"sent": true}))
}

// ---- desktop shortcuts ----------------------------------------------------------

const NO_ENTRY: Refusal = refusal("desktop-entry", "앱의 바로가기 파일을 읽지 못했습니다.");

/// An application that may be shown, from the text of its desktop file.
fn launchable(text: &str) -> bool {
    let (mut section, mut kind, mut hidden) = (false, "", "");
    for line in text.lines().map(str::trim) {
        if line.starts_with('[') { section = line == "[Desktop Entry]"; continue; }
        let Some((key, value)) = line.split_once('=').filter(|_| section && !line.starts_with(['#', ';'])) else { continue };
        match key.trim() { "Type" => kind = value.trim(), "Hidden" => hidden = value.trim(), _ => () }
    }
    kind == "Application" && !hidden.eq_ignore_ascii_case("true")
}

/// Link a catalog entry into the user's desktop folder; never overwrite.
fn desktop_shortcut(id: &str, roots: &[PathBuf], desktop: &Path) -> Reply<Value> {
    let name = if id.ends_with(".desktop") { id.to_owned() } else { format!("{id}.desktop") };
    // A broken or hidden entry never falls through to another one with the same ID.
    let source = roots.iter().map(|root| root.join("applications").join(&name))
        .find(|path| fs::symlink_metadata(path).is_ok())
        .ok_or(refusal("desktop-entry", "앱의 바로가기 파일을 찾지 못했습니다."))?;
    let info = fs::metadata(&source).map_err(|_| NO_ENTRY)?;
    if !info.is_file() || info.size() > 256 * 1024 { return Err(NO_ENTRY); }
    let text = fs::read_to_string(&source).ok().filter(|text| launchable(text));
    let source = source.canonicalize().ok().filter(|_| text.is_some()).ok_or(NO_ENTRY)?;
    const FAILED: Refusal = refusal("shortcut-write", "바탕 화면에 바로가기를 만들지 못했습니다.");
    // Pinned, so that a later path change cannot redirect the link.
    let folder = OpenOptions::new().read(true).custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW).open(desktop).map_err(|_| FAILED)?;
    let target = format!("/proc/self/fd/{}/Marshmallow-{name}", folder.as_raw_fd());
    std::os::unix::fs::symlink(source, target).map_err(|error| if error.kind() == io::ErrorKind::AlreadyExists {
        refusal("shortcut-exists", "이미 같은 이름의 바로가기가 있습니다. 기존 파일은 변경하지 않았습니다.")
    } else { FAILED })?;
    Ok(json!({"created": true}))
}

fn shortcut(id: &str) -> Reply<Value> {
    if !id.starts_with(|c: char| c.is_ascii_alphanumeric()) || id.len() > 180
        || !id.bytes().all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b)) {
        return Err(refusal("shortcut-id", "지원하지 않는 앱 ID입니다."));
    }
    let home = home().and_then(|home| home.canonicalize().ok());
    let desktop = home.as_ref().and_then(|home| user_dir("DESKTOP")?.canonicalize().ok()
        .filter(|path| path.is_dir() && path != home && path.starts_with(home)));
    let (Some(home), Some(desktop)) = (home, desktop) else {
        return Err(refusal("desktop-unavailable", "홈 폴더 안의 바탕 화면 위치를 찾지 못했습니다."));
    };
    let own = env::var_os("XDG_DATA_HOME").map(PathBuf::from).filter(|path| path.is_absolute()).unwrap_or_else(|| home.join(".local/share"));
    let shared = env::var("XDG_DATA_DIRS").ok().filter(|dirs| !dirs.is_empty()).unwrap_or_else(|| "/usr/local/share:/usr/share".into());
    let roots: Vec<PathBuf> = std::iter::once(own).chain(shared.split(':').map(PathBuf::from).filter(|path| path.is_absolute())).collect();
    desktop_shortcut(id, &roots, &desktop)
}

// ---- sound ---------------------------------------------------------------------

const SINK: &str = "@DEFAULT_AUDIO_SINK@";
const SOURCE: &str = "@DEFAULT_AUDIO_SOURCE@";
const NO_SOUND: Refusal = refusal("sound-unavailable", "소리 장치를 제어하지 못했습니다. 연결을 확인하세요.");

fn percent(text: &str) -> Option<u32> {
    if text.is_empty() || text.len() > 3 || !text.bytes().all(|b| b.is_ascii_digit()) { return None; }
    text.parse().ok().filter(|level| *level <= 100)
}

fn fraction(level: u32) -> String { format!("{}.{:02}", level / 100, level % 100) }

fn wpctl(args: &[&str]) -> Reply<Vec<u8>> {
    match tool("wpctl", args, Duration::from_secs(4), 1 << 20) { Some((0, raw)) => Ok(raw), _ => Err(NO_SOUND) }
}

fn sound() -> Value { device_status::volume(which("wpctl").as_deref(), SINK) }
fn mic() -> Value { device_status::microphone(device_status::volume(which("wpctl").as_deref(), SOURCE)) }

/// Only Audio → Sinks holds outputs: later nodes must never be selectable.
fn parse_sinks(status: &str) -> Value {
    let (mut audio, mut listed, mut rows, mut default) = (false, false, Vec::new(), Value::Null);
    for raw in status.lines() {
        let line = raw.trim_start_matches([' ', '\t', '│', '├', '└', '─']);
        if raw == "Audio" { audio = true; continue; }
        if !audio { continue; }
        if !raw.is_empty() && raw == line { break; }
        if line.ends_with(':') { listed = line == "Sinks:"; continue; }
        if !listed { continue; }
        let row = line.strip_prefix('*').map(str::trim_start);
        let Some((id, name)) = row.unwrap_or(line).split_once('.') else { continue };
        let (Ok(id), true) = (id.parse::<u64>(), name.starts_with(char::is_whitespace)) else { continue };
        let name = match name.rfind("[vol:") { Some(at) if name.trim_end().ends_with(']') => &name[..at], _ => name };
        rows.push(json!({"id": id, "name": name.trim()}));
        if row.is_some() { default = json!(id); }
    }
    json!({"sinks": rows, "defaultSink": default})
}

fn sinks() -> Reply<Value> {
    if which("wpctl").is_none() { return Ok(json!({"sinks": [], "defaultSink": null})); }
    Ok(parse_sinks(&String::from_utf8_lossy(&wpctl(&["status"])?)))
}

fn set_sink(id: &str) -> Reply<Value> {
    const GONE: Refusal = refusal("sink-unavailable", "선택한 오디오 출력을 찾을 수 없습니다.");
    if id.starts_with('0') || id.len() > 10 { return Err(GONE); }
    let number: u64 = id.parse().map_err(|_| GONE)?;
    if !sinks()?["sinks"].as_array().is_some_and(|rows| rows.iter().any(|row| row["id"] == number)) { return Err(GONE); }
    wpctl(&["set-default", id])?;
    sinks()
}

fn set_volume(args: &[&str]) -> Reply<Value> {
    wpctl(args)?;
    Ok(json!({"sound": sound()}))
}

fn set_mic_volume(level: u32) -> Reply<Value> {
    let failed = |code, message, mic| Refusal { value: Some(json!({"mic": mic})), ..refusal(code, message) };
    if wpctl(&["set-volume", "-l", "1", SOURCE, &fraction(level)]).is_err() {
        return Err(failed("mic-volume-unavailable", "마이크 음량을 바꾸지 못했습니다. 연결을 확인하세요.", mic()));
    }
    let mic = mic();
    if !mic["value"].as_u64().is_some_and(|value| value.abs_diff(level.into()) <= 1) {
        return Err(failed("mic-volume-unconfirmed", "마이크 음량을 확인하지 못했습니다. 다시 시도하세요.", mic));
    }
    Ok(json!({"mic": mic}))
}

fn set_mic(mute: &str) -> Reply<Value> {
    let mute = match mute { "mute" => "1", "unmute" => "0", _ => "toggle" };
    wpctl(&["set-mute", SOURCE, mute])?;
    Ok(json!({"mic": mic()}))
}

// ---- app appearance --------------------------------------------------------------

/// Nothing has been customized: no state file, or an empty one. Anything else
/// is left to the app lab, which validates it.
fn no_overrides(data: &Path) -> bool {
    let Ok(folder) = data.canonicalize().map(|data| data.join("marshmallow")) else { return !data.exists() };
    let lab = folder.join("app-lab");
    if [&folder, &lab].into_iter().any(|path| fs::symlink_metadata(path).is_ok_and(|info| !info.is_dir())) { return false; }
    match OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(lab.join("state.json")) {
        Err(error) => error.kind() == io::ErrorKind::NotFound,
        Ok(file) => {
            let mut raw = Vec::new();
            file.metadata().is_ok_and(|info| info.is_file()) && file.take(4096).read_to_end(&mut raw).is_ok()
                && serde_json::from_slice::<Value>(&raw).is_ok_and(|state| state == json!({"version": 1, "icons": {}, "profiles": {}}))
        }
    }
}

fn app_overrides(lab: &str, emit: fn(&Value) -> io::Result<()>) -> io::Result<u8> {
    let data = env::var_os("XDG_DATA_HOME").map(PathBuf::from).filter(|path| path.is_absolute())
        .or_else(|| home().map(|home| home.join(".local/share")));
    if data.is_some_and(|data| no_overrides(&data)) {
        return emit(&json!({"ok": true, "icons": {}, "profiles": {}})).map(|()| 0);
    }
    Err(Command::new("python3").arg(lab).args(["--request", r#"{"op":"overrides"}"#]).exec())
}

// ---- dispatch ------------------------------------------------------------------

/// None for anything that is not exactly one known request.
fn dispatch(args: &[String]) -> Option<Reply<Value>> {
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    Some(match args[..] {
        ["apps-store-status" | "flatpak-apps" | "flatpak-permissions", ..] => return super::flatpak::dispatch(&args),
        ["storage"] => storage::home_storage(home()),
        ["storage-breakdown"] => storage::breakdown(home(), storage::MAX_ENTRIES, storage::SCAN_LIMIT),
        ["open-storage-group", kind, name, token] => storage::open_group(home(), kind, name, token),
        ["external-storage"] => storage::external().map(|listing| listing.value()),
        ["lock-external-storage", device, token] => storage::lock(device, token),
        ["open-external-storage", device, token] => storage::open_external(device, token),
        ["mount-external-storage", device, token] => storage::mount(device, token),
        ["power-off-external-storage", device, token] => storage::power_off(device, token),
        // The passphrase is one line on stdin, never an argument.
        ["unlock-external-storage", device, token] => storage::unlock(device, token),
        ["unmount-external-storage", device, token] => storage::unmount(device, token),
        ["disk-health"] => disk_health::health(),
        ["disk-space"] => disk_health::space_usage(),
        ["disk-tools"] => Ok(disk_health::tools()),
        ["desktop-shortcut", id] => shortcut(id),
        ["sinks"] => sinks(),
        ["set-sink", id] => set_sink(id),
        ["sound", "mute"] => set_volume(&["set-mute", SINK, "toggle"]),
        ["sound", "up"] => set_volume(&["set-volume", "-l", "1", SINK, "5%+"]),
        ["sound", "down"] => set_volume(&["set-volume", "-l", "1", SINK, "5%-"]),
        ["volume", level] => set_volume(&["set-volume", "-l", "1", SINK, &fraction(percent(level)?)]),
        ["mic"] => Ok(json!({"mic": mic()})),
        ["mic", change @ ("mute" | "unmute" | "toggle")] => set_mic(change),
        ["mic-volume", level] => set_mic_volume(percent(level)?),
        ["recent", ref rest @ ..] => return recent_files::dispatch(rest),
        ["folders", ref rest @ ..] => return favorite_folders::dispatch(rest),
        ["printers", ref rest @ ..] if !rest.is_empty() => return printer_control::dispatch(rest),
        ["palette-pick"] => file_preview::palette_pick(),
        ["palette-file", uri] => file_preview::palette_file(uri),
        ["printers" | "printer-cancel-job" | "printer-test-page" | "printer-tool-open" | "printer-tools" | "scanners", ..] =>
            return super::printers::dispatch(&args),
        ["capabilities"] | ["session", ..] | ["session-inhibitors", ..] => return session_actions::dispatch(&args),
        ["default-apps" | "open-folder", ..] | ["set-default-app", _, _, "--confirm", ..] | ["set-default-app", _, _] =>
            return default_apps::dispatch(&args),
        ["default-app" | "set-default-app" | "startup-apps" | "startup-apps-run" | "open-with-list" | "open-with", ..] =>
            return desktop_apps::dispatch(&args),
        ["open-trash"] => open_trash(),
        ["open-file-manager"] => open_file_manager(),
        ["file-place", place] => file_place(place),
        ["file-folder", folder] => file_folder(folder),
        ["network-addresses"] => network_addresses(),
        ["network-routing"] => Ok(network_routing()),
        ["network-connectivity-check"] => Ok(connectivity_check()),
        ["diagnostics", "--bridge", shell] => session_diagnostics::run(shell),
        ["wifi-connectivity"] => wifi_portal::check(),
        ["wifi-hotspot", ref rest @ ..] => return wifi_hotspot::dispatch(rest),
        ["media-privacy"] => media_privacy::run(),
        ["wifi-nearby"] => wifi_nearby::scan(),
        ["system-updates", "--details"] => Ok(system_update_details::status()),
        ["vpn-profiles"] => vpn_helpers::profiles(),
        ["vpn-connect", uuid] => vpn_helpers::connect(uuid),
        ["vpn-disconnect", uuid] => vpn_helpers::disconnect(uuid),
        ["vpn-import", kind, path] => vpn_helpers::import(kind, path),
        ["system-updates"] => system_updates::status(),
        ["file-backup-status"] => super::file_backup::status(),
        ["wired-status"] => wired::status(),
        ["wired-ipv4", ref rest @ ..] => wired::set_ipv4(rest),
        ["time-status" | "timezones" | "set-timezone" | "set-ntp" | "locale-status" | "set-system-locale", ..] => return locale_time::dispatch(&args),
        ["power-sensors"] => Ok(power_thermal::sensors()),
        ["power-sample"] => power_thermal::sample(None),
        ["power-sample", "--seconds", seconds] => power_thermal::sample(Some(seconds)),
        ["app-permissions"] => app_permissions::permissions(),
        ["app-permission-revoke", table, id, app, "--confirm"] => app_permissions::revoke(table, id, app),
        ["app-permission-revoke", ..] => Err(refusal("app-permission-confirm", "권한 철회는 확인한 요청에서만 실행합니다.")),
        ["device-usage"] => app_permissions::device_usage(),
        ["hotspot", ref rest @ ..] => return hotspot::dispatch(rest),
        ["hangul-input", ..] => return hangul_input::dispatch(&args),
        ["time-settings"] => time_settings(None),
        ["time-settings", kind, target, expected] => time_settings(Some((kind, target, expected))),
        ["recording", kind @ ("inspect" | "play"), path] => recording(kind, path),
        ["paste-key", key, issued] => paste(key, issued),
        // Read-only lists; account changes stay with the host tools that `account-tools` names.
        ["accounts"] => accounts::accounts(),
        ["account-tools"] => Ok(accounts::account_tools()),
        ["keyring-status"] => keyring::keyring_status(),
        // Lock only, never unlock: unlocking stays with the service's own prompt.
        ["keyring-lock", id, "--confirm"] => keyring::keyring_lock(id),
        _ => return None,
    })
}

pub fn run(args: &[String], emit: fn(&Value) -> io::Result<()>) -> io::Result<u8> {
    if let Some(("snap-zones", rest)) = args.split_first().map(|(verb, rest)| (verb.as_str(), rest)) {
        return emit(&snap_zones::run(&rest.iter().map(String::as_str).collect::<Vec<_>>())).map(|()| 0);
    }
    let words: Vec<&str> = args.iter().map(String::as_str).collect();
    match words[..] {
        ["icons", ref rest @ ..] => return match app_icons::run(rest) { Some(value) => emit(&value).map(|()| 0), None => Ok(2) },
        ["app-overrides", lab] => return app_overrides(lab, emit),
        // Whether each program is installed.
        ["which", ref names @ ..] => return emit(&names.iter().map(|name| which(name).is_some()).collect()).map(|()| 0),
        // One read, or one change that prints progress lines and waits for keep/revert on stdin.
        ["wired-settings", ref rest @ ..] => return wired_settings::run(rest, emit),
        _ => (),
    }
    // The wallpaper picker reads a bare path; 127 means that nothing can ask.
    if args == ["pick-wallpaper"] {
        return Ok(match file_preview::pick_image("바탕화면 사진", true) {
            Ok(path) => { println!("{}", path.display()); 0 }
            Err(error) if error.kind() == io::ErrorKind::NotFound => 127,
            Err(_) => 1,
        });
    }
    let Some(result) = dispatch(args) else { return Ok(2) };
    match result {
        Ok(value) => emit(&json!({"ok": true, "value": value})).map(|()| 0),
        Err(refusal) => {
            let mut reply = json!({"ok": false, "error": refusal.code, "message": refusal.message});
            if let Some(value) = refusal.value { reply["value"] = value; }
            emit(&reply).map(|()| 1)
        }
    }
}

#[path = "manual_time.rs"]
mod manual_time;

#[cfg(test)]
#[path = "shell_helpers_tests.rs"]
mod tests;
