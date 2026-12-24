// SPDX-License-Identifier: MIT
//! `--helper wired-status` and `--helper wired-ipv4`: wired NetworkManager profiles.
//!
//! The status only reads. A change needs `--confirm`, goes through nmcli and so
//! through NetworkManager's own polkit check, and touches only the five ipv4
//! properties of `Ipv4Settings`. The saved values are read first; after the profile is
//! brought up again, every check that passed before the change must pass
//! within the time limit, or the saved values are written back.
use super::shell_helpers::{connectivity, hidden, name_resolution, refusal, runtime_lock, tool, which, Refusal, Reply};
use super::wifi_nearby::fields;
use crate::auto_lock::boottime;
use serde_json::{json, Value};
use std::{env, fs, net::Ipv4Addr, thread, time::Duration};

const OUTPUT: usize = 262_144;
const READ_LIMIT: Duration = Duration::from_secs(6);
/// Long enough to answer a password prompt from the polkit agent.
const WRITE_LIMIT: Duration = Duration::from_secs(90);
const UP_WAIT: &str = "25";
const UP_LIMIT: Duration = Duration::from_secs(30);
/// How long the new settings get to pass the checks again.
const SETTLE: Duration = Duration::from_secs(30);
const PAUSE: Duration = Duration::from_secs(2);
const MAX_DEVICES: usize = 16;
const MAX_PROFILES: usize = 32;
const MAX_ADDRESSES: usize = 16;
const MAX_DNS: usize = 3;
const METHODS: [&str; 5] = ["auto", "manual", "disabled", "link-local", "shared"];
const PROFILE_FIELDS: &str = "connection.uuid,connection.type,ipv4.method,ipv4.addresses,ipv4.gateway,ipv4.dns,ipv4.ignore-auto-dns";
const LIST: [&str; 7] = ["-t", "-e", "yes", "-f", "NAME,UUID,TYPE,DEVICE,STATE", "connection", "show"];
const LOCK: &str = "marshmallow-wired-ipv4.lock";

const UNAVAILABLE: Refusal = refusal("wired-unavailable", "유선 네트워크 정보를 확인하지 못했습니다. NetworkManager 상태를 확인하세요.");
const CONFIRM: Refusal = refusal("wired-confirm-required", "확인 없이 유선 주소 설정을 바꾸지 않습니다.");
const INVALID: Refusal = refusal("wired-invalid", "프로필, 주소·게이트웨이·DNS 형식을 확인하세요.");
const BUSY: Refusal = refusal("wired-busy", "다른 유선 설정 변경이 진행 중입니다. 잠시 뒤 다시 시도하세요.");
const NO_PROFILE: Refusal = refusal("wired-profile-unavailable", "유선 프로필을 찾지 못했거나 되돌릴 수 없는 설정이 있습니다. 새로 고침하세요.");
const INACTIVE: Refusal = refusal("wired-profile-inactive", "연결된 유선 프로필만 바꿀 수 있습니다. 연결한 뒤 다시 시도하세요.");
const WRITE: Refusal = refusal("wired-write", "유선 설정을 바꾸지 못했습니다. 시스템 권한을 확인하세요.");
const ROLLED_BACK: Refusal = refusal("wired-rolled-back", "새 설정으로 연결을 확인하지 못해 이전 설정으로 되돌렸습니다.");
const NOT_ROLLED_BACK: Refusal = refusal("wired-rollback-failed", "이전 설정으로 되돌리지 못했습니다. 네트워크 설정을 직접 확인하세요.");

// ---- parsing -------------------------------------------------------------------

/// nmcli shows an empty value as "" in terse mode and "--" otherwise.
fn unset(value: &str) -> bool { matches!(value, "" | "--") }

/// One `KEY:value` line of terse multiline output; `KEY[n]` loses its index.
fn property(line: &str) -> Option<(String, String)> {
    let [key, value] = <[String; 2]>::try_from(fields(line)?).ok()?;
    let key = match key.split_once('[') {
        None => key,
        Some((name, index)) if index.len() > 1 && index.ends_with(']') && index[..index.len() - 1].bytes().all(|b| b.is_ascii_digit()) => name.to_owned(),
        Some(_) => return None,
    };
    Some((key, value))
}

