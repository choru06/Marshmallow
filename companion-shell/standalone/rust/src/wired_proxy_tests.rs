// SPDX-License-Identifier: MIT
// Wired proxy: PAC address and request validation, the proxy group round
// trip, the PAC file check and an in-memory NetworkManager on a private
// dbus-daemon. Nothing here talks to the system bus, fetches a URL or
// changes a real network.
use super::*;
use zbus::zvariant::OwnedValue;

const UUID: &str = "0f6b6a52-6f0e-4bb4-9f3a-5f2f7b0e2a11";

fn request(method: &str, pac_url: &str, browser_only: bool) -> Value {
    json!({"interface": "enp3s0", "uuid": UUID, "method": method, "pacUrl": pac_url, "browserOnly": browser_only})
}
fn parse(value: Value) -> Result<ProxyRequest, &'static str> { ProxyRequest::parse(&value) }

#[test]
fn pac_addresses_are_https_or_plain_home_files_without_credentials() {
    let pac = parse_pac_url("https://wpad.example.lan/proxy.pac").unwrap();
    assert_eq!(pac, PacUrl { text: "https://wpad.example.lan/proxy.pac".into(), source: PacSource::Https });
    // The scheme is written in lower case; host and path stay as given.
    assert_eq!(parse_pac_url("HTTPS://Pac.Example:8443/a/b.pac").unwrap().text, "https://Pac.Example:8443/a/b.pac");
    assert!(parse_pac_url("https://10.0.0.2/wpad.dat").is_ok());
    assert!(parse_pac_url("https://[2001:db8::1]:443/p.pac").is_ok());
    assert!(parse_pac_url("https://pac.example").is_ok());
    assert_eq!(parse_pac_url("file:///home/person/proxy.pac").unwrap(),
               PacUrl { text: "file:///home/person/proxy.pac".into(), source: PacSource::File { path: "/home/person/proxy.pac".into() } });
    for (text, code) in [
        ("", "pac-required"),
        ("http://wpad.lan/wpad.dat", "pac-insecure"),
        ("HTTP://wpad.lan/wpad.dat", "pac-insecure"),
        ("https://user:pw@pac.example/p.pac", "pac-credentials"),
        ("https://user:p/ss@pac.example/p.pac", "pac-credentials"),
        ("http://user@wpad.lan/wpad.dat", "pac-credentials"),
        ("ftp://pac.example/p.pac", "pac-scheme"),
        ("javascript://alert", "pac-scheme"),
        ("data://text", "pac-scheme"),
        ("pac.example/p.pac", "pac-invalid"),
        ("https://pac.example/p.pac?token=1", "pac-invalid"),
        ("https://pac.example/p.pac#frag", "pac-invalid"),
        ("https://pac example/p.pac", "pac-invalid"),
        ("https://pac.example:0/p.pac", "pac-invalid"),
        ("https://pac.example:65536/p.pac", "pac-invalid"),
        ("https://pac.example:/p.pac", "pac-invalid"),
        ("https://-pac.example/p.pac", "pac-invalid"),
        ("https://pac..example/p.pac", "pac-invalid"),
        ("https:///p.pac", "pac-invalid"),
        ("https://[fe80::1%eth0]/p.pac", "pac-invalid"),
        ("https://[nothost]/p.pac", "pac-invalid"),
        ("https://프록시.example/p.pac", "pac-invalid"),
        ("https://pac.example/p\\ac", "pac-invalid"),
        ("file://host/home/person/p.pac", "pac-invalid"),
        ("file:///home/person/../etc/p.pac", "pac-invalid"),
        ("file:///home/person/./p.pac", "pac-invalid"),
        ("file:///home//person/p.pac", "pac-invalid"),
        ("file:///home/person/my%20proxy.pac", "pac-invalid"),
        ("file:///home/person/", "pac-invalid"),
    ] {
        assert_eq!(parse_pac_url(text).unwrap_err(), code, "{text:?}");
    }
    assert_eq!(parse_pac_url(&format!("https://pac.example/{}", "a".repeat(MAX_PAC_URL))).unwrap_err(), "pac-invalid");
}

