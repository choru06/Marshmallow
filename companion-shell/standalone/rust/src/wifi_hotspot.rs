// SPDX-License-Identifier: MIT
//! `--helper wifi-hotspot [stop | start --confirm [--ssid NAME] [--password-stdin]]`:
//! share this computer's connection over a WPA2-Personal Wi-Fi hotspot.
//!
//! Without arguments the helper only reports: whether a Wi-Fi device can run
//! an access point (WirelessCapabilities AP bit), whether a hotspot is on and
//! whether starting one would drop the current Wi-Fi connection
//! (`disconnectsWifi`), so that the shell can warn before `start --confirm`.
//!
//! The profile is added with `persist: volatile`: NetworkManager forgets it,
//! and its password, as soon as the hotspot stops. A generated password is
//! returned once in the reply so that it can be typed on another device; a
//! password read from stdin is never echoed. Marshmallow logs neither and
//! never puts a password on a command line.
use super::shell_helpers::{on_bus, refusal, Refusal, Reply};
use super::wifi_join::{attempt_uuid, Secret};
use super::{string, unique_owner, Settings, NM, NM_PATH};
use serde_json::{json, Value};
use std::{collections::HashMap, future::Future, io::{self, Read}, time::Duration};
use zbus::{Connection, Proxy, zvariant::{OwnedObjectPath, OwnedValue, Value as Variant}};

const DEVICE: &str = "org.freedesktop.NetworkManager.Device";
const WIRELESS: &str = "org.freedesktop.NetworkManager.Device.Wireless";
const ACTIVE: &str = "org.freedesktop.NetworkManager.Connection.Active";
const PROFILE: &str = "org.freedesktop.NetworkManager.Settings.Connection";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
/// NM_WIFI_DEVICE_CAP_AP: the driver can run an access point.
pub(super) const CAP_AP: u32 = 0x40;
/// The connection id of a hotspot that Marshmallow started and may stop.
pub(super) const HOTSPOT_ID: &str = "Marshmallow Hotspot";
/// Lower case letters and digits without look-alikes (0/o, 1/l/i).
const ALPHABET: &[u8] = b"abcdefghjkmnpqrstuvwxyz23456789";
const CALL_LIMIT: Duration = Duration::from_secs(10);
const ACTIVATE_LIMIT: Duration = Duration::from_secs(30);
const CLEANUP_LIMIT: Duration = Duration::from_secs(6);

const UNAVAILABLE: Refusal = refusal("hotspot-unavailable", "핫스팟 상태를 확인하지 못했습니다. NetworkManager를 확인하세요.");
const NO_WIFI: Refusal = refusal("wifi-unavailable", "Wi-Fi 장치를 찾지 못했습니다.");
const UNSUPPORTED: Refusal = refusal("hotspot-unsupported", "이 Wi-Fi 장치는 핫스팟을 지원하지 않습니다.");
const WIFI_OFF: Refusal = refusal("wifi-off", "Wi-Fi를 켠 뒤 다시 시도하세요.");
const ALREADY_ACTIVE: Refusal = refusal("hotspot-active", "핫스팟이 이미 켜져 있습니다.");
const BAD_PASSWORD: Refusal = refusal("hotspot-password", "핫스팟 비밀번호는 영문·숫자·기호 8~63자여야 합니다.");
const FAILED: Refusal = refusal("hotspot-failed", "핫스팟을 시작하지 못했습니다. Wi-Fi 장치 상태를 확인하세요.");
const SHARING_FAILED: Refusal = refusal("hotspot-sharing-failed", "연결 공유를 시작하지 못했습니다. dnsmasq 설치와 방화벽 설정을 확인하세요.");
const UNCONFIRMED: Refusal = refusal("hotspot-unconfirmed", "핫스팟 상태를 확인하지 못했습니다. 다시 확인하세요.");
const NOT_MANAGED: Refusal = refusal("hotspot-not-managed", "다른 프로그램이 켠 핫스팟은 여기서 끌 수 없습니다.");
const STOP_FAILED: Refusal = refusal("hotspot-stop-failed", "핫스팟을 끄지 못했습니다. 다시 시도하세요.");

// ---- requests and replies ------------------------------------------------------

#[derive(Debug, PartialEq)]
pub(super) struct StartArgs { pub(super) ssid: Option<String>, pub(super) password_stdin: bool }