fn valid_uuid(text: &str) -> bool {
    text.len() == 36 && text.bytes().enumerate().all(|(at, b)| if matches!(at, 8 | 13 | 18 | 23) { b == b'-' } else { b.is_ascii_hexdigit() })
}

/// A kernel interface name, usable in a /sys path.
fn valid_interface(name: &str) -> bool {
    (1..=15).contains(&name.len()) && !matches!(name, "." | "..") && name.bytes().all(|b| b.is_ascii_graphic() && !b"/:\\".contains(&b))
}

fn valid_name(name: &str) -> bool { !name.is_empty() && name.chars().count() <= 256 && !name.chars().any(hidden) }

fn ethernet(kind: &str) -> bool { matches!(kind, "802-3-ethernet" | "ethernet") }

fn ipv4(text: &str) -> Option<Ipv4Addr> { text.parse().ok() }

fn cidr(text: &str) -> Option<(Ipv4Addr, u8)> {
    let (address, prefix) = text.split_once('/')?;
    if !(1..=2).contains(&prefix.len()) || !prefix.bytes().all(|b| b.is_ascii_digit()) { return None; }
    let prefix = prefix.parse().ok().filter(|prefix| (1..=32).contains(prefix))?;
    Some((ipv4(address)?, prefix))
}

/// An address a single host can use.
fn host(address: Ipv4Addr) -> bool {
    let first = address.octets()[0];
    !(address.is_loopback() || address.is_multicast() || first == 0 || first >= 240)
}

fn mask(prefix: u8) -> u32 { u32::MAX.checked_shl(32 - u32::from(prefix)).unwrap_or(0) }

/// A host address with its prefix and a gateway on the same link.
fn static_address(address: &str, gateway: &str) -> Option<(Ipv4Addr, u8, Ipv4Addr)> {
    let (address, prefix) = cidr(address)?;
    let gateway = ipv4(gateway)?;
    if !(8..=31).contains(&prefix) || !host(address) || !host(gateway) || address == gateway { return None; }
    let (net, a, g) = (mask(prefix), u32::from(address), u32::from(gateway));
    if a & net != g & net { return None; }
    // Below /31 the first and last addresses name the network and its broadcast.
    if prefix < 31 && [a, g].into_iter().any(|value| value & !net == 0 || value & !net == !net) { return None; }
    Some((address, prefix, gateway))
}

/// One to three distinct servers, comma-separated without spaces.
fn dns_list(text: &str) -> Option<Vec<Ipv4Addr>> {
    let mut servers = Vec::new();
    for part in text.split(',') {
        let server = ipv4(part)?;
        if server.is_unspecified() || server.is_multicast() || server.is_broadcast() || servers.contains(&server) { return None; }
        servers.push(server);
    }
    (servers.len() <= MAX_DNS).then_some(servers)
}

fn join<T: ToString>(items: impl IntoIterator<Item = T>) -> String {
    items.into_iter().map(|item| item.to_string()).collect::<Vec<_>>().join(",")
}

fn addresses_value(addresses: &[(Ipv4Addr, u8)]) -> Vec<Value> {
    addresses.iter().map(|(address, prefix)| json!({"address": address.to_string(), "prefix": prefix})).collect()
}

/// Scheme, host and port of a proxy address; never its user name, password or path.
fn endpoint(value: &str) -> Option<String> {
    let value = value.trim();
    let (scheme, rest) = match value.split_once("://") {
        Some((scheme, rest)) => (Some(scheme.to_ascii_lowercase()), rest),
        None => (None, value),
    };
    if scheme.as_deref().is_some_and(|scheme| scheme.is_empty() || scheme.len() > 16
        || !scheme.bytes().all(|b| b.is_ascii_alphanumeric() || b"+-.".contains(&b))) { return None; }
    // Drop everything up to the last '@', even a '/' inside a password.
    let rest = rest.rsplit('@').next().unwrap_or("");
    let host = rest.split(['/', '?', '#']).next().unwrap_or("");
    if host.is_empty() || host.len() > 255 || !host.bytes().all(|b| b.is_ascii_alphanumeric() || b".-_:[]".contains(&b)) { return None; }
    Some(match scheme { Some(scheme) => format!("{scheme}://{host}"), None => host.to_owned() })
}

