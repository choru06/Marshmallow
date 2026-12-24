// SPDX-License-Identifier: MIT
use super::*;
use std::os::unix::fs::symlink;

struct TestHome(PathBuf);
impl Drop for TestHome {
    fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
}
fn test_home(name: &str) -> TestHome {
    let home = std::env::temp_dir().join(format!("mm-storage-{name}-{}", std::process::id()));
    let _ = fs::remove_dir_all(&home);
    fs::create_dir_all(&home).unwrap();
    TestHome(home.canonicalize().unwrap())
}
fn scan(home: &TestHome, entries: usize) -> Value { breakdown(Some(home.0.clone()), entries, Duration::from_secs(20)).unwrap() }
fn names(value: &Value) -> Vec<&str> { value["rows"].as_array().unwrap().iter().map(|row| row["name"].as_str().unwrap()).collect() }
fn code<T>(reply: Reply<T>) -> &'static str { reply.err().map_or("ok", |error| error.code) }

#[test]
fn folders_are_ranked_by_allocated_bytes_without_following_links() {
    let home = test_home("rank");
    fs::create_dir_all(home.0.join("큰 폴더/a/b")).unwrap();
    fs::write(home.0.join("큰 폴더/a/b/file"), vec![1; 300_000]).unwrap();
    // A second link to the same file is counted once.
    fs::hard_link(home.0.join("큰 폴더/a/b/file"), home.0.join("큰 폴더/again")).unwrap();
    fs::create_dir(home.0.join("small")).unwrap();
    fs::write(home.0.join("small/file"), vec![1; 9000]).unwrap();
    symlink(home.0.join("큰 폴더"), home.0.join("small/link")).unwrap();
    symlink(home.0.join("큰 폴더"), home.0.join("link")).unwrap();
    fs::create_dir(home.0.join("empty")).unwrap();
    fs::write(home.0.join("direct"), vec![1; 60_000]).unwrap();
    let value = scan(&home, MAX_ENTRIES);
    assert_eq!(names(&value), ["큰 폴더", "", "small"]);
    assert_eq!(value["partial"], false);
    assert_eq!(value["scanned"], 11);
    let bytes = value["rows"][0]["bytes"].as_u64().unwrap();
    assert!((300_000..600_000).contains(&bytes), "{bytes}");
}

#[test]
fn a_spent_budget_is_partial_but_every_folder_gets_a_share() {
    let home = test_home("budget");
    for (name, count) in [("many", 200), ("few", 2)] {
        fs::create_dir(home.0.join(name)).unwrap();
        for index in 0..count { fs::write(home.0.join(name).join(index.to_string()), vec![1; 5000]).unwrap(); }
    }
    let value = scan(&home, 40);
    assert_eq!((value["partial"].as_bool(), value["scanned"].as_u64()), (Some(true), Some(40)));
    let mut found = names(&value);
    found.sort_unstable();
    assert_eq!(found, ["few", "many"]);
    assert_eq!(breakdown(Some(home.0.clone()), MAX_ENTRIES, Duration::ZERO).unwrap()["partial"], true);
    for bad in [None, Some("/".into()), Some("relative".into()), Some(home.0.join("missing"))] {
        assert_eq!(code(breakdown(bad, MAX_ENTRIES, SCAN_LIMIT)), "storage-unavailable");
    }
}

#[test]
fn many_folders_span_batches() {
    let home = test_home("batches");
    for index in 0..70 {
        fs::create_dir(home.0.join(format!("f{index}"))).unwrap();
        fs::write(home.0.join(format!("f{index}/x")), vec![1; 4096 * (index + 1)]).unwrap();
    }
    let value = scan(&home, MAX_ENTRIES);
    assert_eq!(names(&value), (62..70).rev().map(|index| format!("f{index}")).collect::<Vec<_>>());
    assert_eq!(value["partial"], false);
}