/// Flags after `start`, each at most once; `--confirm` is required.
pub(super) fn parse_start(flags: &[&str]) -> Option<StartArgs> {
    let (mut confirm, mut password_stdin, mut ssid) = (false, false, None);
    let mut rest = flags.iter();
    while let Some(flag) = rest.next() {
        match *flag {
            "--confirm" if !confirm => confirm = true,
            "--password-stdin" if !password_stdin => password_stdin = true,
            "--ssid" if ssid.is_none() => ssid = Some(rest.next().filter(|name| valid_ssid(name))?.to_string()),
            _ => return None,
        }
    }
    confirm.then_some(StartArgs { ssid, password_stdin })
}

/// 1..=32 bytes, with nothing that breaks a line or hides or reorders text.
pub(super) fn valid_ssid(name: &str) -> bool {
    (1..=32).contains(&name.len()) && !name.chars().any(|c| c.is_control()
        || matches!(c as u32, 0x200b..=0x200f | 0x202a..=0x202e | 0x2060..=0x2069 | 0xfeff))
}

/// A WPA2-Personal passphrase: 8..=63 printable ASCII characters.
pub(super) fn valid_password(value: &str) -> bool {
    (8..=63).contains(&value.len()) && value.bytes().all(|b| (0x20..=0x7e).contains(&b))
}

/// "xxxx-xxxx-xxxx" from random bytes. Rejection sampling keeps every
/// character equally likely; None if the bytes run out.
pub(super) fn generated_password(random: &[u8]) -> Option<String> {
    let limit = 256 / ALPHABET.len() * ALPHABET.len();
    let mut letters = random.iter().map(|b| *b as usize).filter(|b| *b < limit).map(|b| ALPHABET[b % ALPHABET.len()] as char);
    let mut password = String::with_capacity(14);
    for group in 0..3 {
        if group > 0 { password.push('-'); }
        for _ in 0..4 { password.push(letters.next()?); }
    }
    Some(password)
}

/// "Marshmallow-<host>" with the host name reduced to ASCII letters, digits and '-'.
pub(super) fn default_ssid(host: &str) -> String {
    let host: String = host.trim().chars().filter(|c| c.is_ascii_alphanumeric() || *c == '-').take(20).collect();
    if host.is_empty() { "Marshmallow".into() } else { format!("Marshmallow-{host}") }
}

/// The profile a Wi-Fi device is running.
#[derive(Clone, Debug, Default, PartialEq)]
pub(super) struct Profile { pub(super) id: String, pub(super) access_point: bool, pub(super) ssid: String }

/// One Wi-Fi device as NetworkManager reports it.
#[derive(Clone, Debug, Default, PartialEq)]
pub(super) struct Radio { pub(super) interface: String, pub(super) capabilities: u32, pub(super) profile: Option<Profile> }

/// The device a new hotspot would use: one that can run an access point,
/// preferably one that is not carrying another connection.
pub(super) fn choose(radios: &[Radio]) -> Option<usize> {
    let capable: Vec<usize> = (0..radios.len()).filter(|at| radios[*at].capabilities & CAP_AP != 0).collect();
    capable.iter().copied().find(|at| radios[*at].profile.is_none()).or_else(|| capable.first().copied())
}

/// NMDeviceStateReason of a failed hotspot activation.
pub(super) fn failure(reason: Option<u32>) -> Refusal {
    match reason {
        // SHARED_START_FAILED / SHARED_FAILED: dnsmasq or forwarding did not start.
        Some(18 | 19) => SHARING_FAILED,
        _ => FAILED,
    }
}

/// The status reply. `clients` stays null: NetworkManager does not report
/// the stations connected to its access point.
pub(super) fn status(enabled: bool, radios: &[Radio]) -> Value {
    let hotspot = radios.iter().find(|radio| radio.profile.as_ref().is_some_and(|p| p.access_point));
    let running = hotspot.and_then(|radio| radio.profile.as_ref());
    let chosen = choose(radios).map(|at| &radios[at]);
    let current = chosen.and_then(|radio| radio.profile.as_ref()).filter(|p| !p.access_point);
    json!({
        "wifi": !radios.is_empty(),
        "enabled": enabled,
        "supported": chosen.is_some(),
        "active": running.is_some(),
        "managed": running.is_some_and(|p| p.id == HOTSPOT_ID),
        "ssid": running.map(|p| p.ssid.as_str()),
        "device": hotspot.or(chosen).map(|radio| radio.interface.as_str()),
        "disconnectsWifi": running.is_none() && current.is_some(),
        "currentWifi": current.map(|p| p.id.as_str()),
        "clients": Value::Null,
    })
}

