// SPDX-License-Identifier: MIT
// VPN profile parsing and NetworkManager reason mapping. Nothing here talks
// to a bus, starts nmcli or reads plugin folders.
use super::*;

const UUID: &str = "0b3e1c2a-1d2f-4e5a-8b6c-7d8e9f0a1b2c";

fn openvpn(id: &str) -> Profile {
    profile_from(Some("vpn"), Some(id), Some(UUID), None, Some("org.freedesktop.NetworkManager.openvpn")).unwrap()
}

#[test]
fn uuids_are_hex_and_never_options() {
    assert!(valid_uuid(UUID));
    assert!(valid_uuid("0B3E1C2A1D2F4E5A8B6C7D8E9F0A1B2C"), "NetworkManager also accepts ungrouped UUIDs");
    for bad in ["", "-0b3e1c2a-1d2f-4e5a-8b6c-7d8e9f0a1b2", "0b3e1c2a-1d2f-4e5a-8b6c-7d8e9f0a1b2", "0b3e1c2a-1d2f-4e5a-8b6c-7d8e9f0a1b2g",
                "0b3e1c2a 1d2f 4e5a 8b6c 7d8e9f0a1b2c", "0b3e1c2a-1d2f-4e5a-8b6c-7d8e9f0a1b2c-", "--help",
                "0b3e1c2a1d2f-4e5a-8b6c-7d8e-9f0a1b2c"] {
        assert!(!valid_uuid(bad), "{bad:?}");
    }
}

#[test]
fn only_vpn_and_wireguard_profiles_are_listed() {
    let vpn = openvpn("회사 VPN");
    assert_eq!(vpn, Profile { uuid: UUID.into(), name: "회사 VPN".into(), kind: "openvpn".into(),
        service: Some("org.freedesktop.NetworkManager.openvpn".into()), autoconnect: true });
    let wg = profile_from(Some("wireguard"), Some("wg0"), Some(UUID), Some(false), None).unwrap();
    assert_eq!((wg.kind.as_str(), wg.service.as_deref(), wg.autoconnect), ("wireguard", None, false));
    // A short service type is the plugin name.
    let short = profile_from(Some("vpn"), Some("a"), Some(UUID), None, Some("openconnect")).unwrap();
    assert_eq!((short.kind.as_str(), short.service.as_deref()), ("openconnect", Some("org.freedesktop.NetworkManager.openconnect")));
    let foreign = profile_from(Some("vpn"), Some("a"), Some(UUID), None, Some("com.example.Tunnel")).unwrap();
    assert_eq!(foreign.kind, "vpn");
    for (kind, uuid, service) in [(Some("802-11-wireless"), Some(UUID), None), (Some("vpn"), Some(UUID), None),
                                  (Some("vpn"), Some(UUID), Some("")), (Some("vpn"), Some(UUID), Some("-x")),
                                  (Some("vpn"), Some(UUID), Some("a/b")), (None, Some(UUID), None),
                                  (Some("wireguard"), Some("x"), None), (Some("wireguard"), None, None)] {
        assert!(profile_from(kind, Some("n"), uuid, None, service).is_none(), "{kind:?} {uuid:?} {service:?}");
    }
}

#[test]
fn names_cannot_hide_or_reorder_text() {
    assert_eq!(display_name("a\u{202e}b\nc"), "a\u{fffd}b\u{fffd}c");
    assert_eq!(display_name(&"가".repeat(300)).chars().count(), 256);
    assert_eq!(openvpn("").name, "");
}

