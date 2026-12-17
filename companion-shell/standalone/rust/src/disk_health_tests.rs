// SPDX-License-Identifier: MIT
use super::*;

fn own<'a>(value: impl Into<Variant<'a>>) -> OwnedValue { value.into().try_to_owned().unwrap() }
fn fields(rows: Vec<(&str, OwnedValue)>) -> Fields { rows.into_iter().map(|(key, value)| (key.to_owned(), value)).collect() }
fn object(path: &str) -> OwnedObjectPath { OwnedObjectPath::try_from(path).unwrap() }

const ATA_DRIVE: &str = "/org/freedesktop/UDisks2/drives/ACME_HDD_SERIAL123";
const NVME_DRIVE: &str = "/org/freedesktop/UDisks2/drives/ACME_NVMe_SERIAL456";
const READER: &str = "/org/freedesktop/UDisks2/drives/Card_Reader";

fn drive(model: &str, size: u64) -> Fields {
    fields(vec![("Vendor", own("ACME")), ("Model", own(model)), ("Size", own(size)), ("ConnectionBus", own("")),
                ("Removable", own(false)), ("Serial", own("SERIAL123")), ("WWN", own("0x5000"))])
}
fn ata_fields() -> Fields {
    fields(vec![("SmartSupported", own(true)), ("SmartEnabled", own(true)), ("SmartUpdated", own(1_700_000_000u64)),
                ("SmartFailing", own(false)), ("SmartNumAttributesFailing", own(0i32)), ("SmartNumAttributesFailedInThePast", own(1i32)),
                ("SmartNumBadSectors", own(3i64)), ("SmartTemperature", own(308.15f64)), ("SmartPowerOnSeconds", own(7_200_000u64)),
                ("SmartSelftestStatus", own("success"))])
}
fn nvme_fields() -> Fields {
    fields(vec![("SmartUpdated", own(1_700_000_000u64)), ("SmartCriticalWarning", own(Vec::<String>::new())),
                ("SmartTemperature", own(313u16)), ("SmartPowerOnHours", own(50u64)), ("SmartSelftestStatus", own(""))])
}
fn block(drive: &str) -> Fields { fields(vec![("Drive", own(ObjectPath::try_from(drive).unwrap()))]) }
fn objects() -> Objects {
    HashMap::from([
        (object(ATA_DRIVE), HashMap::from([(DRIVE.to_owned(), drive("HDD\u{202e}  1TB", 1_000_000)), (ATA.to_owned(), ata_fields())])),
        (object(NVME_DRIVE), HashMap::from([(DRIVE.to_owned(), drive("Fast NVMe", 2_000_000)), (NVME.to_owned(), nvme_fields())])),
        (object(READER), HashMap::from([(DRIVE.to_owned(), drive("Reader", 0))])),
        (object(&format!("{BLOCKS}sda")), HashMap::from([(BLOCK.to_owned(), block(ATA_DRIVE))])),
        (object(&format!("{BLOCKS}sda1")), HashMap::from([(BLOCK.to_owned(), block(ATA_DRIVE)), (PARTITION.to_owned(), Fields::new())])),
        (object(&format!("{BLOCKS}nvme0n1")), HashMap::from([(BLOCK.to_owned(), block(NVME_DRIVE))])),
        (object(&format!("{BLOCKS}dm_2d0")), HashMap::from([(BLOCK.to_owned(), block("/"))])),
    ])
}
fn interface<'a>(objects: &'a mut Objects, path: &str, name: &str) -> &'a mut Fields {
    objects.get_mut(&object(path)).unwrap().get_mut(name).unwrap()
}
fn listed(objects: &Objects, logs: &HashMap<String, Log>) -> Value {
    let mut inventory = list_disks(objects).unwrap();
    assert!(!inventory.truncated);
    for (path, disk) in &mut inventory.rows {
        if disk.smart.kind == "nvme" { read_log(&mut disk.smart, logs.get(path)); }
    }
    inventory.value()["drives"].take()
}

