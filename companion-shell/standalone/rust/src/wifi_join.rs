// SPDX-License-Identifier: MIT
//! Join one scanned WPA/WPA2/WPA3-Personal network that has no saved profile,
//! or one hidden network (open or personal) named by the user.
//!
//! The passphrase arrives on the shell's private stdin pipe and leaves this
//! process only inside one NetworkManager AddAndActivateConnection call. It is
//! never logged, formatted, echoed in an acknowledgement or written anywhere
//! by Marshmallow; NetworkManager stores it with the profile it creates. A
//! profile created here that does not reach "activated" is deleted again.
use super::{network, profile_active, string, valid_mac, valid_profile_name, Settings, NM, NM_PATH, SETTINGS, SETTINGS_PATH};
use futures_util::StreamExt;
use serde_json::Value;
use std::{collections::{HashMap, HashSet}, fmt, io::Read, time::{Duration, Instant}};
use zbus::{message::Type, zvariant::{OwnedObjectPath, OwnedValue, Value as Variant}, Connection, MatchRule, MessageStream, Proxy};

const DEVICE: &str = "org.freedesktop.NetworkManager.Device";
const WIRELESS: &str = "org.freedesktop.NetworkManager.Device.Wireless";
const ACCESS_POINT: &str = "org.freedesktop.NetworkManager.AccessPoint";
const ACTIVE: &str = "org.freedesktop.NetworkManager.Connection.Active";
const PROFILE: &str = "org.freedesktop.NetworkManager.Settings.Connection";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
/// Whole request lifetime, including removal of a failed profile.
pub(super) const JOIN_TIMEOUT: Duration = Duration::from_secs(45);
/// Part of the lifetime kept back for cleanup and the final state read.
pub(super) const CLEANUP_RESERVE: Duration = Duration::from_secs(10);
const CLEANUP_LIMIT: Duration = Duration::from_secs(6);
const DEVICE_FAILED: u32 = 120;
const JOIN_READS: usize = 8;

/// A passphrase that cannot be printed and is overwritten when dropped.
pub(super) struct Secret(Vec<u8>);
impl Secret {
    /// Takes ownership so that the only copy is overwritten on drop.
    pub(super) fn new(bytes: Vec<u8>) -> Self { Self(bytes) }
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

/// The security the user picked for a hidden network. A hidden network
/// cannot be inspected before it answers a directed probe, so the choice
/// names the key management unless NetworkManager already sees the SSID.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum HiddenSecurity { Open, Personal, Wpa3 }

#[derive(Debug)]
pub(super) struct JoinTarget {
    pub(super) name: String,
    /// Empty for a hidden network, which is joined by name alone.
    /// Empty for a hidden network, which is joined without an access point.
    pub(super) bssid: String,
    pub(super) hidden: Option<HiddenSecurity>,
    secret: Option<Secret>,
}

/// An SSID is at most 32 bytes; it must also be a usable profile name.
pub(super) fn valid_ssid_name(name: &str) -> bool { valid_profile_name(name) && name.len() <= 32 }

/// WPA passphrase: 8..63 bytes without control characters, or a 64-digit hex PSK.
pub(super) fn valid_passphrase(value: &str) -> bool {
    (value.len() == 64 && value.bytes().all(|b| b.is_ascii_hexdigit()))
        || ((8..=63).contains(&value.len()) && !value.chars().any(char::is_control))
}

impl JoinTarget {
    pub(super) fn parse(setting: &Value) -> Option<Self> {
        let fields = setting.as_object()?;
        if fields.len() != 3 { return None; }
        let name = fields.get("name")?.as_str()?;
        let bssid = fields.get("bssid")?.as_str()?;
        let password = fields.get("password")?.as_str()?;
        if !valid_ssid_name(name) || !valid_mac(bssid) || !valid_passphrase(password) { return None; }
        Some(Self { name: name.to_owned(), bssid: bssid.to_ascii_uppercase(), hidden: None,
                    secret: Some(Secret(password.as_bytes().to_vec())) })
    }
    /// A hidden network: `{name, security:"open"}` or
    /// `{name, security:"personal"|"wpa3", password}`; nothing else.
    pub(super) fn parse_hidden(setting: &Value) -> Option<Self> {
        let fields = setting.as_object()?;
        let name = fields.get("name")?.as_str()?;
        if !valid_ssid_name(name) { return None; }
        let security = match fields.get("security")?.as_str()? {
            "open" => HiddenSecurity::Open,
            "personal" => HiddenSecurity::Personal,
            "wpa3" => HiddenSecurity::Wpa3,
            _ => return None,
        };
        let secret = if security == HiddenSecurity::Open {
            if fields.len() != 2 { return None; }
            None
        } else {
            if fields.len() != 3 { return None; }
            let password = fields.get("password")?.as_str()?;
            if !valid_passphrase(password) { return None; }
            Some(Secret(password.as_bytes().to_vec()))
        };
        Some(Self { name: name.to_owned(), bssid: String::new(), hidden: Some(security), secret })
    }
    #[cfg(test)]
    pub(super) fn password(&self) -> &str { self.secret.as_ref().map_or("", Secret::as_str) }
}

/// Security a person may choose for a hidden network. Enterprise (802.1X),
/// WEP and OWE are not offered here.
pub(super) fn hidden_security(value: &str) -> Option<&'static str> {
    match value { "open" => Some("open"), "wpa-psk" => Some("wpa-psk"), "sae" => Some("sae"), _ => None }
}

