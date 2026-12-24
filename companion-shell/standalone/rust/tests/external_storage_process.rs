// SPDX-License-Identifier: MIT
//! The real `--helper` storage verbs against an in-memory UDisks2 on a private
//! dbus-daemon: unlock, mount, unmount, lock again and power off. Nothing here
//! talks to the system bus or touches a real device.
use serde_json::Value;
use std::{collections::HashMap, ffi::CStr, fs, io::{BufRead, BufReader, Write},
          process::{Child, Command, Output, Stdio},
          sync::{atomic::{AtomicBool, Ordering}, mpsc, Arc, Mutex},
          thread::{self, JoinHandle}, time::{Duration, Instant}};
use zbus::zvariant::{ObjectPath, OwnedObjectPath, OwnedValue, Value as Variant};

const PASSPHRASE: &str = "correct horse 비밀 7";
const MANAGER: &str = "/org/freedesktop/UDisks2";
const CONTAINER: &str = "/org/freedesktop/UDisks2/block_devices/sdc1";
const CLEARTEXT: &str = "/org/freedesktop/UDisks2/block_devices/dm_2d0";
const PLAIN: &str = "/org/freedesktop/UDisks2/block_devices/sdb1";
const SECURE_DRIVE: &str = "/org/freedesktop/UDisks2/drives/secure";
const PLAIN_DRIVE: &str = "/org/freedesktop/UDisks2/drives/plain";

struct PrivateBus { child: Child, address: String }
impl Drop for PrivateBus {
    fn drop(&mut self) { let _ = self.child.kill(); let _ = self.child.wait(); }
}
impl PrivateBus {
    fn start() -> Self {
        let mut child = Command::new("dbus-daemon")
            .args(["--session", "--nofork", "--nopidfile", "--address=unix:tmpdir=/tmp", "--print-address=1"])
            .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null())
            .spawn().expect("private dbus-daemon required");
        let mut address = String::new();
        BufReader::new(child.stdout.take().unwrap()).read_line(&mut address).unwrap();
        let address = address.trim().to_owned();
        assert!(address.starts_with("unix:"), "private bus did not start");
        Self { child, address }
    }
}

#[derive(Default)]
struct World {
    open: bool,
    clear_mounted: bool,
    plain_mounted: bool,
    powered_off: bool,
    can_power_off: bool,
    unlock: &'static str,
    // The container's IdType; crypto_LUKS unless a test says otherwise.
    container_kind: &'static str,
    power: &'static str,
    mount_fails: bool,
    unmount_busy: bool,
    unmount_slow: bool,
    passphrases: Vec<String>,
    // Method name and whether UDisks was allowed to ask through polkit.
    calls: Vec<(String, bool)>,
    option_keys: Vec<String>,
}

#[derive(Default)]
struct Shared { world: Mutex<World>, started: AtomicBool, release: tokio::sync::Notify }

fn own<'a>(value: impl Into<Variant<'a>>) -> OwnedValue { value.into().try_to_owned().unwrap() }
fn object(path: &str) -> OwnedValue { own(ObjectPath::try_from(path).unwrap()) }
fn fields(rows: Vec<(&str, OwnedValue)>) -> HashMap<String, OwnedValue> {
    rows.into_iter().map(|(key, value)| (key.to_owned(), value)).collect()
}
struct Block<'a> { label: &'a str, kind: &'a str, id: &'a str, uuid: &'a str, number: u64, backing: &'a str, drive: &'a str, system: bool }
fn block(block: Block) -> HashMap<String, OwnedValue> {
    fields(vec![("HintSystem", own(block.system)), ("HintIgnore", own(false)), ("Drive", object(block.drive)),
                ("IdLabel", own(block.label)), ("IdType", own(block.kind)), ("Id", own(block.id)), ("IdUUID", own(block.uuid)),
                ("DeviceNumber", own(block.number)), ("CryptoBackingDevice", object(block.backing))])
}
fn mounted_at(folder: Option<String>) -> HashMap<String, OwnedValue> {
    let points: Vec<Vec<u8>> = folder.into_iter().map(|folder| [folder.as_bytes(), b"\0"].concat()).collect();
    fields(vec![("MountPoints", own(points))])
}
fn drive(id: &str, can_power_off: bool) -> HashMap<String, OwnedValue> {
    fields(vec![("ConnectionBus", own("usb")), ("Removable", own(true)), ("MediaAvailable", own(true)), ("Id", own(id)),
                ("CanPowerOff", own(can_power_off))])
}
fn user() -> String {
    // SAFETY: the entry is copied before any other passwd call.
    unsafe {
        let entry = libc::getpwuid(libc::getuid());
        assert!(!entry.is_null());
        CStr::from_ptr((*entry).pw_name).to_str().unwrap().to_owned()
    }
}
fn interactive(options: &HashMap<String, OwnedValue>) -> bool {
    options.get("auth.no_user_interaction").and_then(|value| value.downcast_ref::<bool>().ok()) == Some(false)
}

