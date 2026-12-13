// SPDX-License-Identifier: MIT
use super::*;
use zbus::zvariant::Value as Variant;

fn own<'a>(value: impl Into<Variant<'a>>) -> OwnedValue { value.into().try_to_owned().unwrap() }
fn fields(rows: Vec<(&str, OwnedValue)>) -> Fields { rows.into_iter().map(|(key, value)| (key.to_owned(), value)).collect() }
fn rows(list: &[(u32, &str)]) -> Vec<(u32, String)> { list.iter().map(|(info, id)| (*info, id.to_string())).collect() }

#[test]
fn bus_errors_are_told_apart() {
    for name in ["org.freedesktop.DBus.Error.ServiceUnknown", "org.freedesktop.DBus.Error.NameHasNoOwner",
                 "org.freedesktop.DBus.Error.UnknownInterface", "org.freedesktop.DBus.Error.Spawn.ServiceNotFound"] {
        assert_eq!(failure_named(name), Failure::Unavailable, "{name}");
    }
    for name in ["org.freedesktop.DBus.Error.AccessDenied", "org.freedesktop.fwupd.AuthFailed",
                 "org.freedesktop.fwupd.PermissionDenied", "org.freedesktop.PackageKit.Transaction.NotAuthorized",
                 "org.freedesktop.DBus.Error.InteractiveAuthorizationRequired"] {
        assert_eq!(failure_named(name), Failure::PermissionDenied, "{name}");
    }
    for name in ["org.freedesktop.DBus.Error.NoReply", "org.freedesktop.DBus.Error.Timeout"] {
        assert_eq!(failure_named(name), Failure::Timeout, "{name}");
    }
    for name in ["org.freedesktop.DBus.Error.Spawn.ChildExited", "org.freedesktop.fwupd.Internal", ""] {
        assert_eq!(failure_named(name), Failure::Failed(None), "{name}");
    }
    assert_eq!(failure(&zbus::Error::Failure("x".into())), Failure::Failed(None));
    assert!(!nothing_to_do(&zbus::Error::Failure("org.freedesktop.fwupd.NothingToDo".into())));
    assert_eq!(Failure::Timeout.value(), json!({"state": "timeout"}));
    assert_eq!(Failure::Failed(Some(18)).value(), json!({"state": "failed", "serviceError": 18}));
    assert_eq!(Failure::Failed(None).value(), json!({"state": "failed"}));
}

#[test]
fn package_ids_report_name_version_and_kind_but_never_the_repository() {
    assert_eq!(update(8, "openssl;3.2.2-1.fc41;x86_64;updates"), Some(Update {
        name: "openssl".into(), version: "3.2.2-1.fc41".into(), arch: Some("x86_64".into()), kind: "security", severity: None }));
    // Severity in the high 16 bits (PackageKit 1.2.4 and later).
    assert_eq!(update(6 | (7 << 16), "kernel;6.8.1;;"), Some(Update {
        name: "kernel".into(), version: "6.8.1".into(), arch: None, kind: "bugfix", severity: Some("important") }));
    assert_eq!(update(26 | (26 << 16), "a;1;all;x").map(|u| (u.kind, u.severity)), Some(("critical", Some("critical"))));
    for (info, kind) in [(0, "other"), (2, "other"), (3, "low"), (4, "enhancement"), (5, "normal"), (9, "blocked")] {
        assert_eq!(update(info, "a;1;all;x").unwrap().kind, kind);
    }
    for bad in ["", "a;1;x86_64", "a;1;x86_64;r;extra", ";1;x86_64;r", "a;;x86_64;r", "a\u{202e}b;1;x;r", "a;1\u{7}2;x;r",
                &format!("{};1;x;r", "n".repeat(257))] {
        assert_eq!(update(5, bad), None, "{bad:?}");
    }
}

