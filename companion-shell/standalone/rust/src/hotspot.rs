// SPDX-License-Identifier: MIT
//! `--helper hotspot status|secret|start|stop`: share this computer's
//! connection over Wi-Fi through NetworkManager on the system bus.
//!
//! Marshmallow owns exactly one access-point profile, found by a fixed UUID.
//! It is created once, then reused: a later start only updates it when the
//! name or the password changes, and stopping deactivates it without deleting
//! it, so NetworkManager can reconnect the previous network on its own.
//!
//! The password reaches this process only in the start request's private
//! environment variable, which is removed before any thread or bus
//! connection exists. It leaves only inside one AddConnection or Update call
//! and is stored only in that NetworkManager profile. A saved password is
//! read back (GetSecrets) only when the user asks to see it. Neither is
//! logged, formatted by Debug or written anywhere by Marshmallow.
//!
//! Every write is a single NetworkManager call authorized by polkit. A denied
//! or dismissed authorization is reported as such and never retried.
use super::shell_helpers::{hidden, refusal, Refusal, Reply};
use super::{string, unique_owner, Settings, NM, NM_PATH, SETTINGS, SETTINGS_PATH};
use serde_json::{json, Value};
use std::{collections::HashMap, env, fmt, fs, io::Read, time::{Duration, Instant}};
use zbus::{zvariant::{OwnedObjectPath, OwnedValue, Value as Variant}, Connection, Proxy};

const DEVICE: &str = "org.freedesktop.NetworkManager.Device";
const WIRELESS: &str = "org.freedesktop.NetworkManager.Device.Wireless";
const ACTIVE: &str = "org.freedesktop.NetworkManager.Connection.Active";
const PROFILE: &str = "org.freedesktop.NetworkManager.Settings.Connection";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
const SECURITY: &str = "802-11-wireless-security";
const NO_SUCH_UUID: &str = "org.freedesktop.NetworkManager.Settings.InvalidConnection";

/// The one profile Marshmallow creates and reuses.
pub(super) const HOTSPOT_UUID: &str = "5d3c6f1e-8a2b-4c7d-9e41-6d6d686f7470";
pub(super) const PROFILE_ID: &str = "Marshmallow 핫스팟";
/// Name of the start request's private payload: {"name", "password"}.
pub(super) const PAYLOAD: &str = "MARSHMALLOW_HOTSPOT_PAYLOAD";

// NMDeviceWifiCapabilities.
const CAP_AP: u32 = 0x40;
const CAP_FREQ_2GHZ: u32 = 0x200;

// NMDeviceState: below "disconnected" the device cannot be used at all.
const DEVICE_DISCONNECTED: u32 = 30;

const READ_LIMIT: Duration = Duration::from_secs(8);
/// One write, including a polkit authentication dialog.
pub(super) const WRITE_LIMIT: Duration = Duration::from_secs(40);
pub(super) const ACTIVATION_LIMIT: Duration = Duration::from_secs(25);
const START_LIMIT: Duration = Duration::from_secs(85);
const POLL: Duration = Duration::from_millis(250);

/// A password that cannot be printed and is overwritten when dropped.
pub(super) struct Secret(Vec<u8>);
impl Secret {
    pub(super) fn as_str(&self) -> &str { std::str::from_utf8(&self.0).unwrap_or("") }
}
impl fmt::Debug for Secret {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result { f.write_str("Secret(<redacted>)") }
}
impl Drop for Secret {
    fn drop(&mut self) {
        self.0.iter_mut().for_each(|byte| *byte = 0);
        std::hint::black_box(&self.0);
    }
}

/// An SSID: 1 to 32 bytes, not only spaces, no control or bidi characters.
pub(super) fn valid_name(name: &str) -> bool {
    !name.trim().is_empty() && name.len() <= 32 && !name.chars().any(hidden)
}

/// A WPA passphrase: 8 to 63 printable ASCII characters.
pub(super) fn valid_password(value: &str) -> bool {
    (8..=63).contains(&value.len()) && value.bytes().all(|b| (0x20..=0x7e).contains(&b))
}

// No 0/o, 1/l/i: easy to read aloud and to type on a phone.
const ALPHABET: &[u8] = b"abcdefghjkmnpqrstuvwxyz23456789";

