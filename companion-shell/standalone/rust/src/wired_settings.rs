// SPDX-License-Identifier: MIT
//! Wired (802-3-ethernet) IPv4 and DNS settings through NetworkManager.
//!
//! `--helper wired-settings read` prints the active wired device, its profile
//! and the IPv4/IPv6 state as one JSON reply.
//!
//! `--helper wired-settings apply REQUEST` changes the active wired profile's IPv4
//! method, address, gateway and DNS. The previous profile is kept in memory.
//! The change is written with Update2 *in memory only*, the profile is
//! reactivated, and the device must reach "activated" with an IPv4 address
//! within a short time. Otherwise the previous settings are restored at once.
//! On success the helper prints a `confirm` line and waits for `keep` or
//! `revert` on stdin; without an answer, on EOF or on `revert` it restores the
//! previous settings. Only `keep` saves the profile to disk, so a helper
//! killed while waiting leaves the saved profile untouched.
//!
//! Authorization is NetworkManager's: every write is sent with
//! ALLOW_INTERACTIVE_AUTHORIZATION and polkit asks the person. A refusal is
//! reported once; nothing is retried.
use serde_json::{json, Value};
use std::{collections::HashMap, io::{self, BufRead, Read}, net::Ipv4Addr, str::FromStr, time::{Duration, Instant}};
use tokio::{sync::mpsc, time::timeout};
use zbus::{proxy::{CacheProperties, MethodFlags}, zvariant::{OwnedObjectPath, OwnedValue, Value as Variant}, Connection, Proxy};

const NM: &str = "org.freedesktop.NetworkManager";
const NM_PATH: &str = "/org/freedesktop/NetworkManager";
pub(crate) const DEVICE: &str = "org.freedesktop.NetworkManager.Device";
const WIRED: &str = "org.freedesktop.NetworkManager.Device.Wired";
pub(crate) const ACTIVE: &str = "org.freedesktop.NetworkManager.Connection.Active";
pub(crate) const PROFILE: &str = "org.freedesktop.NetworkManager.Settings.Connection";
const IP4: &str = "org.freedesktop.NetworkManager.IP4Config";
const IP6: &str = "org.freedesktop.NetworkManager.IP6Config";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
const BUS: &str = "org.freedesktop.DBus";
const BUS_PATH: &str = "/org/freedesktop/DBus";
const ETHERNET: &str = "802-3-ethernet";
const DEVICE_ETHERNET: u32 = 1;
pub(crate) const DEVICE_ACTIVATED: u32 = 100;
pub(crate) const DEVICE_FAILED: u32 = 120;
pub(crate) const ACTIVE_ACTIVATED: u32 = 2;
// NMSettingsUpdate2Flags.
pub(crate) const UPDATE_TO_DISK: u32 = 0x1;
pub(crate) const UPDATE_IN_MEMORY: u32 = 0x2;
pub(crate) const MAX_DNS: usize = 3;
const MAX_ROWS: usize = 32;
pub(crate) const READ_LIMIT: Duration = Duration::from_secs(4);
pub(crate) const REQUEST_LIMIT: usize = 4096;

pub(crate) type Properties = HashMap<String, OwnedValue>;
pub(crate) type Settings = HashMap<String, Properties>;

/// How long each step may take. Tests shorten these.
#[derive(Debug, Clone, Copy)]
pub(crate) struct Limits {
    /// A write that polkit may have to ask about.
    pub(crate) auth: Duration,
    /// From reactivation to "activated with an IPv4 address".
    pub(crate) verify: Duration,
    /// How long the confirmation waits before reverting by itself.
    pub(crate) confirm: Duration,
    pub(crate) poll: Duration,
}
pub(crate) const LIMITS: Limits = Limits {
    auth: Duration::from_secs(120),
    verify: Duration::from_secs(30),
    confirm: Duration::from_secs(20),
    poll: Duration::from_millis(250),
};

// ---- the request (pure) --------------------------------------------------------

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Mode { Auto, AutoDns, Manual }

/// One requested change, already validated.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct WiredRequest {
    pub(crate) interface: String,
    pub(crate) uuid: String,
    pub(crate) mode: Mode,
    pub(crate) address: Option<(Ipv4Addr, u8)>,
    pub(crate) gateway: Option<Ipv4Addr>,
    pub(crate) dns: Vec<Ipv4Addr>,
}

/// The part of a profile's "ipv4" group this helper reads and writes.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub(crate) struct Ipv4Config {
    pub(crate) method: String,
    pub(crate) addresses: Vec<(Ipv4Addr, u8)>,
    pub(crate) gateway: Option<Ipv4Addr>,
    pub(crate) dns: Vec<Ipv4Addr>,
    pub(crate) ignore_auto_dns: bool,
}

