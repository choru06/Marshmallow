// SPDX-License-Identifier: MIT
// Wi-Fi hotspot: validation, password generation, profile building and an
// in-memory NetworkManager on a private dbus-daemon. Nothing here talks to
// the system bus or changes a real network.
use super::*;
use super::super::tests::{path, text, PrivateBus, FAKE_WIFI};
use std::sync::{Arc, Mutex};

const PASSWORD: &str = "correct-horse-7";
const HOTSPOT_PROFILE: &str = "/org/freedesktop/NetworkManager/Settings/40";
const HOTSPOT_ACTIVE: &str = "/org/freedesktop/NetworkManager/ActiveConnection/40";
const HOME_PROFILE: &str = "/org/freedesktop/NetworkManager/Settings/1";
const HOME_ACTIVE: &str = "/org/freedesktop/NetworkManager/ActiveConnection/1";

fn variant_str<'a>(value: &'a Variant<'a>) -> &'a str {
    match value { Variant::Str(text) => text.as_str(), other => panic!("not a string: {other:?}") }
}
fn variant_strings(value: &Variant<'_>) -> Vec<String> {
    match value {
        Variant::Array(array) => array.inner().iter().map(|item| variant_str(item).to_owned()).collect(),
        other => panic!("not an array: {other:?}"),
    }
}

#[test]
fn names_and_passwords_are_validated() {
    for name in ["Hotspot-mm", "집 핫스팟", "a", "x".repeat(32).as_str(), "가".repeat(10).as_str()] {
        assert!(valid_name(name), "{name:?}");
    }
    for name in ["", "   ", "x".repeat(33).as_str(), "가".repeat(11).as_str(), "tab\there", "bidi\u{202e}name", "new\nline"] {
        assert!(!valid_name(name), "{name:?}");
    }
    for password in ["12345678", "x".repeat(63).as_str(), "with space ok", "Sym!@#$%^&*()"] {
        assert!(valid_password(password), "{password:?}");
    }
    for password in ["1234567", "", "x".repeat(64).as_str(), "한글암호여덟자리", "tab\tinside", "del\u{7f}xxxxxx"] {
        assert!(!valid_password(password), "{password:?}");
    }
}

#[test]
fn generated_passwords_are_long_readable_and_unique() {
    assert_eq!(ALPHABET.len(), 31);
    let mut seen = std::collections::HashSet::new();
    for _ in 0..256 {
        let password = generate_password().unwrap();
        let text = password.as_str().to_owned();
        assert_eq!(text.len(), 14);
        assert!(valid_password(&text));
        for (index, byte) in text.bytes().enumerate() {
            if index == 4 || index == 9 { assert_eq!(byte, b'-', "{text}"); }
            else { assert!(ALPHABET.contains(&byte), "{text}"); }
        }
        assert!(seen.insert(text));
    }
    let debug = format!("{:?}", generate_password().unwrap());
    assert_eq!(debug, "Secret(<redacted>)");
}

#[test]
fn default_name_comes_from_the_hostname() {
    assert_eq!(default_name("minji-laptop"), "Hotspot-minji-laptop");
    assert_eq!(default_name("box.example.org"), "Hotspot-box");
    assert_eq!(default_name(""), "Hotspot-Marshmallow");
    assert_eq!(default_name("한글"), "Hotspot-Marshmallow");
    let long = default_name(&"h".repeat(60));
    assert_eq!(long.len(), 32);
    assert!(valid_name(&long));
}

