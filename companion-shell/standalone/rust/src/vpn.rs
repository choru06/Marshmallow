// SPDX-License-Identifier: MIT
//! `--helper vpn-*`: NetworkManager VPN and WireGuard profiles.
//!
//! Lists profiles with their live activation state, activates and deactivates
//! one profile by UUID, and imports an OpenVPN or WireGuard file with nmcli.
//! No secret passes through this process: NetworkManager asks its registered
//! secret agent for passwords, and GetSettings never returns secrets. Profile
//! names are user data: they are returned to the shell and never logged.
use super::shell_helpers::{hidden, on_bus, tool, which, Refusal, Reply};
use super::{boolean, string, unique_owner, Settings, NM, NM_PATH, SETTINGS, SETTINGS_PATH};
use futures_util::StreamExt;
use serde_json::{json, Value};
use std::{collections::BTreeSet, fs, os::unix::fs::MetadataExt, path::Path, time::{Duration, Instant}};
use zbus::{message::Type, zvariant::{OwnedObjectPath, OwnedValue}, Connection, MatchRule, Message, MessageStream, Proxy};

const ACTIVE: &str = "org.freedesktop.NetworkManager.Connection.Active";
const VPN_CONNECTION: &str = "org.freedesktop.NetworkManager.VPN.Connection";
const PROFILE: &str = "org.freedesktop.NetworkManager.Settings.Connection";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
const SERVICE_PREFIX: &str = "org.freedesktop.NetworkManager.";
const OPENVPN: &str = "org.freedesktop.NetworkManager.openvpn";
/// Where NetworkManager looks for VPN plugin `.name` files.
const PLUGIN_DIRS: [&str; 2] = ["/usr/lib/NetworkManager/VPN", "/etc/NetworkManager/VPN"];
/// Programs known to register a NetworkManager secret agent for the user.
const AGENTS: [&str; 5] = ["nm-applet", "gnome-shell", "kded5", "kded6", "nm-tray"];
const SCHEMA: u32 = 1;
const LIST_LIMIT: Duration = Duration::from_secs(10);
/// Long enough for a password typed into the secret agent's window.
const CONNECT_WAIT: Duration = Duration::from_secs(90);
const DISCONNECT_WAIT: Duration = Duration::from_secs(15);
const IMPORT_LIMIT: Duration = Duration::from_secs(20);
const MODIFY_LIMIT: Duration = Duration::from_secs(8);
const POLL: Duration = Duration::from_millis(250);
const SETTLE: Duration = Duration::from_millis(150);
const MAX_IMPORT: u64 = 1 << 20;
const READS: usize = 8;

// ---- pure parsing and mapping ------------------------------------------------------

/// 32 hex digits, plain or grouped 8-4-4-4-12; never an option for nmcli.
pub(super) fn valid_uuid(value: &str) -> bool {
    let groups: Vec<&str> = value.split('-').collect();
    let lengths: Vec<usize> = groups.iter().map(|group| group.len()).collect();
    (lengths == [32] || lengths == [8, 4, 4, 4, 12]) && groups.iter().all(|group| group.bytes().all(|b| b.is_ascii_hexdigit()))
}

fn valid_service(value: &str) -> bool {
    (1..=255).contains(&value.len()) && !value.starts_with(['.', '-'])
        && value.bytes().all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
}

/// NetworkManager also accepts the short plugin name as a service type.
pub(super) fn full_service(value: &str) -> Option<String> {
    if !valid_service(value) { return None; }
    Some(if value.contains('.') { value.to_owned() } else { format!("{SERVICE_PREFIX}{value}") })
}

/// "openvpn", "openconnect", ... or "vpn" for a service outside NetworkManager's namespace.
pub(super) fn short_kind(service: &str) -> &str {
    service.strip_prefix(SERVICE_PREFIX)
        .filter(|name| (1..=32).contains(&name.len()) && name.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b"_-".contains(&b)))
        .unwrap_or("vpn")
}

/// Shown as plain text; hidden and bidi characters cannot disguise the name.
pub(super) fn display_name(id: &str) -> String {
    id.chars().take(256).map(|c| if hidden(c) { '\u{fffd}' } else { c }).collect()
}

#[derive(Clone, Debug, PartialEq)]
pub(super) struct Profile { pub(super) uuid: String, pub(super) name: String, pub(super) kind: String, pub(super) service: Option<String>, pub(super) autoconnect: bool }

/// A VPN plugin or WireGuard profile; every other type is ignored.
pub(super) fn profile_from(kind: Option<&str>, id: Option<&str>, uuid: Option<&str>, autoconnect: Option<bool>,
                           service: Option<&str>) -> Option<Profile> {
    let uuid = uuid.filter(|uuid| valid_uuid(uuid))?;
    let (kind, service) = match kind? {
        "wireguard" => ("wireguard".to_owned(), None),
        "vpn" => {
            let service = full_service(service?)?;
            (short_kind(&service).to_owned(), Some(service))
        }
        _ => return None,
    };
    // GetSettings omits defaults, and autoconnect defaults to on.
    Some(Profile { uuid: uuid.to_owned(), name: display_name(id.unwrap_or("")), kind, service, autoconnect: autoconnect.unwrap_or(true) })
}

fn profile(data: &Settings) -> Option<Profile> {
    let fields = data.get("connection")?;
    let service = data.get("vpn").and_then(|vpn| string(vpn, "service-type"));
    profile_from(string(fields, "type"), string(fields, "id"), string(fields, "uuid"), boolean(fields, "autoconnect"), service)
}

/// The `service=` line of a plugin's `[VPN Connection]` section.
pub(super) fn name_file_service(text: &str) -> Option<String> {
    let mut section = false;
    for line in text.lines().map(str::trim) {
        if line.starts_with('[') { section = line == "[VPN Connection]"; continue; }
        let Some((key, value)) = line.split_once('=').filter(|_| section) else { continue };
        if key.trim() == "service" { return full_service(value.trim()); }
    }
    None
}

/// "builtin" for WireGuard; otherwise whether the plugin's name file was found.
pub(super) fn plugin_state(profile: &Profile, installed: Option<&BTreeSet<String>>) -> &'static str {
    match (&profile.service, installed) {
        (None, _) if profile.kind == "wireguard" => "builtin",
        (Some(service), Some(installed)) => if installed.contains(service) { "installed" } else { "missing" },
        _ => "unknown",
    }
}

pub(super) fn known_agent(comm: &str) -> bool { AGENTS.contains(&comm) }

/// NMActiveConnectionState.
pub(super) fn active_state(state: Option<u32>) -> &'static str {
    match state { None | Some(4) => "inactive", Some(1) => "activating", Some(2) => "activated", Some(3) => "deactivating", _ => "unknown" }
}