/// SAE takes a password, never a 64-digit raw PSK.
pub(super) fn valid_hidden_passphrase(security: &str, value: &str) -> bool {
    match security {
        "wpa-psk" => valid_passphrase(value),
        "sae" => value.len() != 64 && valid_passphrase(value),
        _ => false,
    }
}

// NM 802.11 access point security flags (NM80211ApSecurityFlags).
const KEY_MGMT_PSK: u32 = 0x100;
const KEY_MGMT_802_1X: u32 = 0x200;
const KEY_MGMT_SAE: u32 = 0x400;
const KEY_MGMT_EAP_SUITE_B_192: u32 = 0x2000;

/// Personal networks only. WPA2/WPA3 transition networks advertise both PSK
/// and SAE; "wpa-psk" joins them. Enterprise, WEP, OWE and open are refused.
pub(super) fn key_management(wpa: u32, rsn: u32) -> Result<&'static str, &'static str> {
    let suites = wpa | rsn;
    if suites & (KEY_MGMT_802_1X | KEY_MGMT_EAP_SUITE_B_192) != 0 { return Err("unsupported-security"); }
    if suites & KEY_MGMT_PSK != 0 { return Ok("wpa-psk"); }
    if suites & KEY_MGMT_SAE != 0 { return Ok("sae"); }
    Err("unsupported-security")
}

// NM 802.11 access point flags (NM80211ApFlags): privacy without WPA/RSN is WEP.
const AP_PRIVACY: u32 = 0x1;

/// Key management for a hidden network. `seen` holds (Flags, WpaFlags,
/// RsnFlags) of access points NetworkManager already reports under this
/// SSID, usually none. When it sees some, they must agree with the choice;
/// otherwise the choice alone decides. Ok(None) means no security section.
pub(super) fn hidden_key_management(security: HiddenSecurity, seen: &[(u32, u32, u32)])
    -> Result<Option<&'static str>, &'static str> {
    let mut chosen = None;
    for &(flags, wpa, rsn) in seen {
        let suites = wpa | rsn;
        if suites & (KEY_MGMT_802_1X | KEY_MGMT_EAP_SUITE_B_192) != 0 { return Err("unsupported-security"); }
        if wpa == 0 && rsn == 0 {
            // Open, or WEP when only the privacy bit is set.
            if flags & AP_PRIVACY != 0 { return Err("unsupported-security"); }
            if security != HiddenSecurity::Open { return Err("security-mismatch"); }
            continue;
        }
        // The scanned-network rule: PSK (also WPA2/WPA3 transition) or SAE
        // only; OWE and anything else stays unsupported.
        let scanned = key_management(wpa, rsn)?;
        let key = match security {
            HiddenSecurity::Open => return Err("security-mismatch"),
            HiddenSecurity::Wpa3 if suites & KEY_MGMT_SAE == 0 => return Err("security-mismatch"),
            HiddenSecurity::Wpa3 => "sae",
            HiddenSecurity::Personal => scanned,
        };
        // Access points of one SSID that disagree: PSK reaches the PSK ones.
        if chosen != Some("wpa-psk") { chosen = Some(key); }
    }
    Ok(match security {
        HiddenSecurity::Open => None,
        HiddenSecurity::Personal => Some(chosen.unwrap_or("wpa-psk")),
        HiddenSecurity::Wpa3 => Some("sae"),
    })
}