/// A dotted quad; std rejects leading zeros, empty parts and other forms.
pub(crate) fn ipv4(text: &str) -> Option<Ipv4Addr> {
    if text.len() > 15 || text.bytes().any(|b| !(b.is_ascii_digit() || b == b'.')) { return None; }
    Ipv4Addr::from_str(text).ok()
}

/// An address a host can use on its own interface.
pub(crate) fn host_address(address: Ipv4Addr) -> bool {
    !(address.is_unspecified() || address.is_loopback() || address.is_multicast() || address.is_broadcast()
        || address.is_link_local() || address.octets()[0] >= 240)
}

/// A resolver may be local (127.0.0.53, a dnsmasq) but never a group or "any".
pub(crate) fn dns_address(address: Ipv4Addr) -> bool {
    !(address.is_unspecified() || address.is_multicast() || address.is_broadcast() || address.octets()[0] >= 240)
}

fn mask(prefix: u8) -> u32 { if prefix == 0 { 0 } else { u32::MAX << (32 - u32::from(prefix.min(32))) } }

pub(crate) fn same_subnet(left: Ipv4Addr, right: Ipv4Addr, prefix: u8) -> bool {
    u32::from(left) & mask(prefix) == u32::from(right) & mask(prefix)
}

/// Check a manual address, gateway and DNS list. Codes match WiredSettingsLogic.js.
pub(crate) fn check_manual(address: Ipv4Addr, prefix: u8, gateway: Option<Ipv4Addr>) -> Result<(), &'static str> {
    if !(1..=32).contains(&prefix) { return Err("invalid-prefix"); }
    if !host_address(address) { return Err("invalid-address"); }
    if prefix <= 30 {
        let host = u32::from(address) & !mask(prefix);
        // Neither the network's own address nor its broadcast address.
        if host == 0 || host == !mask(prefix) { return Err("invalid-address"); }
    }
    if let Some(gateway) = gateway {
        if !host_address(gateway) || gateway == address { return Err("invalid-gateway"); }
        // /31 and /32 links commonly use an on-link gateway outside the prefix.
        if prefix <= 30 && !same_subnet(address, gateway, prefix) { return Err("gateway-outside-subnet"); }
    }
    Ok(())
}

pub(crate) fn check_dns(dns: &[Ipv4Addr], required: bool) -> Result<(), &'static str> {
    if dns.len() > MAX_DNS { return Err("too-many-dns"); }
    if required && dns.is_empty() { return Err("dns-required"); }
    if dns.iter().any(|server| !dns_address(*server)) { return Err("invalid-dns"); }
    if dns.iter().enumerate().any(|(i, server)| dns[..i].contains(server)) { return Err("duplicate-dns"); }
    Ok(())
}

pub(crate) fn valid_interface(name: &str) -> bool {
    !name.is_empty() && name.len() <= 15 && name != "." && name != ".."
        && name.bytes().all(|b| b.is_ascii_graphic() && b != b'/' && b != b':')
}

pub(crate) fn valid_uuid(text: &str) -> bool {
    text.len() == 36 && text.bytes().enumerate().all(|(i, b)|
        if [8, 13, 18, 23].contains(&i) { b == b'-' } else { b.is_ascii_hexdigit() })
}