#[test]
fn a_replaced_folder_is_neither_followed_nor_opened() {
    let home = test_home("token");
    fs::create_dir(home.0.join("a")).unwrap();
    fs::write(home.0.join("a/x"), vec![1; 9000]).unwrap();
    let root = open_dir(&home.0).unwrap();
    let info = fs::metadata(home.0.join("a")).unwrap();
    let mut state = Scan { deadline: Instant::now() + SCAN_LIMIT, scanned: 0, partial: false, device: info.dev(), directories: HashSet::new() };
    let mut cursor = Cursor::new("a", &info);
    let token = scan(&home, MAX_ENTRIES)["rows"][0]["openToken"].as_str().unwrap().to_owned();
    fs::rename(home.0.join("a"), home.0.join("b")).unwrap();
    fs::create_dir(home.0.join("a")).unwrap();
    fs::write(home.0.join("a/x"), "x").unwrap();
    assert!(!cursor.step(&mut state, &root));
    assert!(state.partial && cursor.bytes == 0);
    let long = "0".repeat(64);
    for (kind, name, token) in [("folder", "a", token.as_str()), ("folder", "..", &long), ("files", "a", &long), ("files", "", &long),
                                ("x", "", &long), ("folder", "a", "x")] {
        assert_eq!(code(open_group(Some(home.0.clone()), kind, name, token)), "storage-changed", "{kind} {name}");
    }
}

#[test]
fn home_capacity_is_bounded() {
    let value = home_storage(Some("/".into())).unwrap();
    assert!(value["available"].as_u64() <= value["total"].as_u64());
    assert_eq!(code(home_storage(None)), "storage-unavailable");
    assert_eq!(code(home_storage(Some("/missing/x".into()))), "storage-unavailable");
}

fn own<'a>(value: impl Into<Variant<'a>>) -> OwnedValue { value.into().try_to_owned().unwrap() }
fn fields(rows: Vec<(&str, OwnedValue)>) -> Fields { rows.into_iter().map(|(key, value)| (key.to_owned(), value)).collect() }
fn objects(points: &[&str]) -> Objects {
    let drive = "/org/freedesktop/UDisks2/drives/d";
    let points: Vec<Vec<u8>> = points.iter().map(|point| [point.as_bytes(), b"\0"].concat()).collect();
    HashMap::from([
        (OwnedObjectPath::try_from(format!("{BLOCKS}sdb1")).unwrap(), HashMap::from([
            (BLOCK.to_owned(), fields(vec![("HintSystem", own(false)), ("HintIgnore", own(false)),
                ("Drive", own(ObjectPath::try_from(drive).unwrap())), ("IdLabel", own("내 USB\u{202e}")), ("Id", own("by-uuid-1")),
                ("IdUUID", own("U")), ("DeviceNumber", own(2065u64))])),
            (FILESYSTEM.to_owned(), fields(vec![("MountPoints", own(points))]))])),
        (OwnedObjectPath::try_from(drive).unwrap(), HashMap::from([(DRIVE.to_owned(), fields(vec![
            ("ConnectionBus", own("usb")), ("Removable", own(false)), ("MediaAvailable", own(true)), ("Id", own("D"))]))])),
    ])
}
fn row(points: &[&str]) -> Value { list_drives(&objects(points), "me").unwrap().value()["rows"][0].clone() }
fn block(objects: &mut Objects) -> &mut Fields { objects.values_mut().find_map(|interfaces| interfaces.get_mut(BLOCK)).unwrap() }

#[test]
fn drives_offer_only_what_their_state_allows() {
    let mounted = row(&["/run/media/me/내 USB"]);
    assert_eq!((mounted["device"].as_str(), mounted["label"].as_str(), mounted["mounted"].as_bool()), (Some("sdb1"), Some("내 USB"), Some(true)));
    assert_eq!(mounted["url"], "file:///run/media/me/%EB%82%B4%20USB");
    assert!(mounted["openToken"].is_string() && mounted["unmountToken"].is_string() && mounted["mountToken"].is_null());
    assert_ne!(mounted["openToken"], mounted["unmountToken"]);
    let idle = row(&[]);
    assert!(idle["mountToken"].is_string() && idle["openToken"].is_null() && idle["unmountToken"].is_null() && idle["mounted"] == false);
    // Another user's folder, the root itself, or an unreadable name.
    for points in [&["/run/media/you/x"][..], &["/run/media/me"], &["/mnt/x"], &["/run/media/me/a\u{202e}"]] {
        let other = row(points);
        assert!(other["url"] == "" && other["openToken"].is_null() && other["unmountToken"].is_null(), "{points:?}");
    }
    let twice = row(&["/run/media/me/x", "/mnt/x"]);
    assert!(twice["openToken"].is_string() && twice["unmountToken"].is_null());
}