#[test]
fn updates_are_counted_ordered_and_bounded() {
    let value = listing(&rows(&[(4, "zlib;2;x;r"), (8, "bash;5;x;r"), (9, "held;1;x;r"), (6, "awk;1;x;r"),
                                (8, "bash;5;x;r"), (5, "bad;;x;r")]));
    assert_eq!(value, json!({"state": "updates-available", "count": 3, "kinds": {"blocked": 1, "bugfix": 1, "enhancement": 1, "security": 1},
        "updates": [
            {"name": "bash", "version": "5", "arch": "x", "kind": "security", "severity": null},
            {"name": "awk", "version": "1", "arch": "x", "kind": "bugfix", "severity": null},
            {"name": "zlib", "version": "2", "arch": "x", "kind": "enhancement", "severity": null},
            {"name": "held", "version": "1", "arch": "x", "kind": "blocked", "severity": null}],
        "truncated": false, "skipped": 1}));
    // No rows is an answer of its own, unlike a failure; a held update alone is not one to apply.
    assert_eq!(listing(&[])["state"], "up-to-date");
    assert_eq!(listing(&rows(&[(9, "held;1;x;r")]))["state"], "up-to-date");
    let many: Vec<(u32, String)> = (0..MAX_ROWS + 5).map(|i| (if i == MAX_ROWS + 4 { 8 } else { 5 }, format!("p{i:04};1;x;r"))).collect();
    let value = listing(&many);
    assert_eq!((value["count"].as_u64(), value["truncated"].as_bool()), (Some(MAX_ROWS as u64 + 5), Some(true)));
    assert_eq!(value["updates"].as_array().unwrap().len(), MAX_ROWS);
    // The one security update survives the cut.
    assert_eq!(value["updates"][0]["name"], format!("p{:04}", MAX_ROWS + 4));
}

#[test]
fn a_transaction_ends_only_on_its_own_signals() {
    let mut done = Transaction::default();
    assert_eq!(done.step(Event::Package(8, "a;1;x;r".into())), None);
    assert_eq!(done.step(Event::Finished(EXIT_SUCCESS)), Some(Ok(rows(&[(8, "a;1;x;r")]))));
    let mut failed = Transaction::default();
    assert_eq!(failed.step(Event::ErrorCode(18)), None);
    assert_eq!(failed.step(Event::ErrorCode(4)), None);
    assert_eq!(failed.step(Event::Finished(2)), Some(Err(Failure::Failed(Some(18)))));
    // An error is never a success, whatever the exit code says.
    let mut contradictory = Transaction::default();
    contradictory.step(Event::ErrorCode(7));
    assert_eq!(contradictory.step(Event::Finished(EXIT_SUCCESS)), Some(Err(Failure::Failed(Some(7)))));
    for end in [Event::Finished(3), Event::Destroy] {
        assert_eq!(Transaction::default().step(end), Some(Err(Failure::Failed(None))));
    }
    let mut flooded = Transaction::default();
    for _ in 0..=MAX_COLLECTED { flooded.step(Event::Package(5, "a;1;x;r".into())); }
    assert_eq!(flooded.rows.len(), MAX_COLLECTED);
    assert_eq!(flooded.step(Event::Finished(EXIT_SUCCESS)), Some(Err(Failure::Failed(None))));
}

#[test]
fn package_service_details_are_validated() {
    let meta = fields(vec![("BackendName", own("dnf")), ("VersionMajor", own(1u32)), ("VersionMinor", own(2u32)),
                           ("VersionMicro", own(8u32)), ("DistroId", own("fedora;41;x86_64"))]);
    let offline = fields(vec![("UpdatePrepared", own(true)), ("UpdateTriggered", own(true)), ("UpgradePrepared", own(false)),
                              ("UpgradeTriggered", own(false)), ("TriggerAction", own("reboot"))]);
    let value = packages_value(&meta, Some(3600), Some(&offline), &rows(&[(8, "a;1;x;r")]));
    assert_eq!((&value["backend"], &value["version"], &value["cacheAgeSeconds"]), (&json!("dnf"), &json!("1.2.8"), &json!(3600)));
    assert_eq!(value["offline"], json!({"updatePrepared": true, "upgradePrepared": false, "triggered": true, "action": "reboot"}));
    assert_eq!(value["count"], 1);
    // Never refreshed, an odd backend name, a mistyped version and an old service without Offline.
    let odd = fields(vec![("BackendName", own("dnf; rm")), ("VersionMajor", own("1")), ("VersionMinor", own(2u32)), ("VersionMicro", own(8u32))]);
    let value = packages_value(&odd, Some(NEVER), None, &[]);
    assert_eq!((&value["backend"], &value["version"], &value["cacheAgeSeconds"], &value["offline"]),
               (&Value::Null, &Value::Null, &Value::Null, &Value::Null));
    assert_eq!(value["state"], "up-to-date");
    let partial = fields(vec![("UpdatePrepared", own(false)), ("TriggerAction", own("unset"))]);
    assert_eq!(offline_value(&partial), json!({"updatePrepared": false, "upgradePrepared": null, "triggered": false, "action": null}));
}