/// Twelve random characters in three groups of four ("abcd-efgh-jkmn").
pub(super) fn generate_password() -> Result<Secret, &'static str> {
    let mut file = fs::File::open("/dev/urandom").map_err(|_| "unavailable")?;
    let mut pool = [0u8; 32];
    let mut out = Vec::with_capacity(14);
    let mut picked = 0;
    while picked < 12 {
        file.read_exact(&mut pool).map_err(|_| "unavailable")?;
        for byte in pool {
            if picked == 12 { break; }
            // 248 = 31 × 8: rejecting the rest keeps every character equally likely.
            if usize::from(byte) >= ALPHABET.len() * 8 { continue; }
            if picked > 0 && picked % 4 == 0 { out.push(b'-'); }
            out.push(ALPHABET[usize::from(byte) % ALPHABET.len()]);
            picked += 1;
        }
    }
    pool.iter_mut().for_each(|byte| *byte = 0);
    std::hint::black_box(&pool);
    Ok(Secret(out))
}

/// "Hotspot-<host>", ASCII so that every phone shows it the same way.
pub(super) fn default_name(host: &str) -> String {
    let host: String = host.split('.').next().unwrap_or("").chars()
        .filter(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_')).collect();
    let mut name = String::from("Hotspot-");
    for c in if host.is_empty() { "Marshmallow".chars() } else { host.chars() } {
        if name.len() + c.len_utf8() > 32 { break; }
        name.push(c);
    }
    name
}

fn hostname() -> String {
    fs::read_to_string("/proc/sys/kernel/hostname").unwrap_or_default().trim().to_owned()
}

/// The start request. The password is None to keep the saved one.
pub(super) struct StartRequest { pub(super) name: String, pub(super) password: Option<Secret> }
impl fmt::Debug for StartRequest {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("StartRequest").field("name", &self.name).field("password", &self.password).finish()
    }
}

pub(super) fn parse_payload(raw: &str) -> Option<StartRequest> {
    let value: Value = serde_json::from_str(raw).ok()?;
    let fields = value.as_object().filter(|fields| fields.len() == 2)?;
    let name = fields.get("name")?.as_str().filter(|name| valid_name(name))?;
    let password = fields.get("password")?.as_str()?;
    let password = match password {
        "" => None,
        value if valid_password(value) => Some(Secret(value.as_bytes().to_vec())),
        _ => return None,
    };
    Some(StartRequest { name: name.to_owned(), password })
}

/// Read and remove the payload. Called before any thread or runtime exists.
fn take_payload() -> Option<StartRequest> {
    let raw = env::var(PAYLOAD).ok();
    env::remove_var(PAYLOAD);
    parse_payload(&raw?)
}

type Section<'a> = HashMap<&'static str, Variant<'a>>;

/// The complete profile: an access point sharing this computer's connection,
/// WPA2-Personal (RSN, CCMP), never started automatically.
pub(super) fn profile_settings<'a>(name: &'a str, password: &'a str, band: Option<&'static str>) -> HashMap<&'static str, Section<'a>> {
    let connection = HashMap::from([
        ("id", Variant::from(PROFILE_ID)),
        ("uuid", Variant::from(HOTSPOT_UUID)),
        ("type", Variant::from("802-11-wireless")),
        ("autoconnect", Variant::from(false)),
    ]);
    let mut wireless = HashMap::from([
        ("ssid", Variant::from(name.as_bytes().to_vec())),
        ("mode", Variant::from("ap")),
    ]);
    if let Some(band) = band { wireless.insert("band", Variant::from(band)); }
    let security = HashMap::from([
        ("key-mgmt", Variant::from("wpa-psk")),
        ("proto", Variant::from(vec!["rsn"])),
        ("pairwise", Variant::from(vec!["ccmp"])),
        ("group", Variant::from(vec!["ccmp"])),
        ("psk", Variant::from(password)),
        // Stored in the system profile itself, not in a user's keyring.
        ("psk-flags", Variant::from(0u32)),
    ]);
    HashMap::from([
        ("connection", connection),
        ("802-11-wireless", wireless),
        (SECURITY, security),
        ("ipv4", HashMap::from([("method", Variant::from("shared"))])),
        ("ipv6", HashMap::from([("method", Variant::from("ignore"))])),
    ])
}