/// NMDeviceStateReason of a failed activation.
pub(super) fn failure(reason: Option<u32>) -> &'static str {
    match reason {
        // NO_SECRETS: the handshake failed and no agent supplied another key.
        // SUPPLICANT_DISCONNECT: the access point dropped us during the handshake.
        Some(7 | 8) => "wrong-password",
        Some(11) => "auth-timeout",
        // SSID_NOT_FOUND: no access point answered for this name.
        Some(53) => "not-found",
        // SSID_NOT_FOUND: nothing answered a probe for this name.
        Some(53) => "network-not-found",
        _ => "join-failed",
    }
}

fn bytes(value: &Variant<'_>) -> Option<Vec<u8>> {
    match value {
        Variant::Array(array) => array.inner().iter().map(|item| match item { Variant::U8(b) => Some(*b), _ => None }).collect(),
        _ => None,
    }
}

// Read directly, never from a proxy cache that may predate the activation.
async fn get(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> Result<OwnedValue, &'static str> {
    let proxy = Proxy::new(conn, owner, path, PROPERTIES).await.map_err(|_| "unavailable")?;
    proxy.call("Get", &(interface, name)).await.map_err(|_| "unavailable")
}
async fn get_u32(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> Result<u32, &'static str> {
    u32::try_from(get(conn, owner, path, interface, name).await?).map_err(|_| "unavailable")
}

struct Point { device: OwnedObjectPath, access_point: OwnedObjectPath, key_management: Result<&'static str, &'static str> }

async fn find_access_point(conn: &Connection, owner: &str, target: &JoinTarget) -> Result<Point, &'static str> {
    find_access_point_with_limit(conn, owner, target, JOIN_READS).await
}

async fn find_access_point_with_limit(conn: &Connection, owner: &str, target: &JoinTarget,
                                      limit: usize) -> Result<Point, &'static str> {
    let nm = Proxy::new(conn, owner, NM_PATH, NM).await.map_err(|_| "unavailable")?;
    let devices: Vec<OwnedObjectPath> = nm.call("GetDevices", &()).await.map_err(|_| "unavailable")?;
    let mut found = Vec::new();
    for device in devices.iter().take(128) {
        if get_u32(conn, owner, device.as_str(), DEVICE, "DeviceType").await? != 2 { continue; }
        let points: Vec<OwnedObjectPath> = Vec::try_from(get(conn, owner, device.as_str(), WIRELESS, "AccessPoints").await?)
            .map_err(|_| "unavailable")?;
        // Independent access-point reads, at most eight outstanding. Keep
        // the provider's order and inspect every candidate for ambiguity.
        // Only matching BSSID/SSID candidates need their security properties.
        let reads = futures_util::stream::iter(points.iter().take(512).map(|point| async move {
            // An access point can vanish between the list and its properties.
            let address = get(conn, owner, point.as_str(), ACCESS_POINT, "HwAddress").await.ok()?;
            if !<&str>::try_from(&address).is_ok_and(|a| a.eq_ignore_ascii_case(&target.bssid)) { return None; }
            let ssid = get(conn, owner, point.as_str(), ACCESS_POINT, "Ssid").await.ok()?;
            if bytes(&ssid).as_deref() != Some(target.name.as_bytes()) { return None; }
            let wpa = get_u32(conn, owner, point.as_str(), ACCESS_POINT, "WpaFlags").await.ok()?;
            let rsn = get_u32(conn, owner, point.as_str(), ACCESS_POINT, "RsnFlags").await.ok()?;
            Some(Point { device: device.clone(), access_point: point.clone(), key_management: key_management(wpa, rsn) })
        })).buffered(limit);
        futures_util::pin_mut!(reads);
        while let Some(result) = reads.next().await {
            if let Some(point) = result { found.push(point); }
        }
    }
    match found.len() {
        0 => Err("target-unavailable"),
        1 => Ok(found.remove(0)),
        _ => Err("ambiguous-target"),
    }
}

