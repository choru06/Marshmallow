// SPDX-License-Identifier: MIT
// Wired IPv4/DNS: request validation, settings round trips and an in-memory
// NetworkManager on a private dbus-daemon. Nothing here talks to the system
// bus or changes a real network.
use super::*;
use super::super::tests::PrivateBus;
use std::sync::{Arc, Mutex};

const WIRED_DEV: &str = "/org/freedesktop/NetworkManager/Devices/2";
const WIFI_DEV: &str = "/org/freedesktop/NetworkManager/Devices/3";
const PROFILE_PATH: &str = "/org/freedesktop/NetworkManager/Settings/4";
const ACTIVE_PATH: &str = "/org/freedesktop/NetworkManager/ActiveConnection/5";
const IP4_PATH: &str = "/org/freedesktop/NetworkManager/IP4Config/6";
const IP6_PATH: &str = "/org/freedesktop/NetworkManager/IP6Config/7";
const UUID: &str = "0f6b6a52-6f0e-4bb4-9f3a-5f2f7b0e2a11";
// Activation of a profile with this manual address fails in the fake.
const BROKEN: Ipv4Addr = Ipv4Addr::new(192, 0, 2, 99);
const FAST: Limits = Limits {
    auth: Duration::from_secs(5),
    verify: Duration::from_secs(3),
    confirm: Duration::from_millis(400),
    poll: Duration::from_millis(20),
};

fn ip(text: &str) -> Ipv4Addr { text.parse().unwrap() }
fn request(mode: &str, address: &str, prefix: Value, gateway: &str, dns: &[&str]) -> Value {
    json!({"interface": "enp3s0", "uuid": UUID, "mode": mode, "address": address, "prefix": prefix,
           "gateway": gateway, "dns": dns})
}
fn parse(value: Value) -> Result<WiredRequest, &'static str> { WiredRequest::parse(&value) }