fn bytes(value: &Variant<'_>) -> Option<Vec<u8>> {
    match value {
        Variant::Array(array) => array.inner().iter().map(|item| match item { Variant::U8(b) => Some(*b), _ => None }).collect(),
        _ => None,
    }
}

fn saved_name(data: &Settings) -> Option<String> {
    let ssid = data.get("802-11-wireless")?.get("ssid").and_then(|v| bytes(v))?;
    String::from_utf8(ssid).ok()
}

/// The saved profile already says exactly this, apart from its secret.
fn current(data: &Settings, name: &str) -> bool {
    let field = |group: &str, key: &str| data.get(group).and_then(|props| string(props, key));
    saved_name(data).as_deref() == Some(name) && field("802-11-wireless", "mode") == Some("ap")
        && field("ipv4", "method") == Some("shared") && field(SECURITY, "key-mgmt") == Some("wpa-psk")
}

// ---- NetworkManager --------------------------------------------------------------

/// A refusal NetworkManager reports for polkit: denied, or the dialog dismissed.
fn denied(error: &zbus::Error) -> bool {
    matches!(error, zbus::Error::MethodError(name, _, _) if
        name.as_str().ends_with(".PermissionDenied")
        || name.as_str() == "org.freedesktop.DBus.Error.AccessDenied"
        || name.as_str() == "org.freedesktop.DBus.Error.InteractiveAuthorizationRequired")
}
fn write_error(error: &zbus::Error) -> &'static str { if denied(error) { "not-authorized" } else { "rejected" } }

// Read directly, never from a proxy cache that may predate a change.
async fn get(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> Result<OwnedValue, &'static str> {
    let proxy = Proxy::new(conn, owner, path, PROPERTIES).await.map_err(|_| "unavailable")?;
    proxy.call("Get", &(interface, name)).await.map_err(|_| "unavailable")
}
async fn get_u32(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> Result<u32, &'static str> {
    u32::try_from(get(conn, owner, path, interface, name).await?).map_err(|_| "unavailable")
}
async fn get_path(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> Result<OwnedObjectPath, &'static str> {
    OwnedObjectPath::try_from(get(conn, owner, path, interface, name).await?).map_err(|_| "unavailable")
}

#[derive(Debug, Clone)]
pub(super) struct Radio { pub(super) path: OwnedObjectPath, pub(super) state: u32, pub(super) caps: u32, pub(super) active: OwnedObjectPath }

/// The Wi-Fi device to use: the one already sharing, else an idle device that
/// can be an access point, else a busy one (its connection will drop).
pub(super) fn choose(radios: &[Radio], sharing: Option<usize>) -> Result<usize, &'static str> {
    if let Some(index) = sharing { return Ok(index); }
    if radios.is_empty() { return Err("no-device"); }
    let capable: Vec<usize> = (0..radios.len()).filter(|i| radios[*i].caps & CAP_AP != 0).collect();
    if capable.is_empty() { return Err("ap-unsupported"); }
    capable.iter().copied().find(|i| radios[*i].state == DEVICE_DISCONNECTED)
        .or_else(|| capable.iter().copied().find(|i| radios[*i].state > DEVICE_DISCONNECTED))
        .ok_or("wifi-off")
}

struct View {
    enabled: bool,
    radios: Vec<Radio>,
    profile: Option<(OwnedObjectPath, Settings)>,
    /// Device index, active connection and its state, while the profile is up.
    sharing: Option<(usize, OwnedObjectPath, u32)>,
}

async fn find_profile(conn: &Connection, owner: &str) -> Result<Option<(OwnedObjectPath, Settings)>, &'static str> {
    let settings = Proxy::new(conn, owner, SETTINGS_PATH, SETTINGS).await.map_err(|_| "unavailable")?;
    let path = match settings.call::<_, _, OwnedObjectPath>("GetConnectionByUuid", &(HOTSPOT_UUID,)).await {
        Ok(path) => path,
        Err(zbus::Error::MethodError(name, _, _)) if name.as_str() == NO_SUCH_UUID => return Ok(None),
        Err(_) => return Err("unavailable"),
    };
    let profile = Proxy::new(conn, owner, path.as_str(), PROFILE).await.map_err(|_| "unavailable")?;
    // GetSettings carries no secrets.
    let data: Settings = profile.call("GetSettings", &()).await.map_err(|_| "unavailable")?;
    if data.get("connection").and_then(|props| string(props, "uuid")) != Some(HOTSPOT_UUID) { return Err("unavailable"); }
    Ok(Some((path, data)))
}