#[derive(Debug, PartialEq)]
struct Device { name: String, state: &'static str, profile: Option<String> }

fn device_state(text: &str) -> &'static str {
    match text.split(' ').next().unwrap_or("") {
        "connected" => "connected", "connecting" => "connecting", "deactivating" => "deactivating",
        "disconnected" => "disconnected", "unavailable" => "unavailable", "unmanaged" => "unmanaged", "failed" => "failed",
        _ => "unknown",
    }
}

/// `device status` rows `DEVICE:TYPE:STATE:CON-UUID` of Ethernet devices.
fn parse_devices(text: &str) -> Vec<Device> {
    text.lines().filter_map(|line| {
        let [name, kind, state, profile] = <[String; 4]>::try_from(fields(line)?).ok()?;
        if kind != "ethernet" || !valid_interface(&name) { return None; }
        let profile = if unset(&profile) { None } else { Some(profile.to_ascii_lowercase()).filter(|uuid| valid_uuid(uuid)) };
        Some(Device { name, state: device_state(&state), profile })
    }).take(MAX_DEVICES).collect()
}

#[derive(Debug, PartialEq)]
struct Listed { name: String, uuid: String, device: Option<String>, state: &'static str }

/// `connection show` rows `NAME:UUID:TYPE:DEVICE:STATE` of Ethernet profiles.
fn parse_profiles(text: &str) -> Vec<Listed> {
    text.lines().filter_map(|line| {
        let [name, uuid, kind, device, state] = <[String; 5]>::try_from(fields(line)?).ok()?;
        let uuid = uuid.to_ascii_lowercase();
        if !ethernet(&kind) || !valid_uuid(&uuid) || !valid_name(&name) { return None; }
        let device = if unset(&device) { None } else { Some(device).filter(|name| valid_interface(name)) };
        let state = match state.as_str() {
            "activated" => "activated", "activating" => "activating", "deactivating" => "deactivating",
            "deactivated" => "inactive", state if unset(state) => "inactive", _ => "unknown",
        };
        Some(Listed { name, uuid, device, state })
    }).take(MAX_PROFILES).collect()
}

/// The saved ipv4 values a change writes, and writes back.
#[derive(Clone, Debug, PartialEq)]
struct Ipv4Settings { method: String, addresses: Vec<(Ipv4Addr, u8)>, gateway: Option<Ipv4Addr>, dns: Vec<Ipv4Addr>, ignore_auto_dns: bool }

impl Ipv4Settings {
    fn properties(&self) -> [(&'static str, String); 5] {
        [
            ("ipv4.method", self.method.clone()),
            ("ipv4.addresses", join(self.addresses.iter().map(|(address, prefix)| format!("{address}/{prefix}")))),
            ("ipv4.gateway", self.gateway.map(|gateway| gateway.to_string()).unwrap_or_default()),
            ("ipv4.dns", join(&self.dns)),
            ("ipv4.ignore-auto-dns", if self.ignore_auto_dns { "yes" } else { "no" }.to_owned()),
        ]
    }
    fn value(&self) -> Value {
        json!({"method": self.method, "addresses": addresses_value(&self.addresses), "gateway": self.gateway.map(|gateway| gateway.to_string()),
               "dns": self.dns.iter().map(ToString::to_string).collect::<Vec<_>>(), "ignoreAutoDns": self.ignore_auto_dns})
    }
}

#[derive(Debug, PartialEq)]
struct Proxy { method: String, pac: Option<String> }

#[derive(Debug, PartialEq)]
struct Profile { uuid: String, kind: String, ipv4: Ipv4Settings, proxy: Option<Proxy> }

/// `connection show uuid U` with PROFILE_FIELDS and maybe proxy.method and proxy.pac-url.
/// Anything this helper could not write back exactly makes the whole profile unreadable.
fn parse_profile(text: &str) -> Option<Profile> {
    let mut seen: Vec<(String, String)> = Vec::new();
    for line in text.lines().filter(|line| !line.is_empty()) {
        let (key, value) = property(line)?;
        if seen.iter().any(|(known, _)| *known == key) { return None; }
        seen.push((key, value));
    }
    let get = |key: &str| seen.iter().find(|(known, _)| known == key).map(|(_, value)| value.as_str());
    let list = |key: &str| get(key).map(|value| if unset(value) { Vec::new() } else { value.split(',').map(str::trim).collect::<Vec<_>>() });
    let uuid = get("connection.uuid")?.to_ascii_lowercase();
    let method = get("ipv4.method").filter(|method| METHODS.contains(method))?.to_owned();
    let addresses = list("ipv4.addresses")?.into_iter().map(cidr).collect::<Option<Vec<_>>>().filter(|rows| rows.len() <= MAX_ADDRESSES)?;
    let gateway = match get("ipv4.gateway")? { value if unset(value) => None, value => Some(ipv4(value)?) };
    let dns = list("ipv4.dns")?.into_iter().map(ipv4).collect::<Option<Vec<_>>>().filter(|rows| rows.len() <= MAX_ADDRESSES)?;
    let ignore_auto_dns = match get("ipv4.ignore-auto-dns")? { "yes" => true, "no" => false, _ => return None };
    let proxy = match (get("proxy.method"), get("proxy.pac-url")) {
        (None, None) => None,
        (Some(method @ ("none" | "auto")), pac) => Some(Proxy { method: method.to_owned(), pac: pac.filter(|pac| !unset(pac)).and_then(endpoint) }),
        _ => return None,
    };
    if !valid_uuid(&uuid) { return None; }
    Some(Profile { uuid, kind: get("connection.type")?.to_owned(), ipv4: Ipv4Settings { method, addresses, gateway, dns, ignore_auto_dns }, proxy })
}

/// What NetworkManager applied to a device now.
#[derive(Debug, Default, PartialEq)]
struct Runtime { addresses: Vec<(Ipv4Addr, u8)>, gateway: Option<Ipv4Addr>, dns: Vec<Ipv4Addr> }

impl Runtime {
    fn value(&self) -> Value {
        json!({"addresses": addresses_value(&self.addresses), "gateway": self.gateway.map(|gateway| gateway.to_string()),
               "dns": self.dns.iter().map(ToString::to_string).collect::<Vec<_>>()})
    }
}

/// `device show D` with IP4.ADDRESS, IP4.GATEWAY and IP4.DNS.
fn parse_runtime(text: &str) -> Option<Runtime> {
    let mut runtime = Runtime::default();
    for line in text.lines().filter(|line| !line.is_empty()) {
        let (key, value) = property(line)?;
        if unset(&value) { continue; }
        match key.as_str() {
            "IP4.ADDRESS" => runtime.addresses.push(cidr(&value)?),
            "IP4.GATEWAY" if runtime.gateway.is_none() => runtime.gateway = Some(ipv4(&value)?),
            "IP4.GATEWAY" => return None,
            "IP4.DNS" => runtime.dns.push(ipv4(&value)?),
            _ => (),
        }
        if runtime.addresses.len() > MAX_ADDRESSES || runtime.dns.len() > MAX_ADDRESSES { return None; }
    }
    Some(runtime)
}

// ---- requests ------------------------------------------------------------------

#[derive(Debug, PartialEq)]
enum Method { Auto, Manual { address: Ipv4Addr, prefix: u8, gateway: Ipv4Addr } }

#[derive(Debug, PartialEq)]
enum Dns { Keep, Automatic, Servers(Vec<Ipv4Addr>) }

#[derive(Debug, PartialEq)]
struct Request { uuid: String, method: Method, dns: Dns }

/// `UUID (auto | manual --address A/P --gateway G) [--dns D1,D2 | --dns auto] --confirm`
fn parse_request(args: &[&str]) -> Option<Request> {
    let [uuid, method, rest @ ..] = args else { return None };
    if !valid_uuid(uuid) { return None; }
    let (mut address, mut gateway, mut dns, mut confirmed) = (None, None, None, false);
    let mut words = rest.iter();
    while let Some(word) = words.next() {
        let slot = match *word {
            "--confirm" if !confirmed => { confirmed = true; continue; }
            "--address" => &mut address,
            "--gateway" => &mut gateway,
            "--dns" => &mut dns,
            _ => return None,
        };
        if slot.replace(*words.next()?).is_some() { return None; }
    }
    if !confirmed { return None; }
    let method = match (*method, address, gateway) {
        ("auto", None, None) => Method::Auto,
        ("manual", Some(address), Some(gateway)) => {
            let (address, prefix, gateway) = static_address(address, gateway)?;
            Method::Manual { address, prefix, gateway }
        }
        _ => return None,
    };
    let dns = match dns {
        None => Dns::Keep,
        // A fixed address gets no DNS from the network.
        Some("auto") if method == Method::Auto => Dns::Automatic,
        Some("auto") => return None,
        Some(list) => Dns::Servers(dns_list(list)?),
    };
    Some(Request { uuid: uuid.to_ascii_lowercase(), method, dns })
}

/// The saved values after the request; other ipv4 values and settings stay.
fn apply(saved: &Ipv4Settings, request: &Request) -> Ipv4Settings {
    let mut next = saved.clone();
    match request.method {
        // DHCP keeps static addresses as extras: drop them.
        Method::Auto => { next.method = "auto".into(); next.addresses.clear(); next.gateway = None; }
        Method::Manual { address, prefix, gateway } => {
            next.method = "manual".into();
            next.addresses = vec![(address, prefix)];
            next.gateway = Some(gateway);
        }
    }
    match &request.dns {
        Dns::Keep => (),
        Dns::Automatic => { next.dns.clear(); next.ignore_auto_dns = false; }
        Dns::Servers(servers) => { next.dns = servers.clone(); next.ignore_auto_dns = true; }
    }
    next
}

/// One observation of the profile's connection.
#[derive(Debug, PartialEq)]
struct Probe { active: bool, device: Option<String>, runtime: Runtime, gateway_reply: Option<bool>, connectivity: &'static str, resolution: &'static str }

impl Probe {
    fn value(&self) -> Value {
        json!({"active": self.active, "device": self.device, "ipv4": self.runtime.value(), "gatewayReply": self.gateway_reply,
               "connectivity": self.connectivity, "resolution": self.resolution})
    }
}

pub(super) fn rank(state: &str) -> Option<u8> {
    match state { "none" => Some(0), "limited" => Some(1), "portal" => Some(2), "full" => Some(3), _ => None }
}

/// What the new settings broke. The profile must be up with the requested
/// values, and each check that passed before the change must pass again.
fn regressions(before: &Probe, after: &Probe, request: &Request) -> Vec<&'static str> {
    let mut failed = Vec::new();
    if !after.active { failed.push("activation"); }
    let addressed = match request.method {
        Method::Auto => !after.runtime.addresses.is_empty(),
        Method::Manual { address, prefix, gateway } =>
            after.runtime.addresses.contains(&(address, prefix)) && after.runtime.gateway == Some(gateway),
    };
    if !addressed { failed.push("address"); }
    if let Dns::Servers(servers) = &request.dns {
        if !servers.iter().all(|server| after.runtime.dns.contains(server)) { failed.push("dns"); }
    }
    if before.gateway_reply == Some(true) && after.gateway_reply != Some(true) { failed.push("gateway"); }
    if let Some(was) = rank(before.connectivity) {
        if !rank(after.connectivity).is_some_and(|now| now >= was) { failed.push("connectivity"); }
    }
    if before.resolution == "resolved" && after.resolution != "resolved" { failed.push("resolution"); }
    failed
}

// ---- NetworkManager ------------------------------------------------------------

fn read(args: &[&str]) -> Option<String> {
    match tool("nmcli", args, READ_LIMIT, OUTPUT)? {
        (0, raw) => String::from_utf8(raw).ok(),
        _ => None,
    }
}

fn profile(uuid: &str) -> Option<Profile> {
    let with_proxy = format!("{PROFILE_FIELDS},proxy.method,proxy.pac-url");
    // Without the proxy fields when this NetworkManager does not know them.
    let text = [with_proxy.as_str(), PROFILE_FIELDS].into_iter()
        .find_map(|fields| read(&["-t", "-e", "yes", "-f", fields, "connection", "show", "uuid", uuid]))?;
    parse_profile(&text).filter(|profile| profile.uuid == uuid && ethernet(&profile.kind))
}

fn runtime(device: &str) -> Option<Runtime> {
    parse_runtime(&read(&["-t", "-e", "yes", "-f", "IP4.ADDRESS,IP4.GATEWAY,IP4.DNS", "device", "show", device])?)
}

fn carrier(device: &str) -> &'static str {
    match fs::read_to_string(format!("/sys/class/net/{device}/carrier")).as_deref().map(str::trim) {
        Ok("1") => "up",
        Ok("0") => "down",
        _ => "unknown",
    }
}