#[test]
fn requests_are_exact_and_manual_proxies_are_refused() {
    let none = parse(request("none", "", false)).unwrap();
    assert_eq!(none, ProxyRequest { interface: "enp3s0".into(), uuid: UUID.into(), pac: None, browser_only: false });
    assert_eq!(none.config(), ProxyConfig::default());
    let auto = parse(request("auto", "https://pac.example/p.pac", true)).unwrap();
    assert_eq!(auto.config(), ProxyConfig { method: METHOD_AUTO, pac_url: Some("https://pac.example/p.pac".into()),
        browser_only: true, pac_script: false });
    // NetworkManager has no host:port proxy, whatever else the request says.
    assert_eq!(parse(request("manual", "", false)).unwrap_err(), "manual-unsupported");
    assert_eq!(parse(json!({"method": "manual", "host": "proxy.lan", "port": 3128})).unwrap_err(), "manual-unsupported");
    for (value, code) in [
        (request("auto", "", false), "pac-required"),
        (request("auto", "http://wpad.lan/wpad.dat", false), "pac-insecure"),
        (request("auto", "https://u:p@pac.example/p.pac", false), "pac-credentials"),
        (request("none", "https://pac.example/p.pac", false), "invalid-request"),
        (request("none", "", true), "invalid-request"),
        (request("wpad", "", false), "invalid-request"),
        (request("NONE", "", false), "invalid-request"),
    ] {
        assert_eq!(parse(value.clone()).unwrap_err(), code, "{value}");
    }
    let mut extra = request("none", "", false);
    extra["pacScript"] = json!("function FindProxyForURL(u, h) { return \"DIRECT\"; }");
    assert_eq!(parse(extra).unwrap_err(), "invalid-request");
    for (key, bad) in [("interface", json!("en/p3s0")), ("interface", json!("")), ("uuid", json!("not-a-uuid")),
                       ("pacUrl", json!(null)), ("browserOnly", json!("false")), ("method", json!(1))] {
        let mut value = request("none", "", false);
        value[key] = bad;
        assert_eq!(parse(value).unwrap_err(), "invalid-request", "{key}");
    }
    let mut upper = request("none", "", false);
    upper["uuid"] = json!(UUID.to_ascii_uppercase());
    assert_eq!(parse(upper).unwrap().uuid, UUID);
}

fn owned_text(value: &str) -> OwnedValue { OwnedValue::try_from(Variant::from(value)).unwrap() }

fn with_proxy(config: &ProxyConfig, script: Option<&str>) -> Settings {
    let mut group = Properties::new();
    write_proxy(&mut group, config).unwrap();
    if let Some(script) = script { group.insert("pac-script".into(), owned_text(script)); }
    Settings::from([("proxy".to_owned(), group)])
}

#[test]
fn proxy_group_round_trips_and_inline_scripts_stay_read_only() {
    assert_eq!(read_proxy(&Settings::new()), ProxyConfig::default());
    assert_eq!(read_proxy(&Settings::from([("proxy".to_owned(), Properties::new())])), ProxyConfig::default());
    let auto = ProxyConfig { method: METHOD_AUTO, pac_url: Some("https://pac.example/p.pac".into()), browser_only: true, pac_script: false };
    let settings = with_proxy(&auto, None);
    assert_eq!(read_proxy(&settings), auto);
    // NetworkManager's own encoding: method is an int32.
    let raw = settings["proxy"].get("method").unwrap().try_clone().unwrap();
    assert_eq!(i32::try_from(raw).unwrap(), METHOD_AUTO);
    assert_eq!(proxy_refusal(&auto), None);

    // "none" drops the PAC address and any script, which NetworkManager refuses with it.
    let mut settings = with_proxy(&auto, Some("function FindProxyForURL(u, h) { return \"DIRECT\"; }"));
    assert!(read_proxy(&settings).pac_script);
    let group = settings.get_mut("proxy").unwrap();
    write_proxy(group, &ProxyConfig::default()).unwrap();
    assert!(!group.contains_key("pac-url") && !group.contains_key("pac-script"));
    assert_eq!(read_proxy(&settings), ProxyConfig::default());

    let scripted = read_proxy(&with_proxy(&ProxyConfig::default(), Some("function FindProxyForURL(u, h) { return \"DIRECT\"; }")));
    assert!(scripted.pac_script);
    assert_eq!(proxy_refusal(&scripted), Some("unsupported-proxy"));
    assert_eq!(proxy_refusal(&ProxyConfig { method: 7, ..ProxyConfig::default() }), Some("unsupported-proxy"));
    // An empty address or script is no value at all.
    let mut empty = Properties::from([("pac-url".to_owned(), owned_text("")), ("pac-script".to_owned(), owned_text(""))]);
    empty.insert("method".into(), OwnedValue::try_from(Variant::from(METHOD_AUTO)).unwrap());
    assert_eq!(read_proxy(&Settings::from([("proxy".to_owned(), empty)])),
               ProxyConfig { method: METHOD_AUTO, ..ProxyConfig::default() });
}