#[test]
fn payload_is_exact_and_never_printed() {
    let request = parse_payload(&json!({"name":"Hotspot-mm","password":PASSWORD}).to_string()).unwrap();
    assert_eq!(request.name, "Hotspot-mm");
    assert_eq!(request.password.as_ref().unwrap().as_str(), PASSWORD);
    let debug = format!("{request:?}");
    assert!(!debug.contains(PASSWORD) && debug.contains("redacted"), "{debug}");
    // An empty password keeps the saved one.
    assert!(parse_payload(r#"{"name":"Hotspot-mm","password":""}"#).unwrap().password.is_none());
    for bad in [json!({"name":"Hotspot-mm"}), json!({"name":"","password":PASSWORD}),
                json!({"name":"Hotspot-mm","password":"short"}), json!({"name":"Hotspot-mm","password":PASSWORD,"device":"wlan0"}),
                json!({"name":"Hotspot-mm","password":7}), json!(["Hotspot-mm", PASSWORD])] {
        assert!(parse_payload(&bad.to_string()).is_none(), "{bad}");
    }
    assert!(parse_payload("not json").is_none());
}

#[test]
fn profile_is_a_shared_wpa2_access_point() {
    let settings = profile_settings("Hotspot-mm", PASSWORD, Some("bg"));
    let connection = &settings["connection"];
    assert_eq!(variant_str(&connection["id"]), PROFILE_ID);
    assert_eq!(variant_str(&connection["uuid"]), HOTSPOT_UUID);
    assert_eq!(variant_str(&connection["type"]), "802-11-wireless");
    assert!(matches!(connection["autoconnect"], Variant::Bool(false)), "never started at login");
    let wireless = &settings["802-11-wireless"];
    assert_eq!(variant_str(&wireless["mode"]), "ap");
    assert_eq!(variant_str(&wireless["band"]), "bg");
    assert_eq!(bytes(&wireless["ssid"]).unwrap(), b"Hotspot-mm");
    let security = &settings[SECURITY];
    assert_eq!(variant_str(&security["key-mgmt"]), "wpa-psk");
    assert_eq!(variant_strings(&security["proto"]), ["rsn"]);
    assert_eq!(variant_strings(&security["pairwise"]), ["ccmp"]);
    assert_eq!(variant_strings(&security["group"]), ["ccmp"]);
    assert_eq!(variant_str(&security["psk"]), PASSWORD);
    assert!(matches!(security["psk-flags"], Variant::U32(0)));
    assert_eq!(variant_str(&settings["ipv4"]["method"]), "shared");
    assert_eq!(variant_str(&settings["ipv6"]["method"]), "ignore");
    assert!(!profile_settings("Hotspot-mm", PASSWORD, None)["802-11-wireless"].contains_key("band"));
}

fn radio(state: u32, caps: u32) -> Radio {
    Radio { path: path(FAKE_WIFI), state, caps, active: path("/") }
}

#[test]
fn device_choice_prefers_an_idle_access_point() {
    let ap = 0x40 | 0x200;
    assert_eq!(choose(&[], None), Err("no-device"));
    assert_eq!(choose(&[radio(30, 0x20 | 0x08)], None), Err("ap-unsupported"));
    assert_eq!(choose(&[radio(20, ap)], None), Err("wifi-off"));
    assert_eq!(choose(&[radio(10, ap)], None), Err("wifi-off"), "unmanaged");
    assert_eq!(choose(&[radio(100, ap), radio(30, ap)], None), Ok(1), "keep the busy device connected");
    assert_eq!(choose(&[radio(30, 0), radio(100, ap)], None), Ok(1));
    assert_eq!(choose(&[radio(30, ap), radio(100, ap)], Some(1)), Ok(1), "the device already sharing");
}

// ---- in-memory NetworkManager ----------------------------------------------------

#[derive(zbus::DBusError, Debug)]
#[zbus(prefix = "org.freedesktop.NetworkManager")]
enum NmError { #[zbus(error)] ZBus(zbus::Error), PermissionDenied(String), Failed(String) }
#[derive(zbus::DBusError, Debug)]
#[zbus(prefix = "org.freedesktop.NetworkManager.Settings")]
enum SettingsError { #[zbus(error)] ZBus(zbus::Error), InvalidConnection(String) }

fn deny() -> NmError { NmError::PermissionDenied("Not authorized to control networking.".into()) }

/// What NetworkManager stored, without and with its secret.
#[derive(Clone, Debug, PartialEq)]
struct Stored { name: Vec<u8>, mode: String, band: String, key: String, proto: Vec<String>, ipv4: String, autoconnect: bool }

struct World {
    enabled: bool,
    devices: bool,
    caps: u32,
    /// The station connection the device had before sharing.
    home: bool,
    profile: Option<Stored>,
    secret: String,
    sharing: bool,
    deny: bool,
    fail_activation: bool,
    adds: usize,
    updates: usize,
    activations: usize,
    deactivations: usize,
    secret_reads: usize,
}
type Shared = Arc<Mutex<World>>;

fn world() -> Shared {
    Arc::new(Mutex::new(World { enabled: true, devices: true, caps: 0x40 | 0x200 | 0x20 | 0x08, home: true, profile: None,
        secret: String::new(), sharing: false, deny: false, fail_activation: false,
        adds: 0, updates: 0, activations: 0, deactivations: 0, secret_reads: 0 }))
}

fn store(settings: &Settings) -> (Stored, String) {
    let field = |group: &str, key: &str| settings.get(group).and_then(|g| g.get(key));
    let text = |group: &str, key: &str| field(group, key).and_then(|v| <&str>::try_from(v).ok()).unwrap_or("").to_owned();
    let list = |group: &str, key: &str| field(group, key).map(|v| match &**v {
        Variant::Array(array) => array.inner().iter().filter_map(|item| match item { Variant::Str(s) => Some(s.as_str().to_owned()), _ => None }).collect(),
        _ => Vec::new(),
    }).unwrap_or_default();
    assert_eq!(text("connection", "uuid"), HOTSPOT_UUID);
    assert_eq!(text("connection", "id"), PROFILE_ID);
    assert_eq!(field(SECURITY, "psk-flags").and_then(|v| u32::try_from(v).ok()), Some(0));
    let stored = Stored {
        name: field("802-11-wireless", "ssid").and_then(|v| bytes(v)).unwrap_or_default(),
        mode: text("802-11-wireless", "mode"), band: text("802-11-wireless", "band"),
        key: text(SECURITY, "key-mgmt"), proto: list(SECURITY, "proto"), ipv4: text("ipv4", "method"),
        autoconnect: field("connection", "autoconnect").and_then(|v| bool::try_from(v).ok()).unwrap_or(true),
    };
    (stored, text(SECURITY, "psk"))
}

struct FakeNm(Shared);
#[zbus::interface(name = "org.freedesktop.NetworkManager")]
impl FakeNm {
    #[zbus(property)] fn wireless_enabled(&self) -> bool { self.0.lock().unwrap().enabled }
    #[zbus(property)] fn active_connections(&self) -> Vec<OwnedObjectPath> {
        let world = self.0.lock().unwrap();
        if world.sharing { vec![path(HOTSPOT_ACTIVE)] } else if world.home { vec![path(HOME_ACTIVE)] } else { vec![] }
    }
    fn get_devices(&self) -> Vec<OwnedObjectPath> {
        if self.0.lock().unwrap().devices { vec![path(FAKE_WIFI)] } else { vec![] }
    }
    fn activate_connection(&self, connection: OwnedObjectPath, device: OwnedObjectPath, specific: OwnedObjectPath)
        -> Result<OwnedObjectPath, NmError> {
        let mut world = self.0.lock().unwrap();
        if world.deny { return Err(deny()); }
        if connection.as_str() != HOTSPOT_PROFILE || device.as_str() != FAKE_WIFI || specific.as_str() != "/" || world.profile.is_none() {
            return Err(NmError::Failed("unexpected activation".into()));
        }
        world.activations += 1;
        // One radio: the station connection drops while the hotspot is up.
        world.sharing = true;
        Ok(path(HOTSPOT_ACTIVE))
    }
    fn deactivate_connection(&self, active: OwnedObjectPath) -> Result<(), NmError> {
        let mut world = self.0.lock().unwrap();
        if world.deny { return Err(deny()); }
        if active.as_str() != HOTSPOT_ACTIVE || !world.sharing { return Err(NmError::Failed("not active".into())); }
        world.deactivations += 1;
        world.sharing = false;
        Ok(())
    }
}

struct FakeSettings(Shared);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Settings")]
impl FakeSettings {
    fn get_connection_by_uuid(&self, uuid: String) -> Result<OwnedObjectPath, SettingsError> {
        if uuid == HOTSPOT_UUID && self.0.lock().unwrap().profile.is_some() { return Ok(path(HOTSPOT_PROFILE)); }
        Err(SettingsError::InvalidConnection("No connection with the UUID was found.".into()))
    }
    fn add_connection(&self, settings: Settings) -> Result<OwnedObjectPath, NmError> {
        let mut world = self.0.lock().unwrap();
        world.adds += 1;
        if world.deny { return Err(deny()); }
        if world.profile.is_some() { return Err(NmError::Failed("a connection with this UUID already exists".into())); }
        let (stored, secret) = store(&settings);
        world.profile = Some(stored);
        world.secret = secret;
        Ok(path(HOTSPOT_PROFILE))
    }
}

struct FakeProfile(Shared);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Settings.Connection")]
impl FakeProfile {
    fn get_settings(&self) -> Settings {
        let world = self.0.lock().unwrap();
        let stored = world.profile.clone().expect("profile exists");
        let ssid = OwnedValue::try_from(Variant::from(stored.name)).unwrap();
        HashMap::from([
            ("connection".into(), HashMap::from([("id".into(), text(PROFILE_ID)), ("uuid".into(), text(HOTSPOT_UUID)),
                ("type".into(), text("802-11-wireless"))])),
            ("802-11-wireless".into(), HashMap::from([("ssid".into(), ssid), ("mode".into(), text(&stored.mode))])),
            (SECURITY.into(), HashMap::from([("key-mgmt".into(), text(&stored.key))])),
            ("ipv4".into(), HashMap::from([("method".into(), text(&stored.ipv4))])),
        ])
    }
    fn get_secrets(&self, setting: String) -> Result<Settings, NmError> {
        let mut world = self.0.lock().unwrap();
        world.secret_reads += 1;
        if world.deny { return Err(deny()); }
        assert_eq!(setting, SECURITY);
        Ok(HashMap::from([(SECURITY.into(), HashMap::from([("psk".into(), text(&world.secret))]))]))
    }
    fn update(&self, settings: Settings) -> Result<(), NmError> {
        let mut world = self.0.lock().unwrap();
        if world.deny { return Err(deny()); }
        let (stored, secret) = store(&settings);
        world.updates += 1;
        world.profile = Some(stored);
        world.secret = secret;
        Ok(())
    }
}

struct FakeDevice(Shared);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Device")]
impl FakeDevice {
    #[zbus(property)] fn device_type(&self) -> u32 { 2 }
    #[zbus(property)] fn state(&self) -> u32 {
        let world = self.0.lock().unwrap();
        if !world.enabled { 20 } else if world.sharing || world.home { 100 } else { 30 }
    }
    #[zbus(property)] fn active_connection(&self) -> OwnedObjectPath {
        let world = self.0.lock().unwrap();
        path(if world.sharing { HOTSPOT_ACTIVE } else if world.home { HOME_ACTIVE } else { "/" })
    }
}
struct FakeWireless(Shared);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Device.Wireless")]
impl FakeWireless {
    #[zbus(property)] fn wireless_capabilities(&self) -> u32 { self.0.lock().unwrap().caps }
}
struct FakeActive(Shared, &'static str, &'static str);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Connection.Active")]
impl FakeActive {
    #[zbus(property)] fn connection(&self) -> OwnedObjectPath { path(self.1) }
    #[zbus(property)] fn id(&self) -> String { self.2.into() }
    #[zbus(property)] fn state(&self) -> u32 {
        let world = self.0.lock().unwrap();
        // A driver that refuses access-point mode: the activation ends deactivated.
        if self.1 == HOTSPOT_PROFILE && world.fail_activation { 4 } else { 2 }
    }
}