/// The one Wi-Fi device a hidden network is activated on.
async fn wifi_device(conn: &Connection, owner: &str) -> Result<OwnedObjectPath, &'static str> {
    let nm = Proxy::new(conn, owner, NM_PATH, NM).await.map_err(|_| "unavailable")?;
    let devices: Vec<OwnedObjectPath> = nm.call("GetDevices", &()).await.map_err(|_| "unavailable")?;
    let mut found = Vec::new();
    for device in devices.iter().take(128) {
        if get_u32(conn, owner, device.as_str(), DEVICE, "DeviceType").await? == 2 { found.push(device.clone()); }
    }
    match found.len() {
        0 => Err("no-device"),
        1 => Ok(found.remove(0)),
        // Never guess which adapter the user meant.
        _ => Err("ambiguous-device"),
    }
}

/// Security flags of access points the device already reports under this
/// SSID. A hidden access point normally reports an empty SSID.
async fn named_points(conn: &Connection, owner: &str, device: &OwnedObjectPath, name: &str)
    -> Result<Vec<(u32, u32, u32)>, &'static str> {
    let points: Vec<OwnedObjectPath> = Vec::try_from(get(conn, owner, device.as_str(), WIRELESS, "AccessPoints").await?)
        .map_err(|_| "unavailable")?;
    let reads = futures_util::stream::iter(points.iter().take(512).map(|point| async move {
        let ssid = get(conn, owner, point.as_str(), ACCESS_POINT, "Ssid").await.ok()?;
        if bytes(&ssid).as_deref() != Some(name.as_bytes()) { return None; }
        let flags = get_u32(conn, owner, point.as_str(), ACCESS_POINT, "Flags").await.ok()?;
        let wpa = get_u32(conn, owner, point.as_str(), ACCESS_POINT, "WpaFlags").await.ok()?;
        let rsn = get_u32(conn, owner, point.as_str(), ACCESS_POINT, "RsnFlags").await.ok()?;
        Some((flags, wpa, rsn))
    })).buffered(JOIN_READS);
    futures_util::pin_mut!(reads);
    let mut seen = Vec::new();
    while let Some(result) = reads.next().await {
        if let Some(point) = result { seen.push(point); }
    }
    Ok(seen)
}

/// The only Wi-Fi device; a hidden network has no access point to choose it.
async fn hidden_point(conn: &Connection, owner: &str, security: &'static str) -> Result<Point, &'static str> {
    let nm = Proxy::new(conn, owner, NM_PATH, NM).await.map_err(|_| "unavailable")?;
    let devices: Vec<OwnedObjectPath> = nm.call("GetDevices", &()).await.map_err(|_| "unavailable")?;
    let mut found = Vec::new();
    for device in devices.iter().take(128) {
        if get_u32(conn, owner, device.as_str(), DEVICE, "DeviceType").await? == 2 { found.push(device.clone()); }
    }
    let access_point = OwnedObjectPath::try_from("/").map_err(|_| "unavailable")?;
    match found.len() {
        0 => Err("target-unavailable"),
        1 => Ok(Point { device: found.remove(0), access_point, key_management: Ok(security) }),
        _ => Err("ambiguous-target"),
    }
}

/// Wi-Fi profiles for this SSID or name, and every profile path seen.
async fn profiles(conn: &Connection, owner: &str, target: &JoinTarget) -> Result<(Vec<OwnedObjectPath>, HashSet<OwnedObjectPath>), &'static str> {
    profiles_with_limit(conn, owner, target, JOIN_READS).await
}