#[test]
fn drives_report_smart_without_serials_or_paths() {
    let logs = HashMap::from([(NVME_DRIVE.to_owned(), Err("denied"))]);
    let value = listed(&objects(), &logs);
    assert_eq!(value, json!([
        {"devices": ["nvme0n1"], "vendor": "ACME", "model": "Fast NVMe", "size": 2_000_000, "bus": "", "removable": false,
         "smart": {"source": "nvme", "state": "unknown", "log": "denied", "updatedAt": 1_700_000_000u64, "temperatureC": 40,
                   "powerOnHours": 50, "criticalWarnings": []}},
        {"devices": ["sda"], "vendor": "ACME", "model": "HDD 1TB", "size": 1_000_000, "bus": "", "removable": false,
         "smart": {"source": "ata", "state": "warning", "updatedAt": 1_700_000_000u64, "temperatureC": 35, "powerOnHours": 2000,
                   "failingAttributes": 0, "attributesFailedInPast": 1, "badSectors": 3, "selfTest": "success"}},
    ]));
    let text = value.to_string();
    assert!(!text.contains("SERIAL") && !text.contains("0x5000") && !text.contains("/org/"), "{text}");
}

#[test]
fn missing_unsupported_and_uncollected_data_is_never_reported_as_healthy() {
    let mut gone = objects();
    interface(&mut gone, ATA_DRIVE, ATA).remove("SmartFailing");
    // A mistyped value counts as missing too.
    interface(&mut gone, ATA_DRIVE, ATA).insert("SmartNumBadSectors".into(), own("3"));
    let rows = listed(&gone, &HashMap::new());
    let smart = &rows[1]["smart"];
    assert_eq!((&smart["state"], &smart["missing"]), (&json!("unknown"), &json!(["SmartFailing", "SmartNumBadSectors"])));
    assert!(smart["badSectors"].is_null());

    let mut unsupported = objects();
    interface(&mut unsupported, ATA_DRIVE, ATA).insert("SmartSupported".into(), own(false));
    assert_eq!(listed(&unsupported, &HashMap::new())[1]["smart"], json!({"source": "ata", "state": "unsupported"}));
    let mut disabled = objects();
    interface(&mut disabled, ATA_DRIVE, ATA).insert("SmartEnabled".into(), own(false));
    assert_eq!(listed(&disabled, &HashMap::new())[1]["smart"]["state"], "disabled");
    let mut stale = objects();
    interface(&mut stale, NVME_DRIVE, NVME).insert("SmartUpdated".into(), own(0u64));
    assert_eq!(listed(&stale, &HashMap::new())[0]["smart"], json!({"source": "nvme", "state": "not-collected", "log": "skipped"}));
    // No SMART interface at all: a USB bridge, a memory card or a virtual disk.
    let mut plain = objects();
    objects_without(&mut plain, ATA_DRIVE, ATA);
    assert_eq!(listed(&plain, &HashMap::new())[1]["smart"], json!({"source": null, "state": "not-reported"}));
    // A mistyped drive property is not guessed about.
    let mut broken = objects();
    interface(&mut broken, ATA_DRIVE, DRIVE).insert("Size".into(), own("big"));
    let intact = listed(&broken, &HashMap::new());
    assert_eq!(intact.as_array().unwrap().len(), 1);
    assert_eq!(intact[0]["devices"], json!(["nvme0n1"]));
}

fn objects_without(objects: &mut Objects, path: &str, name: &str) {
    objects.get_mut(&object(path)).unwrap().remove(name);
}

#[test]
fn nvme_health_logs_and_warnings_decide_the_state() {
    let log = fields(vec![("percent_used", own(100u8)), ("avail_spare", own(90u8)), ("spare_thresh", own(10u8)),
                          ("media_errors", own(0u64))]);
    let logs = HashMap::from([(NVME_DRIVE.to_owned(), Ok(log))]);
    let rows = listed(&objects(), &logs);
    let smart = &rows[0]["smart"];
    assert_eq!((&smart["state"], &smart["log"], &smart["percentUsed"]), (&json!("warning"), &json!("read"), &json!(100)));
    let state = |warnings: Vec<&str>, log: Option<&Log>| {
        let mut nvme_fields = nvme_fields();
        nvme_fields.insert("SmartCriticalWarning".into(), own(warnings.into_iter().map(str::to_owned).collect::<Vec<_>>()));
        let mut smart = nvme(&nvme_fields);
        read_log(&mut smart, log);
        verdict(&smart)
    };
    assert_eq!(state(vec![], None), "unknown");
    assert_eq!(state(vec!["temperature"], None), "warning");
    assert_eq!(state(vec!["temperature", "spare"], None), "failing");
    assert_eq!(state(vec!["Bad Name"], None), "unknown");
    let low_spare = Ok(fields(vec![("avail_spare", own(5u8)), ("spare_thresh", own(10u8))]));
    assert_eq!(state(vec![], Some(&low_spare)), "warning");
    let errors = Ok(fields(vec![("media_errors", own(2u64))]));
    assert_eq!(state(vec![], Some(&errors)), "warning");
    assert_eq!(state(vec![], Some(&Err("unavailable"))), "unknown");
    assert_eq!(state(vec![], Some(&Ok(Fields::new()))), "unknown");
    assert_eq!(state(vec!["degraded"], Some(&Err("denied"))), "failing");
}