/// NMVpnConnectionState.
pub(super) fn vpn_state(state: u32) -> &'static str {
    match state {
        1 => "prepare", 2 => "need-auth", 3 => "connect", 4 => "ip-config", 5 => "activated",
        6 => "failed", 7 => "disconnected", _ => "unknown",
    }
}

/// NMActiveConnectionStateReason (NMVpnConnectionStateReason shares 0..=11).
pub(super) fn failure_code(reason: Option<u32>, plugin: &str, agent: &str) -> &'static str {
    match reason {
        Some(9) if agent == "not-found" => "no-secret-agent",
        Some(9) => "secrets-required",
        Some(10) => "login-failed",
        Some(6) => "timeout",
        Some(7 | 8) if plugin == "missing" => "plugin-missing",
        Some(7 | 8) => "service-missing",
        Some(4) => "service-failed",
        Some(5) => "ip-config-failed",
        Some(2) => "cancelled",
        Some(11) => "profile-missing",
        Some(12) => "dependency-failed",
        Some(3 | 13 | 14) => "device-failed",
        _ => "connect-failed",
    }
}

/// An ActivateConnection error, by D-Bus error name; None is a lost reply.
pub(super) fn activation_error(name: Option<&str>, plugin: &str) -> &'static str {
    match name {
        None => "unconfirmed",
        Some("org.freedesktop.NetworkManager.PermissionDenied" | "org.freedesktop.DBus.Error.AccessDenied"
             | "org.freedesktop.DBus.Error.InteractiveAuthorizationRequired") => "permission-denied",
        Some("org.freedesktop.NetworkManager.MissingPlugin") => "plugin-missing",
        Some("org.freedesktop.NetworkManager.ConnectionNotAvailable") if plugin == "missing" => "plugin-missing",
        Some("org.freedesktop.NetworkManager.ConnectionNotAvailable") => "not-available",
        Some("org.freedesktop.NetworkManager.UnknownConnection") => "profile-missing",
        Some("org.freedesktop.NetworkManager.UnknownDevice") => "no-network",
        Some("org.freedesktop.NetworkManager.DependencyFailed") => "dependency-failed",
        Some(_) => "rejected",
    }
}

/// Where the signal reasons and the last observed states are kept.
#[derive(Debug, Default, PartialEq)]
pub(super) struct Progress { pub(super) state: Option<u32>, pub(super) vpn_state: Option<u32>, reason: Option<u32>, vpn_reason: Option<u32> }

impl Progress {
    /// Active.StateChanged; true when the activation has ended.
    pub(super) fn active(&mut self, state: u32, reason: u32) -> bool {
        self.state = Some(state);
        if state >= 3 { self.reason = Some(reason); }
        state >= 3
    }
    /// VPN.Connection.VpnStateChanged; true when the VPN failed or stopped.
    pub(super) fn vpn(&mut self, state: u32, reason: u32) -> bool {
        self.vpn_state = Some(state);
        let ended = matches!(state, 6 | 7);
        if ended { self.vpn_reason = Some(reason); }
        ended
    }
    /// The VPN's own reason is more specific than the generic one.
    pub(super) fn reason(&self) -> Option<u32> { self.vpn_reason.filter(|reason| *reason > 1).or(self.reason) }
}

pub(super) fn import_kind(kind: &str) -> Option<&'static str> {
    match kind { "openvpn" => Some("openvpn"), "wireguard" => Some("wireguard"), _ => None }
}

fn interface_name(stem: &str) -> bool {
    (1..=15).contains(&stem.len()) && stem != "." && stem != ".."
        && stem.bytes().all(|b| b.is_ascii_graphic() && b != b'/' && b != b':')
}

/// nmcli names a WireGuard interface after the file, so `NAME.conf` with a valid interface name.
pub(super) fn import_file_name(kind: &str, name: &str) -> bool {
    if name.chars().any(hidden) { return false; }
    match kind {
        "wireguard" => name.strip_suffix(".conf").is_some_and(interface_name),
        "openvpn" => {
            let lower = name.to_ascii_lowercase();
            name.len() > 5 && (lower.ends_with(".ovpn") || lower.ends_with(".conf"))
        }
        _ => false,
    }
}

pub(super) fn import_path_text(path: &str) -> bool {
    path.starts_with('/') && path.len() <= 4096 && !path.chars().any(hidden)
}

/// `Connection 'NAME' (UUID) successfully added.` under LC_ALL=C; the name may hold parentheses.
pub(super) fn imported_uuid(output: &str) -> Option<String> {
    const ADDED: &str = ") successfully added.";
    let line = output.lines().rev().find(|line| line.trim_end().ends_with(ADDED))?;
    let end = line.rfind(ADDED)?;
    let start = line[..end].rfind('(')?;
    let uuid = &line[start + 1..end];
    valid_uuid(uuid).then(|| uuid.to_owned())
}

pub(super) fn message(code: &str) -> &'static str {
    match code {
        "unavailable" => "NetworkManager에 연결하지 못했습니다. 서비스 상태를 확인한 뒤 다시 시도하세요.",
        "invalid-uuid" => "VPN 프로필을 다시 선택하세요.",
        "profile-missing" => "VPN 프로필을 찾지 못했습니다. 목록을 새로 고친 뒤 다시 선택하세요.",
        "not-vpn" => "VPN 또는 WireGuard 프로필이 아닙니다.",
        "plugin-missing" => "이 VPN 종류의 NetworkManager 플러그인이 설치되어 있지 않습니다. 배포판에서 플러그인을 설치하세요.",
        "service-missing" => "VPN 플러그인 서비스를 시작하지 못했습니다. 플러그인 설치 상태를 확인하세요.",
        "service-failed" => "VPN 플러그인 서비스가 중간에 멈췄습니다. 다시 시도하세요.",
        "permission-denied" => "이 VPN을 제어할 권한이 없습니다. 시스템 권한 설정을 확인하세요.",
        "secrets-required" => "VPN 인증 정보를 받지 못했습니다. 암호 창에서 취소했거나 저장된 정보가 없습니다.",
        "no-secret-agent" => "VPN 암호를 물어볼 프로그램을 찾지 못했습니다. nm-applet 같은 NetworkManager 암호 도우미를 실행한 뒤 다시 시도하세요.",
        "login-failed" => "VPN 서버가 로그인을 거부했습니다. 사용자 이름과 암호를 확인하세요.",
        "timeout" => "VPN 연결이 제한 시간 안에 끝나지 않았습니다. 상태를 새로 고쳐 확인하세요.",
        "ip-config-failed" => "VPN 서버에서 주소 설정을 받지 못했습니다.",
        "cancelled" => "VPN 연결이 중간에 해제되었습니다.",
        "dependency-failed" => "VPN이 의존하는 연결을 시작하지 못했습니다.",
        "device-failed" => "VPN 장치를 준비하지 못했습니다.",
        "no-network" => "VPN을 시작할 네트워크 연결이 없습니다. 먼저 인터넷에 연결하세요.",
        "not-available" => "지금은 이 VPN을 사용할 수 없습니다. 네트워크 연결과 프로필 설정을 확인하세요.",
        "rejected" => "NetworkManager가 요청을 거부했습니다.",
        "unconfirmed" => "결과를 확인하지 못했습니다. 상태를 새로 고쳐 확인하세요.",
        "disconnect-failed" => "VPN 연결을 해제하지 못했습니다.",
        "import-kind" => "지원하지 않는 VPN 파일 종류입니다. OpenVPN 또는 WireGuard 파일을 선택하세요.",
        "import-path" => "가져올 파일을 읽을 수 없습니다. 파일 위치와 권한을 확인하세요.",
        "import-file-name" => "파일 이름을 확인하세요. OpenVPN은 .ovpn 또는 .conf, WireGuard는 15자 이하 인터페이스 이름의 .conf 파일이어야 합니다.",
        "import-invalid" => "파일 내용을 VPN 프로필로 읽지 못했습니다.",
        "import-failed" => "VPN 프로필을 가져오지 못했습니다.",
        "import-unconfirmed" => "가져오기 결과를 확인하지 못했습니다. VPN 목록을 새로 고쳐 확인하세요.",
        "nmcli-missing" => "nmcli를 찾지 못했습니다. NetworkManager 명령줄 도구를 설치하세요.",
        _ => "VPN에 연결하지 못했습니다.",
    }
}