async fn profiles_with_limit(conn: &Connection, owner: &str, target: &JoinTarget,
                             limit: usize) -> Result<(Vec<OwnedObjectPath>, HashSet<OwnedObjectPath>), &'static str> {
    let proxy = Proxy::new(conn, owner, SETTINGS_PATH, SETTINGS).await.map_err(|_| "unavailable")?;
    let paths: Vec<OwnedObjectPath> = proxy.call("ListConnections", &()).await.map_err(|_| "unavailable")?;
    if paths.len() > 512 { return Err("unavailable"); }
    let mut matching = Vec::new();
    {
        // Keep a bounded ordered window, fail the whole preflight on any
        // failed read, and never issue a mutation from an individual future.
        let reads = futures_util::stream::iter(paths.iter().map(|path| async move {
            let profile = Proxy::new(conn, owner, path.as_str(), PROFILE).await.map_err(|_| "unavailable")?;
            // GetSettings excludes secrets; never use GetSecrets here.
            let data: Settings = profile.call("GetSettings", &()).await.map_err(|_| "unavailable")?;
            let Some(props) = data.get("connection") else { return Ok::<_, &'static str>(None); };
            if string(props, "type") != Some("802-11-wireless") { return Ok(None); }
            let ssid = data.get("802-11-wireless").and_then(|w| w.get("ssid")).and_then(|v| bytes(v));
            Ok((string(props, "id") == Some(target.name.as_str()) || ssid.as_deref() == Some(target.name.as_bytes()))
                .then(|| path.clone()))
        })).buffered(limit);
        futures_util::pin_mut!(reads);
        while let Some(result) = reads.next().await {
            if let Some(path) = result? { matching.push(path); }
        }
    }
    Ok((matching, paths.into_iter().collect()))
}

#[cfg(test)]
pub(super) async fn inspect_for_test(conn: &Connection, owner: &str, target: &JoinTarget, limit: usize)
    -> Result<(String, String, &'static str, Vec<OwnedObjectPath>, usize), &'static str> {
    let point = find_access_point_with_limit(conn, owner, target, limit).await?;
    let (matching, known) = profiles_with_limit(conn, owner, target, limit).await?;
    Ok((point.device.to_string(), point.access_point.to_string(), point.key_management?, matching, known.len()))
}

/// What AddAndActivateConnection is called with. `specific` is the scanned
/// access point, or "/" for a hidden network that NetworkManager probes.
struct Prepared {
    device: OwnedObjectPath,
    specific: OwnedObjectPath,
    key_management: Option<&'static str>,
    known: HashSet<OwnedObjectPath>,
    changes: MessageStream,
}

async fn prepare(conn: &Connection, owner: &str, target: &JoinTarget) -> Result<Prepared, &'static str> {
    let current = network(conn, owner).await.map_err(|_| "unavailable")?;
    if current["wifi"]["enabled"] != true { return Err("blocked"); }
    let (device, specific, key_management, known) = if let Some(security) = target.hidden {
        let device = wifi_device(conn, owner).await?;
        let (existing, known) = profiles(conn, owner, target).await?;
        // A saved profile is activated from the saved list; never add a second one.
        if !existing.is_empty() { return Err("profile-exists"); }
        let seen = named_points(conn, owner, &device, &target.name).await?;
        let key_management = hidden_key_management(security, &seen)?;
        (device, OwnedObjectPath::try_from("/").map_err(|_| "unavailable")?, key_management, known)
    } else {
        let point = find_access_point(conn, owner, target).await?;
        let key_management = point.key_management?;
        let (existing, known) = profiles(conn, owner, target).await?;
        // A saved profile is activated by name instead; never add a second one.
        if !existing.is_empty() { return Err("profile-exists"); }
        (point.device, point.access_point, Some(key_management), known)
    };
    // Subscribe before activating, so a quick failure reason is not missed.
    let rule = MatchRule::builder().msg_type(Type::Signal).sender(owner).and_then(|r| r.path(device.as_str()))
        .and_then(|r| r.interface(DEVICE)).and_then(|r| r.member("StateChanged")).map_err(|_| "unavailable")?.build();
    let changes = MessageStream::for_match_rule(rule, conn, Some(64)).await.map_err(|_| "unavailable")?;
    Ok(Prepared { device, specific, key_management, known, changes })
}

