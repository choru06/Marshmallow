// SPDX-License-Identifier: MIT
// Secured Wi-Fi join: request parsing, security classification and an
// in-memory NetworkManager on a private dbus-daemon. Nothing here talks to
// the system bus or changes a real network.
use super::*;
use super::tests::{path, text, PrivateBus, FAKE_PROFILE, FAKE_WIFI};
use std::sync::{Arc, atomic::{AtomicBool, AtomicUsize, Ordering}};
use super::wifi_join::{failure, hidden_key_management, hidden_security, key_management, valid_hidden_passphrase, valid_passphrase, valid_ssid_name, HiddenSecurity, CLEANUP_RESERVE};
use std::sync::Mutex;

const PASSWORD: &str = "correct horse 7";
const HOME: &str = "02:00:00:00:00:01";
const CORP: &str = "02:00:00:00:00:02";
const OLD: &str = "02:00:00:00:00:03";
const SAVED: &str = "02:00:00:00:00:04";
const MODERN: &str = "02:00:00:00:00:05";
const NEW_PROFILE: &str = "/org/freedesktop/NetworkManager/Settings/9";
const NEW_ACTIVE: &str = "/org/freedesktop/NetworkManager/ActiveConnection/9";
const FOREIGN_PROFILE: &str = "/org/freedesktop/NetworkManager/Settings/10";
const FOREIGN_UUID: &str = "11111111-1111-4111-8111-111111111111";
const POINTS: [(&str, &str, &str, u32, u32, u32); 5] = [
    ("/org/freedesktop/NetworkManager/AccessPoint/1", "Home", HOME, 1, 0, 0x100),
    ("/org/freedesktop/NetworkManager/AccessPoint/2", "Corp", CORP, 1, 0, 0x200),
    ("/org/freedesktop/NetworkManager/AccessPoint/3", "Old", OLD, 1, 0, 0),
    ("/org/freedesktop/NetworkManager/AccessPoint/4", "Saved WiFi", SAVED, 1, 0, 0x100),
    ("/org/freedesktop/NetworkManager/AccessPoint/5", "Modern", MODERN, 1, 0, 0x400),
];

fn join_request(name: &str, bssid: &str, password: &str) -> Value {
    json!({"version":1,"kind":"device-action","requestId":7,"verb":"wifi-join-secure",
           "setting":{"name":name,"bssid":bssid,"password":password}})
}
fn join(name: &str, bssid: &str) -> RadioRequest { RadioRequest::parse(&join_request(name, bssid, PASSWORD)).unwrap() }
fn hidden_request(name: &str, security: &str, password: Option<&str>) -> Value {
    let mut setting = json!({"name":name,"security":security});
    if let Some(password) = password { setting["password"] = json!(password); }
    hidden_setting(setting)
}
fn hidden_setting(setting: Value) -> Value {
    json!({"version":1,"kind":"device-action","requestId":8,"verb":"wifi-join-hidden","setting":setting})
}
fn hidden(name: &str, security: &str) -> RadioRequest {
    RadioRequest::parse(&hidden_request(name, security, (security != "open").then_some(PASSWORD))).unwrap()
}
const SECOND_WIFI: &str = "/org/freedesktop/NetworkManager/Devices/2";

#[test]
fn join_request_validates_passphrase_name_and_shape() {
    let req = join("Home", "02:00:00:00:00:0a");
    assert_eq!(req.service, NM);
    assert_eq!(req.target.as_deref(), Some("Home"));
    let target = req.join.as_ref().unwrap();
    assert_eq!(target.bssid, "02:00:00:00:00:0A");
    assert_eq!(target.password(), PASSWORD);
    for password in ["1234567", "", "tab\tinside", "x".repeat(64).as_str(), "a".repeat(65).as_str()] {
        assert!(RadioRequest::parse(&join_request("Home", HOME, password)).is_none(), "{password:?}");
    }
    for password in ["12345678", "x".repeat(63).as_str(), "0123456789abcdef".repeat(4).as_str(), "비밀번호여덟"] {
        assert!(valid_passphrase(password), "{password:?}");
        assert!(RadioRequest::parse(&join_request("Home", HOME, password)).is_some());
    }
    assert!(valid_ssid_name("가".repeat(10).as_str()));
    assert!(!valid_ssid_name("가".repeat(11).as_str()), "33 bytes is longer than an SSID");
    for (name, bssid) in [("", HOME), ("bad\nname", HOME), ("Home", "--help"), ("Home", "02:00:00:00:00")] {
        assert!(RadioRequest::parse(&join_request(name, bssid, PASSWORD)).is_none());
    }
    let mut extra = join_request("Home", HOME, PASSWORD);
    extra["setting"]["device"] = json!("/org/freedesktop/NetworkManager/Devices/2");
    assert!(RadioRequest::parse(&extra).is_none());
    let mut flat = join_request("Home", HOME, PASSWORD);
    flat["setting"] = json!("Home");
    assert!(RadioRequest::parse(&flat).is_none());
}

