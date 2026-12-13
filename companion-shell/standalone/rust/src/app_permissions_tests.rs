// SPDX-License-Identifier: MIT
// Pure parts only: nothing here talks to a bus, changes a permission or opens a device.
use super::*;

fn strings(values: &[&str]) -> Vec<String> { values.iter().map(|value| (*value).to_owned()).collect() }
fn granted(entries: &[(&str, &[&str])]) -> Granted {
    entries.iter().map(|(app, values)| ((*app).to_owned(), strings(values))).collect()
}
fn table(name: &str) -> &'static Table { TABLES.iter().find(|table| table.name == name).unwrap() }
fn read(listed: Option<Vec<(&str, Option<Granted>)>>, file: bool) -> TableRead {
    TableRead { listed: listed.map(|rows| rows.into_iter().map(|(id, granted)| (id.to_owned(), granted)).collect()), file, cut: false }
}
fn code<T>(reply: Reply<T>) -> &'static str { reply.err().map_or("ok", |error| error.code) }

#[test]
fn app_ids_are_reverse_dns_names() {
    for good in ["org.mozilla.firefox", "com.example.My_App", "org.gnome.Nautilus-2", "snap.foo", "_a.b"] {
        assert!(app_id(good), "{good}");
    }
    let long = format!("a.{}", "b".repeat(254));
    for bad in ["", "firefox", ".a", "a.", "a..b", "1a.b", "a.1b", "a.b c", "a.b/c", "a.b\u{202e}", "a.b\\x2d", long.as_str()] {
        assert!(!app_id(bad), "{bad}");
    }
}

#[test]
fn stored_strings_are_read_only_when_their_meaning_is_known() {
    let choice = |values: &[&str]| grant(Values::Choice, &strings(values));
    assert_eq!(choice(&["yes"]), Some(("allowed", None)));
    assert_eq!(choice(&["no"]), Some(("denied", None)));
    assert_eq!(choice(&["ask"]), Some(("ask", None)));
    for bad in [&[][..], &["YES"], &["yes", "no"], &["maybe"], &[""]] { assert_eq!(choice(bad), None, "{bad:?}"); }
    let location = |values: &[&str]| grant(Values::Location, &strings(values));
    assert_eq!(location(&["EXACT", "1700000000"]), Some(("allowed", Some("exact"))));
    assert_eq!(location(&["CITY"]), Some(("allowed", Some("city"))));
    assert_eq!(location(&["NONE", "0"]), Some(("denied", None)));
    for bad in [&[][..], &["exact"], &["EXACT", "soon"], &["EXACT", ""], &["EXACT", "1", "2"], &["PRECISE", "1"]] {
        assert_eq!(location(bad), None, "{bad:?}");
    }
    // A restore entry grants by existing; its strings are not shown.
    assert_eq!(grant(Values::Restore, &strings(&["GRANTED"])), Some(("saved", None)));
    assert_eq!(grant(Values::Restore, &[]), Some(("saved", None)));
}

#[test]
fn restore_tokens_are_never_shown() {
    let token = "6d1f0a8e-2b9c-4e55-9d7f-0c3a1b2c3d4e";
    let (shown, kind) = resource(table("screencast"), token).unwrap();
    assert!(token_ref_shape(&shown), "{shown}");
    assert!(!shown.contains(token) && shown != token_ref("remote-desktop", token));
    assert_eq!((shown.clone(), kind), (token_ref("screencast", token), "screencast"));
    assert_eq!(resource(table("screencast"), "not a token!").map(|(_, kind)| kind), Some(UNKNOWN));
    assert_eq!(resource(table("devices"), "camera"), Some(("camera".into(), "camera")));
    assert_eq!(resource(table("devices"), "usb"), Some(("usb".into(), UNKNOWN)));
    assert_eq!(resource(table("devices"), "a b"), None);
    for bad in ["token-", "token-0123456789abcdeg", "token-0123456789ABCDEF", "0123456789abcdef", "token-0123456789abcdef0"] {
        assert!(!token_ref_shape(bad), "{bad}");
    }
}