fn fw_device(name: &str, flags: u64, extra: Vec<(&str, OwnedValue)>) -> Fields {
    let mut device = fields(vec![("DeviceId", own("362301da643102b9f38477387e2193e57abaa590")), ("Name", own(name)),
        ("Vendor", own("Lenovo")), ("Version", own("0.1.2")), ("Flags", own(flags)), ("Serial", own("SN-PRIVATE-123"))]);
    device.extend(extra.into_iter().map(|(key, value)| (key.to_owned(), value)));
    device
}

#[test]
fn firmware_reports_trust_power_and_reboot_without_identifiers() {
    let (id, mut capsule) = device(&fw_device("System Firmware", DEVICE_UPDATABLE | DEVICE_REQUIRE_AC | DEVICE_NEEDS_REBOOT,
        vec![("UpdateState", own(2u32))])).unwrap();
    assert_eq!(id, "362301da643102b9f38477387e2193e57abaa590");
    capsule.checked = true;
    capsule.release = release(&fields(vec![("Version", own("0.1.3")), ("Urgency", own(3u32)),
        ("Flags", own(RELEASE_TRUSTED_PAYLOAD | RELEASE_TRUSTED_METADATA)), ("RemoteId", own("lvfs")),
        ("Uri", own("https://fwupd.org/downloads/x.cab"))]));
    let (_, mut mouse) = device(&fw_device("Receiver", DEVICE_UPDATABLE,
        vec![("BatteryLevel", own(5u32)), ("BatteryThreshold", own(10u32))])).unwrap();
    mouse.checked = true;
    mouse.release = release(&fields(vec![("Version", own("2")), ("Flags", own(RELEASE_BLOCKED_APPROVAL)), ("RemoteId", own("a/b"))]));
    let (_, staged) = device(&fw_device("Dock", DEVICE_UPDATABLE, vec![("UpdateState", own(UPDATE_STATE_NEEDS_REBOOT))])).unwrap();
    let (_, plain) = device(&fw_device("TPM", 0, vec![])).unwrap();
    let daemon = fields(vec![("DaemonVersion", own("1.9.24")), ("OnlyTrusted", own(true)), ("BatteryThreshold", own(25u32)),
                             ("HostMachineId", own("private-machine-id"))]);
    let firmware = Firmware { daemon, devices: vec![capsule, mouse, staged, plain], truncated: false };
    let value = firmware_value(&firmware, Some(true));
    assert_eq!(value, json!({"state": "updates-available", "version": "1.9.24", "onlyTrusted": true, "batteryThreshold": 25,
        "count": 2, "updatable": 3, "unchecked": 1, "pendingReboot": true, "truncated": false, "devices": [
        {"name": "System Firmware", "vendor": "Lenovo", "version": "0.1.2", "update": "0.1.3", "urgency": "high", "remote": "lvfs",
         "trusted": {"payload": true, "metadata": true}, "blocked": false, "requiresAc": true, "needsReboot": true,
         "needsShutdown": false, "batteryLevel": null, "batteryThreshold": null, "power": "connect-ac"},
        {"name": "Receiver", "vendor": "Lenovo", "version": "0.1.2", "update": "2", "urgency": null, "remote": null,
         "trusted": {"payload": false, "metadata": false}, "blocked": true, "requiresAc": false, "needsReboot": false,
         "needsShutdown": false, "batteryLevel": 5, "batteryThreshold": 10, "power": "battery-low"}]}));
    let text = value.to_string();
    for private in ["362301da", "SN-PRIVATE", "private-machine-id", "fwupd.org"] {
        assert!(!text.contains(private), "{private}");
    }
    // On AC power the capsule can go ahead; unknown power is not assumed to be AC.
    assert_eq!(firmware_value(&firmware, Some(false))["devices"][0]["power"], "ok");
    assert_eq!(firmware_value(&firmware, None)["devices"][0]["power"], "connect-ac");
}