#[test]
fn ata_verdicts_and_temperatures() {
    let base = || Smart { kind: "ata", supported: Some(true), enabled: Some(true), updated: Some(1), failing: Some(false),
                          failing_attributes: Some(0), bad_sectors: Some(0), kelvin: Some(300.0), ..Smart::default() };
    assert_eq!(verdict(&base()), "ok");
    assert_eq!(verdict(&Smart { failing: Some(true), ..base() }), "failing");
    assert_eq!(verdict(&Smart { failing_attributes: Some(2), ..base() }), "warning");
    // -1 is UDisks' "unknown" count.
    assert_eq!(verdict(&Smart { bad_sectors: Some(-1), failing_attributes: Some(-1), ..base() }), "unknown");
    assert_eq!(verdict(&Smart { enabled: None, ..base() }), "unknown");
    assert_eq!(verdict(&Smart { updated: None, ..base() }), "unknown");
    assert_eq!(verdict(&Smart::default()), "not-reported");
    assert!(smart_value(&Smart { bad_sectors: Some(-1), ..base() })["badSectors"].is_null());
    assert_eq!(celsius(Some(308.15)), Some(35));
    assert_eq!(celsius(Some(233.15)), Some(-40));
    for unknown in [None, Some(0.0), Some(f64::NAN), Some(-5.0), Some(500.0)] { assert_eq!(celsius(unknown), None); }
    assert_eq!(label(" Samsung\u{200b}SSD\t 980\u{202e} "), "Samsung SSD 980");
    assert_eq!(label(&"x".repeat(100)).len(), 64);
}

#[test]
fn only_authorization_errors_count_as_denied() {
    for name in ["org.freedesktop.DBus.Error.AccessDenied", "org.freedesktop.UDisks2.Error.NotAuthorized",
                 "org.freedesktop.UDisks2.Error.NotAuthorizedCanObtain", "org.freedesktop.UDisks2.Error.NotAuthorizedDismissed"] {
        assert!(refused_name(name), "{name}");
    }
    for name in ["org.freedesktop.UDisks2.Error.Failed", "org.freedesktop.UDisks2.Error.NotSupported",
                 "org.freedesktop.DBus.Error.ServiceUnknown"] {
        assert!(!refused_name(name), "{name}");
    }
}

const MOUNTINFO: &str = "\
22 1 259:2 / / rw,relatime shared:1 - ext4 /dev/nvme0n1p2 rw
23 22 259:2 /home /home rw,relatime shared:2 - ext4 /dev/nvme0n1p2 rw
24 22 0:5 / /proc rw,nosuid - proc proc rw
25 22 259:1 / /boot/efi rw,relatime shared:3 - vfat /dev/nvme0n1p1 rw,fmask=0077
26 22 7:0 / /snap/core/1 ro,nodev - squashfs /dev/loop0 ro
27 22 0:30 / /run/user/1000 rw - tmpfs tmpfs rw
28 22 8:17 / /run/media/me/My\\040USB rw,nosuid shared:9 master:2 - exfat /dev/sdb1 rw
29 22 0:40 / /tank rw - zfs tank rw
30 22 0:41 / /tank/home rw - zfs tank/home rw
31 22 8:33 / /mnt/old rw - ext4 /dev/sdc1 ro
32 22 8:49 / /mnt/hidden\u{202e} rw - ext4 /dev/sdd1 rw
33 22 0:50 / /net rw - nfs4 server:/export rw
not a mount line
34 22 8:65 / /mnt/bad\\x rw - ext4 /dev/sde1 rw
";