fn refuse(code: &'static str, value: Option<Value>) -> Refusal {
    Refusal { code, message: message(code), value }
}

// ---- local observations ---------------------------------------------------------------

/// Service names of installed plugins, or None when no plugin folder can be read.
fn installed_services() -> Option<BTreeSet<String>> {
    let mut found = BTreeSet::new();
    let mut readable = false;
    for folder in PLUGIN_DIRS {
        let Ok(entries) = fs::read_dir(folder) else { continue };
        readable = true;
        for entry in entries.take(256).flatten() {
            let path = entry.path();
            if path.extension().and_then(|ext| ext.to_str()) != Some("name") { continue; }
            if !fs::metadata(&path).is_ok_and(|info| info.is_file() && info.len() <= 65_536) { continue; }
            if let Some(service) = fs::read_to_string(&path).ok().and_then(|text| name_file_service(&text)) {
                found.insert(service);
            }
        }
    }
    readable.then_some(found)
}

/// "running" when a known secret agent of this user runs, else "not-found".
/// A heuristic: another agent may be registered without being on the list.
fn secret_agent() -> &'static str {
    // SAFETY: no arguments.
    let uid = unsafe { libc::getuid() };
    let Ok(entries) = fs::read_dir("/proc") else { return "unknown" };
    for entry in entries.take(65_536).flatten() {
        let name = entry.file_name();
        if !name.to_str().is_some_and(|name| !name.is_empty() && name.bytes().all(|b| b.is_ascii_digit())) { continue; }
        let path = entry.path();
        if !fs::metadata(&path).is_ok_and(|info| info.uid() == uid) { continue; }
        if fs::read_to_string(path.join("comm")).is_ok_and(|comm| known_agent(comm.trim_end_matches('\n'))) { return "running"; }
    }
    "not-found"
}

// ---- NetworkManager ------------------------------------------------------------------

// Read directly, never from a proxy cache that may predate the change.
async fn get(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> Result<OwnedValue, &'static str> {
    let proxy = Proxy::new(conn, owner, path, PROPERTIES).await.map_err(|_| "unavailable")?;
    proxy.call("Get", &(interface, name)).await.map_err(|_| "unavailable")
}
async fn get_u32(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> Result<u32, &'static str> {
    u32::try_from(get(conn, owner, path, interface, name).await?).map_err(|_| "unavailable")
}
async fn get_bool(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> Result<bool, &'static str> {
    bool::try_from(get(conn, owner, path, interface, name).await?).map_err(|_| "unavailable")
}

#[derive(Clone, Debug)]
pub(super) struct Active { pub(super) path: OwnedObjectPath, pub(super) state: u32, pub(super) vpn_state: Option<u32>, pub(super) default4: bool, pub(super) default6: bool }

pub(super) fn row(profile: &Profile, active: Option<&Active>, plugin: &str) -> Value {
    json!({"uuid": profile.uuid, "name": profile.name, "kind": profile.kind, "service": profile.service,
           "plugin": plugin, "autoconnect": profile.autoconnect,
           "state": active_state(active.map(|active| active.state)),
           "vpnState": active.and_then(|active| active.vpn_state).map(vpn_state),
           // Whether this connection currently owns the default route.
           "defaultRoute": active.filter(|active| active.state == 2)
               .map(|active| json!({"ipv4": active.default4, "ipv6": active.default6}))})
}

/// Connected first, then by name.
pub(super) fn sort_rows(rows: &mut [(Profile, Option<Active>)]) {
    let rank = |state: Option<u32>| match state { Some(2) => 0u8, Some(1) => 1, Some(3) => 2, _ => 3 };
    rows.sort_by_cached_key(|(profile, active)| (rank(active.as_ref().map(|active| active.state)),
        caseless::default_case_fold_str(&profile.name), profile.uuid.clone()));
}

/// Every active connection with its profile UUID.
async fn actives(conn: &Connection, owner: &str) -> Result<Vec<(String, Active)>, &'static str> {
    let paths: Vec<OwnedObjectPath> = Vec::try_from(get(conn, owner, NM_PATH, NM, "ActiveConnections").await?)
        .map_err(|_| "unavailable")?;
    let mut found = Vec::new();
    for path in paths.into_iter().take(128) {
        // An active connection can vanish between the list and its properties.
        let Ok(uuid) = get(conn, owner, path.as_str(), ACTIVE, "Uuid").await else { continue };
        let Ok(uuid) = String::try_from(uuid) else { continue };
        let Ok(state) = get_u32(conn, owner, path.as_str(), ACTIVE, "State").await else { continue };
        let vpn = get_bool(conn, owner, path.as_str(), ACTIVE, "Vpn").await.unwrap_or(false);
        let vpn_state = if vpn { get_u32(conn, owner, path.as_str(), VPN_CONNECTION, "VpnState").await.ok() } else { None };
        let default4 = get_bool(conn, owner, path.as_str(), ACTIVE, "Default").await.unwrap_or(false);
        let default6 = get_bool(conn, owner, path.as_str(), ACTIVE, "Default6").await.unwrap_or(false);
        found.push((uuid, Active { path, state, vpn_state, default4, default6 }));
    }
    Ok(found)
}