async fn observe(conn: &Connection, owner: &str) -> Result<View, &'static str> {
    let nm = Proxy::new(conn, owner, NM_PATH, NM).await.map_err(|_| "unavailable")?;
    let enabled = bool::try_from(&get(conn, owner, NM_PATH, NM, "WirelessEnabled").await?).map_err(|_| "unavailable")?;
    let devices: Vec<OwnedObjectPath> = nm.call("GetDevices", &()).await.map_err(|_| "unavailable")?;
    let mut radios = Vec::new();
    for device in devices.iter().take(64) {
        if get_u32(conn, owner, device.as_str(), DEVICE, "DeviceType").await? != 2 { continue; }
        radios.push(Radio {
            path: device.clone(),
            state: get_u32(conn, owner, device.as_str(), DEVICE, "State").await?,
            caps: get_u32(conn, owner, device.as_str(), WIRELESS, "WirelessCapabilities").await?,
            active: get_path(conn, owner, device.as_str(), DEVICE, "ActiveConnection").await?,
        });
    }
    let profile = find_profile(conn, owner).await?;
    let mut sharing = None;
    if let Some((path, _)) = &profile {
        for (index, radio) in radios.iter().enumerate() {
            if radio.active.as_str() == "/" { continue; }
            // An activation object can vanish between the two reads.
            let Ok(connection) = get_path(conn, owner, radio.active.as_str(), ACTIVE, "Connection").await else { continue; };
            if &connection != path { continue; }
            let Ok(state) = get_u32(conn, owner, radio.active.as_str(), ACTIVE, "State").await else { continue; };
            if state <= 2 { sharing = Some((index, radio.active.clone(), state)); break; }
        }
    }
    Ok(View { enabled, radios, profile, sharing })
}

/// What the shell shows. Never carries a saved password.
async fn present(conn: &Connection, owner: &str, view: &View, suggest: bool) -> Result<Value, &'static str> {
    let chosen = choose(&view.radios, view.sharing.as_ref().map(|s| s.0));
    let reason = match (view.enabled || view.sharing.is_some(), chosen) {
        (_, Err(code)) => code,
        (false, Ok(_)) => "wifi-off",
        (true, Ok(_)) => "",
    };
    let saved = view.profile.as_ref().and_then(|(_, data)| saved_name(data));
    let mut current = String::new();
    let mut disconnects = false;
    if let (Ok(index), None) = (chosen, &view.sharing) {
        let radio = &view.radios[index];
        disconnects = radio.state > DEVICE_DISCONNECTED;
        if radio.active.as_str() != "/" {
            if let Ok(id) = get(conn, owner, radio.active.as_str(), ACTIVE, "Id").await {
                current = <&str>::try_from(&id).unwrap_or("").chars().filter(|c| !hidden(*c)).take(64).collect();
            }
        }
    }
    let mut value = json!({
        "supported": reason.is_empty(), "reason": reason,
        "active": view.sharing.as_ref().is_some_and(|s| s.2 == 2),
        "activating": view.sharing.as_ref().is_some_and(|s| s.2 < 2),
        "saved": saved.is_some(),
        "name": saved.unwrap_or_else(|| default_name(&hostname())),
        "disconnects": disconnects, "current": current,
    });
    // A suggestion is not yet anyone's password; a saved one stays in NetworkManager.
    if suggest && view.profile.is_none() && reason.is_empty() {
        value["suggestedPassword"] = json!(generate_password()?.as_str());
    }
    Ok(value)
}

async fn nm_owner(conn: &Connection) -> Result<String, &'static str> {
    unique_owner(conn, NM).await.map_err(|_| "unavailable")?.ok_or("unavailable")
}

pub(super) async fn status(conn: &Connection) -> Result<Value, &'static str> {
    let owner = nm_owner(conn).await?;
    let view = observe(conn, &owner).await?;
    present(conn, &owner, &view, true).await
}