impl WiredRequest {
    /// Exactly the seven fields the shell sends; anything else is refused.
    pub(crate) fn parse(value: &Value) -> Result<Self, &'static str> {
        let fields = value.as_object().ok_or("invalid-request")?;
        const KEYS: [&str; 7] = ["interface", "uuid", "mode", "address", "prefix", "gateway", "dns"];
        if fields.len() != KEYS.len() || !KEYS.iter().all(|key| fields.contains_key(*key)) { return Err("invalid-request"); }
        let interface = fields["interface"].as_str().filter(|name| valid_interface(name)).ok_or("invalid-request")?;
        let uuid = fields["uuid"].as_str().filter(|uuid| valid_uuid(uuid)).ok_or("invalid-request")?;
        let mode = match fields["mode"].as_str() {
            Some("auto") => Mode::Auto,
            Some("auto-dns") => Mode::AutoDns,
            Some("manual") => Mode::Manual,
            _ => return Err("invalid-request"),
        };
        let address = fields["address"].as_str().ok_or("invalid-request")?;
        let gateway = fields["gateway"].as_str().ok_or("invalid-request")?;
        let servers = fields["dns"].as_array().ok_or("invalid-request")?;
        if servers.len() > MAX_DNS { return Err("too-many-dns"); }
        let mut dns = Vec::new();
        for server in servers {
            dns.push(server.as_str().and_then(ipv4).ok_or("invalid-dns")?);
        }
        let prefix = &fields["prefix"];
        let request = match mode {
            Mode::Manual => {
                let parsed = ipv4(address).ok_or("invalid-address")?;
                let prefix = prefix.as_u64().filter(|p| (1..=32).contains(p)).ok_or("invalid-prefix")? as u8;
                let gateway = if gateway.is_empty() { None } else { Some(ipv4(gateway).ok_or("invalid-gateway")?) };
                check_manual(parsed, prefix, gateway)?;
                check_dns(&dns, false)?;
                Self { interface: interface.into(), uuid: uuid.to_ascii_lowercase(), mode, address: Some((parsed, prefix)), gateway, dns }
            }
            Mode::Auto | Mode::AutoDns => {
                // Automatic addressing takes no address, prefix or gateway.
                if !address.is_empty() || !gateway.is_empty() || !prefix.is_null() { return Err("invalid-request"); }
                if mode == Mode::Auto && !dns.is_empty() { return Err("invalid-request"); }
                check_dns(&dns, mode == Mode::AutoDns)?;
                Self { interface: interface.into(), uuid: uuid.to_ascii_lowercase(), mode, address: None, gateway: None, dns }
            }
        };
        Ok(request)
    }

    pub(crate) fn config(&self) -> Ipv4Config {
        match self.mode {
            Mode::Auto => Ipv4Config { method: "auto".into(), ..Ipv4Config::default() },
            Mode::AutoDns => Ipv4Config { method: "auto".into(), dns: self.dns.clone(), ignore_auto_dns: true, ..Ipv4Config::default() },
            Mode::Manual => Ipv4Config { method: "manual".into(), addresses: self.address.into_iter().collect(),
                gateway: self.gateway, dns: self.dns.clone(), ignore_auto_dns: false },
        }
    }
}

// ---- settings values -------------------------------------------------------------

/// A nested variant ("v" inside a container) reads as its content.
pub(crate) fn plain<'r, 'v>(value: &'r Variant<'v>) -> &'r Variant<'v> {
    match value { Variant::Value(inner) => plain(&**inner), other => other }
}
pub(crate) fn text_of(value: &Variant<'_>) -> Option<String> {
    match plain(value) { Variant::Str(text) => Some(text.as_str().to_owned()), _ => None }
}
fn u32_of(value: &Variant<'_>) -> Option<u32> {
    match plain(value) { Variant::U32(number) => Some(*number), _ => None }
}
pub(crate) fn bool_of(value: &Variant<'_>) -> Option<bool> {
    match plain(value) { Variant::Bool(flag) => Some(*flag), _ => None }
}

/// An "aa{sv}" value as a bounded list of dictionaries; anything else is empty.
fn records(value: &OwnedValue) -> Vec<Properties> {
    let Ok(copy) = value.try_clone() else { return Vec::new() };
    let Ok(items) = Vec::<OwnedValue>::try_from(copy) else { return Vec::new() };
    items.into_iter().take(MAX_ROWS).filter_map(|item| Properties::try_from(item).ok()).collect()
}

fn address_rows(value: Option<&OwnedValue>, longest: u32) -> Vec<(String, u32)> {
    value.map(records).unwrap_or_default().iter().filter_map(|row| {
        let address = row.get("address").and_then(|v| text_of(v))?;
        let prefix = row.get("prefix").and_then(|v| u32_of(v)).filter(|p| *p <= longest)?;
        Some((address, prefix))
    }).collect()
}

/// The profile's own IPv4 configuration (not what the device currently has).
pub(crate) fn read_ipv4(settings: &Settings) -> Ipv4Config {
    let Some(group) = settings.get("ipv4") else { return Ipv4Config { method: "auto".into(), ..Ipv4Config::default() } };
    let method = group.get("method").and_then(|v| text_of(v)).unwrap_or_else(|| "auto".into());
    let addresses = address_rows(group.get("address-data"), 32).into_iter()
        .filter_map(|(address, prefix)| Some((ipv4(&address)?, prefix as u8))).collect();
    let gateway = group.get("gateway").and_then(|v| text_of(v)).and_then(|g| ipv4(&g));
    // Newer NetworkManager also offers "dns-data" (strings); older ones only "dns".
    let dns = match group.get("dns-data").and_then(|v| v.try_clone().ok()).and_then(|v| Vec::<String>::try_from(v).ok()) {
        Some(rows) if !rows.is_empty() => rows.iter().filter_map(|row| ipv4(row)).take(MAX_ROWS).collect(),
        _ => group.get("dns").and_then(|v| v.try_clone().ok()).and_then(|v| Vec::<u32>::try_from(v).ok()).unwrap_or_default()
            .into_iter().take(MAX_ROWS).map(|raw| Ipv4Addr::from(raw.to_ne_bytes())).collect(),
    };
    let ignore_auto_dns = group.get("ignore-auto-dns").and_then(|v| bool_of(v)).unwrap_or(false);
    Ipv4Config { method, addresses, gateway, dns, ignore_auto_dns }
}

