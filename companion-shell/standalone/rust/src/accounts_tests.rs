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

fn system(name: &str, uid: u64, admin: bool) -> User { User { system: true, ..user(name, uid, admin, false) } }
fn found(names: &'static [&'static str]) -> impl Fn(&str) -> Option<PathBuf> {
    move |name| names.iter().any(|known| *known == name).then(|| PathBuf::from(format!("/usr/bin/{name}")))
}

#[test]
fn the_last_administrator_who_can_sign_in_is_never_demoted() {
    let hong = user("hong", 1000, true, false);
    let kim = user("kim", 1001, false, false);
    // Alone, demoting oneself is refused like anyone else.
    let users = vec![hong.clone(), kim.clone()];
    assert_eq!(admin_change(&users, &hong, false).unwrap_err().code, "last-admin");
    // A locked administrator is no spare; a system account (root's group) neither.
    let locked = user("lee", 1002, true, true);
    let users = vec![hong.clone(), kim.clone(), locked.clone(), system("root", 0, true)];
    assert_eq!(admin_change(&users, &hong, false).unwrap_err().code, "last-admin");
    // The locked one can go while an administrator who can sign in stays.
    assert!(admin_change(&users, &locked, false).unwrap());
    // The only administrator, even locked, keeps the rights.
    let users = vec![locked.clone(), kim.clone()];
    assert_eq!(admin_change(&users, &locked, false).unwrap_err().code, "last-admin");
    // With a second one who can sign in, either may be demoted, the caller included.
    let park = user("park", 1003, true, false);
    let users = vec![hong.clone(), park.clone(), kim.clone()];
    assert_eq!((admin_change(&users, &hong, false).unwrap(), admin_change(&users, &park, false).unwrap()), (true, true));
    // Granting never needs a spare, and what already holds is not requested again.
    assert!(admin_change(&users, &kim, true).unwrap());
    assert_eq!((admin_change(&users, &kim, false).unwrap(), admin_change(&users, &hong, true).unwrap()), (false, false));
}

#[test]
fn root_system_and_dynamic_accounts_are_never_a_target() {
    let hong = user("hong", 1000, true, false);
    for target in [system("root", 0, true), user("daemon", 999, false, false), user("dyn", 61184, false, false), system("hidden", 1005, false)] {
        let users = vec![hong.clone(), target.clone()];
        for admin in [true, false] {
            assert_eq!(admin_change(&users, &target, admin).unwrap_err().code, "account-admin-system", "{} {admin}", target.name);
        }
    }
    assert!(admin_change(&[hong.clone(), user("max", 60000, false, false)], &user("max", 60000, false, false), true).is_ok());
}

#[test]
fn the_fresh_record_replaces_the_listed_one_and_disagreement_fails() {
    let listed = vec![user("hong", 1000, true, false), user("kim", 1001, false, false)];
    // A target missing from the cache is added; a listed one is replaced by the fresh read.
    let fresh = user("kim", 1001, true, false);
    let merged = with_target(listed.clone(), &fresh).unwrap();
    assert_eq!(merged.iter().filter(|user| user.admin).count(), 2);
    assert_eq!(with_target(listed.clone(), &user("lee", 1002, false, false)).unwrap().len(), 3);
    // Same uid under another name, or the same name under another uid, is not guessed.
    assert!(with_target(listed.clone(), &user("kim", 1009, false, false)).is_none());
    assert!(with_target(listed.clone(), &user("lee", 1001, false, false)).is_none());
    assert!(with_target(vec![user("a", 1000, true, false), user("a", 1001, false, false)], &user("b", 1002, false, false)).is_none());
}