async fn active_for(conn: &Connection, owner: &str, uuid: &str) -> Result<Option<Active>, &'static str> {
    Ok(actives(conn, owner).await?.into_iter().find(|(id, active)| id.eq_ignore_ascii_case(uuid) && active.state < 4)
        .map(|(_, active)| active))
}

async fn list_on(conn: &Connection, owner: &str, installed: Option<&BTreeSet<String>>) -> Result<Vec<Value>, &'static str> {
    let settings = Proxy::new(conn, owner, SETTINGS_PATH, SETTINGS).await.map_err(|_| "unavailable")?;
    let paths: Vec<OwnedObjectPath> = settings.call("ListConnections", &()).await.map_err(|_| "unavailable")?;
    if paths.len() > 512 { return Err("unavailable"); }
    let mut profiles = Vec::new();
    {
        let reads = futures_util::stream::iter(paths).map(|path| async move {
            let proxy = Proxy::new(conn, owner, path.as_str(), PROFILE).await.map_err(|_| "unavailable")?;
            // GetSettings excludes secrets; never use GetSecrets here.
            let data: Settings = proxy.call("GetSettings", &()).await.map_err(|_| "unavailable")?;
            Ok::<_, &'static str>(profile(&data))
        }).buffered(READS);
        futures_util::pin_mut!(reads);
        while let Some(result) = reads.next().await {
            if let Some(profile) = result? { profiles.push(profile); }
        }
    }
    let active = actives(conn, owner).await?;
    let mut rows: Vec<(Profile, Option<Active>)> = profiles.into_iter().map(|profile| {
        let found = active.iter().find(|(uuid, active)| uuid.eq_ignore_ascii_case(&profile.uuid) && active.state < 4)
            .map(|(_, active)| active.clone());
        (profile, found)
    }).collect();
    sort_rows(&mut rows);
    Ok(rows.iter().take(128).map(|(profile, active)| row(profile, active.as_ref(), plugin_state(profile, installed))).collect())
}

/// The VPN or WireGuard profile with this UUID.
async fn find_profile(conn: &Connection, owner: &str, uuid: &str) -> Result<(OwnedObjectPath, Profile), &'static str> {
    let settings = Proxy::new(conn, owner, SETTINGS_PATH, SETTINGS).await.map_err(|_| "unavailable")?;
    let path = match settings.call::<_, _, OwnedObjectPath>("GetConnectionByUuid", &(uuid,)).await {
        Ok(path) => path,
        Err(zbus::Error::MethodError(..)) => return Err("profile-missing"),
        Err(_) => return Err("unavailable"),
    };
    let proxy = Proxy::new(conn, owner, path.as_str(), PROFILE).await.map_err(|_| "unavailable")?;
    let data: Settings = proxy.call("GetSettings", &()).await.map_err(|_| "unavailable")?;
    Ok((path, profile(&data).ok_or("not-vpn")?))
}

/// A signal is a hint and the only source of a failure reason; reads stay authoritative.
async fn signals(conn: &Connection, owner: &str, interface: &'static str, member: &'static str) -> Option<MessageStream> {
    let rule = MatchRule::builder().msg_type(Type::Signal).sender(owner).ok()?
        .interface(interface).ok()?.member(member).ok()?.build();
    tokio::time::timeout(Duration::from_secs(1), MessageStream::for_match_rule(rule, conn, Some(32))).await.ok()?.ok()
}

/// `(state, reason)` of a state signal for this active connection.
fn signal_for(message: &Message, active: &OwnedObjectPath) -> Option<(u32, u32)> {
    let header = message.header();
    if header.path().map(|path| path.as_str()) != Some(active.as_str()) { return None; }
    message.body().deserialize::<(u32, u32)>().ok()
}

/// Briefly collect a reason that may follow the terminal state.
async fn settle(stream: &mut Option<MessageStream>, active: &OwnedObjectPath, mut record: impl FnMut(u32, u32) -> bool) {
    let Some(stream) = stream.as_mut() else { return };
    let _ = tokio::time::timeout(SETTLE, async {
        while let Some(Ok(message)) = stream.next().await {
            if let Some((state, reason)) = signal_for(&message, active) {
                if record(state, reason) { break; }
            }
        }
    }).await;
}

enum Waited { Activated, Failed, Timeout }

async fn wait_active(conn: &Connection, owner: &str, active: &OwnedObjectPath, vpn: bool,
                     changes: &mut Option<MessageStream>, vpn_changes: &mut Option<MessageStream>,
                     progress: &mut Progress, deadline: Instant) -> Waited {
    loop {
        match get_u32(conn, owner, active.as_str(), ACTIVE, "State").await {
            Ok(2) => { progress.state = Some(2); return Waited::Activated; }
            Ok(state) if state >= 3 => { progress.state = Some(state); return Waited::Failed; }
            Ok(state) => progress.state = Some(state),
            // NetworkManager removes the object once the activation has ended.
            Err(_) => return Waited::Failed,
        }
        if vpn {
            if let Ok(state) = get_u32(conn, owner, active.as_str(), VPN_CONNECTION, "VpnState").await { progress.vpn_state = Some(state); }
        }
        let now = Instant::now();
        if now >= deadline { return Waited::Timeout; }
        let pause = POLL.min(deadline - now);
        tokio::select! {
            message = async { changes.as_mut().unwrap().next().await }, if changes.is_some() => match message {
                Some(Ok(message)) => if let Some((state, reason)) = signal_for(&message, active) {
                    if progress.active(state, reason) { return Waited::Failed; }
                },
                _ => *changes = None,
            },
            message = async { vpn_changes.as_mut().unwrap().next().await }, if vpn_changes.is_some() => match message {
                Some(Ok(message)) => if let Some((state, reason)) = signal_for(&message, active) {
                    if progress.vpn(state, reason) { return Waited::Failed; }
                },
                _ => *vpn_changes = None,
            },
            _ = tokio::time::sleep(pause) => (),
        }
    }
}