#[test]
fn hidden_join_request_names_its_security_and_validates_the_rest() {
    let req = hidden("Back room", "wpa-psk");
    assert_eq!((req.service, req.target.as_deref()), (NM, Some("Back room")));
    let target = req.join.as_ref().unwrap();
    assert_eq!((target.hidden, target.bssid.as_str(), target.password()), (Some(HiddenSecurity::Psk), "", PASSWORD));
    assert_eq!(hidden("Lobby", "open").join.unwrap().password(), "");
    assert_eq!(hidden("Modern", "sae").join.unwrap().hidden, Some(HiddenSecurity::Wpa3));
    assert!(!format!("{req:?}").contains(PASSWORD));
    assert_eq!([hidden_security("open"), hidden_security("wpa-psk"), hidden_security("sae")],
               [Some(HiddenSecurity::Open), Some(HiddenSecurity::Psk), Some(HiddenSecurity::Wpa3)]);
    let raw_psk = "0123456789abcdef".repeat(4);
    assert!(valid_hidden_passphrase(HiddenSecurity::Psk, &raw_psk));
    assert!(!valid_hidden_passphrase(HiddenSecurity::Wpa3, &raw_psk), "SAE takes a password, not a raw key");
    assert!(!valid_hidden_passphrase(HiddenSecurity::Open, PASSWORD));
    for setting in [
        json!({"name":"Lobby","security":"open","password":PASSWORD}),
        json!({"name":"Lobby","security":"open","password":""}),
        json!({"name":"Back room","security":"wpa-psk"}),
        json!({"name":"Back room","security":"wpa-psk","password":"short"}),
        json!({"name":"Back room","security":"wpa-eap","password":PASSWORD}),
        json!({"name":"Back room","security":"none"}),
        json!({"name":"Back room","security":"wep","password":PASSWORD}),
        json!({"name":"","security":"open"}),
        json!({"name":"가".repeat(11),"security":"open"}),
        json!({"name":"bad\nname","security":"open"}),
        json!({"name":"Lobby","security":"open","bssid":HOME}),
        json!({"name":"Lobby"}),
        json!("Lobby"),
    ] {
        let request = hidden_setting(setting.clone());
        assert!(RadioRequest::parse(&request).is_none(), "{setting}");
        assert_eq!(invalid_radio(&request)["service"], "network");
    }
    // A scanned join never turns into a hidden one, nor the other way round.
    assert_eq!(join("Home", HOME).join.unwrap().hidden, None);
    let mut scanned_shape = hidden_setting(json!({"name":"Home","bssid":HOME,"password":PASSWORD}));
    assert!(RadioRequest::parse(&scanned_shape).is_none());
    scanned_shape["verb"] = json!("wifi-join-secure");
    assert!(RadioRequest::parse(&scanned_shape).is_some());
    for choice in ["sae", "wpa3"] {
        assert!(RadioRequest::parse(&hidden_request("Lab", choice, Some(&raw_psk))).is_none());
    }
    assert!(RadioRequest::parse(&hidden_request("Lab", "wpa-psk", Some(&raw_psk))).is_some());
    assert_eq!(hidden_key_management(HiddenSecurity::Psk, &[(1, 0, 0x400)]), Err("security-mismatch"));
    assert_eq!(hidden_key_management(HiddenSecurity::Psk, &[(1, 0, 0x500)]), Ok(Some("wpa-psk")));
}

#[test]
fn secret_is_redacted_from_debug_and_invalid_replies() {
    let req = join("Home", HOME);
    let debug = format!("{req:?}");
    assert!(!debug.contains(PASSWORD) && debug.contains("redacted"), "{debug}");
    let short = join_request("Home", HOME, "short");
    let reply = invalid_radio(&short).to_string();
    assert!(!reply.contains("short") && reply.contains("\"network\"") && reply.contains("invalid-action"));
    let reply = req.reply(false, "wrong-password", None).to_string();
    assert!(!reply.contains(PASSWORD));
}

#[test]
fn only_personal_networks_are_joined() {
    assert_eq!(key_management(0, 0x100), Ok("wpa-psk"));
    assert_eq!(key_management(0x100, 0), Ok("wpa-psk"), "WPA1-only personal");
    assert_eq!(key_management(0, 0x400), Ok("sae"));
    assert_eq!(key_management(0, 0x500), Ok("wpa-psk"), "WPA2/WPA3 transition");
    for (wpa, rsn) in [(0, 0), (0, 0x200), (0, 0x300), (0, 0x2000), (0, 0x800), (0x200, 0x100)] {
        assert_eq!(key_management(wpa, rsn), Err("unsupported-security"), "{wpa:#x} {rsn:#x}");
    }
    assert_eq!(failure(Some(7)), "wrong-password");
    assert_eq!(failure(Some(8)), "wrong-password");
    assert_eq!(failure(Some(11)), "auth-timeout");
    assert_eq!(failure(Some(36)), "join-failed");
    assert_eq!(failure(None), "join-failed");
}

#[test]
fn hidden_join_request_validates_name_security_and_password() {
    for (security, kind) in [("personal", HiddenSecurity::Personal), ("wpa3", HiddenSecurity::Wpa3), ("open", HiddenSecurity::Open)] {
        let req = hidden("숨은 연구실", security);
        assert_eq!(req.service, NM);
        assert_eq!(req.target.as_deref(), Some("숨은 연구실"));
        let target = req.join.as_ref().unwrap();
        assert_eq!(target.hidden, Some(kind));
        assert_eq!(target.bssid, "", "a hidden network has no scanned access point");
        assert_eq!(target.password(), if security == "open" { "" } else { PASSWORD });
    }
    assert!(RadioRequest::parse(&hidden_request("x".repeat(32).as_str(), "open", None)).is_some());
    for request in [
        hidden_request("Lab", "open", Some(PASSWORD)),
        hidden_request("Lab", "personal", None),
        hidden_request("Lab", "wpa3", None),
        hidden_request("Lab", "personal", Some("short")),
        hidden_request("Lab", "wpa3", Some("tab\tinside")),
        hidden_request("Lab", "wep", Some(PASSWORD)),
        hidden_request("Lab", "enterprise", Some(PASSWORD)),
        hidden_request("Lab", "", None),
        hidden_request("", "open", None),
        hidden_request("가".repeat(11).as_str(), "open", None),
        hidden_request("x".repeat(33).as_str(), "personal", Some(PASSWORD)),
        hidden_request("bad\nname", "open", None),
    ] {
        assert!(RadioRequest::parse(&request).is_none(), "{}", request["setting"]);
    }
    let mut extra = hidden_request("Lab", "open", None);
    extra["setting"]["bssid"] = json!(HOME);
    assert!(RadioRequest::parse(&extra).is_none());
    let mut flat = hidden_request("Lab", "open", None);
    flat["setting"] = json!("Lab");
    assert!(RadioRequest::parse(&flat).is_none());
    let short = hidden_request("Lab", "personal", Some("short"));
    let reply = invalid_radio(&short).to_string();
    assert!(!reply.contains("short") && reply.contains("\"network\"") && reply.contains("invalid-action"));
    let req = hidden("Lab", "personal");
    let debug = format!("{req:?}");
    assert!(!debug.contains(PASSWORD) && debug.contains("redacted"), "{debug}");
    assert!(!req.reply(false, "not-found", None).to_string().contains(PASSWORD));
}