async fn read_secret(conn: &Connection, owner: &str, path: &OwnedObjectPath) -> Result<Secret, &'static str> {
    let profile = Proxy::new(conn, owner, path.as_str(), PROFILE).await.map_err(|_| "unavailable")?;
    let data = match tokio::time::timeout(WRITE_LIMIT, profile.call::<_, _, Settings>("GetSecrets", &(SECURITY,))).await {
        Ok(Ok(data)) => data,
        Ok(Err(error)) => return Err(if denied(&error) { "not-authorized" } else { "unavailable" }),
        Err(_) => return Err("timeout"),
    };
    let psk = data.get(SECURITY).and_then(|props| string(props, "psk")).filter(|psk| valid_password(psk))
        .ok_or("password-required")?;
    Ok(Secret(psk.as_bytes().to_vec()))
}

/// The saved password, only when the user asks to see it.
pub(super) async fn secret(conn: &Connection) -> Result<Secret, &'static str> {
    let owner = nm_owner(conn).await?;
    let (path, _) = find_profile(conn, &owner).await?.ok_or("not-saved")?;
    read_secret(conn, &owner, &path).await
}

async fn wait_active(conn: &Connection, owner: &str, profile: &OwnedObjectPath, active: &OwnedObjectPath,
                     deadline: Instant) -> Result<(), &'static str> {
    loop {
        match get_u32(conn, owner, active.as_str(), ACTIVE, "State").await {
            Ok(2) => {
                let connection = get_path(conn, owner, active.as_str(), ACTIVE, "Connection").await?;
                return if &connection == profile { Ok(()) } else { Err("activation-failed") };
            }
            Ok(0 | 1) => (),
            // Deactivating, deactivated, or gone: the device refused to share.
            _ => return Err("activation-failed"),
        }
        let now = Instant::now();
        if now >= deadline { return Err("timeout"); }
        tokio::time::sleep(POLL.min(deadline - now)).await;
    }
}

/// Create or update the one profile, then activate it on a capable device.
pub(super) async fn start(conn: &Connection, request: &StartRequest) -> Result<Value, &'static str> {
    let owner = nm_owner(conn).await?;
    let view = observe(conn, &owner).await?;
    let index = choose(&view.radios, view.sharing.as_ref().map(|s| s.0))?;
    let radio = &view.radios[index];
    if !view.enabled || radio.state < DEVICE_DISCONNECTED { return Err("wifi-off"); }
    let band = (radio.caps & CAP_FREQ_2GHZ != 0).then_some("bg");
    let settings = Proxy::new(conn, owner.as_str(), SETTINGS_PATH, SETTINGS).await.map_err(|_| "unavailable")?;
    let path = match &view.profile {
        None => {
            let password = request.password.as_ref().ok_or("password-required")?;
            let body = (profile_settings(&request.name, password.as_str(), band),);
            match tokio::time::timeout(WRITE_LIMIT, settings.call::<_, _, OwnedObjectPath>("AddConnection", &body)).await {
                Ok(Ok(path)) => path,
                Ok(Err(error)) => return Err(write_error(&error)),
                Err(_) => return Err("timeout"),
            }
        }
        Some((path, data)) => {
            if request.password.is_some() || !current(data, &request.name) {
                let kept;
                let password = match &request.password {
                    Some(password) => password,
                    None => { kept = read_secret(conn, &owner, path).await?; &kept }
                };
                let profile = Proxy::new(conn, owner.as_str(), path.as_str(), PROFILE).await.map_err(|_| "unavailable")?;
                let body = (profile_settings(&request.name, password.as_str(), band),);
                match tokio::time::timeout(WRITE_LIMIT, profile.call::<_, _, ()>("Update", &body)).await {
                    Ok(Ok(())) => (),
                    Ok(Err(error)) => return Err(write_error(&error)),
                    Err(_) => return Err("timeout"),
                }
            } else if view.sharing.as_ref().is_some_and(|s| s.2 == 2) {
                // Already sharing exactly this.
                return present(conn, &owner, &observe(conn, &owner).await?, false).await;
            }
            path.clone()
        }
    };
    let nm = Proxy::new(conn, owner.as_str(), NM_PATH, NM).await.map_err(|_| "unavailable")?;
    let any = OwnedObjectPath::try_from("/").map_err(|_| "unavailable")?;
    let body = (&path, &radio.path, &any);
    let active = match tokio::time::timeout(WRITE_LIMIT, nm.call::<_, _, OwnedObjectPath>("ActivateConnection", &body)).await {
        Ok(Ok(active)) => active,
        Ok(Err(error)) => return Err(write_error(&error)),
        Err(_) => return Err("timeout"),
    };
    wait_active(conn, &owner, &path, &active, Instant::now() + ACTIVATION_LIMIT).await?;
    present(conn, &owner, &observe(conn, &owner).await?, false).await
}