#[test]
fn addresses_show_only_scheme_and_host() {
    let host = |text: &str| origin(text);
    assert_eq!(host("https://user:pw@Wpad.Example:8443/p.pac?k=v"), Some(("https".into(), Some("wpad.example".into()))));
    assert_eq!(host("http://user:p/ss@proxy.lan:3128/x"), Some(("http".into(), Some("proxy.lan".into()))));
    assert_eq!(host("https://[2001:DB8::1]:443/p.pac"), Some(("https".into(), Some("[2001:db8::1]".into()))));
    assert_eq!(host("file:///home/person/secret-name.pac"), Some(("file".into(), None)));
    for bad in ["", "wpad.lan/p.pac", "://host", "1http://host", "https://pro xy/p.pac", "https://프록시/p"] {
        assert_eq!(host(bad), None, "{bad:?}");
    }
    let config = ProxyConfig { method: METHOD_AUTO, pac_url: Some("https://u:p@pac.example:8443/a.pac".into()), ..ProxyConfig::default() };
    assert_eq!(proxy_json(&config), json!({"method": "auto", "pac": {"scheme": "https", "host": "pac.example"},
        "browserOnly": false, "pacScript": false}));
    assert_eq!(proxy_json(&ProxyConfig { method: 5, ..ProxyConfig::default() })["method"], "other");
}

#[test]
fn gsettings_strings_and_network_regressions() {
    assert_eq!(gvariant_string("'auto'\n").as_deref(), Some("auto"));
    assert_eq!(gvariant_string("''\n").as_deref(), Some(""));
    assert_eq!(gvariant_string("'https://pac.example/p.pac'").as_deref(), Some("https://pac.example/p.pac"));
    for bad in ["auto", "\"it's\"", "'a\\'b'", "'", "'a\u{202e}b'", "@ms nothing"] {
        assert_eq!(gvariant_string(bad), None, "{bad:?}");
    }
    let network = |connectivity, resolution| Network { connectivity, resolution };
    assert!(regressions(&network("full", "resolved"), &network("full", "resolved")).is_empty());
    assert_eq!(regressions(&network("full", "resolved"), &network("limited", "unknown")), ["connectivity", "resolution"]);
    assert_eq!(regressions(&network("portal", "unresolved"), &network("none", "unresolved")), ["connectivity"]);
    // A check that failed or could not run before is not required after.
    assert!(regressions(&network("unknown", "unknown"), &network("none", "unresolved")).is_empty());
    assert!(regressions(&network("limited", "unresolved"), &network("full", "resolved")).is_empty());
}