#[test]
fn unsuitable_or_contradictory_devices_are_never_guessed() {
    let mut system = objects(&[]);
    block(&mut system).insert("HintSystem".into(), own(true));
    assert_eq!(list_drives(&system, "me").unwrap().drives, []);
    let mut anonymous = objects(&[]);
    block(&mut anonymous).remove("IdUUID");
    let listing = list_drives(&anonymous, "me").unwrap().value();
    assert!(listing["rows"][0]["mountToken"].is_null() && listing["rows"][0]["storageIdentity"].is_null());
    let mut mistyped = objects(&[]);
    block(&mut mistyped).insert("HintIgnore".into(), own("no"));
    assert_eq!(list_drives(&mistyped, "me"), None);
    assert_eq!(list_drives(&objects(&["relative"]), "me"), None);
    assert_eq!(list_drives(&objects(&["/run/media/me/../x"]), "me"), None);
    for (device, token) in [("../x", "0".repeat(64)), ("sdb1", "x".into())] {
        assert_eq!(code(mount(device, &token)), "storage-device");
        assert_eq!(code(unmount(device, &token)), "storage-device");
        assert_eq!(code(open_external(device, &token)), "storage-device");
    }
}

// ---- encrypted volumes and safe removal ------------------------------------------

const VAULT: &str = "/org/freedesktop/UDisks2/drives/v";
fn at(path: &str) -> OwnedObjectPath { OwnedObjectPath::try_from(path).unwrap() }
fn object(path: &str) -> OwnedValue { own(ObjectPath::try_from(path).unwrap()) }
fn mounts(points: &[&str]) -> OwnedValue { own(points.iter().map(|point| [point.as_bytes(), b"\0"].concat()).collect::<Vec<Vec<u8>>>()) }
fn add(objects: &mut Objects, path: &str, interface: &str, rows: Vec<(&str, OwnedValue)>) {
    objects.entry(at(path)).or_default().insert(interface.to_owned(), fields(rows));
}
/// A USB drive with one encrypted partition, locked or unlocked with these mount points.
fn vault(kind: &str, cleartext: Option<&[&str]>) -> Objects {
    let (container, opened) = (format!("{BLOCKS}sdc1"), format!("{BLOCKS}dm_2d0"));
    let mut objects = Objects::new();
    add(&mut objects, VAULT, DRIVE, vec![("ConnectionBus", own("usb")), ("Removable", own(true)), ("MediaAvailable", own(true)),
                                         ("Id", own("V")), ("CanPowerOff", own(true))]);
    add(&mut objects, &container, BLOCK, vec![("HintSystem", own(false)), ("HintIgnore", own(false)), ("Drive", object(VAULT)),
        ("IdLabel", own("")), ("IdType", own(kind)), ("Id", own("by-uuid-luks")), ("IdUUID", own("L")), ("DeviceNumber", own(2081u64)),
        ("CryptoBackingDevice", object("/"))]);
    add(&mut objects, &container, ENCRYPTED, vec![("CleartextDevice", object(if cleartext.is_some() { opened.as_str() } else { "/" }))]);
    if let Some(points) = cleartext {
        // A cleartext device has no drive of its own and may be hinted as a system device.
        add(&mut objects, &opened, BLOCK, vec![("HintSystem", own(true)), ("HintIgnore", own(false)), ("Drive", object("/")),
            ("IdLabel", own("비밀")), ("Id", own("by-uuid-fs")), ("IdUUID", own("F")), ("DeviceNumber", own(64768u64)),
            ("CryptoBackingDevice", object(&container))]);
        add(&mut objects, &opened, FILESYSTEM, vec![("MountPoints", mounts(points))]);
    }
    objects
}
fn vault_rows(kind: &str, cleartext: Option<&[&str]>) -> Vec<Value> {
    list_drives(&vault(kind, cleartext), "me").unwrap().value()["rows"].as_array().unwrap().clone()
}
fn find(rows: &[Value], device: &str) -> Value { rows.iter().find(|row| row["device"] == device).unwrap().clone() }