// ---- NetworkManager ------------------------------------------------------------

fn bytes(value: &Variant<'_>) -> Option<Vec<u8>> {
    match value {
        Variant::Array(array) => array.inner().iter().map(|item| match item { Variant::U8(b) => Some(*b), _ => None }).collect(),
        _ => None,
    }
}

/// GetSettings excludes secrets; this never asks for them.
pub(super) fn profile_of(data: &Settings) -> Profile {
    let wireless = data.get("802-11-wireless");
    Profile {
        id: data.get("connection").and_then(|c| string(c, "id")).unwrap_or("").to_owned(),
        access_point: wireless.and_then(|w| string(w, "mode")) == Some("ap"),
        ssid: wireless.and_then(|w| w.get("ssid")).and_then(|v| bytes(v))
            .map(|ssid| String::from_utf8_lossy(&ssid).into_owned()).unwrap_or_default(),
    }
}

struct Observed { device: OwnedObjectPath, active: Option<OwnedObjectPath>, radio: Radio }

fn radios(observed: &[Observed]) -> Vec<Radio> { observed.iter().map(|o| o.radio.clone()).collect() }

async fn read_profile(conn: &Connection, owner: &str, active: &OwnedObjectPath) -> zbus::Result<Profile> {
    let activation = Proxy::new(conn, owner, active.as_str(), ACTIVE).await?;
    let path: OwnedObjectPath = activation.get_property("Connection").await?;
    let settings = Proxy::new(conn, owner, path.as_str(), PROFILE).await?;
    let data: Settings = settings.call("GetSettings", &()).await?;
    Ok(profile_of(&data))
}

/// Whether Wi-Fi is on, and every Wi-Fi device.
async fn observe(conn: &Connection, owner: &str) -> zbus::Result<(bool, Vec<Observed>)> {
    let nm = Proxy::new(conn, owner, NM_PATH, NM).await?;
    let enabled: bool = nm.get_property("WirelessEnabled").await?;
    let hardware: bool = nm.get_property("WirelessHardwareEnabled").await?;
    let devices: Vec<OwnedObjectPath> = nm.call("GetDevices", &()).await?;
    let mut found = Vec::new();
    for path in devices.iter().take(128) {
        let device = Proxy::new(conn, owner, path.as_str(), DEVICE).await?;
        if device.get_property::<u32>("DeviceType").await? != 2 { continue; }
        let wireless = Proxy::new(conn, owner, path.as_str(), WIRELESS).await?;
        let capabilities: u32 = wireless.get_property("WirelessCapabilities").await?;
        let interface: String = device.get_property("Interface").await?;
        let active: OwnedObjectPath = device.get_property("ActiveConnection").await?;
        let (active, profile) = if active.as_str() == "/" { (None, None) } else {
            let profile = read_profile(conn, owner, &active).await?;
            (Some(active), Some(profile))
        };
        found.push(Observed { device: path.clone(), active, radio: Radio { interface, capabilities, profile } });
    }
    Ok((enabled && hardware, found))
}