async fn wait_activation(conn: &Connection, owner: &str, created: &OwnedObjectPath, active: &OwnedObjectPath,
                         device: &OwnedObjectPath, changes: &mut MessageStream, deadline: Instant) -> Result<(), &'static str> {
    let mut signals = true;
    loop {
        match get_u32(conn, owner, active.as_str(), ACTIVE, "State").await {
            Ok(2) => return if profile_active(conn, owner, created).await? { Ok(()) } else { Err("unconfirmed") },
            Ok(0 | 1) => (),
            // Deactivating, deactivated, or the activation object is gone.
            _ => {
                let reason = get(conn, owner, device.as_str(), DEVICE, "StateReason").await.ok()
                    .and_then(|v| <(u32, u32)>::try_from(v).ok()).map(|(_, reason)| reason);
                return Err(failure(reason));
            }
        }
        let now = Instant::now();
        if now >= deadline { return Err("timeout"); }
        let pause = Duration::from_millis(250).min(deadline - now);
        tokio::select! {
            message = changes.next(), if signals => match message {
                Some(Ok(message)) => {
                    if let Ok((new, _, reason)) = message.body().deserialize::<(u32, u32, u32)>() {
                        if new == DEVICE_FAILED { return Err(failure(Some(reason))); }
                    }
                }
                _ => signals = false,
            },
            _ = tokio::time::sleep(pause) => (),
        }
    }
}

// NetworkManager assigns UUIDs when none is supplied. Generate our own
// before sending the mutation so even a lost reply has an exact receipt.
pub(super) fn attempt_uuid() -> Result<String, &'static str> {
    let mut bytes = [0u8;16];
    std::fs::File::open("/dev/urandom").and_then(|mut file| file.read_exact(&mut bytes))
        .map_err(|_| "unavailable")?;
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    let hex: String = bytes.iter().map(|b| format!("{b:02x}")).collect();
    Ok(format!("{}-{}-{}-{}-{}", &hex[..8], &hex[8..12], &hex[12..16], &hex[16..20], &hex[20..]))
}

fn own_profile(data: &Settings, target: &JoinTarget, uuid: &str) -> bool {
    let Some(fields) = data.get("connection") else { return false; };
    string(fields, "uuid") == Some(uuid)
        && string(fields, "type") == Some("802-11-wireless")
        && string(fields, "id") == Some(target.name.as_str())
        && data.get("802-11-wireless").and_then(|w| w.get("ssid")).and_then(|v| bytes(v)).as_deref()
            == Some(target.name.as_bytes())
}

// A transport failure or a bus-generated no-reply error does not establish
// that AddAndActivateConnection was refused by NetworkManager.
fn explicit_refusal(error: &zbus::Error) -> bool {
    matches!(error, zbus::Error::MethodError(name, _, _) if
        name.as_str().starts_with("org.freedesktop.NetworkManager.")
        || name.as_str() == "org.freedesktop.DBus.Error.AccessDenied")
}

