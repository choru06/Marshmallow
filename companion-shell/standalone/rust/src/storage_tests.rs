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