// Read directly, never from a proxy cache that may predate the activation.
async fn get(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> zbus::Result<OwnedValue> {
    Proxy::new(conn, owner, path, PROPERTIES).await?.call("Get", &(interface, name)).await
}

/// Deactivate the activation of exactly this attempt's profile, if any.
/// The volatile profile disappears with it.
async fn withdraw(conn: &Connection, owner: &str, uuid: &str) {
    let _ = tokio::time::timeout(CLEANUP_LIMIT, async {
        let nm = Proxy::new(conn, owner, NM_PATH, NM).await?;
        let active: Vec<OwnedObjectPath> = nm.get_property("ActiveConnections").await?;
        for path in active.iter().take(128) {
            let own = String::try_from(get(conn, owner, path.as_str(), ACTIVE, "Uuid").await?).map_err(zbus::Error::from)? == uuid;
            if own { nm.call::<_, _, ()>("DeactivateConnection", &(path,)).await?; }
        }
        Ok::<_, zbus::Error>(())
    }).await;
}

async fn activated(conn: &Connection, owner: &str, active: &OwnedObjectPath, device: &OwnedObjectPath) -> Reply<()> {
    loop {
        let state = get(conn, owner, active.as_str(), ACTIVE, "State").await.ok().and_then(|v| u32::try_from(v).ok());
        match state {
            Some(2) => return Ok(()),
            Some(0 | 1) => tokio::time::sleep(Duration::from_millis(250)).await,
            // Deactivating, deactivated, or the activation object is gone.
            _ => {
                let reason = get(conn, owner, device.as_str(), DEVICE, "StateReason").await.ok()
                    .and_then(|v| <(u32, u32)>::try_from(v).ok()).map(|(_, reason)| reason);
                return Err(failure(reason));
            }
        }
    }
}

async fn start(conn: &Connection, owner: &str, ssid: &str, password: &Secret) -> Reply<Value> {
    let (enabled, observed) = observe(conn, owner).await.map_err(|_| UNAVAILABLE)?;
    let before = status(enabled, &radios(&observed));
    if observed.is_empty() { return Err(NO_WIFI); }
    if !enabled { return Err(Refusal { value: Some(before), ..WIFI_OFF }); }
    if before["active"] == true { return Err(Refusal { value: Some(before), ..ALREADY_ACTIVE }); }
    let Some(at) = choose(&radios(&observed)) else { return Err(Refusal { value: Some(before), ..UNSUPPORTED }) };
    let device = &observed[at].device;
    let uuid = attempt_uuid().map_err(|_| FAILED)?;
    let specific = OwnedObjectPath::try_from("/").map_err(|_| FAILED)?;
    let nm = Proxy::new(conn, owner, NM_PATH, NM).await.map_err(|_| UNAVAILABLE)?;
    let call = {
        let mut connection = HashMap::new();
        connection.insert("id", Variant::from(HOTSPOT_ID));
        connection.insert("uuid", Variant::from(uuid.as_str()));
        connection.insert("type", Variant::from("802-11-wireless"));
        connection.insert("autoconnect", Variant::from(false));
        connection.insert("interface-name", Variant::from(observed[at].radio.interface.as_str()));
        // No band: NetworkManager and the driver choose one.
        let mut wireless = HashMap::new();
        wireless.insert("ssid", Variant::from(ssid.as_bytes().to_vec()));
        wireless.insert("mode", Variant::from("ap"));
        // WPA2-Personal (RSN/CCMP) only.
        let mut security = HashMap::new();
        security.insert("key-mgmt", Variant::from("wpa-psk"));
        security.insert("psk", Variant::from(password.as_str()));
        security.insert("proto", Variant::from(vec!["rsn"]));
        security.insert("pairwise", Variant::from(vec!["ccmp"]));
        security.insert("group", Variant::from(vec!["ccmp"]));
        let ipv4 = HashMap::from([("method", Variant::from("shared"))]);
        let ipv6 = HashMap::from([("method", Variant::from("ignore"))]);
        let settings: HashMap<&str, HashMap<&str, Variant<'_>>> = HashMap::from([("connection", connection),
            ("802-11-wireless", wireless), ("802-11-wireless-security", security), ("ipv4", ipv4), ("ipv6", ipv6)]);
        // Volatile: NetworkManager deletes the profile once it is deactivated.
        let options = HashMap::from([("persist", Variant::from("volatile"))]);
        tokio::time::timeout(CALL_LIMIT, nm.call::<_, _, (OwnedObjectPath, OwnedObjectPath, HashMap<String, OwnedValue>)>(
            "AddAndActivateConnection2", &(settings, device, &specific, options))).await
    };
    let active = match call {
        Ok(Ok((_, active, _))) => active,
        Ok(Err(_)) => return Err(Refusal { value: Some(before), ..FAILED }),
        // A lost reply may still have started it.
        Err(_) => { withdraw(conn, owner, &uuid).await; return Err(UNCONFIRMED); }
    };
    match tokio::time::timeout(ACTIVATE_LIMIT, activated(conn, owner, &active, device)).await {
        Ok(Ok(())) => (),
        Ok(Err(refused)) => { withdraw(conn, owner, &uuid).await; return Err(refused); }
        Err(_) => { withdraw(conn, owner, &uuid).await; return Err(UNCONFIRMED); }
    }
    let (enabled, observed) = observe(conn, owner).await.map_err(|_| UNCONFIRMED)?;
    let after = status(enabled, &radios(&observed));
    if after["active"] == true && after["managed"] == true { Ok(after) } else { Err(Refusal { value: Some(after), ..UNCONFIRMED }) }
}