#[test]
fn requests_are_exact_and_validated_like_the_shell() {
    let manual = parse(request("manual", "192.168.0.20", json!(24), "192.168.0.1", &["1.1.1.1", "9.9.9.9"])).unwrap();
    assert_eq!(manual.mode, Mode::Manual);
    assert_eq!(manual.address, Some((ip("192.168.0.20"), 24)));
    assert_eq!(manual.gateway, Some(ip("192.168.0.1")));
    assert_eq!(manual.config(), Ipv4Config { method: "manual".into(), addresses: vec![(ip("192.168.0.20"), 24)],
        gateway: Some(ip("192.168.0.1")), dns: vec![ip("1.1.1.1"), ip("9.9.9.9")], ignore_auto_dns: false });
    // A manual address may leave out the gateway and DNS.
    assert!(parse(request("manual", "10.0.0.2", json!(8), "", &[])).is_ok());
    let dhcp = parse(request("auto", "", Value::Null, "", &[])).unwrap();
    assert_eq!(dhcp.config(), Ipv4Config { method: "auto".into(), ..Ipv4Config::default() });
    let dns = parse(request("auto-dns", "", Value::Null, "", &["1.1.1.1"])).unwrap();
    assert_eq!(dns.config(), Ipv4Config { method: "auto".into(), dns: vec![ip("1.1.1.1")], ignore_auto_dns: true, ..Ipv4Config::default() });
    assert_eq!(parse(request("auto-dns", "", Value::Null, "", &[])).unwrap_err(), "dns-required");

    for (value, code) in [
        (request("manual", "192.168.0.0", json!(24), "", &[]), "invalid-address"),
        (request("manual", "192.168.0.255", json!(24), "", &[]), "invalid-address"),
        (request("manual", "127.0.0.2", json!(8), "", &[]), "invalid-address"),
        (request("manual", "224.0.0.1", json!(24), "", &[]), "invalid-address"),
        (request("manual", "169.254.1.1", json!(16), "", &[]), "invalid-address"),
        (request("manual", "192.168.000.20", json!(24), "", &[]), "invalid-address"),
        (request("manual", "192.168.0.20 ", json!(24), "", &[]), "invalid-address"),
        (request("manual", "192.168.0", json!(24), "", &[]), "invalid-address"),
        (request("manual", "192.168.0.20", json!(0), "", &[]), "invalid-prefix"),
        (request("manual", "192.168.0.20", json!(33), "", &[]), "invalid-prefix"),
        (request("manual", "192.168.0.20", json!("24"), "", &[]), "invalid-prefix"),
        (request("manual", "192.168.0.20", json!(24), "192.168.1.1", &[]), "gateway-outside-subnet"),
        (request("manual", "192.168.0.20", json!(24), "192.168.0.20", &[]), "invalid-gateway"),
        (request("manual", "192.168.0.20", json!(24), "gateway", &[]), "invalid-gateway"),
        (request("manual", "192.168.0.20", json!(24), "", &["0.0.0.0"]), "invalid-dns"),
        (request("manual", "192.168.0.20", json!(24), "", &["1.1.1.1", "1.1.1.1"]), "duplicate-dns"),
        (request("manual", "192.168.0.20", json!(24), "", &["1.1.1.1", "1.0.0.1", "9.9.9.9", "8.8.8.8"]), "too-many-dns"),
        (request("auto", "10.0.0.1", Value::Null, "", &[]), "invalid-request"),
        (request("auto", "", json!(24), "", &[]), "invalid-request"),
        (request("auto", "", Value::Null, "", &["1.1.1.1"]), "invalid-request"),
        (request("dhcp", "", Value::Null, "", &[]), "invalid-request"),
    ] {
        assert_eq!(parse(value.clone()).unwrap_err(), code, "{value}");
    }
    // /31 point-to-point links use both addresses; /32 may route via any gateway.
    assert!(parse(request("manual", "10.0.0.0", json!(31), "10.0.0.1", &[])).is_ok());
    assert!(parse(request("manual", "203.0.113.7", json!(32), "203.0.113.1", &[])).is_ok());
    // Local resolvers are allowed for DNS, not as the machine's own address.
    assert!(parse(request("auto-dns", "", Value::Null, "", &["127.0.0.53"])).is_ok());

    let mut extra = request("auto", "", Value::Null, "", &[]);
    extra["device"] = json!(WIRED_DEV);
    assert_eq!(parse(extra).unwrap_err(), "invalid-request");
    for (key, bad) in [("interface", json!("")), ("interface", json!("en/p3s0")), ("interface", json!("a-name-longer-than-15")),
                       ("uuid", json!("not-a-uuid")), ("dns", json!("1.1.1.1"))] {
        let mut value = request("auto", "", Value::Null, "", &[]);
        value[key] = bad;
        assert!(parse(value).is_err(), "{key}");
    }
    assert_eq!(parse(request("auto", "", Value::Null, "", &[])).unwrap().uuid, UUID);
}

#[test]
fn subnet_and_address_rules() {
    assert!(same_subnet(ip("10.1.2.3"), ip("10.1.200.1"), 16));
    assert!(!same_subnet(ip("10.1.2.3"), ip("10.2.0.1"), 16));
    assert!(same_subnet(ip("10.1.2.3"), ip("99.9.9.9"), 0));
    assert_eq!(check_manual(ip("192.168.0.20"), 24, None), Ok(()));
    assert_eq!(check_manual(ip("192.168.0.20"), 24, Some(ip("0.0.0.0"))), Err("invalid-gateway"));
    assert_eq!(check_dns(&[ip("255.255.255.255")], false), Err("invalid-dns"));
    assert_eq!(check_dns(&[ip("240.0.0.1")], false), Err("invalid-dns"));
    for text in ["01.2.3.4", "1.2.3", "1.2.3.4.5", "+1.2.3.4", "1.2.3.256", "١.2.3.4", ""] {
        assert_eq!(ipv4(text), None, "{text:?}");
    }
    assert_eq!(device_state(20), "unavailable");
    assert_eq!(device_state(70), "connecting");
    assert_eq!(device_state(100), "activated");
    assert_eq!(method_label("link-local"), "link-local");
    assert_eq!(method_label("unknown-future"), "other");
}

fn owned_text(value: &str) -> OwnedValue { OwnedValue::try_from(Variant::from(value)).unwrap() }