type Objects = HashMap<OwnedObjectPath, HashMap<String, HashMap<String, OwnedValue>>>;

impl Shared {
    fn objects(&self) -> Objects {
        let world = self.world.lock().unwrap();
        let path = |text: &str| OwnedObjectPath::try_from(text).unwrap();
        let mut objects = HashMap::from([
            (path(PLAIN_DRIVE), HashMap::from([("org.freedesktop.UDisks2.Drive".to_owned(), drive("P", true))])),
            (path(PLAIN), HashMap::from([
                ("org.freedesktop.UDisks2.Block".to_owned(), block(Block { label: "USB", kind: "vfat", id: "by-uuid-plain", uuid: "P1",
                    number: 2065, backing: "/", drive: PLAIN_DRIVE, system: false })),
                ("org.freedesktop.UDisks2.Filesystem".to_owned(),
                 mounted_at(world.plain_mounted.then(|| format!("/run/media/{}/USB", user()))))])),
        ]);
        if world.powered_off { return objects; }
        objects.insert(path(SECURE_DRIVE), HashMap::from([("org.freedesktop.UDisks2.Drive".to_owned(), drive("S", world.can_power_off))]));
        objects.insert(path(CONTAINER), HashMap::from([
            ("org.freedesktop.UDisks2.Block".to_owned(), block(Block { label: "", kind: world.container_kind, id: "by-uuid-luks", uuid: "L",
                number: 2081, backing: "/", drive: SECURE_DRIVE, system: false })),
            ("org.freedesktop.UDisks2.Encrypted".to_owned(),
             fields(vec![("CleartextDevice", object(if world.open { CLEARTEXT } else { "/" }))]))]));
        if world.open {
            objects.insert(path(CLEARTEXT), HashMap::from([
                // UDisks gives a cleartext device no drive and system hints of its own.
                ("org.freedesktop.UDisks2.Block".to_owned(), block(Block { label: "비밀", kind: "ext4", id: "by-uuid-clear", uuid: "C",
                    number: 64768, backing: CONTAINER, drive: "/", system: true })),
                ("org.freedesktop.UDisks2.Filesystem".to_owned(),
                 mounted_at(world.clear_mounted.then(|| format!("/run/media/{}/비밀", user()))))]));
        }
        objects
    }
}

#[derive(zbus::DBusError, Debug)]
#[zbus(prefix = "org.freedesktop.UDisks2.Error")]
enum UdisksError {
    #[zbus(error)]
    ZBus(zbus::Error),
    Failed(String),
    NotAuthorizedDismissed(String),
    NotAuthorized(String),
    DeviceBusy(String),
    NotSupported(String),
}

struct Manager(Arc<Shared>);
#[zbus::interface(name = "org.freedesktop.DBus.ObjectManager")]
impl Manager {
    fn get_managed_objects(&self) -> Objects { self.0.objects() }
}