#[test]
fn plugin_name_files_and_installation() {
    let text = "[VPN Connection]\nname=openvpn\nservice = org.freedesktop.NetworkManager.openvpn\nprogram=/usr/lib/x\n\n[libnm]\nplugin=/x.so\n";
    assert_eq!(name_file_service(text).as_deref(), Some("org.freedesktop.NetworkManager.openvpn"));
    assert_eq!(name_file_service("[GNOME]\nservice=org.freedesktop.NetworkManager.x\n"), None);
    assert_eq!(name_file_service("[VPN Connection]\nname=x\n"), None);
    assert_eq!(name_file_service("[VPN Connection]\nservice=bad name\n"), None);
    let installed: BTreeSet<String> = ["org.freedesktop.NetworkManager.openvpn".to_owned()].into_iter().collect();
    let vpn = openvpn("x");
    assert_eq!(plugin_state(&vpn, Some(&installed)), "installed");
    assert_eq!(plugin_state(&vpn, Some(&BTreeSet::new())), "missing");
    assert_eq!(plugin_state(&vpn, None), "unknown");
    let wg = profile_from(Some("wireguard"), None, Some(UUID), None, None).unwrap();
    assert_eq!(plugin_state(&wg, None), "builtin");
}

#[test]
fn states_and_failure_reasons_have_stable_codes() {
    assert_eq!([None, Some(0), Some(1), Some(2), Some(3), Some(4)].map(active_state),
               ["inactive", "unknown", "activating", "activated", "deactivating", "inactive"]);
    assert_eq!((0..=8).map(vpn_state).collect::<Vec<_>>(),
               ["unknown", "prepare", "need-auth", "connect", "ip-config", "activated", "failed", "disconnected", "unknown"]);
    assert_eq!(failure_code(Some(9), "installed", "running"), "secrets-required");
    assert_eq!(failure_code(Some(9), "installed", "not-found"), "no-secret-agent");
    assert_eq!(failure_code(Some(9), "installed", "unknown"), "secrets-required");
    assert_eq!(failure_code(Some(10), "installed", "running"), "login-failed");
    assert_eq!(failure_code(Some(6), "installed", "running"), "timeout");
    assert_eq!(failure_code(Some(8), "missing", "running"), "plugin-missing");
    assert_eq!(failure_code(Some(7), "installed", "running"), "service-missing");
    assert_eq!(failure_code(Some(4), "installed", "running"), "service-failed");
    assert_eq!(failure_code(Some(5), "builtin", "running"), "ip-config-failed");
    assert_eq!(failure_code(Some(2), "builtin", "running"), "cancelled");
    assert_eq!(failure_code(Some(11), "builtin", "running"), "profile-missing");
    assert_eq!(failure_code(Some(12), "builtin", "running"), "dependency-failed");
    assert_eq!(failure_code(Some(3), "builtin", "running"), "device-failed");
    for reason in [None, Some(0), Some(1), Some(99)] {
        assert_eq!(failure_code(reason, "installed", "running"), "connect-failed");
    }
}

#[test]
fn activation_errors_are_mapped_by_name() {
    let nm = |name: &str| format!("org.freedesktop.NetworkManager.{name}");
    assert_eq!(activation_error(None, "installed"), "unconfirmed");
    assert_eq!(activation_error(Some(nm("PermissionDenied").as_str()), "installed"), "permission-denied");
    assert_eq!(activation_error(Some("org.freedesktop.DBus.Error.AccessDenied"), "installed"), "permission-denied");
    assert_eq!(activation_error(Some(nm("MissingPlugin").as_str()), "unknown"), "plugin-missing");
    assert_eq!(activation_error(Some(nm("ConnectionNotAvailable").as_str()), "missing"), "plugin-missing");
    assert_eq!(activation_error(Some(nm("ConnectionNotAvailable").as_str()), "installed"), "not-available");
    assert_eq!(activation_error(Some(nm("UnknownConnection").as_str()), "installed"), "profile-missing");
    assert_eq!(activation_error(Some(nm("UnknownDevice").as_str()), "installed"), "no-network");
    assert_eq!(activation_error(Some(nm("DependencyFailed").as_str()), "installed"), "dependency-failed");
    assert_eq!(activation_error(Some(nm("Failed").as_str()), "installed"), "rejected");
    for code in ["unconfirmed", "permission-denied", "plugin-missing", "not-available", "profile-missing", "no-network",
                 "dependency-failed", "rejected", "secrets-required", "no-secret-agent", "login-failed", "timeout",
                 "service-missing", "service-failed", "ip-config-failed", "cancelled", "device-failed", "disconnect-failed",
                 "invalid-uuid", "not-vpn", "unavailable", "import-kind", "import-path", "import-file-name",
                 "import-invalid", "import-failed", "import-unconfirmed", "nmcli-missing"] {
        assert_ne!(message(code), message("?"), "{code} needs its own message");
    }
}