async fn stop(conn: &Connection, owner: &str) -> Reply<Value> {
    let (enabled, observed) = observe(conn, owner).await.map_err(|_| UNAVAILABLE)?;
    let before = status(enabled, &radios(&observed));
    let own: Vec<&OwnedObjectPath> = observed.iter()
        .filter(|o| o.radio.profile.as_ref().is_some_and(|p| p.access_point && p.id == HOTSPOT_ID))
        .filter_map(|o| o.active.as_ref()).collect();
    if own.is_empty() {
        return if before["active"] == true { Err(Refusal { value: Some(before), ..NOT_MANAGED }) } else { Ok(before) };
    }
    let nm = Proxy::new(conn, owner, NM_PATH, NM).await.map_err(|_| UNAVAILABLE)?;
    for active in own {
        let call = tokio::time::timeout(CALL_LIMIT, nm.call::<_, _, ()>("DeactivateConnection", &(active,))).await;
        if !matches!(call, Ok(Ok(()))) { return Err(STOP_FAILED); }
    }
    // A method reply alone is not proof that the access point is down.
    for _ in 0..12 {
        let (enabled, observed) = observe(conn, owner).await.map_err(|_| UNCONFIRMED)?;
        let after = status(enabled, &radios(&observed));
        if after["active"] != true { return Ok(after); }
        tokio::time::sleep(Duration::from_millis(250)).await;
    }
    Err(UNCONFIRMED)
}

// ---- helper --------------------------------------------------------------------

/// Run against the current NetworkManager; `fallback` when the bus or the
/// whole request does not answer in time.
fn on_nm<Fut: Future<Output = Reply<Value>>>(limit: Duration, fallback: Refusal,
                                             work: impl FnOnce(Connection, String) -> Fut) -> Reply<Value> {
    on_bus(limit, async {
        let conn = Connection::system().await?;
        let Some(owner) = unique_owner(&conn, NM).await? else { return Ok(Err(UNAVAILABLE)) };
        Ok(work(conn, owner).await)
    }).unwrap_or(Err(fallback))
}

/// One line on stdin; the trailing newline is not part of the password.
fn read_password() -> Option<Secret> {
    let mut raw = Vec::with_capacity(80);
    let read = io::stdin().lock().take(65).read_to_end(&mut raw);
    if raw.last() == Some(&b'\n') { raw.pop(); }
    let secret = Secret::new(raw);
    (read.is_ok() && valid_password(secret.as_str())).then_some(secret)
}

fn new_password() -> Option<Secret> {
    let mut random = [0u8; 64];
    std::fs::File::open("/dev/urandom").and_then(|mut file| file.read_exact(&mut random)).ok()?;
    let password = generated_password(&random);
    random.iter_mut().for_each(|b| *b = 0);
    password.map(|text| Secret::new(text.into_bytes()))
}

fn start_request(request: StartArgs) -> Reply<Value> {
    let generated = !request.password_stdin;
    let password = if generated { new_password().ok_or(FAILED)? } else { read_password().ok_or(BAD_PASSWORD)? };
    let ssid = request.ssid.unwrap_or_else(|| default_ssid(&std::fs::read_to_string("/proc/sys/kernel/hostname").unwrap_or_default()));
    let mut value = on_nm(CALL_LIMIT + ACTIVATE_LIMIT + CLEANUP_LIMIT + Duration::from_secs(8), UNCONFIRMED, |conn, owner| {
        let (ssid, password) = (&ssid, &password);
        async move { start(&conn, &owner, ssid, password).await }
    })?;
    // Shown once so that it can be typed on another device; never stored.
    if generated { value["password"] = json!(password.as_str()); }
    Ok(value)
}

pub(super) fn dispatch(args: &[&str]) -> Option<Reply<Value>> {
    Some(match args {
        [] => on_nm(Duration::from_secs(6), UNAVAILABLE, |conn, owner| async move {
            let (enabled, observed) = observe(&conn, &owner).await.map_err(|_| UNAVAILABLE)?;
            Ok(status(enabled, &radios(&observed)))
        }),
        ["stop"] => on_nm(CALL_LIMIT + Duration::from_secs(8), UNCONFIRMED, |conn, owner| async move { stop(&conn, &owner).await }),
        ["start", flags @ ..] => start_request(parse_start(flags)?),
        _ => return None,
    })
}

#[cfg(test)]
#[path = "wifi_hotspot_tests.rs"]
mod tests;