pub(crate) fn owned(value: Variant<'_>) -> Result<OwnedValue, &'static str> { OwnedValue::try_from(value).map_err(|_| "unavailable") }

/// Replace exactly the keys this helper owns; routes, DHCP options and
/// everything else in the group stay as they were.
pub(crate) fn write_ipv4(group: &mut Properties, config: &Ipv4Config) -> Result<(), &'static str> {
    for key in ["method", "addresses", "address-data", "gateway", "dns", "dns-data", "ignore-auto-dns"] {
        group.remove(key);
    }
    group.insert("method".into(), owned(Variant::from(config.method.as_str()))?);
    if !config.addresses.is_empty() {
        let rows: Vec<HashMap<String, Variant<'static>>> = config.addresses.iter().map(|(address, prefix)| HashMap::from([
            ("address".to_owned(), Variant::from(address.to_string())),
            ("prefix".to_owned(), Variant::from(u32::from(*prefix))),
        ])).collect();
        group.insert("address-data".into(), owned(Variant::from(rows))?);
    }
    if let Some(gateway) = config.gateway {
        group.insert("gateway".into(), owned(Variant::from(gateway.to_string()))?);
    }
    // "dns" is network byte order in a host-order integer, as NetworkManager sends it.
    let dns: Vec<u32> = config.dns.iter().map(|server| u32::from_ne_bytes(server.octets())).collect();
    group.insert("dns".into(), owned(Variant::from(dns))?);
    group.insert("ignore-auto-dns".into(), owned(Variant::from(config.ignore_auto_dns))?);
    Ok(())
}

pub(crate) fn connection_text(settings: &Settings, key: &str) -> Option<String> {
    settings.get("connection").and_then(|group| group.get(key)).and_then(|v| text_of(v))
}

/// Why this profile cannot be edited here, if it cannot.
pub(crate) fn profile_refusal(settings: &Settings) -> Option<&'static str> {
    if connection_text(settings, "type").as_deref() != Some(ETHERNET) { return Some("unsupported-profile"); }
    // 802.1X profiles carry secrets GetSettings does not return; never rewrite them.
    if settings.contains_key("802-1x") { return Some("unsupported-profile"); }
    None
}

fn config_json(config: &Ipv4Config) -> Value {
    json!({
        "method": method_label(&config.method),
        "addresses": config.addresses.iter().map(|(a, p)| json!({"address": a.to_string(), "prefix": p})).collect::<Vec<_>>(),
        "gateway": config.gateway.map(|g| g.to_string()),
        "dns": config.dns.iter().map(|d| d.to_string()).collect::<Vec<_>>(),
        "ignoreAutoDns": config.ignore_auto_dns,
    })
}

pub(crate) fn method_label(method: &str) -> &'static str {
    match method {
        "auto" => "auto", "manual" => "manual", "disabled" => "disabled", "link-local" => "link-local",
        "shared" => "shared", "ignore" => "ignore", _ => "other",
    }
}

pub(crate) fn device_state(state: u32) -> &'static str {
    match state {
        10 => "unmanaged",
        20 => "unavailable",
        30 => "disconnected",
        40..=90 => "connecting",
        DEVICE_ACTIVATED => "activated",
        110 => "deactivating",
        DEVICE_FAILED => "failed",
        _ => "unknown",
    }
}

// ---- bus reads -------------------------------------------------------------------

async fn proxy<'a>(conn: &Connection, name: &'a str, path: &'a str, interface: &'a str) -> zbus::Result<Proxy<'a>> {
    zbus::proxy::Builder::<Proxy>::new(conn).destination(name)?.path(path)?.interface(interface)?
        .cache_properties(CacheProperties::No).build().await
}

// Read directly; never from a property cache that may predate a change.
async fn get(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> Result<OwnedValue, &'static str> {
    let proxy = proxy(conn, owner, path, PROPERTIES).await.map_err(|_| "unavailable")?;
    timeout(READ_LIMIT, proxy.call::<_, _, OwnedValue>("Get", &(interface, name))).await
        .map_err(|_| "unavailable")?.map_err(|_| "unavailable")
}
pub(crate) async fn get_u32(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> Result<u32, &'static str> {
    u32::try_from(get(conn, owner, path, interface, name).await?).map_err(|_| "unavailable")
}
async fn get_text(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> Result<String, &'static str> {
    String::try_from(get(conn, owner, path, interface, name).await?).map_err(|_| "unavailable")
}
pub(crate) async fn get_path(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> Result<OwnedObjectPath, &'static str> {
    OwnedObjectPath::try_from(get(conn, owner, path, interface, name).await?).map_err(|_| "unavailable")
}