#[test]
fn pac_files_must_be_plain_files_inside_home_with_a_pac_function() {
    let body = b"function FindProxyForURL(url, host) { return \"PROXY proxy.lan:3128; DIRECT\"; }\n";
    assert!(pac_body(body));
    assert!(!pac_body(b"<html>captive portal</html>"));
    assert!(!pac_body(&vec![b'a'; MAX_PAC + 1]));

    let root = std::env::temp_dir().join(format!("mm-wired-proxy-{}", std::process::id()));
    let _ = fs::remove_dir_all(&root);
    let home = root.join("home");
    fs::create_dir_all(home.join("net")).unwrap();
    fs::write(home.join("net/proxy.pac"), body).unwrap();
    fs::write(home.join("net/page.html"), b"<html></html>").unwrap();
    fs::write(home.join("net/big.pac"), vec![b' '; MAX_PAC + 1]).unwrap();
    fs::write(root.join("outside.pac"), body).unwrap();
    std::os::unix::fs::symlink(home.join("net/proxy.pac"), home.join("net/link.pac")).unwrap();
    std::os::unix::fs::symlink(root.join("outside.pac"), home.join("net/escape.pac")).unwrap();

    assert_eq!(check_pac_file(&home.join("net/proxy.pac"), &home), Ok(()));
    assert_eq!(check_pac_file(&home.join("net/page.html"), &home), Err("pac-not-pac"));
    assert_eq!(check_pac_file(&home.join("net/big.pac"), &home), Err("pac-not-pac"));
    assert_eq!(check_pac_file(&home.join("net/link.pac"), &home), Err("pac-file-invalid"));
    assert_eq!(check_pac_file(&home.join("net/escape.pac"), &home), Err("pac-file-outside-home"));
    assert_eq!(check_pac_file(&root.join("outside.pac"), &home), Err("pac-file-outside-home"));
    assert_eq!(check_pac_file(&home.join("net"), &home), Err("pac-file-invalid"));
    assert_eq!(check_pac_file(&home, &home), Err("pac-file-outside-home"));
    assert_eq!(check_pac_file(&home.join("net/missing.pac"), &home), Err("pac-unreachable"));
    assert_eq!(check_pac_file(&home.join("net/proxy.pac"), &root.join("no-home")), Err("pac-check-unavailable"));
    fs::remove_dir_all(&root).unwrap();
}

// ---- in-memory NetworkManager ----------------------------------------------------

use super::super::tests::PrivateBus;
use std::{collections::HashMap, sync::{atomic::{AtomicUsize, Ordering}, Arc, Mutex}};

const NM: &str = "org.freedesktop.NetworkManager";
const NM_PATH: &str = "/org/freedesktop/NetworkManager";
const WIRED_DEV: &str = "/org/freedesktop/NetworkManager/Devices/2";
const PROFILE_PATH: &str = "/org/freedesktop/NetworkManager/Settings/4";
const ACTIVE_PATH: &str = "/org/freedesktop/NetworkManager/ActiveConnection/5";
const PAC: &str = "https://pac.example/proxy.pac";
const FAST: Limits = Limits {
    auth: Duration::from_secs(5),
    verify: Duration::from_millis(600),
    confirm: Duration::from_millis(400),
    poll: Duration::from_millis(20),
};

fn path(value: &str) -> OwnedObjectPath { OwnedObjectPath::try_from(value).unwrap() }

#[derive(Default)]
struct Fake {
    config: ProxyConfig,
    saved: ProxyConfig,
    unsaved: bool,
    up: bool,
    script: bool,
    /// Reapply answers "not supported", as an older NetworkManager might.
    no_reapply: bool,
    refuse: Option<&'static str>,
    attempts: usize,
    updates: Vec<(ProxyConfig, u32)>,
    kept_other_groups: bool,
    reapplies: usize,
    activations: usize,
    saves: usize,
}
type Shared = Arc<Mutex<Fake>>;

fn settings_of(fake: &Fake) -> Settings {
    let connection = Properties::from([
        ("id".to_owned(), owned_text("유선 연결 1")),
        ("uuid".to_owned(), owned_text(UUID)),
        ("type".to_owned(), owned_text("802-3-ethernet")),
    ]);
    let mut settings = with_proxy(&fake.config, fake.script.then_some("function FindProxyForURL(u, h) { return \"DIRECT\"; }"));
    settings.insert("connection".into(), connection);
    settings.insert("802-3-ethernet".into(), Properties::new());
    settings.insert("ipv4".into(), Properties::from([("method".to_owned(), owned_text("auto"))]));
    settings
}