struct Failure { code: &'static str, value: Option<Value> }
impl From<&'static str> for Failure {
    fn from(code: &'static str) -> Self { Self { code, value: None } }
}

fn progress_value(uuid: &str, progress: &Progress, agent: Option<&str>) -> Value {
    json!({"schemaVersion": SCHEMA, "uuid": uuid, "state": active_state(progress.state),
           "vpnState": progress.vpn_state.map(vpn_state), "reason": progress.reason(), "secretAgent": agent})
}

async fn connect_on(conn: &Connection, owner: &str, uuid: &str, installed: Option<&BTreeSet<String>>) -> Result<Value, Failure> {
    let deadline = Instant::now() + CONNECT_WAIT;
    let (path, profile) = find_profile(conn, owner, uuid).await?;
    let plugin = plugin_state(&profile, installed);
    let vpn = profile.service.is_some();
    let current = active_for(conn, owner, &profile.uuid).await?;
    if let Some(active) = current.as_ref().filter(|active| active.state == 2) {
        return Ok(json!({"schemaVersion": SCHEMA, "uuid": profile.uuid, "alreadyActive": true, "profile": row(&profile, Some(active), plugin)}));
    }
    // Subscribe first, so a quick failure reason is not missed.
    let mut changes = signals(conn, owner, ACTIVE, "StateChanged").await;
    let mut vpn_changes = if vpn { signals(conn, owner, VPN_CONNECTION, "VpnStateChanged").await } else { None };
    let active = match current.filter(|active| active.state == 1) {
        // Already activating: follow it rather than restart it.
        Some(active) => active.path,
        None => {
            let nm = Proxy::new(conn, owner, NM_PATH, NM).await.map_err(|_| "unavailable")?;
            let any = OwnedObjectPath::try_from("/").map_err(|_| "unavailable")?;
            let call = tokio::time::timeout_at(deadline.into(),
                nm.call::<_, _, OwnedObjectPath>("ActivateConnection", &(&path, &any, &any))).await;
            match call {
                Ok(Ok(active)) => active,
                Ok(Err(zbus::Error::MethodError(name, _, _))) => return Err(activation_error(Some(name.as_str()), plugin).into()),
                _ => return Err(activation_error(None, plugin).into()),
            }
        }
    };
    let mut progress = Progress::default();
    let waited = wait_active(conn, owner, &active, vpn, &mut changes, &mut vpn_changes, &mut progress, deadline).await;
    match waited {
        Waited::Activated => {
            let now = active_for(conn, owner, &profile.uuid).await.ok().flatten();
            Ok(json!({"schemaVersion": SCHEMA, "uuid": profile.uuid, "alreadyActive": false,
                      "profile": row(&profile, now.as_ref(), plugin)}))
        }
        Waited::Timeout => Err(Failure { code: "timeout", value: Some(progress_value(&profile.uuid, &progress, None)) }),
        Waited::Failed => {
            if vpn && progress.vpn_reason.is_none() { settle(&mut vpn_changes, &active, |state, reason| progress.vpn(state, reason)).await; }
            if progress.reason.is_none() { settle(&mut changes, &active, |state, reason| progress.active(state, reason)).await; }
            let agent = (progress.reason() == Some(9)).then(secret_agent);
            let code = failure_code(progress.reason(), plugin, agent.unwrap_or("unknown"));
            Err(Failure { code, value: Some(progress_value(&profile.uuid, &progress, agent)) })
        }
    }
}

/// Deactivate every live activation of this UUID; Ok(true) when one was live.
async fn deactivate(conn: &Connection, owner: &str, uuid: &str, deadline: Instant) -> Result<bool, Failure> {
    let live: Vec<Active> = actives(conn, owner).await?.into_iter()
        .filter(|(id, active)| id.eq_ignore_ascii_case(uuid) && active.state < 4).map(|(_, active)| active).collect();
    if live.is_empty() { return Ok(false); }
    let nm = Proxy::new(conn, owner, NM_PATH, NM).await.map_err(|_| "unavailable")?;
    for active in &live {
        let call = tokio::time::timeout_at(deadline.into(), nm.call::<_, _, ()>("DeactivateConnection", &(&active.path,))).await;
        match call {
            Ok(Ok(())) => (),
            // It ended on its own in the meantime.
            Ok(Err(zbus::Error::MethodError(name, _, _))) if name.as_str() == "org.freedesktop.NetworkManager.ConnectionNotActive" => (),
            Ok(Err(zbus::Error::MethodError(name, _, _))) => return Err(match activation_error(Some(name.as_str()), "unknown") {
                "permission-denied" => "permission-denied",
                _ => "disconnect-failed",
            }.into()),
            _ => return Err("unconfirmed".into()),
        }
    }
    loop {
        let left = active_for(conn, owner, uuid).await?;
        let Some(active) = left else { return Ok(true) };
        let now = Instant::now();
        if now >= deadline {
            return Err(Failure { code: "unconfirmed", value: Some(json!({"schemaVersion": SCHEMA, "uuid": uuid, "state": active_state(Some(active.state))})) });
        }
        tokio::time::sleep(POLL.min(deadline - now)).await;
    }
}

async fn disconnect_on(conn: &Connection, owner: &str, uuid: &str) -> Result<Value, Failure> {
    let deadline = Instant::now() + DISCONNECT_WAIT;
    // Only VPN and WireGuard profiles: this is not a general disconnect.
    let (_, profile) = find_profile(conn, owner, uuid).await?;
    let was_active = deactivate(conn, owner, &profile.uuid, deadline).await?;
    Ok(json!({"schemaVersion": SCHEMA, "uuid": profile.uuid, "state": "inactive", "alreadyInactive": !was_active}))
}

fn reply(result: Result<Value, Failure>) -> Reply<Value> {
    result.map_err(|failure| refuse(failure.code, failure.value))
}

// ---- helper verbs ----------------------------------------------------------------------

/// `vpn-profiles`
pub(super) fn profiles() -> Reply<Value> {
    let installed = installed_services();
    let rows = on_bus(LIST_LIMIT, async {
        let conn = Connection::system().await?;
        let Some(owner) = unique_owner(&conn, NM).await? else { return Ok(Err("unavailable")) };
        Ok(list_on(&conn, &owner, installed.as_ref()).await)
    }).unwrap_or(Err("unavailable")).map_err(|code| refuse(code, None))?;
    Ok(json!({"schemaVersion": SCHEMA, "profiles": rows, "secretAgent": secret_agent()}))
}

/// `vpn-connect UUID`
pub(super) fn connect(uuid: &str) -> Reply<Value> {
    if !valid_uuid(uuid) { return Err(refuse("invalid-uuid", None)); }
    let installed = installed_services();
    reply(on_bus(CONNECT_WAIT + Duration::from_secs(10), async {
        let conn = Connection::system().await?;
        let Some(owner) = unique_owner(&conn, NM).await? else { return Ok(Err(Failure::from("unavailable"))) };
        Ok(connect_on(&conn, &owner, uuid, installed.as_ref()).await)
    }).unwrap_or_else(|| Err(Failure::from("unavailable"))))
}

/// `vpn-disconnect UUID`
pub(super) fn disconnect(uuid: &str) -> Reply<Value> {
    if !valid_uuid(uuid) { return Err(refuse("invalid-uuid", None)); }
    reply(on_bus(DISCONNECT_WAIT + Duration::from_secs(5), async {
        let conn = Connection::system().await?;
        let Some(owner) = unique_owner(&conn, NM).await? else { return Ok(Err(Failure::from("unavailable"))) };
        Ok(disconnect_on(&conn, &owner, uuid).await)
    }).unwrap_or_else(|| Err(Failure::from("unavailable"))))
}

/// `vpn-import openvpn|wireguard PATH`: a new profile that is left inactive.
pub(super) fn import(kind: &str, path: &str) -> Reply<Value> {
    let kind = import_kind(kind).ok_or_else(|| refuse("import-kind", None))?;
    if !import_path_text(path) { return Err(refuse("import-path", None)); }
    let file = Path::new(path).canonicalize().map_err(|_| refuse("import-path", None))?;
    // Checked before opening, so a FIFO or device is never read.
    if !fs::metadata(&file).is_ok_and(|info| info.is_file() && info.len() <= MAX_IMPORT) { return Err(refuse("import-path", None)); }
    let name = file.file_name().and_then(|name| name.to_str()).ok_or_else(|| refuse("import-path", None))?;
    if !import_file_name(kind, name) { return Err(refuse("import-file-name", None)); }
    let text = file.to_str().filter(|text| import_path_text(text)).ok_or_else(|| refuse("import-path", None))?;
    fs::File::open(&file).map_err(|_| refuse("import-path", None))?;
    if which("nmcli").is_none() { return Err(refuse("nmcli-missing", None)); }
    let plugin_missing = kind == "openvpn" && installed_services().is_some_and(|found| !found.contains(OPENVPN));
    // Fixed verbs and one validated absolute path; no shell.
    let uuid = match tool("nmcli", &["connection", "import", "type", kind, "file", text], IMPORT_LIMIT, 65_536) {
        Some((0, output)) => imported_uuid(&String::from_utf8_lossy(&output)).ok_or_else(|| refuse("import-unconfirmed", None))?,
        Some((8, _)) => return Err(refuse("unavailable", None)),
        Some(_) if plugin_missing => return Err(refuse("plugin-missing", None)),
        Some((2, _)) => return Err(refuse("import-invalid", None)),
        Some(_) => return Err(refuse("import-failed", None)),
        None => return Err(refuse("import-unconfirmed", None)),
    };
    // NetworkManager may start a new WireGuard profile by itself: turn off
    // autoconnect, then stop an activation that already began.
    let modify = ["connection", "modify", "uuid", uuid.as_str(), "connection.autoconnect", "no"];
    let autoconnect_off = matches!(tool("nmcli", &modify, MODIFY_LIMIT, 65_536), Some((0, _)));
    let stopped = on_bus(DISCONNECT_WAIT + Duration::from_secs(5), async {
        let conn = Connection::system().await?;
        let Some(owner) = unique_owner(&conn, NM).await? else { return Ok(None) };
        Ok(deactivate(&conn, &owner, &uuid, Instant::now() + DISCONNECT_WAIT).await.ok())
    }).flatten();
    Ok(json!({"schemaVersion": SCHEMA, "uuid": uuid, "kind": kind,
              "autoconnect": if autoconnect_off { json!(false) } else { Value::Null },
              "stoppedActivation": stopped}))
}

#[cfg(test)]
#[path = "vpn_tests.rs"]
mod tests;
// SPDX-License-Identifier: MIT
//! Saved NetworkManager VPN and WireGuard profiles: list them, activate one and
//! deactivate one. Profiles are never created, edited, imported or deleted
//! here. Only GetSettings is read (never GetSecrets); a profile that needs a
//! password or one-time code is left to the session's NetworkManager secret
//! agent, and fails plainly when there is none.
use super::{profile_active_on, string, Settings, ACTIVE_CONNECTION, NM, NM_PATH, SETTINGS, SETTINGS_PATH};
use futures_util::StreamExt;
use serde_json::{json, Value};
use std::time::{Duration, Instant};
use zbus::{message::Type, zvariant::{OwnedObjectPath, OwnedValue, Value as Variant}, Connection, MatchRule, MessageStream, Proxy};

const PROFILE: &str = "org.freedesktop.NetworkManager.Settings.Connection";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
const PLUGIN_PREFIX: &str = "org.freedesktop.NetworkManager.";
/// A VPN list that cannot be read in this time is left out of the record;
/// it never delays or fails the Wi-Fi observation it rides along with.
pub(super) const READ_LIMIT: Duration = Duration::from_secs(2);
const READS: usize = 8;
const MAX_PROFILES: usize = 512;
const MAX_ACTIVE: usize = 128;
pub(super) const MAX_ROWS: usize = 64;
/// VPN plugins often need several round trips to a remote server.
pub(super) const CONNECT_TIMEOUT: Duration = Duration::from_secs(40);
pub(super) const DISCONNECT_TIMEOUT: Duration = Duration::from_secs(15);
/// Part of the request lifetime kept back for the confirming state read.
pub(super) const REFRESH_RESERVE: Duration = Duration::from_secs(5);
const POLL: Duration = Duration::from_millis(250);

/// A profile is addressed by its UUID, never by its (editable, non-unique) name.
pub(super) fn valid_uuid(value: &str) -> bool {
    value.len() == 36 && value.bytes().enumerate().all(|(at, b)|
        if matches!(at, 8 | 13 | 18 | 23) { b == b'-' } else { b.is_ascii_hexdigit() })
}

/// The plugin behind a profile, as a short lower-case word ("openvpn",
/// "wireguard", "vpnc", …). The shell turns it into a display label.
pub(super) fn kind(data: &Settings) -> Option<String> {
    let connection = data.get("connection")?;
    match string(connection, "type")? {
        "wireguard" => Some("wireguard".into()),
        "vpn" => {
            let service = data.get("vpn").and_then(|group| string(group, "service-type")).unwrap_or("");
            let short = service.strip_prefix(PLUGIN_PREFIX).unwrap_or(service);
            let short = short.rsplit('.').next().unwrap_or("");
            let plain = !short.is_empty() && short.len() <= 64
                && short.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-' || b == b'_');
            Some(if plain { short.to_owned() } else { "other".into() })
        }
        _ => None,
    }
}

/// NMActiveConnectionState as the shell sees it.
pub(super) fn state_name(state: Option<u32>) -> &'static str {
    match state { Some(1) => "activating", Some(2) => "active", Some(3) => "deactivating", _ => "inactive" }
}