#[test]
fn the_vpn_reason_wins_over_the_generic_one() {
    let mut progress = Progress::default();
    assert!(!progress.vpn(2, 1));
    assert_eq!(progress.vpn_state, Some(2));
    assert!(!progress.active(1, 0));
    assert!(progress.vpn(6, 10));
    assert!(progress.active(4, 3));
    assert_eq!(progress.reason(), Some(10));
    // VpnStateChanged with reason NONE does not hide the active reason.
    let mut progress = Progress::default();
    assert!(progress.vpn(7, 1));
    assert!(progress.active(4, 9));
    assert_eq!(progress.reason(), Some(9));
    assert_eq!(Progress::default().reason(), None);
}

#[test]
fn rows_show_live_state_and_default_route() {
    let vpn = openvpn("Office");
    let path = OwnedObjectPath::try_from("/org/freedesktop/NetworkManager/ActiveConnection/3").unwrap();
    let active = Active { path, state: 2, vpn_state: Some(5), default4: true, default6: false };
    assert_eq!(row(&vpn, Some(&active), "installed"), json!({"uuid": UUID, "name": "Office", "kind": "openvpn",
        "service": "org.freedesktop.NetworkManager.openvpn", "plugin": "installed", "autoconnect": true,
        "state": "activated", "vpnState": "activated", "defaultRoute": {"ipv4": true, "ipv6": false}}));
    let activating = Active { state: 1, vpn_state: Some(2), ..active.clone() };
    let value = row(&vpn, Some(&activating), "installed");
    assert_eq!((&value["state"], &value["vpnState"], &value["defaultRoute"]), (&json!("activating"), &json!("need-auth"), &Value::Null));
    let value = row(&vpn, None, "missing");
    assert_eq!((&value["state"], &value["vpnState"], &value["plugin"]), (&json!("inactive"), &Value::Null, &json!("missing")));

    let other = |name: &str, uuid: char| Profile { uuid: uuid.to_string().repeat(32), ..openvpn(name) };
    let mut rows = vec![(other("b", 'a'), None), (other("B", '1'), None), (other("z", 'c'), Some(activating)),
                        (other("y", 'd'), Some(active)), (other("A", 'e'), None)];
    sort_rows(&mut rows);
    let order: Vec<&str> = rows.iter().map(|(profile, _)| profile.name.as_str()).collect();
    assert_eq!(order, ["y", "z", "A", "B", "b"]);
}

#[test]
fn import_files_are_named_for_their_kind() {
    assert_eq!((import_kind("openvpn"), import_kind("wireguard"), import_kind("vpnc")), (Some("openvpn"), Some("wireguard"), None));
    for name in ["wg0.conf", "wg-home.conf", "a.conf", "123456789012345.conf"] { assert!(import_file_name("wireguard", name), "{name}"); }
    for name in ["wg0.ovpn", ".conf", "1234567890123456.conf", "w g.conf", "wg:0.conf", "집.conf", "wg0.CONF"] {
        assert!(!import_file_name("wireguard", name), "{name}");
    }
    for name in ["office.ovpn", "Office.OVPN", "client.conf", "회사.ovpn"] { assert!(import_file_name("openvpn", name), "{name}"); }
    for name in [".ovpn", "office.txt", "a\u{202e}nvpo.conf", "office"] { assert!(!import_file_name("openvpn", name), "{name}"); }
    assert!(!import_file_name("vpnc", "a.conf"));
    assert!(import_path_text("/home/user/내려받기/office.ovpn"));
    let long = format!("/{}", "a".repeat(4096));
    for path in ["", "relative/office.ovpn", "-o.ovpn", "/a\nb.ovpn", long.as_str()] {
        assert!(!import_path_text(path), "{path:?}");
    }
}