#[test]
fn rows_group_identified_apps_and_set_aside_host_entries() {
    let devices = read(Some(vec![
        ("camera", Some(granted(&[("org.example.Chat", &["yes"]), ("", &["yes"]), ("bad id", &["yes"])]))),
        ("microphone", Some(granted(&[("org.example.Chat", &["no"]), ("org.example.Odd", &["sometimes"])]))),
    ]), true);
    let location = read(Some(vec![("location", Some(granted(&[("org.example.Chat", &["STREET", "1700000000"])])))]), true);
    let screencast = read(Some(vec![("6d1f0a8e-2b9c", Some(granted(&[("org.example.Meet", &["GRANTED"])])))]), true);
    let value = organize(Some(2), vec![(table("devices"), devices), (table("location"), location), (table("screencast"), screencast)]);
    assert_eq!(value["store"], "ready");
    assert_eq!(value["apps"], json!([
        {"appId": "org.example.Chat", "permissions": [
            {"table": "devices", "id": "camera", "kind": "camera", "state": "allowed", "revocable": true},
            {"table": "devices", "id": "microphone", "kind": "microphone", "state": "denied", "revocable": true},
            {"table": "location", "id": "location", "kind": "location", "state": "allowed", "accuracy": "street", "revocable": true}]},
        {"appId": "org.example.Meet", "permissions": [
            {"table": "screencast", "id": token_ref("screencast", "6d1f0a8e-2b9c"), "kind": "screencast", "state": "saved", "revocable": true}]},
        {"appId": "org.example.Odd", "permissions": [
            {"table": "devices", "id": "microphone", "kind": "microphone", "state": "unknown", "revocable": false}]},
    ]));
    // A host app the portal could not name is shown, but never offered for revocation.
    assert_eq!(value["unidentified"], json!([{"table": "devices", "id": "camera", "kind": "camera", "state": "allowed", "revocable": false}]));
    assert_eq!(value["unreadableEntries"], 1);
    assert!(!value.to_string().contains("6d1f0a8e"));
}

#[test]
fn an_old_store_offers_nothing_to_revoke() {
    for version in [None, Some(1)] {
        let devices = read(Some(vec![("camera", Some(granted(&[("org.example.Chat", &["yes"])])))]), true);
        let value = organize(version, vec![(table("devices"), devices)]);
        assert_eq!(value["apps"][0]["permissions"][0]["revocable"], false, "{version:?}");
        assert_eq!(value["apps"][0]["permissions"][0]["state"], "allowed");
    }
}

#[test]
fn table_states_separate_missing_empty_and_unreadable() {
    let reads = vec![
        (table("devices"), read(None, true)),
        (table("notifications"), read(Some(vec![]), false)),
        (table("location"), read(Some(vec![]), true)),
        (table("background"), read(Some(vec![("background", None)]), true)),
        (table("screenshot"), read(Some(vec![("screenshot", Some(granted(&[])))]), true)),
    ];
    let value = organize(Some(2), reads);
    assert_eq!(value["tables"], json!([
        {"table": "devices", "state": "unreadable"}, {"table": "notifications", "state": "missing"},
        {"table": "location", "state": "empty"}, {"table": "background", "state": "partial"},
        {"table": "screenshot", "state": "ready"}]));
    assert_eq!((value["apps"].clone(), value["truncated"].clone()), (json!([]), json!(false)));
    let cut = TableRead { listed: Some(vec![]), file: true, cut: true };
    assert_eq!(organize(Some(2), vec![(table("devices"), cut)])["truncated"], true);
    for store in ["unavailable", "inactive", "unknown"] {
        let value = unobserved(store);
        assert_eq!((value["store"].as_str(), value["apps"].clone()), (Some(store), json!([])));
    }
}

#[test]
fn rows_are_bounded() {
    let many: Vec<(String, Vec<String>)> = (0..MAX_ROWS + 5).map(|index| (format!("org.example.App{index}"), strings(&["yes"]))).collect();
    let devices = TableRead { listed: Some(vec![("camera".into(), Some(many.into_iter().collect()))]), file: true, cut: false };
    let value = organize(Some(2), vec![(table("devices"), devices)]);
    assert_eq!((value["apps"].as_array().map(Vec::len), value["truncated"].as_bool()), (Some(MAX_ROWS), Some(true)));
}

#[test]
fn revocation_takes_only_allowed_tables_ids_and_named_apps() {
    // Each of these is refused before any bus is reached.
    for (table, id, app) in [("documents", "abc", "org.example.App"), ("devices", "usb", "org.example.App"),
                             ("devices", "camera", ""), ("devices", "camera", "app"), ("location", "camera", "org.example.App"),
                             ("screencast", "6d1f0a8e-2b9c", "org.example.App"), ("screencast", "token-xyz", "org.example.App"),
                             ("Devices", "camera", "org.example.App")] {
        assert_eq!(code(revoke(table, id, app)), "app-permission-invalid", "{table} {id} {app}");
    }
}