#[test]
fn encrypted_volumes_offer_unlock_lock_and_removal_by_state() {
    let locked = vault_rows("crypto_LUKS", None);
    assert_eq!(locked.len(), 1);
    let row = &locked[0];
    assert_eq!((row["device"].as_str(), row["label"].as_str(), row["encrypted"].as_bool(), row["encryption"].as_str(),
                row["locked"].as_bool(), row["mounted"].as_bool(), row["url"].as_str()),
               (Some("sdc1"), Some("sdc1"), Some(true), Some("luks"), Some(true), Some(false), Some("")));
    assert!(row["unlockToken"].is_string() && row["lockToken"].is_null() && row["mountToken"].is_null()
        && row["cleartextDevice"].is_null() && row["cleartextMounted"].is_null() && row["backingDevice"].is_null());
    assert!(row["canPowerOff"] == true && row["readyToRemove"] == true && row["powerOffToken"].is_string());
    assert_ne!(row["unlockToken"], row["powerOffToken"]);

    let opened = vault_rows("crypto_LUKS", Some(&[]));
    let (container, cleartext) = (find(&opened, "sdc1"), find(&opened, "dm_2d0"));
    assert_eq!((container["locked"].as_bool(), container["cleartextDevice"].as_str(), container["cleartextMounted"].as_bool()),
               (Some(false), Some("dm_2d0"), Some(false)));
    assert!(container["unlockToken"].is_null() && container["lockToken"].is_string());
    assert_eq!((cleartext["backingDevice"].as_str(), cleartext["encryption"].as_str(), cleartext["label"].as_str(), cleartext["encrypted"].as_bool()),
               (Some("sdc1"), Some("luks"), Some("비밀"), Some(true)));
    assert!(cleartext["locked"].is_null() && cleartext["mountToken"].is_string() && cleartext["unlockToken"].is_null()
        && cleartext["lockToken"].is_null());
    // An unlocked volume is in use: the drive cannot be powered off yet.
    for row in [&container, &cleartext] {
        assert!(row["readyToRemove"] == false && row["powerOffToken"].is_null() && row["driveKey"] == locked[0]["driveKey"], "{row}");
    }

    let mounted = vault_rows("crypto_LUKS", Some(&["/run/media/me/비밀"]));
    let container_mounted = find(&mounted, "sdc1");
    assert!(container_mounted["cleartextMounted"] == true && container_mounted["lockToken"].is_string());
    assert_ne!(container_mounted["lockToken"], container["lockToken"]);
    assert!(find(&mounted, "dm_2d0")["unmountToken"].is_string());
    // Another user's mount, or more than one: locking never unmounts those.
    for points in [&["/mnt/x"][..], &["/run/media/me/a", "/run/media/me/b"]] {
        assert!(find(&vault_rows("crypto_LUKS", Some(points)), "sdc1")["lockToken"].is_null(), "{points:?}");
    }
}

#[test]
fn only_known_encryption_is_unlocked_and_nothing_is_guessed() {
    let bitlocker = &vault_rows("BitLocker", None)[0];
    assert!(bitlocker["encryption"] == "bitlocker" && bitlocker["unlockToken"].is_string());
    let other = &vault_rows("crypto_TCRYPT", None)[0];
    assert!(other["encryption"] == "other" && other["unlockToken"].is_null() && other["locked"] == true);
    // A system container hides its unlocked filesystem too, whatever the cleartext's own hints say.
    let mut system = vault("crypto_LUKS", Some(&[]));
    system.get_mut(&at(&format!("{BLOCKS}sdc1"))).unwrap().get_mut(BLOCK).unwrap().insert("HintSystem".into(), own(true));
    assert_eq!(list_drives(&system, "me").unwrap().drives, []);
    let mut mistyped = vault("crypto_LUKS", None);
    mistyped.get_mut(&at(&format!("{BLOCKS}sdc1"))).unwrap().get_mut(ENCRYPTED).unwrap().insert("CleartextDevice".into(), own("/"));
    assert_eq!(list_drives(&mistyped, "me"), None);
    let mut untyped = vault("crypto_LUKS", None);
    untyped.get_mut(&at(&format!("{BLOCKS}sdc1"))).unwrap().get_mut(BLOCK).unwrap().remove("IdType");
    assert_eq!(list_drives(&untyped, "me"), None);
}