async fn serve(bus: &PrivateBus, world: &Shared) -> Connection {
    zbus::connection::Builder::address(bus.address.as_str()).unwrap().name(NM).unwrap()
        .serve_at(NM_PATH, FakeNm(world.clone())).unwrap()
        .serve_at(SETTINGS_PATH, FakeSettings(world.clone())).unwrap()
        .serve_at(HOTSPOT_PROFILE, FakeProfile(world.clone())).unwrap()
        .serve_at(FAKE_WIFI, FakeDevice(world.clone())).unwrap()
        .serve_at(FAKE_WIFI, FakeWireless(world.clone())).unwrap()
        .serve_at(HOTSPOT_ACTIVE, FakeActive(world.clone(), HOTSPOT_PROFILE, PROFILE_ID)).unwrap()
        .serve_at(HOME_ACTIVE, FakeActive(world.clone(), HOME_PROFILE, "Home")).unwrap()
        .build().await.unwrap()
}

fn start_request(name: &str, password: &str) -> StartRequest {
    parse_payload(&json!({"name":name,"password":password}).to_string()).unwrap()
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_hotspot_start_creates_the_profile_once_and_reuses_it() {
    let bus = PrivateBus::start();
    let world = world();
    let _server = serve(&bus, &world).await;
    let client = bus.client().await;

    let before = status(&client).await.unwrap();
    assert_eq!(before["supported"], true);
    assert_eq!((before["active"].clone(), before["saved"].clone()), (json!(false), json!(false)));
    assert_eq!(before["disconnects"], true, "one radio: the current Wi-Fi drops");
    assert_eq!(before["current"], "Home");
    assert!(before["name"].as_str().unwrap().starts_with("Hotspot-"));
    assert!(valid_password(before["suggestedPassword"].as_str().unwrap()));

    let after = start(&client, &start_request("Hotspot-mm", PASSWORD)).await.unwrap();
    assert_eq!((after["active"].clone(), after["saved"].clone(), after["name"].clone()), (json!(true), json!(true), json!("Hotspot-mm")));
    assert!(after.get("suggestedPassword").is_none(), "a saved password is never echoed");
    assert!(!after.to_string().contains(PASSWORD));
    {
        let world = world.lock().unwrap();
        assert_eq!((world.adds, world.updates, world.activations), (1, 0, 1));
        assert_eq!(world.secret, PASSWORD);
        assert_eq!(world.profile.clone().unwrap(), Stored { name: b"Hotspot-mm".to_vec(), mode: "ap".into(), band: "bg".into(),
            key: "wpa-psk".into(), proto: vec!["rsn".into()], ipv4: "shared".into(), autoconnect: false });
    }

    // Stopping deactivates and keeps the profile; NetworkManager reconnects on its own.
    let stopped = stop(&client).await.unwrap();
    assert_eq!((stopped["active"].clone(), stopped["saved"].clone()), (json!(false), json!(true)));
    assert_eq!(stopped["name"], "Hotspot-mm");
    assert!(stopped.get("suggestedPassword").is_none());
    {
        let mut world = world.lock().unwrap();
        assert_eq!(world.deactivations, 1);
        assert!(world.profile.is_some(), "the profile is not deleted");
        world.home = true;
    }
    // Stopping again changes nothing.
    assert_eq!(stop(&client).await.unwrap()["active"], false);
    assert_eq!(world.lock().unwrap().deactivations, 1);

    // The same name with the saved password: no second profile and no write.
    start(&client, &start_request("Hotspot-mm", "")).await.unwrap();
    {
        let world = world.lock().unwrap();
        assert_eq!((world.adds, world.updates, world.activations, world.secret_reads), (1, 0, 2, 0));
    }
    // Already sharing exactly this: nothing to do.
    start(&client, &start_request("Hotspot-mm", "")).await.unwrap();
    assert_eq!(world.lock().unwrap().activations, 2);

    // A new name keeps the saved password; a new password updates the same profile.
    stop(&client).await.unwrap();
    start(&client, &start_request("Hotspot-new", "")).await.unwrap();
    {
        let world = world.lock().unwrap();
        assert_eq!((world.adds, world.updates, world.secret_reads), (1, 1, 1));
        assert_eq!((world.profile.as_ref().unwrap().name.as_slice(), world.secret.as_str()), (b"Hotspot-new".as_slice(), PASSWORD));
    }
    start(&client, &start_request("Hotspot-new", "new-pass-123")).await.unwrap();
    assert_eq!(world.lock().unwrap().updates, 2);
    assert_eq!(secret(&client).await.unwrap().as_str(), "new-pass-123");
    assert_eq!(world.lock().unwrap().adds, 1);
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_hotspot_refuses_without_a_capable_device() {
    let bus = PrivateBus::start();
    let world = world();
    let _server = serve(&bus, &world).await;
    let client = bus.client().await;

    world.lock().unwrap().caps = 0x20 | 0x08 | 0x200;
    let value = status(&client).await.unwrap();
    assert_eq!((value["supported"].clone(), value["reason"].clone()), (json!(false), json!("ap-unsupported")));
    assert!(value.get("suggestedPassword").is_none());
    assert_eq!(start(&client, &start_request("Hotspot-mm", PASSWORD)).await.unwrap_err(), "ap-unsupported");

    world.lock().unwrap().devices = false;
    assert_eq!(status(&client).await.unwrap()["reason"], "no-device");
    assert_eq!(start(&client, &start_request("Hotspot-mm", PASSWORD)).await.unwrap_err(), "no-device");

    {
        let mut world = world.lock().unwrap();
        world.devices = true;
        world.caps = 0x40;
        world.enabled = false;
    }
    assert_eq!(status(&client).await.unwrap()["reason"], "wifi-off");
    assert_eq!(start(&client, &start_request("Hotspot-mm", PASSWORD)).await.unwrap_err(), "wifi-off");

    // A new profile needs a password; a driver that refuses AP mode is reported.
    world.lock().unwrap().enabled = true;
    assert_eq!(start(&client, &start_request("Hotspot-mm", "")).await.unwrap_err(), "password-required");
    assert_eq!(secret(&client).await.unwrap_err(), "not-saved");
    world.lock().unwrap().fail_activation = true;
    assert_eq!(start(&client, &start_request("Hotspot-mm", PASSWORD)).await.unwrap_err(), "activation-failed");
    let world = world.lock().unwrap();
    assert_eq!((world.adds, world.activations), (1, 1), "nothing was attempted before");
    assert!(world.profile.is_some(), "the profile stays for the next try");
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_hotspot_denied_authorization_is_reported_and_not_retried() {
    let bus = PrivateBus::start();
    let world = world();
    let _server = serve(&bus, &world).await;
    let client = bus.client().await;

    world.lock().unwrap().deny = true;
    assert_eq!(start(&client, &start_request("Hotspot-mm", PASSWORD)).await.unwrap_err(), "not-authorized");
    {
        let world = world.lock().unwrap();
        assert_eq!((world.adds, world.activations), (1, 0), "one request, no retry");
        assert!(world.profile.is_none());
    }

    world.lock().unwrap().deny = false;
    start(&client, &start_request("Hotspot-mm", PASSWORD)).await.unwrap();
    world.lock().unwrap().deny = true;
    assert_eq!(stop(&client).await.unwrap_err(), "not-authorized");
    assert_eq!(secret(&client).await.unwrap_err(), "not-authorized");
    assert_eq!(start(&client, &start_request("Hotspot-mm", "other-pass-1")).await.unwrap_err(), "not-authorized");
    let world = world.lock().unwrap();
    assert!(world.sharing, "a refused stop leaves the hotspot up");
    assert_eq!((world.deactivations, world.updates, world.secret_reads), (0, 0, 1));
    assert_eq!(world.secret, PASSWORD);
}