#[test]
fn mountinfo_is_unescaped_and_malformed_lines_are_noticed() {
    assert_eq!(unescape("My\\040USB"), Some(b"My USB".to_vec()));
    assert_eq!(unescape("a\\134b\\011"), Some(b"a\\b\t".to_vec()));
    for bad in ["x\\9", "x\\04", "x\\400"] { assert_eq!(unescape(bad), None, "{bad}"); }
    let (mounts, malformed) = parse_mounts(MOUNTINFO);
    assert!(malformed);
    assert_eq!(mounts.len(), 12);
    assert_eq!(mounts[6], Mount { key: "8:17".into(), point: "/run/media/me/My USB".into(), kind: "exfat".into(),
                                  source: "/dev/sdb1".into(), read_only: false });
    assert_eq!((mounts[8].key.as_str(), mounts[9].read_only), ("zfs:tank", true));
    let (_, clean) = parse_mounts("22 1 8:1 / / rw - ext4 /dev/sda1 rw\n\n");
    assert!(!clean);
}

#[test]
fn space_is_grouped_per_filesystem_and_partial_results_are_marked() {
    let (mounts, malformed) = parse_mounts(MOUNTINFO);
    let mut asked = Vec::new();
    let value = space_report(mounts, malformed, |points| {
        asked.clone_from(&points);
        points.iter().map(|point| (point != Path::new("/mnt/old")).then(|| (space(4096, 4096, 1000, 500, 400).unwrap(), false))).collect()
    });
    let points: Vec<&str> = asked.iter().map(|point| point.to_str().unwrap()).collect();
    assert_eq!(points, ["/", "/boot/efi", "/mnt/old", "/run/media/me/My USB", "/tank"]);
    assert_eq!(value["partial"], true);
    assert_eq!(value["unmeasured"], json!(["/mnt/old"]));
    let rows = value["filesystems"].as_array().unwrap();
    assert_eq!(rows[0], json!({"mountPoint": "/", "alsoMountedAt": ["/home"], "device": "nvme0n1p2", "type": "ext4",
        "total": 4_096_000, "used": 2_048_000, "available": 1_638_400, "reserved": 409_600, "usedPercent": 56,
        "readOnly": false, "level": "ok"}));
    assert_eq!((&rows[3]["alsoMountedAt"], &rows[3]["device"]), (&json!(["/tank/home"]), &json!("tank")));
    assert_eq!(rows.len(), 4);
    // A table that was read whole is not partial.
    let (mounts, malformed) = parse_mounts("22 1 8:1 / / rw - ext4 /dev/sda1 ro\n");
    let value = space_report(mounts, malformed, |points| points.iter().map(|_| Some((space(1, 1, 100, 50, 50).unwrap(), false))).collect());
    assert_eq!((&value["partial"], &value["filesystems"][0]["level"]), (&json!(false), &json!("read-only")));
}

#[test]
fn impossible_user_space_is_unmeasured_not_spendable() {
    let (mounts, malformed) = parse_mounts("11 1 8:1 / /data rw - ext4 /dev/sda1 rw\n");
    let value = space_report(mounts, malformed, |_| {
        vec![space(4096, 4096, 100, 3, 40).map(|space| (space, false))]
    });
    assert_eq!(value["filesystems"], json!([]));
    assert_eq!(value["partial"], true);
    assert_eq!(value["unmeasured"], json!(["/data"]));
}