#[test]
fn the_imported_uuid_comes_from_nmcli_output() {
    let line = format!("Connection 'Office (new)' ({UUID}) successfully added.\n");
    assert_eq!(imported_uuid(&line).as_deref(), Some(UUID));
    assert_eq!(imported_uuid(&format!("Warning: x\n{line}")).as_deref(), Some(UUID));
    for bad in ["", "Connection 'a' (not-a-uuid) successfully added.", "Connection 'a' successfully added.",
                "Error: failed to import"] {
        assert_eq!(imported_uuid(bad), None, "{bad}");
    }
}

#[test]
fn only_known_secret_agents_count() {
    for comm in ["nm-applet", "gnome-shell", "kded6"] { assert!(known_agent(comm)); }
    for comm in ["", "nmcli", "nm-applet2", "NetworkManager"] { assert!(!known_agent(comm)); }
}
// SPDX-License-Identifier: MIT
// Saved VPN profiles: request parsing, plugin labels, failure reasons and an
// in-memory NetworkManager on a private dbus-daemon. Nothing here talks to the
// system bus or changes a real connection.
use super::*;
use super::tests::{path, text, PrivateBus};
use std::sync::{Arc, Mutex, atomic::{AtomicBool, AtomicU32, AtomicUsize, Ordering}};

const OVPN: &str = "/org/freedesktop/NetworkManager/Settings/21";
const WG: &str = "/org/freedesktop/NetworkManager/Settings/22";
const WIFI_PROFILE: &str = "/org/freedesktop/NetworkManager/Settings/23";
const OVPN_ACTIVE: &str = "/org/freedesktop/NetworkManager/ActiveConnection/21";
const WG_ACTIVE: &str = "/org/freedesktop/NetworkManager/ActiveConnection/22";
const OVPN_UUID: &str = "6f1d2c3e-0000-4000-8000-000000000021";
const WG_UUID: &str = "6f1d2c3e-0000-4000-8000-000000000022";
const WIFI_UUID: &str = "6f1d2c3e-0000-4000-8000-000000000023";
const UNKNOWN_UUID: &str = "6f1d2c3e-0000-4000-8000-000000000099";
// (profile, active object, uuid)
const PROFILES: [(&str, &str, &str); 2] = [(OVPN, OVPN_ACTIVE, OVPN_UUID), (WG, WG_ACTIVE, WG_UUID)];

fn vpn_request(verb: &str, uuid: &str) -> RadioRequest {
    RadioRequest::parse(&json!({"version":1,"kind":"device-action","requestId":3,"verb":verb,"setting":uuid})).unwrap()
}

fn settings(id: &str, uuid: &str, kind: &str, service: Option<&str>) -> Settings {
    let mut data: Settings = HashMap::from([("connection".into(), HashMap::from([
        ("id".into(), text(id)), ("uuid".into(), text(uuid)), ("type".into(), text(kind))]))]);
    if let Some(service) = service {
        data.insert("vpn".into(), HashMap::from([("service-type".into(), text(service))]));
    }
    data
}