#[test]
fn hidden_networks_take_key_management_from_the_choice() {
    use super::wifi_join::HiddenSecurity::{Open, Personal, Wpa3};
    // Usually NetworkManager sees no access point under a hidden name yet.
    assert_eq!(hidden_key_management(Personal, &[]), Ok(Some("wpa-psk")));
    assert_eq!(hidden_key_management(Wpa3, &[]), Ok(Some("sae")));
    assert_eq!(hidden_key_management(Open, &[]), Ok(None));
    // When it does, the scanned-network rule applies and must agree.
    assert_eq!(hidden_key_management(Personal, &[(1, 0, 0x400)]), Ok(Some("sae")), "WPA3-only");
    assert_eq!(hidden_key_management(Personal, &[(1, 0, 0x500)]), Ok(Some("wpa-psk")), "WPA2/WPA3 transition");
    assert_eq!(hidden_key_management(Personal, &[(1, 0, 0x400), (1, 0, 0x100)]), Ok(Some("wpa-psk")));
    assert_eq!(hidden_key_management(Personal, &[(1, 0, 0x100), (1, 0, 0x400)]), Ok(Some("wpa-psk")));
    assert_eq!(hidden_key_management(Wpa3, &[(1, 0, 0x500)]), Ok(Some("sae")));
    assert_eq!(hidden_key_management(Wpa3, &[(1, 0, 0x100)]), Err("security-mismatch"));
    assert_eq!(hidden_key_management(Open, &[(0, 0, 0)]), Ok(None));
    assert_eq!(hidden_key_management(Open, &[(1, 0, 0x100)]), Err("security-mismatch"));
    assert_eq!(hidden_key_management(Personal, &[(0, 0, 0)]), Err("security-mismatch"));
    for security in [Open, Personal, Wpa3] {
        for seen in [(1, 0, 0), (1, 0, 0x200), (1, 0x200, 0x100), (1, 0, 0x2000)] {
            assert_eq!(hidden_key_management(security, &[seen]), Err("unsupported-security"), "{security:?} {seen:?}");
        }
    }
    assert_eq!(hidden_key_management(Personal, &[(1, 0, 0x800)]), Err("unsupported-security"), "OWE");
    assert_eq!(failure(Some(53)), "not-found", "SSID_NOT_FOUND");
}

#[derive(Default)]
struct JoinState {
    mode: Mutex<&'static str>,
    created: AtomicBool,
    active: AtomicBool,
    adds: AtomicUsize,
    deletes: AtomicUsize,
    delete_fails: AtomicBool,
    received: Mutex<Option<(String, String, Vec<u8>, String, String)>>,
    attempt: Mutex<(String,String)>,
    foreign_created: AtomicBool,
    foreign_deletes: AtomicUsize,
    scan_fixture: AtomicBool,
    duplicate_point: AtomicBool,
    missing_profile: AtomicBool,
    ap_reads: ReadMeter,
    profile_reads: ReadMeter,
    /// (802-11-wireless.hidden, security group present, connection.autoconnect)
    shape: Mutex<Option<(Option<bool>, bool, Option<bool>)>>,
    second_device: AtomicBool,
}
impl JoinState {
    fn mode(&self) -> &'static str { *self.mode.lock().unwrap() }
}

#[derive(Default)]
struct ReadMeter { count: AtomicUsize, active: AtomicUsize, peak: AtomicUsize }
struct ReadGuard<'a>(&'a ReadMeter);
impl Drop for ReadGuard<'_> {
    fn drop(&mut self) { self.0.active.fetch_sub(1, Ordering::SeqCst); }
}
impl ReadMeter {
    async fn delay(&self, enabled: bool) {
        self.count.fetch_add(1, Ordering::SeqCst);
        let active = self.active.fetch_add(1, Ordering::SeqCst) + 1;
        self.peak.fetch_max(active, Ordering::SeqCst);
        let _guard = ReadGuard(self);
        if enabled { tokio::time::sleep(Duration::from_millis(12)).await; }
    }
    fn reset(&self) {
        assert_eq!(self.active.load(Ordering::SeqCst), 0);
        self.count.store(0, Ordering::SeqCst);
        self.peak.store(0, Ordering::SeqCst);
    }
}
const EXTRA_READS: usize = 24;
fn extra_point(i: usize) -> String { format!("/org/freedesktop/NetworkManager/AccessPoint/{}",100+i) }
fn extra_profile(i: usize) -> String { format!("/org/freedesktop/NetworkManager/Settings/{}",100+i) }