/// The variables this helper inherited from the session, not a system-wide setting.
fn environment_proxy() -> Value {
    let variable = |names: [&str; 2]| names.into_iter().find_map(|name| env::var(name).ok().filter(|value| !value.trim().is_empty()));
    let entry = |names| variable(names).map(|value| json!({"endpoint": endpoint(&value)}));
    json!({"http": entry(["http_proxy", "HTTP_PROXY"]), "https": entry(["https_proxy", "HTTPS_PROXY"]),
           "all": entry(["all_proxy", "ALL_PROXY"]), "noProxy": variable(["no_proxy", "NO_PROXY"]).is_some()})
}

pub(super) fn status() -> Reply<Value> {
    if which("nmcli").is_none() { return Err(UNAVAILABLE); }
    let devices = read(&["-t", "-e", "yes", "-f", "DEVICE,TYPE,STATE,CON-UUID", "device", "status"]).ok_or(UNAVAILABLE)?;
    let profiles = read(&LIST).ok_or(UNAVAILABLE)?;
    let devices: Vec<Value> = parse_devices(&devices).into_iter().map(|device| {
        let applied = if device.state == "connected" { runtime(&device.name) } else { None };
        let link = carrier(&device.name);
        json!({"name": device.name, "state": device.state, "carrier": link, "profile": device.profile,
               "ipv4": applied.map(|runtime| runtime.value())})
    }).collect();
    let profiles: Vec<Value> = parse_profiles(&profiles).into_iter().map(|listed| {
        let saved = profile(&listed.uuid);
        let proxy = saved.as_ref().and_then(|saved| saved.proxy.as_ref()).map(|proxy| json!({"method": proxy.method, "pacEndpoint": proxy.pac}));
        json!({"name": listed.name, "uuid": listed.uuid, "device": listed.device, "state": listed.state,
               "ipv4": saved.map(|saved| saved.ipv4.value()), "proxy": proxy})
    }).collect();
    Ok(json!({"devices": devices, "profiles": profiles, "proxy": {"environment": environment_proxy()}}))
}