#[test]
fn vpn_requests_are_typed_by_uuid_and_never_confirm_a_wifi_profile() {
    let req = vpn_request("vpn-connect", &OVPN_UUID.to_ascii_uppercase());
    assert_eq!((req.service, req.enabled, req.vpn), (NM, true, true));
    assert_eq!(req.target.as_deref(), Some(OVPN_UUID), "the UUID is normalized to lower case");
    assert!(req.expires > Instant::now() + vpn::CONNECT_TIMEOUT);
    let off = vpn_request("vpn-disconnect", WG_UUID);
    assert_eq!((off.enabled, off.vpn), (false, true));
    for setting in [json!("Home VPN"), json!(""), json!("6f1d2c3e-0000-4000-8000-00000000002"),
                    json!("6f1d2c3e-0000-4000-8000-0000000000zz"), json!("6f1d2c3e+0000-4000-8000-000000000021"),
                    json!(21), json!({"uuid": OVPN_UUID})] {
        let request = json!({"version":1,"kind":"device-action","requestId":3,"verb":"vpn-connect","setting":setting});
        assert!(RadioRequest::parse(&request).is_none(), "{setting}");
        assert_eq!(invalid_radio(&request)["service"], "network");
    }
    // A VPN success is confirmed by its own row, not by the Wi-Fi name.
    let reply = req.reply(true, "", Some(&json!({"wifi": null})));
    assert!(reply.get("confirmedProfile").is_none());
    assert!(vpn::confirmed(&json!({"vpnControl":true,"vpn":[{"uuid":OVPN_UUID,"state":"active"}]}), OVPN_UUID, true));
    assert!(!vpn::confirmed(&json!({"vpnControl":true,"vpn":[{"uuid":OVPN_UUID,"state":"activating"}]}), OVPN_UUID, true));
    assert!(!vpn::confirmed(&json!({"vpnControl":false,"vpn":null}), OVPN_UUID, false));
    assert!(vpn::confirmed(&json!({"vpnControl":true,"vpn":[{"uuid":OVPN_UUID,"state":"inactive"}]}), OVPN_UUID, false));
    assert!(!vpn::confirmed(&json!({"vpnControl":true,"vpn":[]}), OVPN_UUID, false), "a removed profile is not a disconnect");
}

#[test]
fn vpn_plugins_states_and_failure_reasons_are_named_conservatively() {
    let plugin = |service: &str| vpn::kind(&settings("x", OVPN_UUID, "vpn", Some(service)));
    assert_eq!(plugin("org.freedesktop.NetworkManager.openvpn").as_deref(), Some("openvpn"));
    assert_eq!(plugin("org.freedesktop.NetworkManager.strongswan").as_deref(), Some("strongswan"));
    assert_eq!(plugin("openconnect").as_deref(), Some("openconnect"));
    assert_eq!(plugin("org.example.Vendor VPN").as_deref(), Some("other"));
    assert_eq!(plugin("").as_deref(), Some("other"));
    assert_eq!(vpn::kind(&settings("x", WG_UUID, "wireguard", None)).as_deref(), Some("wireguard"));
    assert_eq!(vpn::kind(&settings("x", WIFI_UUID, "802-11-wireless", None)), None);
    assert_eq!(vpn::kind(&HashMap::new()), None);
    assert_eq!([0, 1, 2, 3, 4].map(|s| vpn::state_name(Some(s))), ["inactive", "activating", "active", "deactivating", "inactive"]);
    assert_eq!(vpn::state_name(None), "inactive");
    assert_eq!([9, 10, 6, 4, 7, 8, 12, 2, 0].map(|r| vpn::failure(Some(r))),
        ["no-secrets", "login-failed", "vpn-timeout", "service-failed", "service-failed", "service-failed",
         "dependency-failed", "vpn-failed", "vpn-failed"]);
    assert_eq!(vpn::failure(None), "vpn-failed");
    assert!(vpn::valid_uuid(OVPN_UUID) && vpn::valid_uuid(&OVPN_UUID.to_ascii_uppercase()));
    assert!(!vpn::valid_uuid(&format!("{OVPN_UUID}0")) && !vpn::valid_uuid("--help"));
}

#[test]
fn saved_profile_changes_refresh_the_network_record() {
    let added = Message::signal(SETTINGS_PATH, SETTINGS, "NewConnection").unwrap().build(&(path(OVPN),)).unwrap();
    let removed = Message::signal(SETTINGS_PATH, SETTINGS, "ConnectionRemoved").unwrap().build(&(path(OVPN),)).unwrap();
    let updated = Message::signal(OVPN, "org.freedesktop.NetworkManager.Settings.Connection", "Updated").unwrap().build(&()).unwrap();
    for message in [&added, &removed, &updated] {
        assert!(relevant(NM, message));
        assert!(!relevant(BLUEZ, message));
    }
    let other = Message::signal(SETTINGS_PATH, "org.example.Other", "NewConnection").unwrap().build(&(path(OVPN),)).unwrap();
    assert!(!relevant(NM, &other));
}