/// Delete only the exact attempt UUID, not every newly observed profile
/// for the same SSID. Keep the pre-call path inventory as a second guard.
async fn cleanup(conn: &Connection, owner: &str, target: &JoinTarget, uuid: &str,
                 known: &HashSet<OwnedObjectPath>, created: Option<&OwnedObjectPath>,
                 error: &'static str, missing_is_safe: bool) -> &'static str {
    let removed = tokio::time::timeout(CLEANUP_LIMIT, async {
        let path = if let Some(path) = created {
            path.clone()
        } else {
            let Ok(settings) = Proxy::new(conn, owner, SETTINGS_PATH, SETTINGS).await else { return false; };
            let paths: Vec<OwnedObjectPath> = match settings.call("ListConnections", &()).await {
                Ok(paths) => paths, Err(_) => return false,
            };
            if paths.len() > 512 { return false; }
            // The only possible new profile has our UUID. Do not reread
            // known paths or use the matching-name preflight as authority.
            let reads = futures_util::stream::iter(paths.into_iter().filter(|p| !known.contains(p)).map(|path| async move {
                let proxy = Proxy::new(conn, owner, path.as_str(), PROFILE).await.map_err(|_| ())?;
                let data: Settings = proxy.call("GetSettings", &()).await.map_err(|_| ())?;
                Ok::<_, ()>((data.get("connection").and_then(|p| string(p,"uuid")) == Some(uuid)).then_some(path))
            })).buffered(JOIN_READS);
            futures_util::pin_mut!(reads);
            let mut found = None;
            while let Some(result) = reads.next().await {
                match result {
                    Ok(Some(path)) if found.is_none() => found = Some(path),
                    Ok(None) => (),
                    _ => return false,
                }
            }
            let Some(path) = found else { return missing_is_safe; };
            path
        };
        if known.contains(&path) { return false; }
        // Revalidate even a returned path: it is not proof of UUID or
        // current ownership. No matching identity, no Delete call.
        let Ok(profile) = Proxy::new(conn, owner, path.as_str(), PROFILE).await else { return false; };
        let Ok(data) = profile.call::<_, _, Settings>("GetSettings", &()).await else { return false; };
        if !own_profile(&data, target, uuid) { return false; }
        profile.call::<_, _, ()>("Delete", &()).await.is_ok()
    }).await;
    if removed == Ok(true) { error } else { "cleanup-failed" }
}

/// Add and activate a profile; Ok only after NetworkManager reports it active.
pub(super) async fn join(conn: &Connection, owner: &str, target: &JoinTarget, deadline: Instant) -> Result<(), &'static str> {
    if Instant::now() >= deadline { return Err("expired"); }
    let mut prepared = match tokio::time::timeout_at(deadline.into(), prepare(conn, owner, target)).await {
        Ok(result) => result?,
        Err(_) => return Err("timeout"),
    };
    let uuid = attempt_uuid()?;
    let nm = Proxy::new(conn, owner, NM_PATH, NM).await.map_err(|_| "unavailable")?;
    let call = {
        let mut connection = HashMap::new();
        connection.insert("id", Variant::from(target.name.as_str()));
        connection.insert("uuid", Variant::from(uuid.as_str()));
        connection.insert("type", Variant::from("802-11-wireless"));
        // Like the open nearby join, a network without a password is not
        // joined again by itself.
        if prepared.key_management.is_none() { connection.insert("autoconnect", Variant::from(false)); }
        let mut wireless = HashMap::new();
        wireless.insert("ssid", Variant::from(target.name.as_bytes().to_vec()));
        wireless.insert("mode", Variant::from("infrastructure"));
        if target.hidden.is_some() { wireless.insert("hidden", Variant::from(true)); }
        let mut settings: HashMap<&str, HashMap<&str, Variant<'_>>> = HashMap::from([
            ("connection", connection), ("802-11-wireless", wireless)]);
        if let Some(key_management) = prepared.key_management {
            let Some(secret) = target.secret.as_ref() else { return Err("invalid-action"); };
            let mut security = HashMap::new();
            security.insert("key-mgmt", Variant::from(key_management));
            security.insert("psk", Variant::from(secret.as_str()));
            settings.insert("802-11-wireless-security", security);
        }
        tokio::time::timeout_at(deadline.into(), nm.call::<_, _, (OwnedObjectPath, OwnedObjectPath)>(
            "AddAndActivateConnection", &(settings, &prepared.device, &prepared.specific))).await
    };
    let (created, active) = match call {
        Ok(Ok(paths)) => paths,
        // A refused call adds nothing, but a lost reply might have added it.
        Ok(Err(error)) => return Err(cleanup(conn, owner, target, &uuid, &prepared.known, None,
            "rejected", explicit_refusal(&error)).await),
        Err(_) => return Err(cleanup(conn, owner, target, &uuid, &prepared.known, None, "timeout", false).await),
    };
    // Each read inside the wait may itself go unanswered; bound the whole wait
    // so the cleanup reserve is always reached.
    let activation = tokio::time::timeout_at(deadline.into(),
        wait_activation(conn, owner, &created, &active, &prepared.device, &mut prepared.changes, deadline)).await;
    match activation.unwrap_or(Err("timeout")) {
        Ok(()) => Ok(()),
        Err(error) => Err(cleanup(conn, owner, target, &uuid, &prepared.known, Some(&created), error, false).await),
    }
}