fn ping(device: &str, gateway: Ipv4Addr) -> Option<bool> {
    let target = gateway.to_string();
    match tool("ping", &["-n", "-q", "-c", "1", "-W", "2", "-I", device, target.as_str()], Duration::from_secs(4), 65_536)? {
        (0, _) => Some(true),
        (1, _) => Some(false),
        _ => None,
    }
}

fn probe(uuid: &str) -> Probe {
    let row = read(&LIST).and_then(|text| parse_profiles(&text).into_iter().find(|row| row.uuid == uuid));
    let active = row.as_ref().is_some_and(|row| row.state == "activated");
    let device = row.and_then(|row| row.device);
    let applied = device.as_deref().and_then(runtime).unwrap_or_default();
    let target = device.as_deref().zip(applied.gateway);
    let (gateway_reply, connectivity, resolution) = thread::scope(|scope| {
        let reply = scope.spawn(|| target.and_then(|(device, gateway)| ping(device, gateway)));
        let resolution = scope.spawn(name_resolution);
        let connectivity = connectivity();
        (reply.join().unwrap_or(None), connectivity, resolution.join().unwrap_or("unknown"))
    });
    Probe { active, device, runtime: applied, gateway_reply, connectivity, resolution }
}

/// Probe until nothing regressed or the time runs out.
fn settle(before: &Probe, request: &Request) -> (Probe, Vec<&'static str>) {
    let deadline = boottime() + SETTLE;
    loop {
        let after = probe(&request.uuid);
        let failed = regressions(before, &after, request);
        if failed.is_empty() || boottime() + PAUSE >= deadline { return (after, failed); }
        thread::sleep(PAUSE);
    }
}