#[derive(zbus::DBusError, Debug)]
#[zbus(prefix = "org.freedesktop.NetworkManager.Device")]
enum DeviceError { #[zbus(error)] ZBus(zbus::Error), IncompatibleConnection(String) }

struct FakeNm(Shared);
#[zbus::interface(name = "org.freedesktop.NetworkManager")]
impl FakeNm {
    fn get_devices(&self) -> Vec<OwnedObjectPath> { vec![path(WIRED_DEV)] }
    fn activate_connection(&self, connection: OwnedObjectPath, device: OwnedObjectPath, _specific: OwnedObjectPath)
        -> zbus::fdo::Result<OwnedObjectPath> {
        if connection.as_str() != PROFILE_PATH || device.as_str() != WIRED_DEV {
            return Err(zbus::fdo::Error::InvalidArgs("wrong profile or device".into()));
        }
        let mut fake = self.0.lock().unwrap();
        fake.activations += 1;
        fake.up = true;
        Ok(path(ACTIVE_PATH))
    }
}
struct FakeDevice(Shared);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Device")]
impl FakeDevice {
    fn reapply(&self, connection: Settings, _version_id: u64, _flags: u32) -> Result<(), DeviceError> {
        let mut fake = self.0.lock().unwrap();
        assert!(connection.is_empty(), "the profile's own settings are reapplied");
        if fake.no_reapply { return Err(DeviceError::IncompatibleConnection("Can't reapply changes to 'proxy'".into())); }
        fake.reapplies += 1;
        Ok(())
    }
    #[zbus(property)] fn device_type(&self) -> u32 { 1 }
    #[zbus(property)] fn interface(&self) -> String { "enp3s0".into() }
    #[zbus(property)] fn state(&self) -> u32 { if self.0.lock().unwrap().up { 100 } else { 30 } }
    #[zbus(property)] fn active_connection(&self) -> OwnedObjectPath {
        path(if self.0.lock().unwrap().up { ACTIVE_PATH } else { "/" })
    }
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
    fn get_settings(&self) -> Settings { settings_of(&self.0.lock().unwrap()) }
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
        fake.kept_other_groups = settings.get("ipv4").and_then(|g| g.get("method")).and_then(|v| text_of(v)).as_deref() == Some("auto");
        let config = read_proxy(&settings);
        fake.updates.push((config.clone(), flags));
        if flags & UPDATE_TO_DISK != 0 { fake.saved = config.clone(); fake.unsaved = false; } else { fake.unsaved = true; }
        fake.script = config.pac_script;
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

fn shared() -> Shared { Arc::new(Mutex::new(Fake { up: true, ..Fake::default() })) }

async fn serve(bus: &PrivateBus, state: &Shared) -> Connection {
    zbus::connection::Builder::address(bus.address.as_str()).unwrap().name(NM).unwrap()
        .serve_at(NM_PATH, FakeNm(state.clone())).unwrap()
        .serve_at(WIRED_DEV, FakeDevice(state.clone())).unwrap()
        .serve_at(ACTIVE_PATH, FakeActive(state.clone())).unwrap()
        .serve_at(PROFILE_PATH, FakeProfile(state.clone())).unwrap()
        .build().await.unwrap()
}

fn healthy() -> Network { Network { connectivity: "full", resolution: "resolved" } }
fn pac_ok(_: &PacUrl) -> Result<(), &'static str> { Ok(()) }
fn pac_down(_: &PacUrl) -> Result<(), &'static str> { Err("pac-unreachable") }
static AFTER_CHANGE: AtomicUsize = AtomicUsize::new(0);
/// Healthy before the change, without DNS after it.
fn broken_after_change() -> Network {
    if AFTER_CHANGE.fetch_add(1, Ordering::SeqCst) == 0 { healthy() } else { Network { connectivity: "full", resolution: "unresolved" } }
}
const GOOD: Checks = Checks { network: healthy, pac: pac_ok };

/// Run one change; `answer` is sent when the confirmation is asked.
async fn run_apply(client: &Connection, value: Value, checks: &Checks, answer: Option<Decision>) -> (Value, Vec<Value>) {
    let request = ProxyRequest::parse(&value).unwrap();
    let (sender, mut decisions) = mpsc::channel(8);
    let mut lines = Vec::new();
    let mut report = |line: &Value| {
        lines.push(line.clone());
        if line["phase"] == "confirm" {
            if let Some(decision) = answer { sender.try_send(decision).unwrap(); }
        }
    };
    let last = apply(client, &request, &FAST, checks, &mut decisions, &mut report).await;
    (last, lines)
}
fn phases(lines: &[Value]) -> Vec<&str> { lines.iter().map(|line| line["phase"].as_str().unwrap()).collect() }
fn outcome(last: &Value) -> (Value, Value, Value) { (last["ok"].clone(), last["result"].clone(), last["error"].clone()) }
fn auto() -> ProxyConfig { ProxyConfig { method: METHOD_AUTO, pac_url: Some(PAC.into()), browser_only: false, pac_script: false } }

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wired_proxy_read_reports_scheme_and_host_only() {
    let bus = PrivateBus::start();
    let client = bus.client().await;
    assert_eq!(read(&client).await.unwrap()["reason"], "no-network-manager");
    let state = shared();
    let _server = serve(&bus, &state).await;
    state.lock().unwrap().config = ProxyConfig { pac_url: Some("https://pac.example:8443/team/proxy.pac".into()), ..auto() };
    let value = read(&client).await.unwrap();
    assert_eq!(value["device"], json!({"interface": "enp3s0", "state": "activated"}));
    assert_eq!(value["profile"], json!({"uuid": UUID, "name": "유선 연결 1"}));
    assert_eq!(value["proxy"], json!({"method": "auto", "pac": {"scheme": "https", "host": "pac.example"},
        "browserOnly": false, "pacScript": false}));
    assert!(!value.to_string().contains("team/proxy.pac") && !value.to_string().contains("8443"));
    assert_eq!((value["editable"].clone(), value["reason"].clone()), (json!(true), json!("")));
    state.lock().unwrap().script = true;
    let value = read(&client).await.unwrap();
    assert_eq!((value["editable"].clone(), value["reason"].clone()), (json!(false), json!("unsupported-proxy")));
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wired_proxy_auto_is_reapplied_checked_then_kept() {
    let bus = PrivateBus::start();
    let state = shared();
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    let (last, lines) = run_apply(&client, request("auto", PAC, false), &GOOD, Some(Decision::Keep)).await;
    assert_eq!(phases(&lines), ["checking", "authorizing", "verifying", "confirm", "done"]);
    assert_eq!(outcome(&last), (json!(true), json!("kept"), json!("")));
    assert_eq!(lines[3]["value"]["proxy"]["method"], "auto");
    assert_eq!(lines[3]["value"]["check"]["after"], json!({"connectivity": "full", "resolution": "resolved"}));
    let fake = state.lock().unwrap();
    assert_eq!(fake.updates, vec![(auto(), UPDATE_IN_MEMORY)], "never written to disk before keep");
    assert!(fake.kept_other_groups, "other groups are sent back unchanged");
    assert_eq!((fake.reapplies, fake.activations, fake.saves), (1, 0, 1), "no reconnection when Reapply works");
    assert_eq!((fake.saved.clone(), fake.unsaved), (auto(), false));
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wired_proxy_revert_silence_or_closed_pipe_restores_and_reads_back() {
    let bus = PrivateBus::start();
    let state = shared();
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    for (answer, reason) in [(Some(Decision::Revert), ""), (None, "timeout"), (Some(Decision::Closed), "closed")] {
        state.lock().unwrap().updates.clear();
        let (last, lines) = run_apply(&client, request("auto", PAC, true), &GOOD, answer).await;
        assert_eq!(phases(&lines), ["checking", "authorizing", "verifying", "confirm", "done"], "{reason}");
        assert_eq!(outcome(&last), (json!(true), json!("reverted"), json!(reason)));
        let fake = state.lock().unwrap();
        let wanted = ProxyConfig { browser_only: true, ..auto() };
        assert_eq!(fake.updates, vec![(wanted, UPDATE_IN_MEMORY), (ProxyConfig::default(), UPDATE_TO_DISK)], "{reason}");
        assert_eq!((fake.config.clone(), fake.saved.clone(), fake.unsaved, fake.saves),
                   (ProxyConfig::default(), ProxyConfig::default(), false, 0));
        assert_eq!(last["value"]["proxy"]["method"], "none");
    }
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wired_proxy_unfetchable_pac_or_lost_dns_never_stays() {
    let bus = PrivateBus::start();
    let state = shared();
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    // The PAC file is fetched before anything is written.
    let (last, lines) = run_apply(&client, request("auto", PAC, false), &Checks { network: healthy, pac: pac_down },
        Some(Decision::Keep)).await;
    assert_eq!(phases(&lines), ["checking", "done"]);
    assert_eq!(outcome(&last), (json!(false), json!("unchanged"), json!("pac-unreachable")));
    assert_eq!(state.lock().unwrap().attempts, 0);
    // Name resolution that worked before and fails after: restored without asking.
    let (last, lines) = run_apply(&client, request("auto", PAC, false), &Checks { network: broken_after_change, pac: pac_ok },
        Some(Decision::Keep)).await;
    assert_eq!(phases(&lines), ["checking", "authorizing", "verifying", "done"]);
    assert_eq!(outcome(&last), (json!(false), json!("reverted"), json!("check-failed")));
    assert_eq!(last["value"]["check"]["failed"], json!(["resolution"]));
    let fake = state.lock().unwrap();
    assert_eq!(fake.updates, vec![(auto(), UPDATE_IN_MEMORY), (ProxyConfig::default(), UPDATE_TO_DISK)]);
    assert_eq!((fake.config.clone(), fake.saves), (ProxyConfig::default(), 0));
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wired_proxy_falls_back_to_reactivation_and_back_to_none() {
    let bus = PrivateBus::start();
    let state = shared();
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    {
        let mut fake = state.lock().unwrap();
        fake.config = auto();
        fake.saved = auto();
        fake.no_reapply = true;
    }
    let (last, _) = run_apply(&client, request("none", "", false), &GOOD, Some(Decision::Keep)).await;
    assert_eq!(outcome(&last), (json!(true), json!("kept"), json!("")));
    let fake = state.lock().unwrap();
    assert_eq!((fake.reapplies, fake.activations), (0, 1));
    assert_eq!(fake.saved, ProxyConfig::default());
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wired_proxy_denied_scripted_and_stale_requests_change_nothing() {
    let bus = PrivateBus::start();
    let state = shared();
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    for (refuse, code) in [("denied", "denied"), ("cancelled", "cancelled")] {
        {
            let mut fake = state.lock().unwrap();
            fake.refuse = Some(refuse);
            fake.attempts = 0;
        }
        let (last, lines) = run_apply(&client, request("auto", PAC, false), &GOOD, Some(Decision::Keep)).await;
        assert_eq!(phases(&lines), ["checking", "authorizing", "done"]);
        assert_eq!(outcome(&last), (json!(false), json!("unchanged"), json!(code)));
        let fake = state.lock().unwrap();
        assert_eq!(fake.attempts, 1, "never retried");
        assert!(fake.updates.is_empty());
        assert_eq!((fake.reapplies, fake.activations, fake.saves), (0, 0, 0));
    }
    state.lock().unwrap().refuse = None;
    state.lock().unwrap().script = true;
    assert_eq!(run_apply(&client, request("none", "", false), &GOOD, None).await.0["error"], "unsupported-proxy");
    state.lock().unwrap().script = false;
    let mut stale = request("auto", PAC, false);
    stale["uuid"] = json!("11111111-1111-4111-8111-111111111111");
    assert_eq!(run_apply(&client, stale, &GOOD, None).await.0["error"], "profile-changed");
    // The same setting again needs no check or authorization.
    let (last, lines) = run_apply(&client, request("none", "", false), &GOOD, None).await;
    assert_eq!(phases(&lines), ["done"]);
    assert_eq!(outcome(&last), (json!(true), json!("unchanged"), json!("")));
    assert_eq!(state.lock().unwrap().attempts, 1, "only the refused attempt reached NetworkManager");
}