/// NMActiveConnectionStateReason of an activation that ended.
pub(super) fn failure(reason: Option<u32>) -> &'static str {
    match reason {
        Some(9) => "no-secrets",
        Some(10) => "login-failed",
        Some(6) => "vpn-timeout",
        Some(4 | 7 | 8) => "service-failed",
        Some(12) => "dependency-failed",
        _ => "vpn-failed",
    }
}

fn hides_text(c: char) -> bool {
    c.is_control() || matches!(c as u32, 0x202a..=0x202e | 0x2066..=0x2069)
}

// Read directly, never from a proxy cache that may predate a state change.
async fn get(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> Result<OwnedValue, &'static str> {
    let proxy = Proxy::new(conn, owner, path, PROPERTIES).await.map_err(|_| "unavailable")?;
    proxy.call("Get", &(interface, name)).await.map_err(|_| "unavailable")
}

fn object_path(value: &OwnedValue) -> Option<OwnedObjectPath> {
    match &**value {
        Variant::ObjectPath(path) => OwnedObjectPath::try_from(path.as_str()).ok(),
        _ => None,
    }
}

#[derive(Debug, Clone, PartialEq)]
pub(super) struct Profile {
    pub(super) path: OwnedObjectPath,
    pub(super) uuid: String,
    pub(super) name: String,
    pub(super) kind: String,
}