/// The exit status is not trusted: the caller reads the profile again.
fn modify(uuid: &str, settings: &Ipv4Settings) {
    let properties = settings.properties();
    let mut args = vec!["connection", "modify", "uuid", uuid];
    for (key, value) in &properties { args.extend([*key, value.as_str()]); }
    let _ = tool("nmcli", &args, WRITE_LIMIT, OUTPUT);
}

fn activate(uuid: &str) -> bool {
    matches!(tool("nmcli", &["-w", UP_WAIT, "connection", "up", "uuid", uuid], UP_LIMIT, OUTPUT), Some((0, _)))
}

fn roll_back(uuid: &str, saved: &Ipv4Settings, failed: Vec<&'static str>) -> Refusal {
    modify(uuid, saved);
    let restored = profile(uuid).is_some_and(|now| now.ipv4 == *saved);
    let reactivated = restored && activate(uuid);
    let value = json!({"changed": !restored, "rolledBack": restored, "reactivated": reactivated, "failed": failed,
                       "saved": saved.value(), "check": probe(uuid).value()});
    Refusal { value: Some(value), ..(if restored { ROLLED_BACK } else { NOT_ROLLED_BACK }) }
}

pub(super) fn set_ipv4(args: &[&str]) -> Reply<Value> {
    if !args.contains(&"--confirm") { return Err(CONFIRM); }
    let request = parse_request(args).ok_or(INVALID)?;
    if which("nmcli").is_none() { return Err(UNAVAILABLE); }
    let _lock = runtime_lock(LOCK).ok_or(BUSY)?;
    let before = profile(&request.uuid).ok_or(NO_PROFILE)?;
    let baseline = probe(&request.uuid);
    if !baseline.active || baseline.device.is_none() {
        return Err(Refusal { value: Some(json!({"check": baseline.value()})), ..INACTIVE });
    }
    let wanted = apply(&before.ipv4, &request);
    if wanted == before.ipv4 {
        return Ok(json!({"changed": false, "rolledBack": false, "saved": before.ipv4.value(), "check": baseline.value()}));
    }
    modify(&request.uuid, &wanted);
    match profile(&request.uuid) {
        Some(now) if now.ipv4 == wanted => (),
        Some(now) if now.ipv4 == before.ipv4 => {
            return Err(Refusal { value: Some(json!({"changed": false, "rolledBack": false})), ..WRITE });
        }
        _ => return Err(roll_back(&request.uuid, &before.ipv4, vec!["write"])),
    }
    let (after, failed) = if activate(&request.uuid) { settle(&baseline, &request) } else { (probe(&request.uuid), vec!["activation"]) };
    if !failed.is_empty() { return Err(roll_back(&request.uuid, &before.ipv4, failed)); }
    Ok(json!({"changed": true, "rolledBack": false, "previous": before.ipv4.value(), "saved": wanted.value(),
              "before": baseline.value(), "check": after.value()}))
}

#[cfg(test)]
#[path = "wired_tests.rs"]
mod tests;