/// NetworkManager's current unique name, or None when it is not running.
pub(crate) async fn owner(conn: &Connection) -> Result<Option<String>, &'static str> {
    let bus = proxy(conn, BUS, BUS_PATH, BUS).await.map_err(|_| "unavailable")?;
    match timeout(READ_LIMIT, bus.call::<_, _, String>("GetNameOwner", &(NM,))).await {
        Ok(Ok(name)) => Ok(Some(name)),
        Ok(Err(zbus::Error::MethodError(name, _, _))) if name.as_str() == "org.freedesktop.DBus.Error.NameHasNoOwner" => Ok(None),
        _ => Err("unavailable"),
    }
}

pub(crate) struct Device {
    pub(crate) path: OwnedObjectPath,
    pub(crate) interface: String,
    pub(crate) state: u32,
    pub(crate) active: Option<OwnedObjectPath>,
}

/// Wired devices in NetworkManager's order; the first one with an active
/// connection is the one shown, else the first wired device.
pub(crate) async fn wired_device(conn: &Connection, owner: &str) -> Result<Option<Device>, &'static str> {
    let nm = proxy(conn, owner, NM_PATH, NM).await.map_err(|_| "unavailable")?;
    let devices: Vec<OwnedObjectPath> = timeout(READ_LIMIT, nm.call("GetDevices", &())).await
        .map_err(|_| "unavailable")?.map_err(|_| "unavailable")?;
    let mut first = None;
    for path in devices.into_iter().take(128) {
        if get_u32(conn, owner, path.as_str(), DEVICE, "DeviceType").await? != DEVICE_ETHERNET { continue; }
        let interface = get_text(conn, owner, path.as_str(), DEVICE, "Interface").await?;
        let state = get_u32(conn, owner, path.as_str(), DEVICE, "State").await?;
        let active = get_path(conn, owner, path.as_str(), DEVICE, "ActiveConnection").await?;
        let device = Device { path, interface, state, active: (active.as_str() != "/").then_some(active) };
        if device.active.is_some() { return Ok(Some(device)); }
        if first.is_none() { first = Some(device); }
    }
    Ok(first)
}

pub(crate) async fn profile_settings(conn: &Connection, owner: &str, profile: &OwnedObjectPath) -> Result<Settings, &'static str> {
    let proxy = proxy(conn, owner, profile.as_str(), PROFILE).await.map_err(|_| "unavailable")?;
    // GetSettings never includes secrets; GetSecrets is never called.
    timeout(READ_LIMIT, proxy.call("GetSettings", &())).await.map_err(|_| "unavailable")?.map_err(|_| "unavailable")
}

/// Addresses, gateway and DNS the device has now, from its IP config object.
async fn runtime(conn: &Connection, owner: &str, device: &OwnedObjectPath, ip6: bool) -> Value {
    let (property, interface, longest) = if ip6 { ("Ip6Config", IP6, 128) } else { ("Ip4Config", IP4, 32) };
    let Ok(config) = get_path(conn, owner, device.as_str(), DEVICE, property).await else {
        return json!({"addresses": [], "gateway": null, "dns": []});
    };
    if config.as_str() == "/" { return json!({"addresses": [], "gateway": null, "dns": []}); }
    let data = get(conn, owner, config.as_str(), interface, "AddressData").await.ok();
    let addresses: Vec<Value> = address_rows(data.as_ref(), longest).into_iter()
        .filter(|(address, _)| address.len() <= 45 && address.parse::<std::net::IpAddr>().is_ok())
        .map(|(address, prefix)| json!({"address": address, "prefix": prefix})).collect();
    let gateway = get_text(conn, owner, config.as_str(), interface, "Gateway").await.ok()
        .filter(|g| !g.is_empty() && g.parse::<std::net::IpAddr>().is_ok());
    let dns: Vec<String> = if ip6 { Vec::new() } else {
        get(conn, owner, config.as_str(), interface, "NameserverData").await.ok().as_ref().map(records).unwrap_or_default()
            .iter().filter_map(|row| row.get("address").and_then(|v| text_of(v))).filter_map(|a| ipv4(&a))
            .map(|a| a.to_string()).collect()
    };
    json!({"addresses": addresses, "gateway": gateway, "dns": dns})
}