fn profile(config: &Ipv4Config, enterprise: bool) -> Settings {
    let connection = Properties::from([
        ("id".to_owned(), owned_text("유선 연결 1")),
        ("uuid".to_owned(), owned_text(UUID)),
        ("type".to_owned(), owned_text(ETHERNET)),
    ]);
    let mut ipv4 = Properties::from([("dhcp-hostname".to_owned(), owned_text("desk"))]);
    write_ipv4(&mut ipv4, config).unwrap();
    let mut settings = Settings::from([
        ("connection".to_owned(), connection),
        (ETHERNET.to_owned(), Properties::new()),
        ("ipv4".to_owned(), ipv4),
        ("ipv6".to_owned(), Properties::from([("method".to_owned(), owned_text("auto"))])),
    ]);
    if enterprise {
        settings.insert("802-1x".into(), Properties::from([("identity".to_owned(), owned_text("person"))]));
    }
    settings
}

fn dhcp() -> Ipv4Config { Ipv4Config { method: "auto".into(), ..Ipv4Config::default() } }

#[test]
fn ipv4_group_round_trips_and_keeps_unrelated_keys() {
    let config = Ipv4Config { method: "manual".into(), addresses: vec![(ip("192.0.2.50"), 24)], gateway: Some(ip("192.0.2.1")),
        dns: vec![ip("1.1.1.1"), ip("9.9.9.9")], ignore_auto_dns: false };
    let mut settings = profile(&config, false);
    assert_eq!(read_ipv4(&settings), config);
    let group = settings.get_mut("ipv4").unwrap();
    // Raw NetworkManager encoding: network byte order inside the integer.
    let raw = Vec::<u32>::try_from(group.get("dns").unwrap().try_clone().unwrap()).unwrap();
    assert_eq!(raw, vec![u32::from_ne_bytes([1, 1, 1, 1]), u32::from_ne_bytes([9, 9, 9, 9])]);
    // Stale legacy keys are replaced, not merged; other keys survive.
    group.insert("addresses".into(), OwnedValue::try_from(Variant::from(vec![vec![1u32, 24, 0]])).unwrap());
    write_ipv4(group, &dhcp()).unwrap();
    assert!(!group.contains_key("addresses") && !group.contains_key("address-data") && !group.contains_key("gateway"));
    assert!(group.contains_key("dhcp-hostname"));
    assert_eq!(read_ipv4(&settings), dhcp());
    // Newer NetworkManager lists DNS as strings; those win over the integers.
    let group = settings.get_mut("ipv4").unwrap();
    group.insert("dns-data".into(), OwnedValue::try_from(Variant::from(vec!["8.8.4.4".to_owned()])).unwrap());
    assert_eq!(read_ipv4(&settings).dns, vec![ip("8.8.4.4")]);
    assert_eq!(read_ipv4(&Settings::new()), dhcp());
    assert_eq!(profile_refusal(&profile(&dhcp(), false)), None);
    assert_eq!(profile_refusal(&profile(&dhcp(), true)), Some("unsupported-profile"));
}

// ---- in-memory NetworkManager ----------------------------------------------------

fn path(value: &str) -> OwnedObjectPath { OwnedObjectPath::try_from(value).unwrap() }

#[derive(Default)]
struct Fake {
    config: Ipv4Config,
    saved: Ipv4Config,
    unsaved: bool,
    up: bool,
    enterprise: bool,
    refuse: Option<&'static str>,
    attempts: usize,
    updates: Vec<(Ipv4Config, u32)>,
    kept_unrelated: bool,
    activations: usize,
    saves: usize,
}
type Shared = Arc<Mutex<Fake>>;

fn rows(entries: Vec<(String, u32)>) -> Vec<HashMap<String, Variant<'static>>> {
    entries.into_iter().map(|(address, prefix)| HashMap::from([
        ("address".to_owned(), Variant::from(address)), ("prefix".to_owned(), Variant::from(prefix))])).collect()
}