#[derive(Clone)]
struct FakeJoinNm(Arc<JoinState>);
#[zbus::interface(name = "org.freedesktop.NetworkManager")]
impl FakeJoinNm {
    #[zbus(property)] fn wireless_enabled(&self) -> bool { true }
    #[zbus(property)] fn wireless_hardware_enabled(&self) -> bool { true }
    #[zbus(property)] fn active_connections(&self) -> Vec<OwnedObjectPath> {
        if self.0.active.load(Ordering::SeqCst) { vec![path(NEW_ACTIVE)] } else { vec![] }
    }
    fn get_devices(&self) -> Vec<OwnedObjectPath> {
        if self.0.second_device.load(Ordering::SeqCst) { vec![path(FAKE_WIFI), path(SECOND_WIFI)] } else { vec![path(FAKE_WIFI)] }
    }
    #[zbus(out_args("path", "active_connection"))]
    async fn add_and_activate_connection(&self, #[zbus(connection)] conn: &zbus::Connection, settings: Settings,
                                         device: OwnedObjectPath, specific: OwnedObjectPath)
                                         -> zbus::fdo::Result<(OwnedObjectPath, OwnedObjectPath)> {
        let field = |group: &str, key: &str| settings.get(group).and_then(|g| g.get(key));
        let text = |group: &str, key: &str| field(group, key).and_then(|v| <&str>::try_from(v).ok()).unwrap_or("").to_owned();
        let ssid = field("802-11-wireless", "ssid").and_then(|v| match &**v {
            zbus::zvariant::Value::Array(a) => a.inner().iter().map(|b| u8::try_from(b).ok()).collect(),
            _ => None,
        }).unwrap_or_default();
        *self.0.received.lock().unwrap() = Some((text("802-11-wireless-security", "key-mgmt"),
            text("802-11-wireless-security", "psk"), ssid, device.to_string(), specific.to_string()));
        let flag = |group: &str, key: &str| field(group, key).and_then(|v| match &**v {
            zbus::zvariant::Value::Bool(b) => Some(*b),
            _ => None,
        });
        *self.0.shape.lock().unwrap() = Some((flag("802-11-wireless", "hidden"),
            settings.contains_key("802-11-wireless-security"), flag("connection", "autoconnect")));
        self.0.adds.fetch_add(1, Ordering::SeqCst);
        let uuid = text("connection","uuid");
        assert_eq!(uuid.len(),36);
        assert_ne!(uuid,FOREIGN_UUID);
        *self.0.attempt.lock().unwrap() = (text("connection","id"),uuid);
        if matches!(self.0.mode(),"reject-race" | "lost-race" | "late-race" | "foreign-return") {
            self.0.foreign_created.store(true,Ordering::SeqCst);
        }
        if matches!(self.0.mode(),"reject" | "reject-race") {
            return Err(zbus::fdo::Error::AccessDenied("refused".into()));
        }
        if self.0.mode() == "late-race" { std::future::pending::<()>().await; }
        if self.0.mode() == "foreign-return" {
            return Ok((path(FOREIGN_PROFILE),path(NEW_ACTIVE)));
        }
        self.0.created.store(true, Ordering::SeqCst);
        if self.0.mode() == "lost-race" {
            return Err(zbus::fdo::Error::Failed("reply lost after creating profile".into()));
        }
        match self.0.mode() {
            "ok" | "hidden-ok" => self.0.active.store(true, Ordering::SeqCst),
            // The handshake fails: the device reports FAILED / NO_SECRETS.
            "wrong" => conn.emit_signal(None::<zbus::names::BusName<'_>>, FAKE_WIFI, "org.freedesktop.NetworkManager.Device",
                                        "StateChanged", &(120u32, 50u32, 7u32)).await.map_err(|e| zbus::fdo::Error::Failed(e.to_string()))?,
            // No access point answers the probe: FAILED / SSID_NOT_FOUND.
            "missing" => conn.emit_signal(None::<zbus::names::BusName<'_>>, FAKE_WIFI, "org.freedesktop.NetworkManager.Device",
                                          "StateChanged", &(120u32, 50u32, 53u32)).await.map_err(|e| zbus::fdo::Error::Failed(e.to_string()))?,
            _ => (),
        }
        Ok((path(NEW_PROFILE), path(NEW_ACTIVE)))
    }
}
struct FakeJoinSettings(Arc<JoinState>);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Settings")]
impl FakeJoinSettings {
    fn list_connections(&self) -> Vec<OwnedObjectPath> {
        let mut paths = vec![path(FAKE_PROFILE)];
        if self.0.created.load(Ordering::SeqCst) { paths.push(path(NEW_PROFILE)); }
        if self.0.foreign_created.load(Ordering::SeqCst) { paths.push(path(FOREIGN_PROFILE)); }
        if self.0.scan_fixture.load(Ordering::SeqCst) {
            paths.extend((0..EXTRA_READS).map(|i| path(&extra_profile(i))));
            if self.0.missing_profile.load(Ordering::SeqCst) { paths.push(path("/org/freedesktop/NetworkManager/Settings/999")); }
        }
        paths
    }
}
fn wifi_settings(id: &str) -> Settings {
    let ssid = OwnedValue::try_from(zbus::zvariant::Value::from(id.as_bytes().to_vec())).unwrap();
    HashMap::from([
        ("connection".into(), HashMap::from([("id".into(), text(id)), ("type".into(), text("802-11-wireless"))])),
        ("802-11-wireless".into(), HashMap::from([("ssid".into(), ssid)])),
    ])
}
struct FakeSavedProfile(Arc<JoinState>, &'static str);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Settings.Connection")]
impl FakeSavedProfile {
    async fn get_settings(&self) -> Settings {
        self.0.profile_reads.delay(self.0.scan_fixture.load(Ordering::SeqCst)).await;
        wifi_settings(self.1)
    }
}
struct FakeNewProfile(Arc<JoinState>);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Settings.Connection")]
impl FakeNewProfile {
    fn get_settings(&self) -> Settings {
        let (name, uuid) = self.0.attempt.lock().unwrap().clone();
        let mut data = wifi_settings(&name);
        data.get_mut("connection").unwrap().insert("uuid".into(),text(&uuid));
        data
    }
    fn delete(&self) -> zbus::fdo::Result<()> {
        if self.0.delete_fails.load(Ordering::SeqCst) { return Err(zbus::fdo::Error::AccessDenied("test".into())); }
        self.0.deletes.fetch_add(1, Ordering::SeqCst);
        self.0.created.store(false, Ordering::SeqCst);
        self.0.active.store(false, Ordering::SeqCst);
        Ok(())
    }
}
struct FakeForeignProfile(Arc<JoinState>);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Settings.Connection")]
impl FakeForeignProfile {
    fn get_settings(&self) -> Settings {
        let mut data = wifi_settings("Home");
        data.get_mut("connection").unwrap().insert("uuid".into(),text(FOREIGN_UUID));
        data
    }
    fn delete(&self) {
        self.0.foreign_deletes.fetch_add(1,Ordering::SeqCst);
        self.0.foreign_created.store(false,Ordering::SeqCst);
    }
}
struct FakeJoinDevice(Arc<JoinState>);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Device")]
impl FakeJoinDevice {
    #[zbus(property)] fn device_type(&self) -> u32 { 2 }
    #[zbus(property)] fn state(&self) -> u32 { if self.0.active.load(Ordering::SeqCst) { 100 } else { 30 } }
    #[zbus(property)] fn active_connection(&self) -> OwnedObjectPath {
        path(if self.0.active.load(Ordering::SeqCst) { NEW_ACTIVE } else { "/" })
    }
    #[zbus(property)] fn state_reason(&self) -> (u32, u32) { if self.0.mode() == "gone" { (30, 11) } else { (30, 0) } }
}
struct FakeWireless(Arc<JoinState>);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Device.Wireless")]
impl FakeWireless {
    #[zbus(property)] fn access_points(&self) -> Vec<OwnedObjectPath> {
        let mut points: Vec<_> = POINTS.iter().map(|p| path(p.0)).collect();
        if self.0.scan_fixture.load(Ordering::SeqCst) {
            points.extend((0..EXTRA_READS).map(|i| path(&extra_point(i))));
        }
        if self.0.duplicate_point.load(Ordering::SeqCst) { points.push(path(POINTS[0].0)); }
        points
    }
}
struct FakePoint(&'static str, &'static str, u32, u32, u32, Arc<JoinState>);
#[zbus::interface(name = "org.freedesktop.NetworkManager.AccessPoint")]
impl FakePoint {
    #[zbus(property)] fn ssid(&self) -> Vec<u8> { self.0.as_bytes().to_vec() }
    #[zbus(property)] async fn hw_address(&self) -> String {
        self.5.ap_reads.delay(self.5.scan_fixture.load(Ordering::SeqCst)).await;
        self.1.into()
    }
    #[zbus(property)] fn flags(&self) -> u32 { self.2 }
    #[zbus(property)] fn wpa_flags(&self) -> u32 { self.3 }
    #[zbus(property)] fn rsn_flags(&self) -> u32 { self.4 }
}
struct FakeJoinActive(Arc<JoinState>);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Connection.Active")]
impl FakeJoinActive {
    #[zbus(property)] fn connection(&self) -> OwnedObjectPath { path(NEW_PROFILE) }
    #[zbus(property)] fn id(&self) -> String {
        // A hidden join activates under the name the user typed.
        if self.0.mode() == "hidden-ok" { self.0.attempt.lock().unwrap().0.clone() } else { "Home".into() }
    }
    #[zbus(property)] async fn state(&self) -> zbus::fdo::Result<u32> {
        // A NetworkManager that accepted the call but never answers this read.
        if self.0.mode() == "stall" { std::future::pending::<()>().await; }
        if self.0.active.load(Ordering::SeqCst) { return Ok(2); }
        match self.0.mode() {
            // The activation object disappears after a failure.
            "gone" => Err(zbus::fdo::Error::UnknownObject("gone".into())),
            _ => Ok(1),
        }
    }
}