#[test]
fn a_drive_is_ready_to_remove_only_when_nothing_of_it_is_in_use() {
    let powered = |points: &[&str]| {
        let mut objects = objects(points);
        objects.values_mut().find_map(|interfaces| interfaces.get_mut(DRIVE)).unwrap().insert("CanPowerOff".into(), own(true));
        objects
    };
    let first = |objects: &Objects| list_drives(objects, "me").unwrap().value()["rows"][0].clone();
    let plain = first(&objects(&[]));
    assert!(plain["encrypted"] == false && plain["canPowerOff"] == false && plain["readyToRemove"] == true && plain["powerOffToken"].is_null());
    let ready = first(&powered(&[]));
    assert!(ready["canPowerOff"] == true && ready["readyToRemove"] == true && ready["powerOffToken"].is_string());
    let mounted = first(&powered(&["/run/media/me/x"]));
    assert!(mounted["readyToRemove"] == false && mounted["powerOffToken"].is_null());
    // A hidden partition of the same drive still counts: mounted, swapping or unreadable.
    let hidden = format!("{BLOCKS}sdb2");
    let partition = || vec![("HintSystem", own(false)), ("HintIgnore", own(true)), ("Drive", object("/org/freedesktop/UDisks2/drives/d"))];
    for (interface, state, ready) in [(FILESYSTEM, vec![("MountPoints", mounts(&["/boot"]))], false),
                                      (SWAPSPACE, vec![("Active", own(true))], false),
                                      (FILESYSTEM, vec![("MountPoints", own("x"))], false),
                                      (SWAPSPACE, vec![("Active", own(false))], true),
                                      (FILESYSTEM, vec![("MountPoints", mounts(&[]))], true)] {
        let mut objects = powered(&[]);
        add(&mut objects, &hidden, BLOCK, partition());
        add(&mut objects, &hidden, interface, state);
        let row = first(&objects);
        assert!(row["device"] == "sdb1" && row["readyToRemove"] == ready && row["powerOffToken"].is_string() == ready, "{interface} {ready}");
    }
}

#[test]
fn udisks_errors_are_explained_without_guessing() {
    let udisks = |name: &str| format!("org.freedesktop.UDisks2.Error.{name}");
    for (name, message, unlocking, kind) in [
        (udisks("Failed"), "Error unlocking /dev/sdc1: Failed to activate device: Operation not permitted", true, "wrong-passphrase"),
        (udisks("Failed"), "cryptsetup exited with non-zero exit status 2: No key available with this passphrase.", true, "wrong-passphrase"),
        (udisks("Failed"), "Failed to activate device: Operation not permitted", false, "failed"),
        (udisks("Failed"), "Device /dev/sdc1 is already unlocked as /dev/dm-0", true, "already-unlocked"),
        (udisks("Failed"), "Device /dev/sdc1 is not unlocked", false, "already-locked"),
        (udisks("Failed"), "Error locking /dev/dm-0: Device or resource busy", false, "busy"),
        (udisks("Failed"), "Error unmounting /dev/dm-0: target is busy", false, "busy"),
        (udisks("DeviceBusy"), "", false, "busy"),
        (udisks("NotAuthorizedCanObtain"), "", true, "not-authorized"),
        (udisks("NotAuthorized"), "", false, "not-authorized"),
        ("org.freedesktop.DBus.Error.AccessDenied".into(), "", false, "not-authorized"),
        (udisks("NotAuthorizedDismissed"), "", true, "auth-cancelled"),
        (udisks("Cancelled"), "", false, "auth-cancelled"),
        (udisks("Timedout"), "", false, "timeout"),
        ("org.freedesktop.DBus.Error.NoReply".into(), "", true, "timeout"),
        (udisks("NotMounted"), "", false, "not-mounted"),
        (udisks("NotSupported"), "Not supported", false, "unsupported"),
        (udisks("NotSupported"), "Unlocking BitLocker devices is not supported", true, "unsupported"),
        // A system that cannot open the volume is not told that the passphrase was wrong.
        (udisks("Failed"), "Error unlocking /dev/sdc1: Failed to activate device: Operation not supported", true, "unsupported"),
        (udisks("Failed"), "BITLK technology requires libcryptsetup >= 2.3.0", true, "unsupported"),
        (udisks("Failed"), "Failed to activate device: Operation not supported", false, "failed"),
        (udisks("Failed"), "something else", true, "failed"),
        ("org.example.Error.Failed".into(), "passphrase", true, "failed"),
    ] {
        assert_eq!(classify(&name, message, unlocking), kind, "{name} {message}");
    }
    for (kind, expected) in [("wrong-passphrase", "storage-wrong-passphrase"), ("already-unlocked", "storage-already-unlocked"),
                             ("already-locked", "storage-already-locked"), ("not-authorized", "storage-not-authorized"),
                             ("auth-cancelled", "storage-auth-cancelled"), ("busy", "storage-busy"), ("timeout", "storage-timeout"),
                             ("not-mounted", "storage-lock-failed"), ("failed", "storage-lock-failed"),
                             ("unsupported", "storage-lock-failed")] {
        assert_eq!(refused(kind, LOCK_FAILED).code, expected, "{kind}");
    }
    assert_eq!(failure(None, true), Failure::TimedOut);
}