#[test]
fn firmware_power_problems_and_odd_entries() {
    let problem = |problems: u64| Device { problems, ..Device::default() };
    assert_eq!(device_power(&problem(PROBLEM_REQUIRE_AC_POWER), Some(false)), "connect-ac");
    assert_eq!(device_power(&problem(PROBLEM_SYSTEM_POWER_TOO_LOW | PROBLEM_REQUIRE_AC_POWER), Some(false)), "battery-low");
    assert_eq!(device_power(&problem(PROBLEM_POWER_TOO_LOW), Some(false)), "battery-low");
    assert_eq!(device_power(&problem(0), Some(true)), "ok");
    assert!(pending(&problem(PROBLEM_UPDATE_PENDING)));
    assert!(pending(&Device { update_state: UPDATE_STATE_PENDING, ..Device::default() }));
    assert!(!pending(&Device { update_state: 2, ..Device::default() }));
    // No id, no name, hidden characters, a mistyped flag field and fwupd's "no battery" level.
    assert_eq!(device(&fields(vec![("Name", own("x"))])), None);
    assert_eq!(device(&fields(vec![("DeviceId", own("a b")), ("Name", own("x"))])), None);
    assert_eq!(device(&fields(vec![("DeviceId", own("a")), ("Name", own("x\u{200b}"))])), None);
    let (_, odd) = device(&fields(vec![("DeviceId", own("a")), ("Name", own("x")), ("Flags", own(2u32)),
        ("BatteryLevel", own(101u32)), ("Vendor", own("\u{202e}"))])).unwrap();
    assert_eq!((odd.flags, odd.battery, odd.vendor), (0, None, None));
    assert_eq!(release(&fields(vec![("Urgency", own(4u32))])), None);
    let empty = Firmware { daemon: Fields::new(), devices: vec![], truncated: false };
    assert_eq!(firmware_value(&empty, None), json!({"state": "up-to-date", "version": null, "onlyTrusted": null,
        "batteryThreshold": null, "count": 0, "devices": [], "updatable": 0, "unchecked": 0, "pendingReboot": false, "truncated": false}));
}

#[test]
fn each_section_answers_on_its_own() {
    let offline = fields(vec![("UpdateTriggered", own(true)), ("TriggerAction", own("reboot"))]);
    let packages = packages_value(&Fields::new(), None, Some(&offline), &[]);
    let value = compose(Ok(packages), Err(Failure::Unavailable), Err(Failure::PermissionDenied), true);
    assert_eq!(value["schemaVersion"], SCHEMA);
    assert_eq!(value["packages"]["state"], "up-to-date");
    assert_eq!(value["firmware"], json!({"state": "unavailable"}));
    assert_eq!(value["power"], json!({"state": "permission-denied", "source": "unknown"}));
    assert_eq!(value["reboot"], json!({"pending": true, "reasons": ["distribution", "offline-update"]}));
    let staged = Device { name: "Dock".into(), update_state: UPDATE_STATE_NEEDS_REBOOT, ..Device::default() };
    let firmware = Firmware { daemon: Fields::new(), devices: vec![staged], truncated: false };
    let value = compose(Err(Failure::Timeout), Ok(firmware), Ok((false, Some(80))), false);
    assert_eq!(value["packages"], json!({"state": "timeout"}));
    assert_eq!(value["power"], json!({"state": "ok", "source": "ac", "percent": 80}));
    assert_eq!(value["reboot"], json!({"pending": true, "reasons": ["firmware"]}));
    let value = compose(Err(Failure::Failed(None)), Err(Failure::Timeout), Ok((true, None)), false);
    assert_eq!(value["power"], json!({"state": "ok", "source": "battery", "percent": null}));
    assert_eq!(value["reboot"], json!({"pending": false, "reasons": []}));
}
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