/// The shell's view of the wired connection. Err only if the bus cannot answer.
pub(crate) async fn read(conn: &Connection) -> Result<Value, &'static str> {
    let Some(owner) = owner(conn).await? else {
        return Ok(json!({"networkManager": false, "device": null, "profile": null, "editable": false, "reason": "no-network-manager"}));
    };
    let Some(device) = wired_device(conn, &owner).await? else {
        return Ok(json!({"networkManager": true, "device": null, "profile": null, "editable": false, "reason": "no-wired-device"}));
    };
    let carrier = get(conn, &owner, device.path.as_str(), WIRED, "Carrier").await.ok().and_then(|v| bool::try_from(v).ok());
    let mut reply = json!({
        "networkManager": true,
        "device": {"interface": device.interface, "state": device_state(device.state), "carrier": carrier},
        "profile": null, "editable": false, "reason": "not-connected",
    });
    let Some(active) = device.active.as_ref() else { return Ok(reply); };
    let profile = get_path(conn, &owner, active.as_str(), ACTIVE, "Connection").await?;
    let settings = profile_settings(conn, &owner, &profile).await?;
    let uuid = connection_text(&settings, "uuid").filter(|u| valid_uuid(u)).unwrap_or_default();
    let name = connection_text(&settings, "id").unwrap_or_default();
    let blocked = profile_refusal(&settings).or(if uuid.is_empty() { Some("unsupported-profile") } else { None });
    let ipv6_method = settings.get("ipv6").and_then(|group| group.get("method")).and_then(|v| text_of(v)).unwrap_or_else(|| "auto".into());
    let mut ipv4 = config_json(&read_ipv4(&settings));
    ipv4["current"] = runtime(conn, &owner, &device.path, false).await;
    let mut ipv6 = json!({"method": method_label(&ipv6_method)});
    ipv6["current"] = runtime(conn, &owner, &device.path, true).await;
    reply["profile"] = json!({"uuid": uuid.to_ascii_lowercase(), "name": name});
    reply["ipv4"] = ipv4;
    reply["ipv6"] = ipv6;
    reply["editable"] = json!(blocked.is_none() && device.state == DEVICE_ACTIVATED);
    reply["reason"] = json!(match (blocked, device.state == DEVICE_ACTIVATED) {
        (Some(reason), _) => reason,
        (None, false) => "not-connected",
        (None, true) => "",
    });
    Ok(reply)
}

// ---- writes ----------------------------------------------------------------------

/// What NetworkManager's refusal means for the person.
pub(crate) fn refusal(error: &zbus::Error) -> &'static str {
    let zbus::Error::MethodError(name, detail, _) = error else { return "rejected" };
    let name = name.as_str();
    let detail = detail.as_deref().unwrap_or("").to_ascii_lowercase();
    let authorization = name.ends_with(".PermissionDenied") || name == "org.freedesktop.DBus.Error.AccessDenied"
        || name.ends_with(".InteractiveAuthorizationRequired") || name.starts_with("org.freedesktop.PolicyKit1.");
    if !authorization { return "rejected"; }
    if name.ends_with(".Cancelled") || detail.contains("cancel") || detail.contains("dismiss") { "cancelled" } else { "denied" }
}

pub(crate) async fn interactive<B, R>(conn: &Connection, owner: &str, path: &str, interface: &str, method: &str, body: &B, limit: Duration)
    -> Result<R, &'static str>
where
    B: serde::Serialize + zbus::zvariant::DynamicType,
    R: for<'d> zbus::zvariant::DynamicDeserialize<'d>,
{
    let proxy = proxy(conn, owner, path, interface).await.map_err(|_| "unavailable")?;
    match timeout(limit, proxy.call_with_flags::<_, B, R>(method, MethodFlags::AllowInteractiveAuth.into(), body)).await {
        Err(_) => Err("auth-timeout"),
        Ok(Err(error)) => Err(refusal(&error)),
        Ok(Ok(Some(reply))) => Ok(reply),
        Ok(Ok(None)) => Err("rejected"),
    }
}

pub(crate) async fn update(conn: &Connection, owner: &str, profile: &OwnedObjectPath, settings: &Settings, flags: u32, limit: Duration)
    -> Result<(), &'static str> {
    let arguments: HashMap<String, OwnedValue> = HashMap::new();
    let _: HashMap<String, OwnedValue> = interactive(conn, owner, profile.as_str(), PROFILE, "Update2",
        &(settings, flags, arguments), limit).await?;
    Ok(())
}

pub(crate) async fn activate(conn: &Connection, owner: &str, profile: &OwnedObjectPath, device: &OwnedObjectPath, limit: Duration)
    -> Result<OwnedObjectPath, &'static str> {
    let any = OwnedObjectPath::try_from("/").map_err(|_| "unavailable")?;
    interactive(conn, owner, NM_PATH, NM, "ActivateConnection", &(profile, device, any), limit).await
}