/// Deactivate the shared connection. The profile is kept.
pub(super) async fn stop(conn: &Connection) -> Result<Value, &'static str> {
    let owner = nm_owner(conn).await?;
    let view = observe(conn, &owner).await?;
    let Some((_, active, _)) = &view.sharing else { return present(conn, &owner, &view, false).await; };
    let nm = Proxy::new(conn, owner.as_str(), NM_PATH, NM).await.map_err(|_| "unavailable")?;
    match tokio::time::timeout(WRITE_LIMIT, nm.call::<_, _, ()>("DeactivateConnection", &(active,))).await {
        Ok(Ok(())) => (),
        Ok(Err(error)) => return Err(write_error(&error)),
        Err(_) => return Err("timeout"),
    }
    let mut view = observe(conn, &owner).await?;
    for _ in 0..8 {
        if view.sharing.is_none() { break; }
        tokio::time::sleep(POLL).await;
        view = observe(conn, &owner).await?;
    }
    present(conn, &owner, &view, false).await
}

// ---- helper ----------------------------------------------------------------------

fn refuse(code: &'static str) -> Refusal {
    refusal(code, match code {
        "no-device" => "Wi-Fi 장치를 찾을 수 없어 핫스팟을 만들 수 없습니다.",
        "ap-unsupported" => "이 컴퓨터의 Wi-Fi 장치는 핫스팟(AP 모드)을 지원하지 않습니다.",
        "wifi-off" => "Wi-Fi가 꺼져 있습니다. Wi-Fi를 켠 뒤 핫스팟을 시작하세요.",
        "not-authorized" => "권한이 확인되지 않아 핫스팟을 바꾸지 않았습니다. 인증 창을 닫았거나 권한이 없습니다.",
        "password-required" => "핫스팟 암호를 입력하세요.",
        "not-saved" => "저장된 핫스팟 설정이 없습니다.",
        "activation-failed" => "핫스팟을 시작하지 못했습니다. Wi-Fi 장치가 핫스팟을 거부했습니다.",
        "timeout" => "핫스팟 요청이 끝나지 않았습니다. 상태를 다시 확인하세요.",
        "rejected" => "NetworkManager가 핫스팟 요청을 거부했습니다.",
        "invalid-request" => "핫스팟 이름이나 암호 형식이 올바르지 않습니다.",
        _ => "NetworkManager에 연결할 수 없습니다. 네트워크 서비스를 확인하세요.",
    })
}

/// Run one request on a fresh system-bus connection.
fn on_system_bus<T, F, Fut>(limit: Duration, work: F) -> Result<T, &'static str>
where F: FnOnce(Connection) -> Fut, Fut: std::future::Future<Output = Result<T, &'static str>> {
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().map_err(|_| "unavailable")?;
    runtime.block_on(async {
        let conn = tokio::time::timeout(READ_LIMIT, Connection::system()).await
            .map_err(|_| "unavailable")?.map_err(|_| "unavailable")?;
        tokio::time::timeout(limit, work(conn)).await.map_err(|_| "timeout")?
    })
}

/// None for anything that is not exactly one known request.
pub(super) fn dispatch(args: &[&str]) -> Option<Reply<Value>> {
    let result = match args {
        ["status"] => on_system_bus(READ_LIMIT, |conn| async move { status(&conn).await }),
        ["secret"] => on_system_bus(WRITE_LIMIT + READ_LIMIT, |conn| async move { secret(&conn).await })
            .map(|password| json!({"password": password.as_str()})),
        ["stop"] => on_system_bus(WRITE_LIMIT + READ_LIMIT, |conn| async move { stop(&conn).await }),
        ["start"] => match take_payload() {
            Some(request) => on_system_bus(START_LIMIT, |conn| async move { start(&conn, &request).await }),
            None => Err("invalid-request"),
        },
        _ => return None,
    };
    Some(result.map_err(refuse))
}

#[cfg(test)]
#[path = "hotspot_tests.rs"]
mod tests;