#[derive(Default)]
struct VpnState {
    mode: Mutex<&'static str>,
    // NMActiveConnectionState of each profile; 0 means no active object.
    states: [AtomicU32; 2],
    activations: AtomicUsize,
    deactivations: AtomicUsize,
    list_fails: AtomicBool,
}
impl VpnState {
    fn mode(&self) -> &'static str { *self.mode.lock().unwrap() }
    fn set(&self, mode: &'static str) { *self.mode.lock().unwrap() = mode; }
}

struct FakeVpnNm(Arc<VpnState>);
#[zbus::interface(name = "org.freedesktop.NetworkManager")]
impl FakeVpnNm {
    #[zbus(property)] fn wireless_enabled(&self) -> bool { true }
    #[zbus(property)] fn wireless_hardware_enabled(&self) -> bool { true }
    #[zbus(property)] fn active_connections(&self) -> Vec<OwnedObjectPath> {
        PROFILES.iter().enumerate().filter(|(index, _)| self.0.states[*index].load(Ordering::SeqCst) != 0)
            .map(|(_, profile)| path(profile.1)).collect()
    }
    // A wired-only machine: no Wi-Fi device at all.
    fn get_devices(&self) -> Vec<OwnedObjectPath> { Vec::new() }
    async fn activate_connection(&self, #[zbus(connection)] conn: &zbus::Connection, connection: OwnedObjectPath,
                                 device: OwnedObjectPath, specific: OwnedObjectPath) -> zbus::fdo::Result<OwnedObjectPath> {
        if device.as_str() != "/" || specific.as_str() != "/" {
            return Err(zbus::fdo::Error::InvalidArgs("unexpected device".into()));
        }
        let Some(index) = PROFILES.iter().position(|profile| profile.0 == connection.as_str()) else {
            return Err(zbus::fdo::Error::InvalidArgs("not a VPN profile".into()));
        };
        self.0.activations.fetch_add(1, Ordering::SeqCst);
        let active = PROFILES[index].1;
        match self.0.mode() {
            "refuse" => return Err(zbus::fdo::Error::AccessDenied("refused".into())),
            "hang" => self.0.states[index].store(1, Ordering::SeqCst),
            // The plugin asked for a password and no secret agent answered.
            "secrets" => {
                self.0.states[index].store(0, Ordering::SeqCst);
                conn.emit_signal(None::<zbus::names::BusName<'_>>, active, ACTIVE_CONNECTION, "StateChanged", &(4u32, 9u32))
                    .await.map_err(|e| zbus::fdo::Error::Failed(e.to_string()))?;
            }
            _ => self.0.states[index].store(2, Ordering::SeqCst),
        }
        Ok(path(active))
    }
    fn deactivate_connection(&self, active: OwnedObjectPath) -> zbus::fdo::Result<()> {
        let Some(index) = PROFILES.iter().position(|profile| profile.1 == active.as_str()) else {
            return Err(zbus::fdo::Error::InvalidArgs("unknown active connection".into()));
        };
        self.0.deactivations.fetch_add(1, Ordering::SeqCst);
        self.0.states[index].store(0, Ordering::SeqCst);
        Ok(())
    }
}
struct FakeVpnSettings(Arc<VpnState>);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Settings")]
impl FakeVpnSettings {
    fn list_connections(&self) -> zbus::fdo::Result<Vec<OwnedObjectPath>> {
        if self.0.list_fails.load(Ordering::SeqCst) { return Err(zbus::fdo::Error::Failed("test".into())); }
        Ok(vec![path(WIFI_PROFILE), path(WG), path(OVPN)])
    }
    fn get_connection_by_uuid(&self, uuid: String) -> zbus::fdo::Result<OwnedObjectPath> {
        match uuid.as_str() {
            OVPN_UUID => Ok(path(OVPN)),
            WG_UUID => Ok(path(WG)),
            WIFI_UUID => Ok(path(WIFI_PROFILE)),
            _ => Err(zbus::fdo::Error::Failed("No connection with the UUID was found.".into())),
        }
    }
}
struct FakeVpnProfile(&'static str, &'static str, &'static str, Option<&'static str>);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Settings.Connection")]
impl FakeVpnProfile {
    fn get_settings(&self) -> Settings { settings(self.0, self.1, self.2, self.3) }
}
struct FakeVpnActive(Arc<VpnState>, usize);
#[zbus::interface(name = "org.freedesktop.NetworkManager.Connection.Active")]
impl FakeVpnActive {
    #[zbus(property)] fn connection(&self) -> OwnedObjectPath { path(PROFILES[self.1].0) }
    #[zbus(property)] fn state(&self) -> zbus::fdo::Result<u32> {
        match self.0.states[self.1].load(Ordering::SeqCst) {
            0 => Err(zbus::fdo::Error::UnknownObject("gone".into())),
            state => Ok(state),
        }
    }
}