/// Wait until the device is activated with the expected profile and has an
/// IPv4 address (the requested one, for a manual address).
async fn verify(conn: &Connection, owner: &str, device: &OwnedObjectPath, active: &OwnedObjectPath, profile: &OwnedObjectPath,
                want: Option<Ipv4Addr>, limits: &Limits) -> Result<(), &'static str> {
    let deadline = Instant::now() + limits.verify;
    loop {
        // An activation object that is gone or deactivated has failed.
        let state = get_u32(conn, owner, active.as_str(), ACTIVE, "State").await.map_err(|_| "activation-failed")?;
        if state > ACTIVE_ACTIVATED { return Err("activation-failed"); }
        let device_state = get_u32(conn, owner, device.as_str(), DEVICE, "State").await?;
        if device_state == DEVICE_FAILED { return Err("activation-failed"); }
        if state == ACTIVE_ACTIVATED && device_state == DEVICE_ACTIVATED
            && get_path(conn, owner, active.as_str(), ACTIVE, "Connection").await.ok().as_ref() == Some(profile) {
            let current = runtime(conn, owner, device, false).await;
            let addresses: Vec<&str> = current["addresses"].as_array().map(|rows| rows.iter()
                .filter_map(|row| row["address"].as_str()).collect()).unwrap_or_default();
            let found = match want { Some(address) => addresses.contains(&address.to_string().as_str()), None => !addresses.is_empty() };
            if found { return Ok(()); }
        }
        let now = Instant::now();
        if now >= deadline { return Err("no-address"); }
        tokio::time::sleep(limits.poll.min(deadline - now)).await;
    }
}

/// The person's answer to the confirmation, or the end of the shell's pipe.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Decision { Keep, Revert, Closed }

pub(crate) struct Target {
    pub(crate) device: OwnedObjectPath,
    pub(crate) profile: OwnedObjectPath,
    pub(crate) previous: Settings,
    pub(crate) unsaved: bool,
}

/// The connected wired profile `uuid` on `interface`, with its settings as they are now.
pub(crate) async fn locate(conn: &Connection, owner: &str, interface: &str, uuid: &str) -> Result<Target, &'static str> {
    let device = wired_device(conn, owner).await?.ok_or("no-wired-device")?;
    if device.interface != interface { return Err("profile-changed"); }
    let active = device.active.as_ref().ok_or("not-connected")?;
    if device.state != DEVICE_ACTIVATED { return Err("not-connected"); }
    let profile = get_path(conn, owner, active.as_str(), ACTIVE, "Connection").await?;
    let previous = profile_settings(conn, owner, &profile).await?;
    if connection_text(&previous, "uuid").map(|u| u.to_ascii_lowercase()).as_deref() != Some(uuid) {
        return Err("profile-changed");
    }
    if let Some(reason) = profile_refusal(&previous) { return Err(reason); }
    let unsaved = get(conn, owner, profile.as_str(), PROFILE, "Unsaved").await.ok()
        .and_then(|v| bool::try_from(v).ok()).unwrap_or(false);
    Ok(Target { device: device.path, profile, previous, unsaved })
}

/// Put the previous profile back and bring it up again. A profile that was
/// saved before is rewritten to disk, which also clears the unsaved change.
async fn restore(conn: &Connection, owner: &str, target: &Target, limits: &Limits) -> Result<(), &'static str> {
    let flags = if target.unsaved { UPDATE_IN_MEMORY } else { UPDATE_TO_DISK };
    update(conn, owner, &target.profile, &target.previous, flags, limits.auth).await?;
    let previous = read_ipv4(&target.previous);
    let want = if previous.method == "manual" { previous.addresses.first().map(|(a, _)| *a) } else { None };
    match activate(conn, owner, &target.profile, &target.device, limits.auth).await {
        Ok(active) => verify(conn, owner, &target.device, &active, &target.profile, want, limits).await
            // The settings are back even if the old network does not answer now.
            .or(Ok(())),
        // Restored but not reactivated: still the old settings on the next connect.
        Err(_) => Ok(()),
    }
}

pub(crate) fn line(phase: &str, ok: bool, result: &str, error: &str, value: Option<Value>) -> Value {
    json!({"phase": phase, "ok": ok, "result": result, "error": error, "value": value})
}

pub(crate) fn done(report: &mut dyn FnMut(&Value), ok: bool, result: &str, error: &str, value: Option<Value>) -> Value {
    let last = line("done", ok, result, error, value);
    report(&last);
    last
}