async fn serve(bus: &PrivateBus, state: &Arc<JoinState>) -> zbus::Connection {
    let mut builder = zbus::connection::Builder::address(bus.address.as_str()).unwrap().name(NM).unwrap()
        .serve_at(NM_PATH, FakeJoinNm(state.clone())).unwrap()
        .serve_at(SETTINGS_PATH, FakeJoinSettings(state.clone())).unwrap()
        .serve_at(FAKE_PROFILE, FakeSavedProfile(state.clone(),"Saved WiFi")).unwrap()
        .serve_at(NEW_PROFILE, FakeNewProfile(state.clone())).unwrap()
        .serve_at(FOREIGN_PROFILE, FakeForeignProfile(state.clone())).unwrap()
        .serve_at(FAKE_WIFI, FakeJoinDevice(state.clone())).unwrap()
        .serve_at(FAKE_WIFI, FakeWireless(state.clone())).unwrap()
        .serve_at(SECOND_WIFI, FakeJoinDevice(state.clone())).unwrap()
        .serve_at(NEW_ACTIVE, FakeJoinActive(state.clone())).unwrap();
    for (p, ssid, hw, flags, wpa, rsn) in POINTS {
        builder = builder.serve_at(p, FakePoint(ssid, hw, flags, wpa, rsn, state.clone())).unwrap();
    }
    if state.scan_fixture.load(Ordering::SeqCst) {
        for i in 0..EXTRA_READS {
            builder = builder.serve_at(extra_point(i), FakePoint("Noise","02:00:00:00:00:88",1,0,0x100,state.clone())).unwrap()
                .serve_at(extra_profile(i), FakeSavedProfile(state.clone(),"Unrelated")).unwrap();
        }
    }
    builder.build().await.unwrap()
}