struct FakeNm(Shared);
#[zbus::interface(name = "org.freedesktop.NetworkManager")]
impl FakeNm {
    fn get_devices(&self) -> Vec<OwnedObjectPath> { vec![path(WIFI_DEV), path(WIRED_DEV)] }
    fn activate_connection(&self, connection: OwnedObjectPath, device: OwnedObjectPath, _specific: OwnedObjectPath)
        -> zbus::fdo::Result<OwnedObjectPath> {
        if connection.as_str() != PROFILE_PATH || device.as_str() != WIRED_DEV {
            return Err(zbus::fdo::Error::InvalidArgs("wrong profile or device".into()));
        }
        let mut fake = self.0.lock().unwrap();
        fake.activations += 1;
        fake.up = !(fake.config.method == "manual" && fake.config.addresses.first().map(|a| a.0) == Some(BROKEN));
        Ok(path(ACTIVE_PATH))
    }
}

struct FakeDevice(Shared, bool);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Device")]
impl FakeDevice {
    #[zbus(property)] fn device_type(&self) -> u32 { if self.1 { 1 } else { 2 } }
    #[zbus(property)] fn interface(&self) -> String { (if self.1 { "enp3s0" } else { "wlan0" }).to_owned() }
    #[zbus(property)] fn state(&self) -> u32 {
        if !self.1 { 30 } else if self.0.lock().unwrap().up { 100 } else { 120 }
    }
    #[zbus(property)] fn active_connection(&self) -> OwnedObjectPath {
        path(if self.1 && self.0.lock().unwrap().up { ACTIVE_PATH } else { "/" })
    }
    #[zbus(property)] fn ip4_config(&self) -> OwnedObjectPath {
        path(if self.1 && self.0.lock().unwrap().up { IP4_PATH } else { "/" })
    }
    #[zbus(property)] fn ip6_config(&self) -> OwnedObjectPath {
        path(if self.1 && self.0.lock().unwrap().up { IP6_PATH } else { "/" })
    }
}
struct FakeWired;
#[zbus::interface(name = "org.freedesktop.NetworkManager.Device.Wired")]
impl FakeWired {
    #[zbus(property)] fn carrier(&self) -> bool { true }
}
struct FakeActive(Shared);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Connection.Active")]
impl FakeActive {
    #[zbus(property)] fn connection(&self) -> OwnedObjectPath { path(PROFILE_PATH) }
    #[zbus(property)] fn state(&self) -> u32 { if self.0.lock().unwrap().up { 2 } else { 4 } }
}
struct FakeProfile(Shared);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Settings.Connection")]
impl FakeProfile {
    fn get_settings(&self) -> Settings {
        let fake = self.0.lock().unwrap();
        profile(&fake.config, fake.enterprise)
    }
    // zbus names this method "Update2".
    fn update2(&self, settings: Settings, flags: u32, _arguments: HashMap<String, OwnedValue>)
        -> zbus::fdo::Result<HashMap<String, OwnedValue>> {
        let mut fake = self.0.lock().unwrap();
        fake.attempts += 1;
        match fake.refuse {
            Some("denied") => return Err(zbus::fdo::Error::AccessDenied("Insufficient privileges".into())),
            Some(_) => return Err(zbus::fdo::Error::AccessDenied("Authorization request was dismissed".into())),
            None => (),
        }
        assert_eq!(connection_text(&settings, "uuid").as_deref(), Some(UUID));
        fake.kept_unrelated = settings.get("ipv4").and_then(|g| g.get("dhcp-hostname")).and_then(|v| text_of(v)).as_deref() == Some("desk");
        let config = read_ipv4(&settings);
        fake.updates.push((config.clone(), flags));
        if flags & UPDATE_TO_DISK != 0 { fake.saved = config.clone(); fake.unsaved = false; } else { fake.unsaved = true; }
        fake.config = config;
        Ok(HashMap::new())
    }
    fn save(&self) {
        let mut fake = self.0.lock().unwrap();
        fake.saves += 1;
        fake.saved = fake.config.clone();
        fake.unsaved = false;
    }
    #[zbus(property)] fn unsaved(&self) -> bool { self.0.lock().unwrap().unsaved }
}
struct FakeIp4(Shared);
#[zbus::interface(name = "org.freedesktop.NetworkManager.IP4Config")]
impl FakeIp4 {
    #[zbus(property)] fn address_data(&self) -> Vec<HashMap<String, Variant<'static>>> {
        let fake = self.0.lock().unwrap();
        rows(if fake.config.method == "manual" {
            fake.config.addresses.iter().map(|(a, p)| (a.to_string(), u32::from(*p))).collect()
        } else { vec![("192.0.2.10".to_owned(), 24)] })
    }
    #[zbus(property)] fn gateway(&self) -> String {
        let fake = self.0.lock().unwrap();
        fake.config.gateway.map(|g| g.to_string()).unwrap_or_else(|| if fake.config.method == "auto" { "192.0.2.1".into() } else { String::new() })
    }
    #[zbus(property)] fn nameserver_data(&self) -> Vec<HashMap<String, Variant<'static>>> {
        let fake = self.0.lock().unwrap();
        let servers: Vec<String> = if fake.config.method == "manual" || fake.config.ignore_auto_dns {
            fake.config.dns.iter().map(|d| d.to_string()).collect()
        } else { vec!["192.0.2.1".to_owned()] };
        servers.into_iter().map(|address| HashMap::from([("address".to_owned(), Variant::from(address))])).collect()
    }
}
struct FakeIp6;
#[zbus::interface(name = "org.freedesktop.NetworkManager.IP6Config")]
impl FakeIp6 {
    #[zbus(property)] fn address_data(&self) -> Vec<HashMap<String, Variant<'static>>> { rows(vec![("2001:db8::10".to_owned(), 64)]) }
    #[zbus(property)] fn gateway(&self) -> String { "fe80::1".into() }
}