#[test]
fn an_unlock_udisks_cannot_do_names_the_system_not_the_passphrase() {
    let (bitlocker, luks) = (unlock_unsupported("bitlocker"), unlock_unsupported("luks"));
    assert_eq!((bitlocker.code, luks.code), ("storage-unlock-unsupported", "storage-unlock-unsupported"));
    assert_eq!(bitlocker.message, "이 시스템의 UDisks2는 이 BitLocker 볼륨의 잠금 해제를 지원하지 않습니다.");
    assert!(luks.message.contains("UDisks2") && !luks.message.contains("BitLocker"));
    for refusal in [bitlocker, luks] { assert!(!refusal.message.contains("암호가 맞지")); }
    // Elsewhere an unsupported unlock is still only a failed one.
    assert_eq!(refused("unsupported", UNLOCK_FAILED).code, "storage-unlock-failed");
}

#[test]
fn removal_refusals_say_what_the_user_can_do_in_korean() {
    // Open files are named as the reason, never forced.
    assert!(BUSY.message.starts_with("사용 중인 파일이 있어 꺼낼 수 없습니다"));
    for refusal in [WRONG_PASSPHRASE, AUTH_CANCELLED, NOT_AUTHORIZED, POWER_OFF_UNSUPPORTED, UNLOCKED_NOT_MOUNTED, RELOCK_FAILED] {
        assert!(refusal.message.chars().any(|c| ('가'..='힣').contains(&c)), "{}", refusal.code);
        // Only a confirmed power-off may say that the drive can be unplugged.
        assert!(!refusal.message.contains("뽑아도"), "{}", refusal.code);
    }
    assert_eq!((POWER_OFF_UNSUPPORTED.code, UNLOCKED_NOT_MOUNTED.code, RELOCK_FAILED.code),
               ("storage-power-off-unsupported", "storage-unlocked-not-mounted", "storage-relock-failed"));
}

#[test]
fn a_passphrase_is_one_bounded_line_and_never_printed() {
    let read = |raw: &[u8]| read_passphrase(&mut io::Cursor::new(raw.to_vec())).map(|secret| secret.as_str().to_owned());
    assert_eq!(read(b"correct horse \n").as_deref(), Some("correct horse "));
    assert_eq!(read("비밀 번호\n".as_bytes()).as_deref(), Some("비밀 번호"));
    let longest = "x".repeat(PASSPHRASE_MAX);
    assert_eq!(read(format!("{longest}\n").as_bytes()).as_deref(), Some(longest.as_str()));
    let too_long = format!("{longest}x\n");
    for bad in [&b""[..], b"\n", b"no newline", b"a\0b\n", b"\xff\xfe\n", too_long.as_bytes()] {
        assert_eq!(read(bad), None, "{bad:?}");
    }
    // Only the first line is taken; nothing after it is read.
    let mut input = io::Cursor::new(b"one\ntwo\n".to_vec());
    assert_eq!(read_passphrase(&mut input).unwrap().as_str(), "one");
    assert_eq!(input.position(), 4);
    assert_eq!(format!("{:?}", read_passphrase(&mut io::Cursor::new(b"secret\n".to_vec())).unwrap()), "Passphrase(<redacted>)");
    for (device, token) in [("../x", "0".repeat(64)), ("sdb1", "x".into())] {
        for reply in [unlock(device, &token), lock(device, &token), power_off(device, &token)] {
            assert_eq!(code(reply), "storage-device");
        }
    }
}
