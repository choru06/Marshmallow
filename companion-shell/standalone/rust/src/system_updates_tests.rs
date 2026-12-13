// SPDX-License-Identifier: MIT
// System and firmware update status: package and device parsing, and an
// in-memory PackageKit and fwupd on a private dbus-daemon. Nothing here talks
// to the system bus, refreshes metadata or installs anything.
use super::*;
use std::sync::{Arc, Mutex};
use zbus::zvariant::Value as Variant;

fn owned(value: Variant<'_>) -> OwnedValue { OwnedValue::try_from(value).unwrap() }
fn fields<const N: usize>(entries: [(&str, Variant<'static>); N]) -> Fields {
    entries.into_iter().map(|(key, value)| (key.to_string(), owned(value))).collect()
}

#[test]
fn packages_are_counted_once_and_security_survives_severity_bits() {
    let mut tally = Tally::default();
    tally.add(5, "bash;5.2;x86_64;updates");
    tally.add(8, "openssl;3.0;x86_64;security");
    // PackageKit 1.2.6+ may put a severity in the upper 16 bits.
    tally.add(8 | (3 << 16), "linux;6.8;x86_64;security");
    tally.add(6, "openssl;3.0;x86_64;security");
    tally.add(7 | (8 << 16), "curl;8.5;x86_64;updates");
    // Unusable package IDs are not counted.
    tally.add(8, "");
    tally.add(8, "bad\nid");
    tally.add(8, &"x".repeat(1025));
    assert_eq!((tally.count(), tally.security()), (4, 2));
    assert!(security(8) && security(8 | (1 << 16)) && !security(26) && !security(8 << 16));
}

#[test]
fn firmware_devices_report_updatability_and_pending_restarts() {
    let plain = fields([("DeviceId", Variant::from("a1")), ("Flags", Variant::from(1u64 << 1))]);
    assert_eq!(device(&plain), Some(Device { id: "a1".into(), updatable: true, reboot: false }));
    let flagged = fields([("DeviceId", Variant::from("b2")), ("Flags", Variant::from((1u64 << 8) | 1))]);
    assert_eq!(device(&flagged), Some(Device { id: "b2".into(), updatable: false, reboot: true }));
    for state in [1u32, 4] {
        let pending = fields([("DeviceId", Variant::from("c3")), ("UpdateState", Variant::from(state))]);
        assert_eq!(device(&pending), Some(Device { id: "c3".into(), updatable: false, reboot: true }), "{state}");
    }
    let done = fields([("DeviceId", Variant::from("d4")), ("UpdateState", Variant::from(2u32)), ("Flags", Variant::from(2u32))]);
    // A wrongly typed flag field is ignored, not guessed.
    assert_eq!(device(&done), Some(Device { id: "d4".into(), updatable: false, reboot: false }));
    for bad in [fields([]), fields([("DeviceId", Variant::from(""))]), fields([("DeviceId", Variant::from(7u32))]),
                fields([("DeviceId", Variant::from("e\n5"))])] {
        assert_eq!(device(&bad), None);
    }
}

// ---- private bus fixtures --------------------------------------------------------

const FAKE_TRANSACTION: &str = "/org/freedesktop/PackageKit/1_abcdef";
const UPDATES: [(u32, &str); 5] = [
    (5, "bash;5.2;x86_64;updates"),
    (8, "openssl;3.0;x86_64;security"),
    (8 | (2 << 16), "linux;6.8;x86_64;security"),
    (6, "curl;8.5;x86_64;updates"),
    // Reported twice by a backend: counted once.
    (6, "curl;8.5;x86_64;updates"),
];

#[derive(Default)]
struct Calls(Mutex<Vec<String>>);
impl Calls {
    fn push(&self, call: String) { self.0.lock().unwrap().push(call); }
    fn taken(&self) -> Vec<String> { std::mem::take(&mut *self.0.lock().unwrap()) }
}

fn failed(error: zbus::Error) -> zbus::fdo::Error { zbus::fdo::Error::Failed(error.to_string()) }

struct FakeEngine { calls: Arc<Calls>, since: u32 }
#[zbus::interface(name = "org.freedesktop.PackageKit")]
impl FakeEngine {
    fn get_time_since_action(&self, role: u32) -> u32 {
        self.calls.push(format!("GetTimeSinceAction {role}"));
        self.since
    }
    fn create_transaction(&self) -> OwnedObjectPath {
        self.calls.push("CreateTransaction".into());
        OwnedObjectPath::try_from(FAKE_TRANSACTION).unwrap()
    }
}

struct FakeTransaction { calls: Arc<Calls>, mode: &'static str }
#[zbus::interface(name = "org.freedesktop.PackageKit.Transaction")]
impl FakeTransaction {
    fn set_hints(&self, hints: Vec<String>) { self.calls.push(format!("SetHints {}", hints.join(","))); }
    async fn get_updates(&self, #[zbus(connection)] conn: &zbus::Connection, filter: u64) -> zbus::fdo::Result<()> {
        self.calls.push(format!("GetUpdates {filter}"));
        // Accepted, but the backend never finishes.
        if self.mode == "stall" { return Ok(()); }
        for (info, id) in UPDATES {
            conn.emit_signal(None::<&str>, FAKE_TRANSACTION, TRANSACTION, "Package", &(info, id, "요약")).await.map_err(failed)?;
        }
        let exit = if self.mode == "failed" {
            conn.emit_signal(None::<&str>, FAKE_TRANSACTION, TRANSACTION, "ErrorCode", &(1u32, "no cache")).await.map_err(failed)?;
            2u32
        } else { 1u32 };
        conn.emit_signal(None::<&str>, FAKE_TRANSACTION, TRANSACTION, "Finished", &(exit, 12u32)).await.map_err(failed)?;
        Ok(())
    }
    fn cancel(&self) { self.calls.push("Cancel".into()); }
}

#[derive(zbus::DBusError, Debug)]
#[zbus(prefix = "org.freedesktop.fwupd")]
enum FakeFwupdError { #[zbus(error)] ZBus(zbus::Error), NothingToDo(String), NotSupported(String) }

const DEVICE_WITH_RELEASE: &str = "1111111111111111111111111111111111111111";
const DEVICE_CURRENT: &str = "2222222222222222222222222222222222222222";
const DEVICE_RESTART: &str = "3333333333333333333333333333333333333333";
const DEVICE_UNSUPPORTED: &str = "4444444444444444444444444444444444444444";

struct FakeFwupd { calls: Arc<Calls>, mode: &'static str }
#[zbus::interface(name = "org.freedesktop.fwupd")]
impl FakeFwupd {
    async fn get_devices(&self) -> Result<Vec<Fields>, FakeFwupdError> {
        self.calls.push("GetDevices".into());
        match self.mode {
            "stall" => std::future::pending::<()>().await,
            "none" => return Err(FakeFwupdError::NothingToDo("No detected devices".into())),
            "broken" => return Err(FakeFwupdError::NotSupported("broken".into())),
            _ => (),
        }
        Ok(vec![
            fields([("DeviceId", Variant::from(DEVICE_WITH_RELEASE)), ("Name", Variant::from("System Firmware")),
                     ("Flags", Variant::from(1u64 << 1))]),
            fields([("DeviceId", Variant::from(DEVICE_CURRENT)), ("Flags", Variant::from((1u64 << 1) | 1))]),
            // Not updatable here, but an earlier update waits for a restart.
            fields([("DeviceId", Variant::from(DEVICE_RESTART)), ("Flags", Variant::from(1u64 << 8))]),
            fields([("DeviceId", Variant::from(DEVICE_UNSUPPORTED)), ("Flags", Variant::from(1u64 << 1))]),
            fields([("Name", Variant::from("no identifier"))]),
        ])
    }
    fn get_upgrades(&self, device: String) -> Result<Vec<Fields>, FakeFwupdError> {
        self.calls.push(format!("GetUpgrades {device}"));
        match device.as_str() {
            DEVICE_WITH_RELEASE => Ok(vec![fields([("Version", Variant::from("1.2.3"))])]),
            DEVICE_CURRENT => Err(FakeFwupdError::NothingToDo("No upgrades".into())),
            _ => Err(FakeFwupdError::NotSupported("No metadata".into())),
        }
    }
}

async fn serve_packagekit(bus: &super::super::tests::PrivateBus, calls: &Arc<Calls>, since: u32, mode: &'static str) -> zbus::Connection {
    zbus::connection::Builder::address(bus.address.as_str()).unwrap().name(PACKAGEKIT).unwrap()
        .serve_at(PACKAGEKIT_PATH, FakeEngine { calls: calls.clone(), since }).unwrap()
        .serve_at(FAKE_TRANSACTION, FakeTransaction { calls: calls.clone(), mode }).unwrap()
        .build().await.unwrap()
}

async fn serve_fwupd(bus: &super::super::tests::PrivateBus, calls: &Arc<Calls>, mode: &'static str) -> zbus::Connection {
    zbus::connection::Builder::address(bus.address.as_str()).unwrap().name(FWUPD).unwrap()
        .serve_at(FWUPD_PATH, FakeFwupd { calls: calls.clone(), mode }).unwrap()
        .build().await.unwrap()
}

fn hints() -> String { format!("SetHints {}", HINTS.join(",")) }

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
async fn private_bus_system_updates_count_cached_packages_and_firmware_without_refreshing() {
    let bus = super::super::tests::PrivateBus::start();
    let (package_calls, firmware_calls) = (Arc::new(Calls::default()), Arc::new(Calls::default()));
    let _packagekit = serve_packagekit(&bus, &package_calls, 3600, "ok").await;
    let _fwupd = serve_fwupd(&bus, &firmware_calls, "ok").await;
    let client = bus.client().await;
    assert_eq!(read(&client, Duration::from_secs(5)).await, json!({
        "packages": {"state": "ok", "count": 4, "security": 2, "refreshedAgo": 3600},
        "firmware": {"state": "ok", "count": 1, "rebootPending": true},
    }));
    // Exactly these reads: no RefreshCache, download, install or metadata refresh.
    assert_eq!(package_calls.taken(), vec![format!("GetTimeSinceAction {ROLE_REFRESH_CACHE}"), "CreateTransaction".into(),
                                           hints(), format!("GetUpdates {FILTER_NONE}")]);
    let mut asked = firmware_calls.taken();
    asked.sort();
    assert_eq!(asked, vec!["GetDevices".to_string(), format!("GetUpgrades {DEVICE_WITH_RELEASE}"),
                           format!("GetUpgrades {DEVICE_CURRENT}"), format!("GetUpgrades {DEVICE_UNSUPPORTED}")]);
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
async fn private_bus_system_updates_absent_empty_and_failed_services_are_told_apart() {
    let bus = super::super::tests::PrivateBus::start();
    let client = bus.client().await;
    // Neither running nor activatable on this bus.
    assert_eq!(read(&client, Duration::from_secs(2)).await,
               json!({"packages": {"state": "absent"}, "firmware": {"state": "absent"}}));

    // Never refreshed: no age. No firmware devices at all.
    let bus = super::super::tests::PrivateBus::start();
    let (package_calls, firmware_calls) = (Arc::new(Calls::default()), Arc::new(Calls::default()));
    let _packagekit = serve_packagekit(&bus, &package_calls, u32::MAX, "ok").await;
    let _fwupd = serve_fwupd(&bus, &firmware_calls, "none").await;
    let client = bus.client().await;
    assert_eq!(read(&client, Duration::from_secs(5)).await, json!({
        "packages": {"state": "ok", "count": 4, "security": 2, "refreshedAgo": null},
        "firmware": {"state": "ok", "count": 0, "rebootPending": false},
    }));
    assert_eq!(firmware_calls.taken(), vec!["GetDevices".to_string()]);

    // A transaction that ends unsuccessfully, and a fwupd error that is not "nothing".
    let bus = super::super::tests::PrivateBus::start();
    let _packagekit = serve_packagekit(&bus, &package_calls, 60, "failed").await;
    let _fwupd = serve_fwupd(&bus, &firmware_calls, "broken").await;
    let client = bus.client().await;
    package_calls.taken();
    assert_eq!(read(&client, Duration::from_secs(5)).await,
               json!({"packages": {"state": "failed"}, "firmware": {"state": "failed"}}));
    assert!(!package_calls.taken().iter().any(|call| call == "Cancel"));
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
async fn private_bus_system_updates_time_out_and_cancel_their_own_read() {
    let bus = super::super::tests::PrivateBus::start();
    let (package_calls, firmware_calls) = (Arc::new(Calls::default()), Arc::new(Calls::default()));
    let _packagekit = serve_packagekit(&bus, &package_calls, 60, "stall").await;
    let _fwupd = serve_fwupd(&bus, &firmware_calls, "stall").await;
    let client = bus.client().await;
    let started = std::time::Instant::now();
    assert_eq!(read(&client, Duration::from_millis(400)).await,
               json!({"packages": {"state": "timeout"}, "firmware": {"state": "timeout"}}));
    assert!(started.elapsed() < Duration::from_secs(3), "{:?}", started.elapsed());
    assert_eq!(package_calls.taken(), vec![format!("GetTimeSinceAction {ROLE_REFRESH_CACHE}"), "CreateTransaction".into(),
                                           hints(), format!("GetUpdates {FILTER_NONE}"), "Cancel".into()]);
    assert_eq!(firmware_calls.taken(), vec!["GetDevices".to_string()]);
}