#[test]
fn writable_alias_wins_over_a_short_read_only_mount() {
    let (mounts, malformed) = parse_mounts("\
11 1 8:1 / /archive ro - ext4 /dev/sda1 rw
12 1 8:1 /data /home/data rw - ext4 /dev/sda1 rw
13 1 8:2 / /media rw - ext4 /dev/sda2 rw
14 1 8:3 / /backup ro - ext4 /dev/sda3 rw
15 1 8:4 / /other rw - ext4 /dev/sda4 rw
");
    let value = space_report(mounts, malformed, |points| {
        points.iter().map(|point| {
            let (available, read_only) = match point.to_str().unwrap() {
                "/archive" => (0, true),
                "/home/data" => (0, false),
                "/media" => (GIB, false),
                "/backup" => (0, false),
                "/other" => (GIB, true),
                _ => unreachable!(),
            };
            Some((space(1, 1, 16 * GIB, available + GIB, available).unwrap(), read_only))
        }).collect()
    });
    assert_eq!(value["partial"], false);
    let rows = value["filesystems"].as_array().unwrap();
    assert_eq!(rows.len(), 4);
    assert_eq!(rows[0]["level"], "read-only");
    assert_eq!(rows[1]["mountPoint"], "/home/data");
    assert_eq!(rows[1]["alsoMountedAt"], json!(["/archive"]));
    assert_eq!(rows[1]["level"], "critical");
    assert_eq!(rows[2]["level"], "low");
    assert_eq!(rows[3]["level"], "read-only");
}

#[test]
fn hidden_writable_alias_does_not_make_the_displayed_mount_writable() {
    let (mounts, malformed) = parse_mounts("\
11 1 8:1 / /archive ro - ext4 /dev/sda1 rw
12 1 8:1 /data /home/hidden\u{202e} rw - ext4 /dev/sda1 rw
");
    let value = space_report(mounts, malformed, |points| {
        assert_eq!(points, [Path::new("/archive")]);
        vec![Some((space(1, 1, 100, 0, 0).unwrap(), false))]
    });
    assert_eq!(value["partial"], true);
    assert_eq!(value["filesystems"][0]["level"], "read-only");
    assert_eq!(value["filesystems"][0]["alsoMountedAt"], json!([]));
}

#[test]
fn shadowed_mounts_are_not_probed_or_mislabeled_but_other_aliases_survive() {
    let (mounts, malformed) = parse_mounts("\
11 1 8:1 / /data rw - ext4 /dev/sda1 rw
12 1 8:1 / /safe/data rw - ext4 /dev/sda1 rw
13 1 0:5 / /data rw - tmpfs tmpfs rw
14 1 8:2 / /other ro - ext4 /dev/sda2 rw
15 1 8:3 / /other rw - ext4 /dev/sda3 rw
");
    let value = space_report(mounts, malformed, |points| {
        assert_eq!(points, [Path::new("/safe/data")]);
        vec![Some((space(1, 1, 100, 0, 0).unwrap(), false))]
    });
    assert_eq!(value["partial"], true);
    assert_eq!(value["filesystems"][0]["device"], "sda1");
    assert_eq!(value["filesystems"][0]["level"], "critical");
    assert_eq!(value["filesystems"][0]["alsoMountedAt"], json!([]));
}

#[test]
fn the_probe_limit_applies_to_filesystems_not_bind_mounts() {
    let mut table = String::new();
    for at in 0..=MAX_FILESYSTEMS {
        table.push_str(&format!("{} 1 8:{at} / /disk{at:03} rw - ext4 /dev/disk{at} rw\n", at + 1));
    }
    for at in 0..10 {
        table.push_str(&format!("{} 1 8:0 / /long/bind{at} rw - ext4 /dev/disk0 rw\n", at + 100));
    }
    let (mounts, malformed) = parse_mounts(&table);
    let value = space_report(mounts, malformed, |points| {
        assert_eq!(points.len(), MAX_FILESYSTEMS);
        assert_eq!(points[0], Path::new("/disk000"));
        vec![Some((space(1, 1, 100, 80, 80).unwrap(), false)); points.len()]
    });
    assert_eq!(value["partial"], true);
    assert_eq!(value["filesystems"].as_array().unwrap().len(), MAX_FILESYSTEMS);
    assert_eq!(value["filesystems"][0]["alsoMountedAt"].as_array().unwrap().len(), 4);
}

#[test]
fn levels_separate_shortage_from_small_filesystems() {
    const MIB: u64 = 1 << 20;
    let level_of = |total: u64, available: u64| level(&space(1, 1, total, available, available).unwrap(), false);
    // The byte limits do not apply to a small boot or EFI partition.
    assert_eq!(level_of(GIB, 300 * MIB), "ok");
    assert_eq!(level_of(GIB, 80 * MIB), "low");
    assert_eq!(level_of(GIB, 40 * MIB), "critical");
    assert_eq!(level_of(10 * GIB, 3 * GIB), "ok");
    assert_eq!(level_of(10 * GIB, 1536 * MIB), "low");
    assert_eq!(level_of(10 * GIB, 400 * MIB), "critical");
    assert_eq!(level_of(1000 * GIB, 95 * GIB), "low");
    assert_eq!(level_of(1000 * GIB, 0), "critical");
    // Blocks reserved for root are neither free nor counted as room.
    let reserved = space(1, 1, 100 * GIB, 10 * GIB, 4 * GIB).unwrap();
    assert_eq!((reserved.reserved, used_percent(&reserved), level(&reserved, false)), (6 * GIB, 96, "critical"));
    assert_eq!(level(&reserved, true), "read-only");
    for (fragment, block, blocks, free, available) in [(0, 0, 10, 1, 1), (1, 1, 0, 0, 0), (1, 1, 10, 11, 1), (1, 1, 10, 1, 11),
                                                       (1 << 40, 1, 1 << 20, 0, 0)] {
        assert_eq!(space(fragment, block, blocks, free, available), None);
    }
    assert_eq!(space(0, 512, 2, 1, 1).map(|space| space.total), Some(1024));
}

#[test]
fn real_filesystems_are_measured_and_missing_ones_are_not() {
    let measured = measure_all(vec![std::env::temp_dir(), PathBuf::from("/nonexistent/marshmallow")], Duration::from_secs(10));
    assert_eq!(measured.len(), 2);
    assert!(measured[0].is_some_and(|(space, _)| space.total > 0 && space.available <= space.total));
    assert_eq!(measured[1], None);
    assert!(measure_all(Vec::new(), Duration::from_secs(1)).is_empty());
}

#[test]
fn tools_are_listed_with_commands_but_never_run() {
    let value = tool_rows(|tool| match tool.id {
        "gnome-disks" => Some(vec!["/usr/bin/gnome-disks".into()]),
        "smartctl" => Some(vec!["/usr/sbin/smartctl".into()]),
        "kdiskmark" => Some(vec!["/usr/bin/flatpak".into(), "run".into(), "io.github.jonmagon.kdiskmark".into()]),
        _ => None,
    });
    let rows = value["tools"].as_array().unwrap();
    let row = |id: &str| rows.iter().find(|row| row["id"] == id).unwrap().clone();
    assert_eq!(rows.len(), TOOLS.len());
    assert_eq!(row("gnome-disks"), json!({"id": "gnome-disks", "name": "디스크 (GNOME Disks)", "purpose": "health",
        "installed": true, "admin": "asks", "terminal": false, "command": ["/usr/bin/gnome-disks"],
        "deviceCommand": ["/usr/bin/gnome-disks", "--block-device", "/dev/{device}"]}));
    let smartctl = row("smartctl");
    assert_eq!((&smartctl["command"], &smartctl["deviceCommand"], &smartctl["admin"]),
               (&Value::Null, &json!(["/usr/sbin/smartctl", "--all", "/dev/{device}"]), &json!("required")));
    assert_eq!(row("kdiskmark")["command"], json!(["/usr/bin/flatpak", "run", "io.github.jonmagon.kdiskmark"]));
    let gparted = row("gparted");
    assert_eq!((&gparted["installed"], &gparted["command"], &gparted["deviceCommand"]), (&json!(false), &Value::Null, &Value::Null));
    // The real lookup only reads the file system.
    assert_eq!(tools()["tools"].as_array().map(Vec::len), Some(TOOLS.len()));
}

#[tokio::test]
async fn cached_drive_receipt() {
    let mut data = list_disks(&objects()).unwrap();
    data.read_logs(Instant::now() + LOG_BUDGET, |path| async move {
        assert_eq!(path, NVME_DRIVE);
        Err("denied")
    }).await;
    let receipt = data.value();
    assert_eq!(receipt["partial"], true);
    assert_eq!(receipt["truncated"], false);
    assert_eq!(receipt["drives"][0]["smart"]["state"], "unknown");
    assert_eq!(receipt["drives"][1]["smart"]["state"], "warning");
}

fn clean_log() -> Log {
    Ok(fields(vec![("percent_used", own(20u8)), ("avail_spare", own(90u8)),
                   ("spare_thresh", own(10u8)), ("media_errors", own(0u64))]))
}

#[test]
fn damaged_siblings_and_aliases_are_isolated_not_guessed_or_reported_empty() {
    let mut mixed = objects();
    interface(&mut mixed, NVME_DRIVE, DRIVE).remove("Model");
    interface(&mut mixed, &format!("{BLOCKS}sda"), BLOCK).insert("Drive".into(), own("not a path"));
    let value = list_disks(&mixed).unwrap().value();
    assert_eq!(value["partial"], true);
    assert_eq!(value["truncated"], false);
    assert_eq!(value["drives"].as_array().unwrap().len(), 1);
    assert_eq!(value["drives"][0]["smart"]["state"], "warning");
    assert_eq!(value["drives"][0]["devices"], json!([]));
    interface(&mut mixed, ATA_DRIVE, DRIVE).remove("Size");
    assert!(list_disks(&mixed).is_none());
    assert_eq!(list_disks(&Objects::new()).unwrap().value(), json!({"drives": [], "partial": false, "truncated": false}));
}

#[test]
fn only_complete_consistent_cached_evidence_yields_ok() {
    let mut clean = objects();
    interface(&mut clean, ATA_DRIVE, ATA).insert("SmartNumBadSectors".into(), own(0i64));
    let mut data = list_disks(&clean).unwrap();
    read_log(&mut data.rows[0].1.smart, Some(&clean_log()));
    let value = data.value();
    assert_eq!(value["partial"], false);
    assert!(value["drives"].as_array().unwrap().iter().all(|drive| drive["smart"]["state"] == "ok"));
    for (field, invalid) in [("percent_used", 256), ("avail_spare", 101), ("spare_thresh", 101), ("media_errors", u64::MAX)] {
        let mut detail = clean_log().unwrap();
        detail.insert(field.into(), own(invalid));
        read_log(&mut data.rows[0].1.smart, Some(&Ok(detail)));
        let value = data.value();
        assert_eq!(value["partial"], true, "{field}");
        let expected = if field == "media_errors" { "warning" } else { "unknown" };
        assert_eq!(value["drives"][0]["smart"]["state"], expected, "{field}");
        assert!(!value.to_string().contains(&u64::MAX.to_string()));
    }
}

#[tokio::test]
async fn expired_or_slow_optional_log_never_loses_cached_siblings() {
    let mut data = list_disks(&objects()).unwrap();
    data.read_logs(Instant::now() - Duration::from_secs(1), |_| async { panic!("expired log started") }).await;
    assert_eq!(data.value()["drives"][0]["smart"]["log"], "skipped");
    let mut mixed = objects();
    let slow = format!("{DRIVES}slow");
    mixed.insert(object(&slow), HashMap::from([(DRIVE.into(), drive("Slow", 20)), (NVME.into(), nvme_fields())]));
    let mut data = list_disks(&mixed).unwrap();
    data.read_logs(Instant::now() + Duration::from_millis(50), |path| async move {
        if path == NVME_DRIVE { clean_log() } else { std::future::pending().await }
    }).await;
    let value = data.value();
    assert_eq!(value["partial"], true);
    assert_eq!(value["drives"][0]["smart"]["log"], "unavailable");
    assert_eq!(value["drives"][1]["smart"]["state"], "ok");
    assert_eq!(value["drives"][2]["smart"]["state"], "warning");
}

#[tokio::test]
async fn truncation_precedes_log_reads_and_uncached_drives_are_skipped() {
    let mut many = objects();
    interface(&mut many, NVME_DRIVE, NVME).insert("SmartUpdated".into(), own(0u64));
    let mut data = list_disks(&many).unwrap();
    data.read_logs(Instant::now() + LOG_BUDGET, |_| async { panic!("uncollected log started") }).await;
    for i in 0..=MAX_DRIVES {
        let path = object(&format!("{DRIVES}extra{i:02}"));
        many.insert(path, HashMap::from([(DRIVE.into(), drive(&format!("D{i:02}"), 10)), (NVME.into(), nvme_fields())]));
    }
    let mut data = list_disks(&many).unwrap();
    let calls = std::cell::Cell::new(0);
    data.read_logs(Instant::now() + LOG_BUDGET, |path| {
        assert_ne!(path, format!("{DRIVES}extra{MAX_DRIVES:02}"));
        calls.set(calls.get() + 1);
        std::future::ready(clean_log())
    }).await;
    let value = data.value();
    assert_eq!(calls.get(), MAX_DRIVES - 1);
    assert_eq!(value["drives"][0]["smart"]["state"], "warning");
    assert_eq!(value["drives"].as_array().unwrap().len(), MAX_DRIVES);
    assert_eq!(value["truncated"], true);
    assert_eq!(value["partial"], true);
    for i in 0..=MAX_OBJECTS {
        many.insert(object(&format!("{BLOCKS}dev{i}")), HashMap::new());
    }
    assert!(list_disks(&many).is_none());
}