fn profile(path: OwnedObjectPath, data: &Settings) -> Option<Profile> {
    let kind = kind(data)?;
    let connection = data.get("connection")?;
    let uuid = string(connection, "uuid").filter(|uuid| valid_uuid(uuid))?.to_ascii_lowercase();
    let name = string(connection, "id")
        .filter(|name| !name.is_empty() && name.chars().count() <= 256 && !name.chars().any(hides_text))?.to_owned();
    Some(Profile { path, uuid, name, kind })
}

/// Every saved VPN/WireGuard profile. Any failed read fails the whole list:
/// a partial list could hide the profile that is connected.
async fn profiles(conn: &Connection, owner: &str, limit: usize) -> Result<Vec<Profile>, &'static str> {
    let settings = Proxy::new(conn, owner, SETTINGS_PATH, SETTINGS).await.map_err(|_| "unavailable")?;
    let paths: Vec<OwnedObjectPath> = settings.call("ListConnections", &()).await.map_err(|_| "unavailable")?;
    if paths.len() > MAX_PROFILES { return Err("unavailable"); }
    let reads = futures_util::stream::iter(paths.into_iter().map(|path| async move {
        let proxy = Proxy::new(conn, owner, path.as_str(), PROFILE).await.map_err(|_| "unavailable")?;
        // GetSettings excludes secrets; never use GetSecrets here.
        let data: Settings = proxy.call("GetSettings", &()).await.map_err(|_| "unavailable")?;
        Ok::<_, &'static str>(profile(path, &data))
    })).buffered(limit.max(1));
    futures_util::pin_mut!(reads);
    let mut found = Vec::new();
    while let Some(result) = reads.next().await {
        if let Some(profile) = result? { found.push(profile); }
    }
    Ok(found)
}

/// (profile path, active object, NMActiveConnectionState) for every active
/// connection still answering. One that vanishes mid-read has just ended.
async fn active(conn: &Connection, owner: &str, limit: usize) -> Result<Vec<(OwnedObjectPath, OwnedObjectPath, u32)>, &'static str> {
    // A new proxy each time, so its property cache starts from this read.
    let nm = Proxy::new(conn, owner, NM_PATH, NM).await.map_err(|_| "unavailable")?;
    let paths: Vec<OwnedObjectPath> = nm.get_property("ActiveConnections").await.map_err(|_| "unavailable")?;
    let reads = futures_util::stream::iter(paths.into_iter().take(MAX_ACTIVE).map(|active| async move {
        let connection = get(conn, owner, active.as_str(), ACTIVE_CONNECTION, "Connection").await.ok()?;
        let connection = object_path(&connection)?;
        let state = get(conn, owner, active.as_str(), ACTIVE_CONNECTION, "State").await.ok()?;
        Some((connection, active, u32::try_from(state).ok()?))
    })).buffered(limit.max(1));
    futures_util::pin_mut!(reads);
    let mut found = Vec::new();
    while let Some(result) = reads.next().await {
        if let Some(row) = result { found.push(row); }
    }
    Ok(found)
}

/// One row per saved profile, ordered by name, at most MAX_ROWS.
pub(super) async fn list_with_limit(conn: &Connection, owner: &str, limit: usize) -> Result<Vec<Value>, &'static str> {
    let profiles = profiles(conn, owner, limit).await?;
    if profiles.is_empty() { return Ok(Vec::new()); }
    let active = active(conn, owner, limit).await?;
    let mut rows: Vec<(String, Profile, &'static str)> = profiles.into_iter().map(|profile| {
        // Several active objects for one profile: report the most advanced one.
        let state = active.iter().filter(|(path, _, _)| *path == profile.path)
            .map(|(_, _, state)| *state).filter(|state| (1..=3).contains(state))
            .max_by_key(|state| match state { 2 => 3, 1 => 2, _ => 1 });
        (caseless::default_case_fold_str(&profile.name), profile, state_name(state))
    }).collect();
    rows.sort_by(|a, b| (&a.0, &a.1.uuid).cmp(&(&b.0, &b.1.uuid)));
    Ok(rows.into_iter().take(MAX_ROWS).map(|(_, profile, state)|
        json!({"uuid": profile.uuid, "name": profile.name, "kind": profile.kind, "state": state})).collect())
}

/// Add the saved VPN rows to a network record. A failed or slow read hides
/// the VPN controls (`vpnControl: false`) instead of failing Wi-Fi.
pub(super) async fn attach(conn: &Connection, owner: &str, value: &mut Value) {
    let rows = tokio::time::timeout(READ_LIMIT, list_with_limit(conn, owner, READS)).await;
    let Some(record) = value.as_object_mut() else { return; };
    match rows {
        Ok(Ok(rows)) => { record.insert("vpn".into(), Value::Array(rows)); record.insert("vpnControl".into(), json!(true)); }
        _ => { record.insert("vpn".into(), Value::Null); record.insert("vpnControl".into(), json!(false)); }
    }
}

/// The refreshed record shows the requested outcome for this profile.
pub(super) fn confirmed(value: &Value, uuid: &str, connect: bool) -> bool {
    value["vpnControl"] == true && value["vpn"].as_array().is_some_and(|rows| rows.iter().any(|row|
        row["uuid"] == uuid && row["state"] == if connect { "active" } else { "inactive" }))
}