struct Encrypted(Arc<Shared>);
#[zbus::interface(name = "org.freedesktop.UDisks2.Encrypted")]
impl Encrypted {
    async fn unlock(&self, passphrase: String, options: HashMap<String, OwnedValue>) -> Result<OwnedObjectPath, UdisksError> {
        let mode = {
            let mut world = self.0.world.lock().unwrap();
            world.calls.push(("Unlock".into(), interactive(&options)));
            world.passphrases.push(passphrase.clone());
            world.unlock
        };
        if mode == "hold" {
            self.0.started.store(true, Ordering::SeqCst);
            self.0.release.notified().await;
        }
        let wrong = || UdisksError::Failed("Error unlocking /dev/sdc1: Failed to activate device: Operation not permitted".into());
        match mode {
            "cancel" => Err(UdisksError::NotAuthorizedDismissed("Not authorized to perform operation".into())),
            "deny" => Err(UdisksError::NotAuthorized("Not authorized to perform operation".into())),
            "unsupported" => Err(UdisksError::NotSupported("Unlocking BitLocker devices is not supported".into())),
            "ok" if passphrase == PASSPHRASE => {
                self.0.world.lock().unwrap().open = true;
                Ok(OwnedObjectPath::try_from(CLEARTEXT).unwrap())
            }
            _ => Err(wrong()),
        }
    }
    fn lock(&self, options: HashMap<String, OwnedValue>) -> Result<(), UdisksError> {
        let mut world = self.0.world.lock().unwrap();
        world.calls.push(("Lock".into(), interactive(&options)));
        if world.clear_mounted { return Err(UdisksError::DeviceBusy("still mounted".into())); }
        world.open = false;
        Ok(())
    }
}