fn shared() -> Shared { Arc::new(Mutex::new(Fake { config: dhcp(), saved: dhcp(), up: true, ..Fake::default() })) }

async fn serve(bus: &PrivateBus, state: &Shared) -> Connection {
    zbus::connection::Builder::address(bus.address.as_str()).unwrap().name(NM).unwrap()
        .serve_at(NM_PATH, FakeNm(state.clone())).unwrap()
        .serve_at(WIRED_DEV, FakeDevice(state.clone(), true)).unwrap()
        .serve_at(WIRED_DEV, FakeWired).unwrap()
        .serve_at(WIFI_DEV, FakeDevice(state.clone(), false)).unwrap()
        .serve_at(ACTIVE_PATH, FakeActive(state.clone())).unwrap()
        .serve_at(PROFILE_PATH, FakeProfile(state.clone())).unwrap()
        .serve_at(IP4_PATH, FakeIp4(state.clone())).unwrap()
        .serve_at(IP6_PATH, FakeIp6).unwrap()
        .build().await.unwrap()
}

/// Run one change; `answer` is sent when the confirmation is asked.
async fn run_apply(client: &Connection, value: Value, answer: Option<Decision>, early: Option<Decision>) -> (Value, Vec<Value>) {
    let request = WiredRequest::parse(&value).unwrap();
    let (sender, mut decisions) = mpsc::channel(8);
    if let Some(decision) = early { sender.try_send(decision).unwrap(); }
    let mut lines = Vec::new();
    let mut report = |line: &Value| {
        lines.push(line.clone());
        if line["phase"] == "confirm" {
            if let Some(decision) = answer { sender.try_send(decision).unwrap(); }
        }
    };
    let last = apply(client, &request, &FAST, &mut decisions, &mut report).await;
    (last, lines)
}
fn phases(lines: &[Value]) -> Vec<&str> { lines.iter().map(|line| line["phase"].as_str().unwrap()).collect() }

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wired_read_reports_device_profile_and_addresses() {
    let bus = PrivateBus::start();
    let client = bus.client().await;
    let absent = read(&client).await.unwrap();
    assert_eq!(absent["networkManager"], false);
    assert_eq!(absent["reason"], "no-network-manager");

    let state = shared();
    let _server = serve(&bus, &state).await;
    let value = read(&client).await.unwrap();
    assert_eq!(value["networkManager"], true);
    assert_eq!(value["device"], json!({"interface": "enp3s0", "state": "activated", "carrier": true}), "Wi-Fi is skipped");
    assert_eq!(value["profile"], json!({"uuid": UUID, "name": "유선 연결 1"}));
    assert_eq!(value["editable"], true);
    assert_eq!(value["reason"], "");
    assert_eq!(value["ipv4"]["method"], "auto");
    assert_eq!(value["ipv4"]["addresses"], json!([]));
    assert_eq!(value["ipv4"]["current"], json!({"addresses": [{"address": "192.0.2.10", "prefix": 24}],
        "gateway": "192.0.2.1", "dns": ["192.0.2.1"]}));
    assert_eq!(value["ipv6"]["method"], "auto");
    assert_eq!(value["ipv6"]["current"]["addresses"], json!([{"address": "2001:db8::10", "prefix": 64}]));
    assert_eq!(value["ipv6"]["current"]["gateway"], "fe80::1");

    state.lock().unwrap().enterprise = true;
    let value = read(&client).await.unwrap();
    assert_eq!((value["editable"].clone(), value["reason"].clone()), (json!(false), json!("unsupported-profile")));
    state.lock().unwrap().enterprise = false;
    state.lock().unwrap().up = false;
    let value = read(&client).await.unwrap();
    assert_eq!(value["profile"], Value::Null);
    assert_eq!((value["editable"].clone(), value["reason"].clone()), (json!(false), json!("not-connected")));
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wired_apply_manual_is_verified_then_kept() {
    let bus = PrivateBus::start();
    let state = shared();
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    let (last, lines) = run_apply(&client, request("manual", "192.0.2.50", json!(24), "192.0.2.1", &["1.1.1.1", "9.9.9.9"]),
        Some(Decision::Keep), None).await;
    assert_eq!(phases(&lines), ["authorizing", "verifying", "confirm", "done"]);
    assert_eq!((last["ok"].clone(), last["result"].clone(), last["error"].clone()), (json!(true), json!("kept"), json!("")));
    let confirm = &lines[2];
    assert_eq!(confirm["seconds"], 0, "FAST waits under a second");
    assert_eq!(confirm["value"]["ipv4"]["method"], "manual");
    assert_eq!(confirm["value"]["ipv4"]["current"]["addresses"], json!([{"address": "192.0.2.50", "prefix": 24}]));
    let fake = state.lock().unwrap();
    let wanted = Ipv4Config { method: "manual".into(), addresses: vec![(ip("192.0.2.50"), 24)], gateway: Some(ip("192.0.2.1")),
        dns: vec![ip("1.1.1.1"), ip("9.9.9.9")], ignore_auto_dns: false };
    assert_eq!(fake.updates, vec![(wanted.clone(), UPDATE_IN_MEMORY)], "never written to disk before keep");
    assert!(fake.kept_unrelated, "other ipv4 keys are sent back unchanged");
    assert_eq!((fake.activations, fake.saves), (1, 1));
    assert_eq!(fake.saved, wanted);
    assert!(!fake.unsaved);
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wired_apply_dhcp_dns_then_revert_or_silence_restores_previous() {
    let bus = PrivateBus::start();
    let state = shared();
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    let wanted = Ipv4Config { method: "auto".into(), dns: vec![ip("1.1.1.1")], ignore_auto_dns: true, ..Ipv4Config::default() };
    for (answer, reason) in [(Some(Decision::Revert), ""), (None, "timeout"), (Some(Decision::Closed), "closed")] {
        {
            let mut fake = state.lock().unwrap();
            fake.updates.clear();
            fake.activations = 0;
        }
        let (last, lines) = run_apply(&client, request("auto-dns", "", Value::Null, "", &["1.1.1.1"]), answer, None).await;
        assert_eq!(phases(&lines), ["authorizing", "verifying", "confirm", "done"], "{reason}");
        assert_eq!(lines[2]["value"]["ipv4"]["current"]["dns"], json!(["1.1.1.1"]));
        assert_eq!((last["ok"].clone(), last["result"].clone(), last["error"].clone()), (json!(true), json!("reverted"), json!(reason)));
        let fake = state.lock().unwrap();
        assert_eq!(fake.updates, vec![(wanted.clone(), UPDATE_IN_MEMORY), (dhcp(), UPDATE_TO_DISK)], "{reason}");
        assert_eq!(fake.activations, 2);
        assert_eq!((fake.config.clone(), fake.saved.clone(), fake.unsaved, fake.saves), (dhcp(), dhcp(), false, 0));
        assert_eq!(last["value"]["ipv4"]["current"]["dns"], json!(["192.0.2.1"]));
    }
    // A closed pipe before the question is never taken for "keep".
    state.lock().unwrap().updates.clear();
    let (last, lines) = run_apply(&client, request("auto-dns", "", Value::Null, "", &["1.1.1.1"]),
        Some(Decision::Keep), Some(Decision::Closed)).await;
    assert_eq!(phases(&lines), ["authorizing", "verifying", "done"]);
    assert_eq!((last["result"].clone(), last["error"].clone()), (json!("reverted"), json!("closed")));
    assert_eq!(state.lock().unwrap().saves, 0);
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wired_failed_activation_reverts_automatically() {
    let bus = PrivateBus::start();
    let state = shared();
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    let (last, lines) = run_apply(&client, request("manual", "192.0.2.99", json!(24), "192.0.2.1", &[]),
        Some(Decision::Keep), None).await;
    assert_eq!(phases(&lines), ["authorizing", "verifying", "done"], "no confirmation for a failed change");
    assert_eq!((last["ok"].clone(), last["result"].clone(), last["error"].clone()),
               (json!(false), json!("reverted"), json!("activation-failed")));
    let fake = state.lock().unwrap();
    assert_eq!(fake.updates.len(), 2);
    assert_eq!(fake.updates[1], (dhcp(), UPDATE_TO_DISK));
    assert_eq!((fake.config.clone(), fake.up, fake.activations, fake.saves), (dhcp(), true, 2, 0));
    assert_eq!(last["value"]["ipv4"]["method"], "auto");
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wired_denied_cancelled_and_stale_requests_change_nothing() {
    let bus = PrivateBus::start();
    let state = shared();
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    let manual = || request("manual", "192.0.2.50", json!(24), "", &[]);
    for (refuse, code) in [("denied", "denied"), ("cancelled", "cancelled")] {
        {
            let mut fake = state.lock().unwrap();
            fake.refuse = Some(refuse);
            fake.attempts = 0;
        }
        let (last, lines) = run_apply(&client, manual(), Some(Decision::Keep), None).await;
        assert_eq!(phases(&lines), ["authorizing", "done"]);
        assert_eq!((last["ok"].clone(), last["result"].clone(), last["error"].clone()), (json!(false), json!("unchanged"), json!(code)));
        let fake = state.lock().unwrap();
        assert_eq!(fake.attempts, 1, "never retried");
        assert!(fake.updates.is_empty());
        assert_eq!((fake.activations, fake.saves, fake.config.clone()), (0, 0, dhcp()));
    }
    state.lock().unwrap().refuse = None;

    let mut stale = manual();
    stale["uuid"] = json!("11111111-1111-4111-8111-111111111111");
    assert_eq!(run_apply(&client, stale, None, None).await.0["error"], "profile-changed");
    let mut other = manual();
    other["interface"] = json!("enp4s0");
    assert_eq!(run_apply(&client, other, None, None).await.0["error"], "profile-changed");
    state.lock().unwrap().enterprise = true;
    assert_eq!(run_apply(&client, manual(), None, None).await.0["error"], "unsupported-profile");
    state.lock().unwrap().enterprise = false;
    // The same settings again need no authorization at all.
    let (last, lines) = run_apply(&client, request("auto", "", Value::Null, "", &[]), None, None).await;
    assert_eq!(phases(&lines), ["done"]);
    assert_eq!((last["ok"].clone(), last["result"].clone()), (json!(true), json!("unchanged")));
    let fake = state.lock().unwrap();
    assert_eq!((fake.attempts, fake.activations), (1, 0), "only the refused attempt reached NetworkManager");
}
