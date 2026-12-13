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