#[test]
fn a_change_counts_only_when_read_back() {
    let after = user("kim", 1001, true, false);
    let done = admin_result(Written::Done, Some(&after), true).unwrap();
    assert_eq!((done["changed"].as_bool(), done["admin"].as_bool(), done["name"].as_str()), (Some(true), Some(true), Some("kim")));
    // A prompt that outlived the wait still counts once the record shows it.
    assert!(admin_result(Written::Unknown, Some(&after), true).is_ok());
    let before = user("kim", 1001, false, false);
    for (written, code) in [(Written::Done, "account-admin-unconfirmed"), (Written::Unknown, "account-admin-unconfirmed"),
                            (Written::Denied, "account-admin-denied"), (Written::Failed, "account-admin-failed")] {
        let refused = admin_result(written, Some(&before), true).unwrap_err();
        assert_eq!(refused.code, code);
        assert_eq!(refused.value.unwrap()["admin"], false);
    }
    // Even a denied request is not reported as changed when the record happens to show it.
    assert_eq!(admin_result(Written::Denied, Some(&after), true).unwrap_err().code, "account-admin-denied");
    assert!(admin_result(Written::Done, None, true).unwrap_err().value.is_none());
}

#[test]
fn polkit_refusals_are_told_apart_from_failures() {
    for name in ["org.freedesktop.Accounts.Error.PermissionDenied", "org.freedesktop.DBus.Error.AccessDenied", "org.freedesktop.DBus.Error.InteractiveAuthorizationRequired"] {
        assert!(denied_name(name), "{name}");
    }
    for name in ["org.freedesktop.Accounts.Error.Failed", "org.freedesktop.DBus.Error.NoReply", ""] { assert!(!denied_name(name), "{name}"); }
    assert_eq!(outcome::<(), ()>(Ok(Err(zbus::Error::Failure("x".into())))), Written::Failed);
    assert_eq!(outcome::<(), ()>(Ok(Ok(()))), Written::Done);
    // The prompt may still be open: unknown, never denied or done.
    assert_eq!(outcome::<(), ()>(Err(())), Written::Unknown);
}

#[test]
fn administrator_requests_are_checked_before_any_lock_or_bus() {
    for change in ["", "promote", "GRANT", "--confirm"] {
        assert_eq!(account_admin("hong", change).unwrap_err().code, "account-admin-invalid", "{change:?}");
    }
    for name in ["", "a b", "a/b", "-\u{202e}x", "a\n"] {
        assert_eq!(account_admin(name, "revoke").unwrap_err().code, "account-admin-invalid", "{name:?}");
    }
}

#[test]
fn only_a_windowed_tool_opens_for_a_password_with_fixed_arguments() {
    assert_eq!(password_tool(found(&["passwd", "kcmshell6", "gnome-control-center"])),
               Some(("gnome", vec!["/usr/bin/gnome-control-center".to_owned(), "user-accounts".to_owned()])));
    assert_eq!(password_tool(found(&["passwd", "kcmshell6"])).unwrap().1, ["/usr/bin/kcmshell6", "kcm_users"]);
    // Neither the terminal passwd nor a tool that only manages users is opened for a password.
    assert_eq!(password_tool(found(&["passwd", "lxqt-admin-user"])), None);
    // A program found through a relative PATH entry is not run.
    assert_eq!(password_tool(|_: &str| Some(PathBuf::from("bin/gnome-control-center"))), None);
}

/// Nothing in these helpers sets or reads a password, makes or removes a
/// user, or ends, kills or activates anyone's session.
#[test]
fn account_changes_have_no_path_to_passwords_users_or_sessions() {
    let source = include_str!("accounts.rs");
    for forbidden in ["\"SetPassword", "\"SetPasswordMode", "\"SetPasswordHint", "\"CreateUser", "\"DeleteUser", "\"UncacheUser",
                      "\"SetLocked", "\"Terminate", "\"Kill", "\"Activate", "\"LockSession", "\"UnlockSession", "stdin(", "Stdio::piped", "env::var"] {
        assert!(!source.contains(forbidden), "{forbidden}");
    }
    // Exactly one write: the account type, with polkit asked interactively.
    assert_eq!(source.matches("call_with_flags").count(), 1);
    assert!(source.contains("\"SetAccountType\", MethodFlags::AllowInteractiveAuth.into()"));
}