/// The whole change: write, verify, confirm, keep or restore. Every line goes
/// to `report`; the last one (phase "done") is also returned.
pub(crate) async fn apply(conn: &Connection, request: &WiredRequest, limits: &Limits,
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
    let wanted = request.config();
    if read_ipv4(&target.previous) == wanted {
        return done(report, true, "unchanged", "", read(conn).await.ok());
    }
    // A second copy to edit: OwnedValue cannot be cloned infallibly.
    let mut next = match profile_settings(conn, &owner, &target.profile).await {
        Ok(next) => next,
        Err(error) => return done(report, false, "unchanged", error, None),
    };
    if let Err(error) = write_ipv4(next.entry("ipv4".into()).or_default(), &wanted) {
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
    let want = request.address.map(|(address, _)| address);
    let checked = match activate(conn, &owner, &target.profile, &target.device, limits.auth).await {
        Ok(active) => verify(conn, &owner, &target.device, &active, &target.profile, want, limits).await,
        Err("denied" | "cancelled") => Err("activation-denied"),
        Err(_) => Err("activation-failed"),
    };
    if let Err(error) = checked {
        let restored = restore(conn, &owner, &target, limits).await;
        return done(report, false, if restored.is_ok() { "reverted" } else { "revert-failed" }, error, read(conn).await.ok());
    }
    // A line written before the question is not an answer to it, but a
    // closed pipe still means nobody is there to answer.
    let mut closed = false;
    while let Ok(decision) = decisions.try_recv() {
        if decision == Decision::Closed { closed = true; }
    }
    let (decision, reason) = if closed { (Decision::Closed, "closed") } else {
        report(&json!({"phase": "confirm", "ok": true, "result": "", "error": "",
            "seconds": limits.confirm.as_secs(), "value": read(conn).await.ok()}));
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
            Ok(()) => done(report, true, "kept", "", read(conn).await.ok()),
            // Still applied, but only until NetworkManager restarts.
            Err(error) => done(report, false, "kept-unsaved", error, read(conn).await.ok()),
        };
    }
    match restore(conn, &owner, &target, limits).await {
        Ok(()) => done(report, true, "reverted", reason, read(conn).await.ok()),
        Err(error) => done(report, false, "revert-failed", error, read(conn).await.ok()),
    }
}

// ---- process entry ---------------------------------------------------------------

pub(crate) fn runtime_for_helper() -> io::Result<tokio::runtime::Runtime> {
    tokio::runtime::Builder::new_current_thread().enable_all().build()
}

/// Each stdin line is one answer; only `keep` and `revert` mean anything.
pub(crate) fn watch_stdin(sender: mpsc::Sender<Decision>) {
    std::thread::spawn(move || {
        let mut input = io::stdin().lock();
        loop {
            let mut line = Vec::new();
            let decision = match (&mut input).take(64).read_until(b'\n', &mut line) {
                Ok(0) | Err(_) => Decision::Closed,
                Ok(_) => match line.strip_suffix(b"\n").unwrap_or(&line[..]) {
                    b"keep" => Decision::Keep,
                    b"revert" => Decision::Revert,
                    _ => continue,
                },
            };
            if sender.blocking_send(decision).is_err() || decision == Decision::Closed { return; }
        }
    });
}

pub(super) fn run(args: &[&str], emit: fn(&Value) -> io::Result<()>) -> io::Result<u8> {
    match *args {
        ["read"] => {
            let runtime = runtime_for_helper()?;
            let result = runtime.block_on(async {
                let conn = timeout(READ_LIMIT, Connection::system()).await.map_err(|_| "unavailable")?.map_err(|_| "unavailable")?;
                read(&conn).await
            });
            match result {
                Ok(value) => emit(&json!({"ok": true, "value": value})).map(|()| 0),
                Err(error) => emit(&json!({"ok": false, "error": error})).map(|()| 1),
            }
        }
        ["apply", request] => {
            let parsed = if request.len() > REQUEST_LIMIT { Err("invalid-request") } else {
                serde_json::from_str::<Value>(request).map_err(|_| "invalid-request").and_then(|v| WiredRequest::parse(&v))
            };
            let request = match parsed {
                Ok(request) => request,
                Err(error) => return emit(&line("done", false, "unchanged", error, None)).map(|()| 1),
            };
            let runtime = runtime_for_helper()?;
            let (sender, mut decisions) = mpsc::channel(8);
            watch_stdin(sender);
            let mut report = |value: &Value| { let _ = emit(value); };
            let last = runtime.block_on(async {
                match timeout(READ_LIMIT, Connection::system()).await {
                    Ok(Ok(conn)) => apply(&conn, &request, &LIMITS, &mut decisions, &mut report).await,
                    _ => done(&mut report, false, "unchanged", "unavailable", None),
                }
            });
            Ok(if last["ok"] == true { 0 } else { 1 })
        }
        _ => Ok(2),
    }
}

#[cfg(test)]
#[path = "wired_settings_tests.rs"]
mod tests;