/// The saved profile with this UUID, only if it is a VPN or WireGuard profile.
async fn find(conn: &Connection, owner: &str, uuid: &str) -> Result<Profile, &'static str> {
    let settings = Proxy::new(conn, owner, SETTINGS_PATH, SETTINGS).await.map_err(|_| "unavailable")?;
    let path: OwnedObjectPath = match settings.call("GetConnectionByUuid", &(uuid,)).await {
        Ok(path) => path,
        // NetworkManager answers an unknown UUID with Settings.InvalidConnection.
        Err(zbus::Error::MethodError(_, _, _)) => return Err("target-unavailable"),
        Err(_) => return Err("unavailable"),
    };
    let proxy = Proxy::new(conn, owner, path.as_str(), PROFILE).await.map_err(|_| "unavailable")?;
    let data: Settings = proxy.call("GetSettings", &()).await.map_err(|_| "unavailable")?;
    // Revalidate: the lookup is not proof of type or of the same identity.
    profile(path, &data).filter(|profile| profile.uuid == uuid).ok_or("target-unavailable")
}

/// The most advanced active object of this profile, if any.
async fn active_for(conn: &Connection, owner: &str, path: &OwnedObjectPath) -> Result<Option<(OwnedObjectPath, u32)>, &'static str> {
    Ok(active(conn, owner, READS).await?.into_iter().filter(|(profile, _, state)| profile == path && (1..=3).contains(state))
        .max_by_key(|(_, _, state)| match state { 2 => 3, 1 => 2, _ => 1 })
        .map(|(_, active, state)| (active, state)))
}

// A NetworkManager refusal, as opposed to a lost reply or transport failure.
fn refusal(error: &zbus::Error) -> &'static str {
    match error {
        zbus::Error::MethodError(_, _, _) => "rejected",
        _ => "unavailable",
    }
}

/// StateChanged of every active connection on the pinned owner. Subscribed
/// before activation, so a quick failure reason is not missed. Optional: a
/// missing stream only loses the reason, never the result.
async fn state_changes(conn: &Connection, owner: &str) -> Option<MessageStream> {
    let rule = MatchRule::builder().msg_type(Type::Signal).sender(owner).ok()?
        .interface(ACTIVE_CONNECTION).ok()?.member("StateChanged").ok()?.build();
    tokio::time::timeout(Duration::from_millis(500), MessageStream::for_match_rule(rule, conn, Some(64))).await.ok()?.ok()
}

/// A failure's reason may still be queued when the state read reports the end.
async fn queued_reason(changes: &mut Option<MessageStream>, active: &OwnedObjectPath) -> Option<u32> {
    let stream = changes.as_mut()?;
    tokio::time::timeout(Duration::from_millis(100), async {
        while let Some(Ok(message)) = stream.next().await {
            if message.header().path().map(|path| path.as_str()) != Some(active.as_str()) { continue; }
            if let Ok((state, why)) = message.body().deserialize::<(u32, u32)>() {
                if state >= 3 { return Some(why); }
            }
        }
        None
    }).await.ok().flatten()
}

async fn wait_active(conn: &Connection, owner: &str, profile: &OwnedObjectPath, active: &OwnedObjectPath,
                     mut changes: Option<MessageStream>, deadline: Instant) -> Result<(), &'static str> {
    let mut reason = None;
    loop {
        match get(conn, owner, active.as_str(), ACTIVE_CONNECTION, "State").await.ok().and_then(|v| u32::try_from(v).ok()) {
            Some(2) => return if profile_active_on(conn, owner, profile, Some(active)).await? { Ok(()) } else { Err("unconfirmed") },
            Some(0 | 1) => (),
            // Deactivating, deactivated, or the activation object is gone.
            _ => {
                let reason = if reason.is_some() { reason } else { queued_reason(&mut changes, active).await };
                return Err(failure(reason));
            }
        }
        let now = Instant::now();
        if now >= deadline { return Err("timeout"); }
        let pause = tokio::time::sleep(POLL.min(deadline - now));
        tokio::pin!(pause);
        loop {
            let Some(stream) = changes.as_mut() else { (&mut pause).await; break; };
            tokio::select! {
                message = stream.next() => match message {
                    Some(Ok(message)) => {
                        if message.header().path().map(|path| path.as_str()) != Some(active.as_str()) { continue; }
                        let Ok((state, why)) = message.body().deserialize::<(u32, u32)>() else { continue; };
                        if state == 4 { return Err(failure(Some(why))); }
                        if state >= 3 { reason = Some(why); }
                        if state >= 2 { break; }
                    }
                    _ => changes = None,
                },
                _ = &mut pause => break,
            }
        }
    }
}

/// Activate one saved profile. Ok only once NetworkManager reports it active.
/// A timeout leaves an activation in progress alone: a secret agent may be
/// waiting for the user, and the list shows it as connecting.
pub(super) async fn connect(conn: &Connection, owner: &str, uuid: &str, deadline: Instant) -> Result<(), &'static str> {
    let work = async {
        let profile = find(conn, owner, uuid).await?;
        let changes = state_changes(conn, owner).await;
        let active = match active_for(conn, owner, &profile.path).await? {
            Some((_, 2)) => return Ok(()),
            // Already on its way: wait for that attempt, never restart it.
            Some((active, 1)) => active,
            _ => {
                if Instant::now() >= deadline { return Err("expired"); }
                let nm = Proxy::new(conn, owner, NM_PATH, NM).await.map_err(|_| "unavailable")?;
                let any = OwnedObjectPath::try_from("/").map_err(|_| "unavailable")?;
                nm.call::<_, _, OwnedObjectPath>("ActivateConnection", &(&profile.path, &any, &any)).await
                    .map_err(|error| refusal(&error))?
            }
        };
        wait_active(conn, owner, &profile.path, &active, changes, deadline).await
    };
    // Each read may itself go unanswered; the deadline bounds all of them.
    tokio::time::timeout_at(deadline.into(), work).await.unwrap_or(Err("timeout"))
}

/// Deactivate one saved profile; Ok once no active object remains for it.
pub(super) async fn disconnect(conn: &Connection, owner: &str, uuid: &str, deadline: Instant) -> Result<(), &'static str> {
    let work = async {
        let profile = find(conn, owner, uuid).await?;
        let Some((active, _)) = active_for(conn, owner, &profile.path).await? else { return Ok(()); };
        if Instant::now() >= deadline { return Err("expired"); }
        let nm = Proxy::new(conn, owner, NM_PATH, NM).await.map_err(|_| "unavailable")?;
        match nm.call::<_, _, ()>("DeactivateConnection", &(&active,)).await {
            Ok(()) => (),
            // It ended on its own between the read and the call.
            Err(zbus::Error::MethodError(name, _, _))
                if name.as_str() == "org.freedesktop.NetworkManager.ConnectionNotActive" => (),
            Err(error) => return Err(refusal(&error)),
        }
        loop {
            match active_for(conn, owner, &profile.path).await? {
                None => return Ok(()),
                Some(_) if Instant::now() >= deadline => return Err("timeout"),
                Some(_) => tokio::time::sleep(POLL).await,
            }
        }
    };
    tokio::time::timeout_at(deadline.into(), work).await.unwrap_or(Err("timeout"))
}