async fn serve(bus: &PrivateBus, state: &Arc<VpnState>) -> zbus::Connection {
    zbus::connection::Builder::address(bus.address.as_str()).unwrap().name(NM).unwrap()
        .serve_at(NM_PATH, FakeVpnNm(state.clone())).unwrap()
        .serve_at(SETTINGS_PATH, FakeVpnSettings(state.clone())).unwrap()
        .serve_at(OVPN, FakeVpnProfile("Home OpenVPN", OVPN_UUID, "vpn", Some("org.freedesktop.NetworkManager.openvpn"))).unwrap()
        .serve_at(WG, FakeVpnProfile("office WireGuard", WG_UUID, "wireguard", None)).unwrap()
        .serve_at(WIFI_PROFILE, FakeVpnProfile("Cafe", WIFI_UUID, "802-11-wireless", None)).unwrap()
        .serve_at(OVPN_ACTIVE, FakeVpnActive(state.clone(), 0)).unwrap()
        .serve_at(WG_ACTIVE, FakeVpnActive(state.clone(), 1)).unwrap()
        .build().await.unwrap()
}

fn row<'a>(value: &'a Option<Value>, uuid: &str) -> &'a Value {
    value.as_ref().unwrap()["vpn"].as_array().unwrap().iter().find(|row| row["uuid"] == uuid).unwrap()
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_vpn_profiles_list_connect_and_disconnect() {
    let bus = PrivateBus::start();
    let state = Arc::new(VpnState::default());
    state.set("ok");
    state.states[1].store(2, Ordering::SeqCst);
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;
    let owner = unique_owner(&client, NM).await.unwrap().unwrap();
    // Name order ignores case; the Wi-Fi profile is not a VPN.
    assert_eq!(json!(vpn::list_with_limit(&client, &owner, 1).await.unwrap()), json!([
        {"uuid": OVPN_UUID, "name": "Home OpenVPN", "kind": "openvpn", "state": "inactive"},
        {"uuid": WG_UUID, "name": "office WireGuard", "kind": "wireguard", "state": "active"},
    ]));
    let value = match read_service(&client, NM).await { Reading::Ready(value) => value, other => panic!("{other:?}") };
    assert_eq!(value["vpnControl"], true);
    assert_eq!(value["wifi"], Value::Null, "VPN control does not need a Wi-Fi device");
    assert_eq!(value["vpn"].as_array().unwrap().len(), 2);

    let req = vpn_request("vpn-connect", OVPN_UUID);
    let (value, error) = radio_action(&client, &req).await;
    assert_eq!(error, "");
    assert_eq!(row(&value, OVPN_UUID)["state"], "active");
    assert_eq!(state.activations.load(Ordering::SeqCst), 1);
    assert!(req.reply(true, error, value.as_ref()).get("confirmedProfile").is_none());
    assert_eq!(radio_action(&client, &req).await.1, "", "already connected");
    assert_eq!(state.activations.load(Ordering::SeqCst), 1, "an active profile is never activated again");

    let (value, error) = radio_action(&client, &vpn_request("vpn-disconnect", OVPN_UUID)).await;
    assert_eq!(error, "");
    assert_eq!(row(&value, OVPN_UUID)["state"], "inactive");
    assert_eq!(row(&value, WG_UUID)["state"], "active", "only the chosen profile is touched");
    assert_eq!(state.deactivations.load(Ordering::SeqCst), 1);
    assert_eq!(radio_action(&client, &vpn_request("vpn-disconnect", OVPN_UUID)).await.1, "");
    assert_eq!(state.deactivations.load(Ordering::SeqCst), 1, "nothing to deactivate");

    for uuid in [UNKNOWN_UUID, WIFI_UUID] {
        assert_eq!(radio_action(&client, &vpn_request("vpn-connect", uuid)).await.1, "target-unavailable", "{uuid}");
        assert_eq!(radio_action(&client, &vpn_request("vpn-disconnect", uuid)).await.1, "target-unavailable", "{uuid}");
    }
    assert_eq!(state.activations.load(Ordering::SeqCst), 1);
    assert_eq!(state.deactivations.load(Ordering::SeqCst), 1);

    // An unreadable profile list hides VPN control but keeps the network record.
    state.list_fails.store(true, Ordering::SeqCst);
    let value = match read_service(&client, NM).await { Reading::Ready(value) => value, other => panic!("{other:?}") };
    assert_eq!((value["vpnControl"].clone(), value["vpn"].clone()), (json!(false), Value::Null));
    assert_eq!(value["radioControl"], false);
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_vpn_failures_name_the_reason_and_leave_pending_attempts_alone() {
    let bus = PrivateBus::start();
    let state = Arc::new(VpnState::default());
    let _server = serve(&bus, &state).await;
    let client = bus.client().await;

    state.set("secrets");
    let (value, error) = radio_action(&client, &vpn_request("vpn-connect", OVPN_UUID)).await;
    assert_eq!(error, "no-secrets");
    assert_eq!(row(&value, OVPN_UUID)["state"], "inactive");

    state.set("refuse");
    assert_eq!(radio_action(&client, &vpn_request("vpn-connect", OVPN_UUID)).await.1, "rejected");
    assert_eq!(state.activations.load(Ordering::SeqCst), 2, "no automatic retry");

    // A stalled attempt (a secret agent may be waiting for the user) ends the
    // request at its deadline but is not cancelled behind the user's back.
    state.set("hang");
    let mut req = vpn_request("vpn-connect", WG_UUID);
    req.expires = Instant::now() + vpn::REFRESH_RESERVE + Duration::from_millis(600);
    let started = Instant::now();
    let (value, error) = radio_action(&client, &req).await;
    assert_eq!(error, "timeout");
    assert!(started.elapsed() < Duration::from_millis(600) + Duration::from_secs(3), "{:?}", started.elapsed());
    assert_eq!(row(&value, WG_UUID)["state"], "activating");
    assert_eq!(state.deactivations.load(Ordering::SeqCst), 0);
    // A second tap waits for the same attempt instead of restarting it.
    let mut again = vpn_request("vpn-connect", WG_UUID);
    again.expires = Instant::now() + vpn::REFRESH_RESERVE + Duration::from_millis(300);
    assert_eq!(radio_action(&client, &again).await.1, "timeout");
    assert_eq!(state.activations.load(Ordering::SeqCst), 3);
    // The user can still cancel it.
    let (value, error) = radio_action(&client, &vpn_request("vpn-disconnect", WG_UUID)).await;
    assert_eq!(error, "");
    assert_eq!(row(&value, WG_UUID)["state"], "inactive");
    assert_eq!(state.deactivations.load(Ordering::SeqCst), 1);

    let mut expired = vpn_request("vpn-connect", OVPN_UUID);
    expired.expires = Instant::now() - Duration::from_secs(1);
    assert_eq!(radio_action(&client, &expired).await.1, "expired");
    assert_eq!(state.activations.load(Ordering::SeqCst), 3);
}
