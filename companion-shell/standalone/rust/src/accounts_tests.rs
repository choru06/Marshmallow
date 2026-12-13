// SPDX-License-Identifier: MIT
use super::*;
use zbus::zvariant::Value as Variant;

fn own<'a>(value: impl Into<Variant<'a>>) -> OwnedValue { value.into().try_to_owned().unwrap() }
fn record(name: &str, uid: u64, kind: i32) -> Fields {
    [("UserName", own(name)), ("RealName", own("홍 길동\u{202e}")), ("Uid", own(uid)), ("AccountType", own(kind)),
     ("IconFile", own("/var/lib/AccountsService/icons/a")), ("Locked", own(false)), ("SystemAccount", own(false))]
        .into_iter().map(|(key, value)| (key.to_owned(), value)).collect()
}
fn user(name: &str, uid: u64, admin: bool, locked: bool) -> User {
    User { uid, name: name.into(), real_name: String::new(), icon: None, admin, locked, system: false }
}
fn rows(value: &Value) -> Vec<(&str, bool)> {
    value["users"].as_array().unwrap().iter().map(|row| (row["name"].as_str().unwrap(), row["lastAdmin"] == true)).collect()
}

#[test]
fn a_record_is_read_only_with_every_field_of_its_exact_type() {
    let parsed = parse_user(&record("hong", 1000, 1)).unwrap();
    assert_eq!((parsed.uid, parsed.name.as_str(), parsed.admin, parsed.locked, parsed.system), (1000, "hong", true, false, false));
    // Display text loses invisible and direction characters.
    assert_eq!(parsed.real_name, "홍 길동");
    assert_eq!(parsed.icon.as_deref(), Some("/var/lib/AccountsService/icons/a"));
    assert!(!parse_user(&record("hong", 1000, 0)).unwrap().admin);
    // An unknown account type, a missing field or a mistyped one fails the record.
    assert!(parse_user(&record("hong", 1000, 2)).is_none());
    for key in ["Locked", "SystemAccount", "IconFile", "RealName", "Uid"] {
        let mut fields = record("hong", 1000, 0);
        fields.remove(key);
        assert!(parse_user(&fields).is_none(), "{key}");
    }
    let mut fields = record("hong", 1000, 0);
    fields.insert("Uid".into(), own(1000u32));
    assert!(parse_user(&fields).is_none());
    let mut fields = record("hong", 1000, 0);
    fields.insert("Locked".into(), own("false"));
    assert!(parse_user(&fields).is_none());
}

#[test]
fn names_are_taken_as_given_and_icons_only_as_plain_absolute_paths() {
    let long = "x".repeat(257);
    for bad in ["", "a b", "a/b", "a\u{200b}", "a\n", long.as_str()] {
        assert!(parse_user(&record(bad, 1000, 0)).is_none(), "{bad:?}");
    }
    assert!(parse_user(&record("한글", 1000, 0)).is_some());
    for (path, kept) in [("", false), ("icons/a", false), ("/a/../b", false), ("/a/./b", false), ("//a", false), ("/a/", false), ("/a\u{202e}b", false), ("/a/b c", true)] {
        let mut fields = record("hong", 1000, 0);
        fields.insert("IconFile".into(), own(path));
        assert_eq!(parse_user(&fields).unwrap().icon.is_some(), kept, "{path:?}");
    }
}

#[test]
fn only_open_sessions_of_people_are_counted() {
    let sessions: Vec<(u32, String, String)> = [
        (1000, "user", "active"), (1000, "user", "online"), (1000, "user", "closing"), (1001, "user-early", "online"),
        (1002, "greeter", "active"), (1003, "background", "active"), (1004, "manager", "online"), (1005, "lock-screen", "active"),
    ].into_iter().map(|(uid, class, state)| (uid, class.to_owned(), state.to_owned())).collect();
    assert_eq!(count_sessions(&sessions), HashMap::from([(1000, 2), (1001, 1)]));
}

#[test]
fn the_only_administrator_is_marked_and_system_accounts_are_left_out() {
    let mut daemon = user("daemon", 2, false, false);
    daemon.system = true;
    let users = vec![user("kim", 1001, false, false), user("hong", 1000, true, false), daemon];
    let counts = HashMap::from([(1001, 1)]);
    let value = listing(users, 1000, Some(&counts)).unwrap();
    assert_eq!(rows(&value), [("hong", true), ("kim", false)]);
    assert_eq!((value["currentUser"].as_str(), value["adminCount"].as_u64(), value["sessionsKnown"].as_bool()), (Some("hong"), Some(1), Some(true)));
    let users = value["users"].as_array().unwrap();
    assert_eq!((users[0]["current"].as_bool(), users[1]["current"].as_bool()), (Some(true), Some(false)));
    // Another person's running session is reported, and nobody running is zero.
    assert_eq!((users[0]["sessions"].as_u64(), users[1]["sessions"].as_u64()), (Some(0), Some(1)));
}

#[test]
fn a_locked_administrator_does_not_count_as_a_spare() {
    let both = vec![user("a", 1000, true, false), user("b", 1001, true, false)];
    assert_eq!(rows(&listing(both, 1000, None).unwrap()), [("a", false), ("b", false)]);
    let one_locked = vec![user("a", 1000, true, false), user("b", 1001, true, true)];
    assert_eq!(rows(&listing(one_locked, 1000, None).unwrap()), [("a", true), ("b", false)]);
    let alone_locked = vec![user("a", 1000, true, true), user("b", 1001, false, false)];
    assert_eq!(rows(&listing(alone_locked, 1001, None).unwrap()), [("a", true), ("b", false)]);
}

#[test]
fn unknown_sessions_are_not_zero_and_duplicates_fail_the_listing() {
    let value = listing(vec![user("a", 1000, true, false)], 1000, None).unwrap();
    assert!(value["users"][0]["sessions"].is_null() && value["sessionsKnown"] == false);
    // The current user may be missing, e.g. a system account running the shell.
    assert!(listing(vec![user("a", 1000, true, false)], 5, None).unwrap()["currentUser"].is_null());
    assert!(listing(vec![user("a", 1000, true, false), user("a", 1001, false, false)], 1000, None).is_none());
    assert!(listing(vec![user("a", 1000, true, false), user("b", 1000, false, false)], 1000, None).is_none());
}

#[test]
fn host_tools_are_listed_but_never_run() {
    let value = host_tools(|name| matches!(name, "passwd" | "kcmshell6"));
    let tools = value["tools"].as_array().unwrap();
    let available: Vec<&str> = tools.iter().filter(|tool| tool["available"] == true).map(|tool| tool["id"].as_str().unwrap()).collect();
    assert_eq!(available, ["plasma-module", "passwd"]);
    let passwd = tools.iter().find(|tool| tool["id"] == "passwd").unwrap();
    assert_eq!(passwd["command"], json!(["passwd"]));
    assert_eq!((passwd["terminal"].as_bool(), passwd["tasks"].clone()), (Some(true), json!(["password"])));
    // Only fixed argument lists: no user name, password or other input is ever part of a command.
    for tool in tools {
        assert!(tool["command"].as_array().unwrap().iter().all(|part| part.as_str().is_some_and(|part| !part.starts_with('-'))));
    }
}