// Everything the daemon would publish for this request: the device record
// and the acknowledgement, exactly as written to stdout.
fn published(req: &RadioRequest, value: &Option<Value>, error: &str) -> String {
    format!("{}\n{}\n{:?}", record(NM, value.clone()), req.reply(error.is_empty(), error, value.as_ref()), req)
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wifi_join_activates_and_never_publishes_the_secret() {
    let bus = PrivateBus::start();
    let state = Arc::new(JoinState::default());
    *state.mode.lock().unwrap() = "ok";
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    let req = join("Home", HOME);
    let (value, error) = join_action(&client, &req).await;
    assert_eq!(error, "");
    let value_ref = value.as_ref().unwrap();
    assert_eq!(value_ref["wifi"]["name"], "Home");
    assert_eq!(value_ref["joinControl"], true);
    let (mgmt, psk, ssid, device, point) = state.received.lock().unwrap().clone().unwrap();
    assert_eq!((mgmt.as_str(), psk.as_str(), ssid.as_slice()), ("wpa-psk", PASSWORD, b"Home".as_slice()));
    assert_eq!((device.as_str(), point.as_str()), (FAKE_WIFI, POINTS[0].0));
    assert_eq!(state.deletes.load(Ordering::SeqCst), 0, "a joined network keeps its profile");
    assert!(!published(&req, &value, error).contains(PASSWORD));

    // WPA3-only networks use SAE; a saved network is never added twice.
    *state.mode.lock().unwrap() = "ok";
    state.active.store(false, Ordering::SeqCst);
    state.created.store(false, Ordering::SeqCst);
    assert_eq!(join_action(&client, &join("Modern", MODERN)).await.1, "unconfirmed",
               "the fixture's active connection belongs to another name");
    assert_eq!(state.received.lock().unwrap().as_ref().unwrap().0, "sae");
    let adds = state.adds.load(Ordering::SeqCst);
    assert_eq!(join_action(&client, &join("Saved WiFi", SAVED)).await.1, "profile-exists");
    assert_eq!(state.adds.load(Ordering::SeqCst), adds);
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wifi_join_wrong_password_removes_the_new_profile() {
    let bus = PrivateBus::start();
    let state = Arc::new(JoinState::default());
    *state.mode.lock().unwrap() = "wrong";
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    let req = join("Home", HOME);
    let (value, error) = join_action(&client, &req).await;
    assert_eq!(error, "wrong-password");
    assert_eq!(state.adds.load(Ordering::SeqCst), 1, "no automatic retry");
    assert_eq!(state.deletes.load(Ordering::SeqCst), 1);
    assert!(!state.created.load(Ordering::SeqCst), "no broken profile is left behind");
    assert_eq!(value.as_ref().unwrap()["wifi"]["name"], "");
    assert!(!published(&req, &value, error).contains(PASSWORD));

    // A deactivated attempt reads the device's own reason.
    *state.mode.lock().unwrap() = "gone";
    assert_eq!(join_action(&client, &join("Home", HOME)).await.1, "auth-timeout");
    assert_eq!(state.deletes.load(Ordering::SeqCst), 2);

    // If the profile cannot be deleted, say so instead of the plain failure.
    *state.mode.lock().unwrap() = "wrong";
    state.delete_fails.store(true, Ordering::SeqCst);
    let (_, error) = join_action(&client, &join("Home", HOME)).await;
    assert_eq!(error, "cleanup-failed");
    state.delete_fails.store(false, Ordering::SeqCst);
    state.created.store(false, Ordering::SeqCst);

    // NetworkManager refusing the call adds nothing and deletes nothing.
    *state.mode.lock().unwrap() = "reject";
    assert_eq!(join_action(&client, &join("Home", HOME)).await.1, "rejected");
    assert_eq!(state.deletes.load(Ordering::SeqCst), 2);
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wifi_join_refuses_unsupported_and_times_out_cleanly() {
    let bus = PrivateBus::start();
    let state = Arc::new(JoinState::default());
    *state.mode.lock().unwrap() = "hang";
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    for (name, bssid) in [("Corp", CORP), ("Old", OLD)] {
        assert_eq!(join_action(&client, &join(name, bssid)).await.1, "unsupported-security", "{name}");
    }
    assert_eq!(join_action(&client, &join("Home", "02:00:00:00:00:99")).await.1, "target-unavailable");
    assert_eq!(join_action(&client, &join("Other", HOME)).await.1, "target-unavailable", "BSSID and name must agree");
    assert_eq!(state.adds.load(Ordering::SeqCst), 0);

    let mut req = join("Home", HOME);
    req.expires = Instant::now() + CLEANUP_RESERVE + Duration::from_millis(800);
    let started = Instant::now();
    let (_, error) = join_action(&client, &req).await;
    assert_eq!(error, "timeout");
    assert!(started.elapsed() < CLEANUP_RESERVE, "cleanup fits in the reserved time");
    assert_eq!(state.deletes.load(Ordering::SeqCst), 1, "an unfinished activation is removed");
    let mut expired = join("Home", HOME);
    expired.expires = Instant::now() - Duration::from_secs(1);
    assert_eq!(join_action(&client, &expired).await.1, "expired");
    assert_eq!(state.adds.load(Ordering::SeqCst), 1);
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wifi_join_unanswered_state_read_still_expires_and_removes_the_profile() {
    let bus = PrivateBus::start();
    let state = Arc::new(JoinState::default());
    *state.mode.lock().unwrap() = "stall";
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    let mut req = join("Home", HOME);
    req.expires = Instant::now() + CLEANUP_RESERVE + Duration::from_millis(800);
    let started = Instant::now();
    // The request owns a deadline; one unanswered D-Bus read must not outlive
    // it and leave a profile holding the passphrase behind.
    let outcome = tokio::time::timeout(CLEANUP_RESERVE + Duration::from_secs(5), join_action(&client, &req)).await;
    let (_, error) = outcome.expect("join must end at its own deadline");
    assert_eq!(error, "timeout");
    assert!(started.elapsed() < CLEANUP_RESERVE + Duration::from_millis(800) + Duration::from_secs(1));
    assert_eq!(state.adds.load(Ordering::SeqCst), 1);
    assert_eq!(state.deletes.load(Ordering::SeqCst), 1, "the unfinished profile is removed");
    assert!(!state.created.load(Ordering::SeqCst));
}


#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wifi_join_bounded_parallel_target_and_profile_reads() {
    let bus = PrivateBus::start();
    let state = Arc::new(JoinState::default());
    state.scan_fixture.store(true, Ordering::SeqCst);
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    let owner = unique_owner(&client,NM).await.unwrap().unwrap();
    let req = join("Home",HOME);
    let target = req.join.as_ref().unwrap();
    let mut samples = [Vec::new(),Vec::new()];
    for round in 0..4 {
        for index in if round%2==0 {[0,1]} else {[1,0]} {
            state.ap_reads.reset();
            state.profile_reads.reset();
            let limit = if index==0 {1} else {8};
            let start=Instant::now();
            let result=wifi_join::inspect_for_test(&client,&owner,target,limit).await.unwrap();
            let elapsed=start.elapsed().as_secs_f64()*1000.0;
            assert_eq!(result,(FAKE_WIFI.to_owned(),POINTS[0].0.to_owned(),"wpa-psk",Vec::<OwnedObjectPath>::new(),1+EXTRA_READS));
            assert_eq!(state.ap_reads.count.load(Ordering::SeqCst),POINTS.len()+EXTRA_READS);
            assert_eq!(state.profile_reads.count.load(Ordering::SeqCst),1+EXTRA_READS);
            for meter in [&state.ap_reads,&state.profile_reads] {
                let peak=meter.peak.load(Ordering::SeqCst);
                assert!(peak<=limit,"{peak} > {limit}");
                if index==0 { assert_eq!(peak,1); } else { assert!(peak>1,"reads remained serial"); }
            }
            if round>0 {samples[index].push(elapsed);}
        }
    }
    println!("Wi-Fi preflight 29 AP / 25 profile reads: serial_ms={:?}, bounded_ms={:?}",samples[0],samples[1]);
    state.duplicate_point.store(true, Ordering::SeqCst);
    assert_eq!(wifi_join::inspect_for_test(&client,&owner,target,8).await.unwrap_err(),"ambiguous-target");
    state.duplicate_point.store(false, Ordering::SeqCst);
    state.missing_profile.store(true, Ordering::SeqCst);
    assert_eq!(wifi_join::inspect_for_test(&client,&owner,target,8).await.unwrap_err(),"unavailable");
    assert_eq!(state.adds.load(Ordering::SeqCst),0);
    assert_eq!(state.deletes.load(Ordering::SeqCst),0);
}


#[test]
fn wifi_join_attempt_uuid_is_v4_and_unique() {
    let mut values = std::collections::HashSet::new();
    for _ in 0..256 {
        let id=wifi_join::attempt_uuid().unwrap();
        assert_eq!(id.len(),36);
        for (i,b) in id.bytes().enumerate() {
            if [8,13,18,23].contains(&i) { assert_eq!(b,b'-'); }
            else { assert!(b.is_ascii_hexdigit() && !b.is_ascii_uppercase()); }
        }
        assert_eq!(id.as_bytes()[14],b'4');
        assert!(b"89ab".contains(&id.as_bytes()[19]));
        assert!(values.insert(id));
    }
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wifi_join_cleanup_never_deletes_concurrent_same_name_profile() {
    let bus=PrivateBus::start();
    let state=Arc::new(JoinState::default());
    let _server=serve(&bus,&state).await;
    let client=bus.client().await;
    for (mode,expected,deletes) in [("reject-race","rejected",0),
            ("lost-race","rejected",1),("foreign-return","cleanup-failed",1),
            ("late-race","cleanup-failed",1)] {
        state.foreign_created.store(false,Ordering::SeqCst);
        state.created.store(false,Ordering::SeqCst);
        state.active.store(false,Ordering::SeqCst);
        *state.mode.lock().unwrap()=mode;
        let mut req=join("Home",HOME);
        req.expires=Instant::now()+CLEANUP_RESERVE+Duration::from_millis(800);
        assert_eq!(join_action(&client,&req).await.1,expected,"{mode}");
        assert!(state.foreign_created.load(Ordering::SeqCst),"{mode}");
        assert_eq!(state.foreign_deletes.load(Ordering::SeqCst),0,"{mode}");
        assert_eq!(state.deletes.load(Ordering::SeqCst),deletes,"{mode}");
        assert!(!state.created.load(Ordering::SeqCst),"{mode}");
    }
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wifi_join_hidden_marks_the_profile_hidden_with_the_chosen_security() {
    let bus = PrivateBus::start();
    let state = Arc::new(JoinState::default());
    *state.mode.lock().unwrap() = "hidden-ok";
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    let reset = || {
        state.active.store(false, Ordering::SeqCst);
        state.created.store(false, Ordering::SeqCst);
        *state.shape.lock().unwrap() = None;
    };

    let req = hidden("숨은 연구실", "personal");
    let (value, error) = join_action(&client, &req).await;
    assert_eq!(error, "");
    let value_ref = value.as_ref().unwrap();
    assert_eq!(value_ref["wifi"]["name"], "숨은 연구실");
    assert_eq!(value_ref["hiddenJoinControl"], true);
    let (mgmt, psk, ssid, device, point) = state.received.lock().unwrap().clone().unwrap();
    assert_eq!((mgmt.as_str(), psk.as_str(), ssid.as_slice()), ("wpa-psk", PASSWORD, "숨은 연구실".as_bytes()));
    assert_eq!((device.as_str(), point.as_str()), (FAKE_WIFI, "/"), "NetworkManager probes; no scanned access point");
    assert_eq!(*state.shape.lock().unwrap(), Some((Some(true), true, None)), "hidden, secured, default autoconnect");
    assert_eq!(state.deletes.load(Ordering::SeqCst), 0, "a joined network keeps its profile");
    assert!(!published(&req, &value, error).contains(PASSWORD));

    // WPA3 forces SAE; a WPA3-only network NetworkManager already sees by
    // this name gets SAE from the scanned-network rule.
    reset();
    assert_eq!(join_action(&client, &hidden("Lab", "wpa3")).await.1, "");
    assert_eq!(state.received.lock().unwrap().as_ref().unwrap().0, "sae");
    reset();
    let raw_psk = "0123456789abcdef".repeat(4);
    let request = RadioRequest::parse(&hidden_request("Modern", "personal", Some(&raw_psk))).unwrap();
    let adds = state.adds.load(Ordering::SeqCst);
    assert_eq!(join_action(&client, &request).await.1, "security-mismatch");
    assert_eq!(state.adds.load(Ordering::SeqCst), adds);
    assert_eq!(join_action(&client, &hidden("Modern", "personal")).await.1, "");
    assert_eq!(state.received.lock().unwrap().as_ref().unwrap().0, "sae");

    // No password: no security group, and no automatic reconnection.
    reset();
    assert_eq!(join_action(&client, &hidden("Cafe", "open")).await.1, "");
    let (mgmt, psk, ..) = state.received.lock().unwrap().clone().unwrap();
    assert_eq!((mgmt.as_str(), psk.as_str()), ("", ""));
    assert_eq!(*state.shape.lock().unwrap(), Some((Some(true), false, Some(false))));

    // Refusals before anything is added.
    reset();
    let adds = state.adds.load(Ordering::SeqCst);
    for (name, security, expected) in [
        ("Saved WiFi", "personal", "profile-exists"),
        ("Saved WiFi", "open", "profile-exists"),
        ("Home", "wpa3", "security-mismatch"),
        ("Home", "open", "security-mismatch"),
        ("Corp", "personal", "unsupported-security"),
        ("Old", "open", "unsupported-security"),
    ] {
        assert_eq!(join_action(&client, &hidden(name, security)).await.1, expected, "{name} {security}");
    }
    state.second_device.store(true, Ordering::SeqCst);
    assert_eq!(join_action(&client, &hidden("Lab", "personal")).await.1, "ambiguous-device");
    state.second_device.store(false, Ordering::SeqCst);
    assert_eq!(state.adds.load(Ordering::SeqCst), adds);
    assert_eq!(state.deletes.load(Ordering::SeqCst), 0);
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_wifi_join_hidden_failure_removes_only_its_own_profile() {
    let bus = PrivateBus::start();
    let state = Arc::new(JoinState::default());
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    for (mode, security, expected, deletes) in [
        ("missing", "personal", "not-found", 1),
        ("missing", "open", "not-found", 2),
        ("wrong", "wpa3", "wrong-password", 3),
    ] {
        *state.mode.lock().unwrap() = mode;
        let req = hidden("Lab", security);
        let (value, error) = join_action(&client, &req).await;
        assert_eq!(error, expected, "{mode} {security}");
        assert_eq!(state.deletes.load(Ordering::SeqCst), deletes, "{mode} {security}");
        assert!(!state.created.load(Ordering::SeqCst), "no broken profile is left behind");
        assert!(!published(&req, &value, error).contains(PASSWORD));
    }
    assert_eq!(state.adds.load(Ordering::SeqCst), 3, "no automatic retry");

    // An unfinished activation is removed before the request expires.
    *state.mode.lock().unwrap() = "hang";
    let mut req = hidden("Lab", "personal");
    req.expires = Instant::now() + CLEANUP_RESERVE + Duration::from_millis(800);
    assert_eq!(join_action(&client, &req).await.1, "timeout");
    assert_eq!(state.deletes.load(Ordering::SeqCst), 4);

    // A same-name profile that someone else adds meanwhile is never deleted.
    for (mode, expected, deletes) in [("reject-race", "rejected", 4), ("lost-race", "rejected", 5)] {
        state.foreign_created.store(false, Ordering::SeqCst);
        state.created.store(false, Ordering::SeqCst);
        *state.mode.lock().unwrap() = mode;
        let mut req = hidden("Home", "personal");
        req.expires = Instant::now() + CLEANUP_RESERVE + Duration::from_millis(800);
        assert_eq!(join_action(&client, &req).await.1, expected, "{mode}");
        assert!(state.foreign_created.load(Ordering::SeqCst), "{mode}");
        assert_eq!(state.foreign_deletes.load(Ordering::SeqCst), 0, "{mode}");
        assert_eq!(state.deletes.load(Ordering::SeqCst), deletes, "{mode}");
        assert!(!state.created.load(Ordering::SeqCst), "{mode}");
    }
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_hidden_join_probes_by_name_and_cleans_up_like_a_scanned_join() {
    let bus = PrivateBus::start();
    let state = Arc::new(JoinState::default());
    *state.mode.lock().unwrap() = "ok";
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    // "Home" has no saved profile; it is joined without an access point.
    let req = hidden("Home", "wpa-psk");
    let (value, error) = join_action(&client, &req).await;
    assert_eq!(error, "");
    assert_eq!(value.as_ref().unwrap()["wifi"]["name"], "Home");
    assert_eq!(value.as_ref().unwrap()["hiddenJoinControl"], true);
    let (mgmt, psk, ssid, device, point) = state.received.lock().unwrap().clone().unwrap();
    assert_eq!((mgmt.as_str(), psk.as_str(), ssid.as_slice()), ("wpa-psk", PASSWORD, b"Home".as_slice()));
    assert_eq!((device.as_str(), point.as_str()), (FAKE_WIFI, "/"));
    assert_eq!(*state.shape.lock().unwrap(), Some((Some(true), true, None)));
    assert!(!published(&req, &value, error).contains(PASSWORD));

    // An open hidden network sends no security setting at all.
    state.active.store(false, Ordering::SeqCst);
    state.created.store(false, Ordering::SeqCst);
    // Home is known to require a password. Probe an unseen name for the open join.
    *state.mode.lock().unwrap() = "hidden-ok";
    assert_eq!(join_action(&client, &hidden("Lobby", "open")).await.1, "");
    let (mgmt, psk, ..) = state.received.lock().unwrap().clone().unwrap();
    assert_eq!((mgmt.as_str(), psk.as_str()), ("", ""));

    assert_eq!(*state.shape.lock().unwrap(), Some((Some(true), false, Some(false))));

    // A saved name is still refused, and a failed handshake removes the profile.
    let adds = state.adds.load(Ordering::SeqCst);
    assert_eq!(join_action(&client, &hidden("Saved WiFi", "sae")).await.1, "profile-exists");
    assert_eq!(state.adds.load(Ordering::SeqCst), adds);
    state.active.store(false, Ordering::SeqCst);
    state.created.store(false, Ordering::SeqCst);
    *state.mode.lock().unwrap() = "wrong";
    let deletes = state.deletes.load(Ordering::SeqCst);
    assert_eq!(join_action(&client, &hidden("Home", "wpa-psk")).await.1, "wrong-password");
    assert_eq!(state.deletes.load(Ordering::SeqCst), deletes + 1);
    assert!(!state.created.load(Ordering::SeqCst));
}