#[test]
fn camera_holders_come_from_video_nodes() {
    for good in ["/dev/video0", "/dev/video12", "/dev/video9999"] { assert!(camera_link(Path::new(good)).is_some(), "{good}"); }
    for bad in ["/dev/video", "/dev/videox", "/dev/video0 (deleted)", "/dev/media0", "/dev/v4l/by-id/x", "video0", "/dev/video12345", "/tmp/dev/video0"] {
        assert_eq!(camera_link(Path::new(bad)), None, "{bad}");
    }
}

#[test]
fn app_ids_come_from_systemd_unit_names() {
    let unit = |name: &str| cgroup_app(&format!("0::/user.slice/user-1000.slice/user@1000.service/app.slice/{name}\n"));
    assert_eq!(unit("app-flatpak-org.mozilla.firefox-12345.scope").as_deref(), Some("org.mozilla.firefox"));
    assert_eq!(unit("app-gnome-org.gnome.Terminal-4321.scope").as_deref(), Some("org.gnome.Terminal"));
    assert_eq!(unit("app-org.kde.dolphin-a1b2.scope").as_deref(), Some("org.kde.dolphin"));
    assert_eq!(unit("app-org.kde.konsole@7f3e.service").as_deref(), Some("org.kde.konsole"));
    assert_eq!(unit("app-gnome-org.gnome.Nautilus@abc.service").as_deref(), Some("org.gnome.Nautilus"));
    assert_eq!(unit("app-org.example.My\\x2dApp.service").as_deref(), Some("org.example.My-App"));
    for bad in ["app-firefox-1.scope", "app-org.example.App.scope", "session-2.scope", "app-a-b-org.example.App-1.scope",
                "app-org.example.App", "app-org.example.\\x41pp.service", "pipewire.service"] {
        assert_eq!(unit(bad), None, "{bad}");
    }
    // Only the unified hierarchy line is read.
    assert_eq!(cgroup_app("1:name=systemd:/app-flatpak-org.example.App-1.scope\n"), None);
}

#[test]
fn hidden_processes_are_detected_from_the_proc_mount() {
    let line = |options: &str| format!("22 26 0:21 / /proc rw,nosuid,nodev,noexec,relatime shared:12 - proc proc {options}\n");
    assert_eq!(proc_hidden(&line("rw")), Some(false));
    assert_eq!(proc_hidden(&line("rw,hidepid=0")), Some(false));
    assert_eq!(proc_hidden(&line("rw,hidepid=off,subset=pid")), Some(false));
    assert_eq!(proc_hidden(&line("rw,hidepid=2")), Some(true));
    assert_eq!(proc_hidden(&line("rw,hidepid=invisible")), Some(true));
    // The last mount on /proc wins; other mounts are ignored.
    assert_eq!(proc_hidden(&format!("{}{}", line("rw,hidepid=2"), line("rw"))), Some(false));
    assert_eq!(proc_hidden("30 22 0:5 / /dev rw - devtmpfs udev rw\n31 22 0:21 / /proc2 rw - proc proc rw\n"), None);
    assert_eq!(proc_hidden(""), None);
}

#[test]
fn the_camera_is_idle_only_when_nothing_could_be_missed() {
    let holders = |rows: Vec<Value>, unreadable, others, partial| Some(Holders { rows, unreadable, others, partial, truncated: false });
    let user = json!({"pid": 7, "name": "chat", "appId": "org.example.Chat", "relay": false, "identified": true, "devices": ["video0"]});
    assert_eq!(camera(Some(1), false, holders(vec![user], 3, 9, true))["state"], "in-use");
    assert_eq!(camera(Some(0), true, holders(vec![], 0, 0, false))["state"], "no-device");
    assert_eq!(camera(Some(2), true, holders(vec![], 0, 0, false))["state"], "idle");
    let others = camera(Some(2), true, holders(vec![], 0, 4, false));
    assert_eq!((others["state"].as_str(), others["ownIdle"].as_bool()), (Some("unverified"), Some(true)));
    for (nodes, visible, unreadable, partial) in [(None, true, 0, false), (Some(1), false, 0, false), (Some(1), true, 1, false), (Some(1), true, 0, true)] {
        let value = camera(nodes, visible, holders(vec![], unreadable, 0, partial));
        assert_eq!(value["state"], "unverified", "{nodes:?} {visible} {unreadable} {partial}");
    }
    assert_eq!(camera(Some(1), true, None)["state"], "unverified");
}