struct Filesystem(Arc<Shared>, &'static str);
#[zbus::interface(name = "org.freedesktop.UDisks2.Filesystem")]
impl Filesystem {
    fn mount(&self, options: HashMap<String, OwnedValue>) -> Result<String, UdisksError> {
        let mut world = self.0.world.lock().unwrap();
        world.calls.push((format!("Mount {}", self.1), interactive(&options)));
        if world.mount_fails { return Err(UdisksError::Failed("Error mounting: wrong fs type".into())); }
        if self.1 == CLEARTEXT { world.clear_mounted = true; } else { world.plain_mounted = true; }
        Ok(String::new())
    }
    fn unmount(&self, options: HashMap<String, OwnedValue>) -> Result<(), UdisksError> {
        let mut world = self.0.world.lock().unwrap();
        world.calls.push((format!("Unmount {}", self.1), interactive(&options)));
        world.option_keys.extend(options.keys().cloned());
        if world.unmount_busy { return Err(UdisksError::DeviceBusy("Error unmounting /dev/sdb1: target is busy".into())); }
        if world.unmount_slow {
            self.0.started.store(true, Ordering::SeqCst);
            thread::sleep(Duration::from_millis(500));
        }
        if self.1 == CLEARTEXT { world.clear_mounted = false; } else { world.plain_mounted = false; }
        Ok(())
    }
}

struct Drive(Arc<Shared>);
#[zbus::interface(name = "org.freedesktop.UDisks2.Drive")]
impl Drive {
    fn power_off(&self, options: HashMap<String, OwnedValue>) -> Result<(), UdisksError> {
        let mut world = self.0.world.lock().unwrap();
        world.calls.push(("PowerOff".into(), interactive(&options)));
        if world.power == "unsupported" { return Err(UdisksError::NotSupported("Not supported".into())); }
        world.powered_off = true;
        Ok(())
    }
}

struct Fake { shared: Arc<Shared>, stop: Option<tokio::sync::oneshot::Sender<()>>, thread: Option<JoinHandle<()>>, bus: PrivateBus }
impl Drop for Fake {
    fn drop(&mut self) {
        let _ = self.stop.take().map(|stop| stop.send(()));
        let _ = self.thread.take().map(JoinHandle::join);
    }
}

fn serve(setup: impl FnOnce(&mut World)) -> Fake {
    let bus = PrivateBus::start();
    let shared = Arc::new(Shared::default());
    {
        let mut world = shared.world.lock().unwrap();
        world.unlock = "ok";
        world.container_kind = "crypto_LUKS";
        world.power = "ok";
        world.can_power_off = true;
        setup(&mut world);
    }
    let (address, server) = (bus.address.clone(), shared.clone());
    let (ready, started) = mpsc::channel();
    let (stop, stopped) = tokio::sync::oneshot::channel::<()>();
    let thread = thread::spawn(move || {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        runtime.block_on(async move {
            let conn = zbus::connection::Builder::address(address.as_str()).unwrap()
                .name("org.freedesktop.UDisks2").unwrap()
                .serve_at(MANAGER, Manager(server.clone())).unwrap()
                .serve_at(CONTAINER, Encrypted(server.clone())).unwrap()
                .serve_at(CLEARTEXT, Filesystem(server.clone(), CLEARTEXT)).unwrap()
                .serve_at(PLAIN, Filesystem(server.clone(), PLAIN)).unwrap()
                .serve_at(SECURE_DRIVE, Drive(server.clone())).unwrap()
                .serve_at(PLAIN_DRIVE, Drive(server.clone())).unwrap()
                .build().await.unwrap();
            ready.send(()).unwrap();
            let _ = stopped.await;
            drop(conn);
        });
    });
    started.recv_timeout(Duration::from_secs(5)).expect("fake UDisks started");
    Fake { shared, stop: Some(stop), thread: Some(thread), bus }
}

impl Fake {
    fn spawn(&self, args: &[&str], input: Option<&str>) -> Child {
        let mut child = Command::new(env!("CARGO_BIN_EXE_marshmallow-daemon")).arg("--helper").args(args)
            .env("DBUS_SYSTEM_BUS_ADDRESS", &self.bus.address).env_remove("DBUS_SESSION_BUS_ADDRESS")
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().unwrap();
        let mut stdin = child.stdin.take().unwrap();
        if let Some(input) = input { stdin.write_all(format!("{input}\n").as_bytes()).unwrap(); }
        drop(stdin);
        child
    }
    fn run(&self, args: &[&str], input: Option<&str>) -> (Value, Output) {
        let output = self.spawn(args, input).wait_with_output().unwrap();
        let reply: Value = serde_json::from_slice(&output.stdout).unwrap_or_else(|_| panic!("{output:?}"));
        (reply, output)
    }
    fn listing(&self) -> Value {
        let (reply, _) = self.run(&["external-storage"], None);
        assert_eq!(reply["ok"], true, "{reply}");
        reply["value"].clone()
    }
    fn row(&self, device: &str) -> Value {
        self.listing()["rows"].as_array().unwrap().iter().find(|row| row["device"] == device).cloned().unwrap_or(Value::Null)
    }
    fn calls(&self) -> Vec<(String, bool)> { self.shared.world.lock().unwrap().calls.clone() }
}

fn token(row: &Value, key: &str) -> String { row[key].as_str().unwrap_or_else(|| panic!("{key} in {row}")).to_owned() }
fn error(reply: &Value) -> &str { reply["error"].as_str().unwrap_or("ok") }
fn find(reply: &Value, device: &str) -> Value {
    reply["value"]["rows"].as_array().unwrap().iter().find(|row| row["device"] == device).cloned().unwrap_or(Value::Null)
}

#[test]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
fn private_bus_storage_unlocks_mounts_then_locks_after_unmount_and_powers_off() {
    let fake = serve(|_| ());
    let locked = fake.row("sdc1");
    assert_eq!((locked["encrypted"].as_bool(), locked["locked"].as_bool(), locked["mounted"].as_bool(), locked["encryption"].as_str()),
               (Some(true), Some(true), Some(false), Some("luks")));
    assert!(locked["mountToken"].is_null() && locked["unlockToken"].is_string());
    let (reply, output) = fake.run(&["unlock-external-storage", "sdc1", &token(&locked, "unlockToken")], Some(PASSPHRASE));
    assert_eq!(reply["ok"], true, "{reply}");
    assert!(output.status.success());
    // One request unlocks and mounts: the opened filesystem is ready to open.
    let opened = find(&reply, "dm_2d0");
    assert_eq!((opened["label"].as_str(), opened["mounted"].as_bool(), opened["backingDevice"].as_str()), (Some("비밀"), Some(true), Some("sdc1")));
    assert!(opened["url"].as_str().unwrap().starts_with("file:///run/media/") && opened["unmountToken"].is_string());
    let container = find(&reply, "sdc1");
    assert_eq!((container["locked"].as_bool(), container["cleartextMounted"].as_bool()), (Some(false), Some(true)));
    assert!(opened["powerOffToken"].is_null() && container["powerOffToken"].is_null(), "an unlocked volume keeps its drive powered");
    assert_eq!(fake.shared.world.lock().unwrap().passphrases, [PASSPHRASE]);
    assert_eq!(fake.calls(), [("Unlock".to_owned(), true), (format!("Mount {CLEARTEXT}"), false)]);
    // Unmounting the opened filesystem locks its container again.
    let (reply, _) = fake.run(&["unmount-external-storage", "dm_2d0", &token(&opened, "unmountToken")], None);
    assert_eq!(reply["ok"], true, "{reply}");
    let relocked = find(&reply, "sdc1");
    assert_eq!((relocked["locked"].as_bool(), relocked["readyToRemove"].as_bool()), (Some(true), Some(true)));
    assert!(find(&reply, "dm_2d0").is_null());
    assert!(!fake.shared.world.lock().unwrap().open);
    assert_eq!(fake.calls()[2..], [(format!("Unmount {CLEARTEXT}"), false), ("Lock".to_owned(), true)]);
    // Only now may the drive be powered off, and only its confirmed reply says so.
    let (reply, _) = fake.run(&["power-off-external-storage", "sdc1", &token(&relocked, "powerOffToken")], None);
    assert_eq!(reply["ok"], true, "{reply}");
    assert_eq!(reply["value"]["poweredOff"], true);
    assert!(find(&reply, "sdc1").is_null() && find(&reply, "sdb1").is_object(), "the other drive stays listed");
    assert_eq!(fake.calls().last().unwrap(), &("PowerOff".to_owned(), true));
    // A stale token from before is refused without another call.
    let calls = fake.calls().len();
    let (reply, _) = fake.run(&["power-off-external-storage", "sdc1", &token(&relocked, "powerOffToken")], None);
    assert_eq!(error(&reply), "storage-changed");
    assert_eq!(fake.calls().len(), calls);
}

#[test]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
fn private_bus_storage_reports_wrong_passphrase_and_cancelled_auth_once() {
    for (mode, expected, words) in [("ok", "storage-wrong-passphrase", "암호가 맞지 않습니다"),
                                    ("cancel", "storage-auth-cancelled", "인증을 취소"),
                                    ("deny", "storage-not-authorized", "권한이 없어")] {
        let fake = serve(|world| world.unlock = mode);
        let locked = fake.row("sdc1");
        let (reply, output) = fake.run(&["unlock-external-storage", "sdc1", &token(&locked, "unlockToken")], Some("not the passphrase"));
        assert_eq!(error(&reply), expected, "{mode}");
        assert_eq!(output.status.code(), Some(1));
        assert!(reply["message"].as_str().is_some_and(|message| message.contains(words)), "{reply}");
        // Exactly one attempt: nothing is retried, mounted or kept open.
        assert_eq!(fake.calls(), [("Unlock".to_owned(), true)], "{mode}");
        assert_eq!(fake.row("sdc1")["locked"], true);
    }
    // No passphrase on stdin is refused before UDisks is asked.
    let fake = serve(|_| ());
    let locked = fake.row("sdc1");
    let (reply, _) = fake.run(&["unlock-external-storage", "sdc1", &token(&locked, "unlockToken")], None);
    assert_eq!(error(&reply), "storage-passphrase");
    let (reply, _) = fake.run(&["unlock-external-storage", "sdc1", &"0".repeat(64)], Some(PASSPHRASE));
    assert_eq!(error(&reply), "storage-changed");
    assert!(fake.calls().is_empty());
}

#[test]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
fn private_bus_storage_bitlocker_unlocks_like_luks_or_says_udisks_cannot() {
    // UDisks 2.10 and later open BitLocker through the same Encrypted.Unlock.
    let fake = serve(|world| world.container_kind = "BitLocker");
    let locked = fake.row("sdc1");
    assert_eq!((locked["encryption"].as_str(), locked["locked"].as_bool()), (Some("bitlocker"), Some(true)));
    let (reply, _) = fake.run(&["unlock-external-storage", "sdc1", &token(&locked, "unlockToken")], Some(PASSPHRASE));
    assert_eq!(reply["ok"], true, "{reply}");
    assert_eq!(find(&reply, "dm_2d0")["mounted"], true);
    assert_eq!(fake.calls(), [("Unlock".to_owned(), true), (format!("Mount {CLEARTEXT}"), false)]);
    // An older or limited UDisks refuses: the system is named, never the passphrase, and nothing is retried.
    let fake = serve(|world| { world.container_kind = "BitLocker"; world.unlock = "unsupported"; });
    let (reply, output) = fake.run(&["unlock-external-storage", "sdc1", &token(&fake.row("sdc1"), "unlockToken")], Some(PASSPHRASE));
    assert_eq!(error(&reply), "storage-unlock-unsupported");
    assert_eq!(output.status.code(), Some(1));
    assert_eq!(reply["message"], "이 시스템의 UDisks2는 이 BitLocker 볼륨의 잠금 해제를 지원하지 않습니다.");
    assert_eq!(fake.calls(), [("Unlock".to_owned(), true)]);
    assert_eq!(fake.row("sdc1")["locked"], true);
}

#[test]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
fn private_bus_storage_passphrase_never_reaches_argv_environment_or_output() {
    let fake = serve(|world| world.unlock = "hold");
    let locked = fake.row("sdc1");
    let unlock = token(&locked, "unlockToken");
    let child = fake.spawn(&["unlock-external-storage", "sdc1", &unlock], Some(PASSPHRASE));
    let started = Instant::now();
    while !fake.shared.started.load(Ordering::SeqCst) {
        assert!(started.elapsed() < Duration::from_secs(10), "the helper never called Unlock");
        thread::sleep(Duration::from_millis(20));
    }
    // While UDisks holds the call, everything another process could list.
    let proc = format!("/proc/{}", child.id());
    for name in ["cmdline", "environ"] {
        let raw = fs::read(format!("{proc}/{name}")).unwrap();
        assert!(!raw.windows(PASSPHRASE.len()).any(|part| part == PASSPHRASE.as_bytes()), "{name}");
        assert!(!String::from_utf8_lossy(&raw).contains("horse"), "{name}");
    }
    assert!(String::from_utf8_lossy(&fs::read(format!("{proc}/cmdline")).unwrap()).contains(&unlock));
    fake.shared.release.notify_one();
    let output = child.wait_with_output().unwrap();
    for stream in [&output.stdout, &output.stderr] {
        assert!(!String::from_utf8_lossy(stream).contains("horse"));
    }
    let reply: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(error(&reply), "storage-wrong-passphrase");
    // UDisks received it once, over the bus.
    assert_eq!(fake.shared.world.lock().unwrap().passphrases, [PASSPHRASE]);
}

#[test]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
fn private_bus_storage_busy_unmount_is_reported_never_forced() {
    let fake = serve(|world| { world.plain_mounted = true; world.unmount_busy = true; });
    let plain = fake.row("sdb1");
    assert!(plain["powerOffToken"].is_null() && plain["readyToRemove"] == false, "a mounted drive is not offered power off");
    let (reply, _) = fake.run(&["unmount-external-storage", "sdb1", &token(&plain, "unmountToken")], None);
    assert_eq!(error(&reply), "storage-busy");
    assert!(reply["message"].as_str().unwrap().starts_with("사용 중인 파일이 있어 꺼낼 수 없습니다"));
    assert_eq!(fake.calls(), [(format!("Unmount {PLAIN}"), false)]);
    let keys = fake.shared.world.lock().unwrap().option_keys.clone();
    assert_eq!(keys, ["auth.no_user_interaction"], "no force or lazy option");
    assert_eq!(fake.row("sdb1")["mounted"], true);
}

#[test]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
fn private_bus_storage_relocks_even_if_the_panel_closes_during_unmount() {
    let fake = serve(|world| world.unmount_slow = true);
    let locked = fake.row("sdc1");
    let (reply, _) = fake.run(&["unlock-external-storage", "sdc1", &token(&locked, "unlockToken")], Some(PASSPHRASE));
    let mut child = fake.spawn(&["unmount-external-storage", "dm_2d0", &token(&find(&reply, "dm_2d0"), "unmountToken")], None);
    let started = Instant::now();
    while !fake.shared.started.load(Ordering::SeqCst) {
        assert!(started.elapsed() < Duration::from_secs(10), "the helper never called Unmount");
        thread::sleep(Duration::from_millis(10));
    }
    // What Quickshell does to its child when the panel is destroyed.
    child.kill().unwrap();
    assert!(!child.wait().unwrap().success());
    while fake.shared.world.lock().unwrap().open {
        assert!(started.elapsed() < Duration::from_secs(10), "the volume was left unlocked: {:?}", fake.calls());
        thread::sleep(Duration::from_millis(20));
    }
    assert_eq!(fake.calls()[2..], [(format!("Unmount {CLEARTEXT}"), false), ("Lock".to_owned(), true)]);
}

#[test]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
fn private_bus_storage_power_off_only_where_supported() {
    let fake = serve(|world| world.can_power_off = false);
    let row = fake.row("sdc1");
    assert!(row["powerOffToken"].is_null() && row["canPowerOff"] == false && row["readyToRemove"] == true);
    let (reply, _) = fake.run(&["power-off-external-storage", "sdc1", &"0".repeat(64)], None);
    assert_eq!(error(&reply), "storage-changed");
    assert!(fake.calls().is_empty());
    // UDisks may still refuse a drive that claimed support.
    let fake = serve(|world| world.power = "unsupported");
    let (reply, _) = fake.run(&["power-off-external-storage", "sdc1", &token(&fake.row("sdc1"), "powerOffToken")], None);
    assert_eq!(error(&reply), "storage-power-off-unsupported");
    assert!(reply.get("value").is_none() && !reply["message"].as_str().unwrap().contains("뽑아도"));
    assert_eq!(fake.row("sdc1")["locked"], true, "still present: never reported as safe to unplug");
}

#[test]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
fn private_bus_storage_an_unlocked_volume_that_did_not_mount_can_be_locked() {
    let fake = serve(|world| world.mount_fails = true);
    let locked = fake.row("sdc1");
    let (reply, _) = fake.run(&["unlock-external-storage", "sdc1", &token(&locked, "unlockToken")], Some(PASSPHRASE));
    assert_eq!(error(&reply), "storage-unlocked-not-mounted");
    let (container, opened) = (find(&reply, "sdc1"), find(&reply, "dm_2d0"));
    assert!(container["lockToken"].is_string() && container["powerOffToken"].is_null() && opened["mountToken"].is_string());
    let (reply, _) = fake.run(&["lock-external-storage", "sdc1", &token(&container, "lockToken")], None);
    assert_eq!(reply["ok"], true, "{reply}");
    assert_eq!(fake.row("sdc1")["locked"], true);
    assert_eq!(fake.calls().last().unwrap(), &("Lock".to_owned(), true));
}
