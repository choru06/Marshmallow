// SPDX-License-Identifier: MIT
// Session end: which inhibitors are shown and counted, what is hidden for
// other users, the --check verdict and which session a logout may end.
// Nothing here talks to logind; only the last test reads this process's /proc.
use super::*;

const ME: u32 = 1000;

fn row(what: &str, who: &str, why: &str, mode: &str, uid: u32, pid: u32) -> Listed {
    (what.into(), who.into(), why.into(), mode.into(), uid, pid)
}

/// 10: an editor, 20: the daemon's own helper, 30: a reused pid, 40: a system service.
fn fake(pid: u32) -> Process {
    match pid {
        10 => Process { uid: Some(ME), name: Some("gedit\n".into()), ours: false },
        20 => Process { uid: Some(ME), name: Some("marshmallow-dae\n".into()), ours: true },
        30 => Process { uid: Some(0), name: Some("other\n".into()), ours: true },
        40 => Process { uid: Some(0), name: Some("packagekitd\n".into()), ours: false },
        _ => Process::default(),
    }
}

fn shown(found: &Value) -> Vec<(&str, &str, &str)> {
    found["inhibitors"].as_array().unwrap().iter()
        .map(|row| (row["who"].as_str().unwrap(), row["mode"].as_str().unwrap(), row["origin"].as_str().unwrap())).collect()
}

fn listing() -> Vec<Listed> {
    vec![
        row("sleep", "Marshmallow", "Prepare screen lock before sleep", "delay", ME, 20),
        row("idle", "Marshmallow", "Temporary user-requested idle inhibition", "block", ME, 20),
        row("shutdown:sleep", "PackageKit", "Installing updates", "delay", 0, 40),
        row("handle-power-key:shutdown", "Text Editor", "Unsaved document", "block", ME, 10),
        row("shutdown", "Backup", "Copying files", "block", 1001, 77),
    ]
}

#[test]
fn only_the_actions_own_lock_counts() {
    assert!(holds("shutdown", "shutdown"));
    assert!(holds("sleep:shutdown:idle", "shutdown"));
    for what in ["", "shutdownx", "handle-power-key", "idle:sleep"] { assert!(!holds(what, "shutdown"), "{what}"); }
    assert_eq!((Action::Suspend.lock(), Action::Reboot.lock(), Action::PowerOff.lock(), Action::Logout.lock()),
               ("sleep", "shutdown", "shutdown", "shutdown"));
    assert_eq!(kind("block"), Some(("block", true)));
    assert_eq!(kind("block-weak"), Some(("block-weak", true)));
    assert_eq!(kind("delay"), Some(("delay", false)));
    assert_eq!(kind("Block"), None);
}

#[test]
fn users_are_told_apart_by_uid() {
    assert_eq!(holder(ME, ME), Holder::Me);
    assert_eq!(holder(0, ME), Holder::System);
    assert_eq!(holder(999, ME), Holder::System);
    assert_eq!(holder(1001, ME), Holder::OtherUser);
    assert_eq!(holder(60000, ME), Holder::OtherUser);
    assert_eq!(holder(65534, ME), Holder::System);
    // Root's own session sees root's rows as its own.
    assert_eq!(holder(0, 0), Holder::Me);
}

#[test]
fn reboot_lists_blocks_first_and_hides_other_users_details() {
    let found = summary(Action::Reboot, &listing(), ME, fake);
    assert_eq!((found["action"].as_str(), &found["enforced"], &found["blocked"], &found["delayed"], &found["truncated"]),
               (Some("reboot"), &json!(true), &json!(true), &json!(true), &json!(false)));
    assert_eq!(shown(&found), [("Text Editor", "block", "app"), ("Backup", "block", "app"), ("PackageKit", "delay", "app")]);
    let rows = found["inhibitors"].as_array().unwrap();
    assert_eq!(rows[0], json!({"who": "Text Editor", "why": "Unsaved document", "mode": "block", "holder": "self",
                               "origin": "app", "uid": ME, "pid": 10, "app": "gedit"}));
    // Another user's row: the name the app gave and the mode, nothing more.
    assert_eq!(rows[1], json!({"who": "Backup", "mode": "block", "holder": "other-user", "origin": "app"}));
    assert_eq!((rows[2]["holder"].as_str(), rows[2]["app"].as_str(), rows[2]["why"].as_str()),
               (Some("system"), Some("packagekitd"), Some("Installing updates")));
    assert_eq!(summary(Action::PowerOff, &listing(), ME, fake)["inhibitors"], found["inhibitors"]);
}

#[test]
fn the_daemons_own_inhibitors_are_shown_but_never_counted() {
    let found = summary(Action::Suspend, &listing(), ME, fake);
    assert_eq!(shown(&found), [("Marshmallow", "delay", "daemon"), ("PackageKit", "delay", "app")]);
    assert_eq!((&found["blocked"], &found["delayed"]), (&json!(false), &json!(true)));
    let alone = summary(Action::Suspend, &listing()[..1], ME, fake);
    assert_eq!((&alone["blocked"], &alone["delayed"]), (&json!(false), &json!(false)));
    // Calling itself Marshmallow is only a label: it is still counted.
    let named = summary(Action::Reboot, &[row("shutdown", "Marshmallow", "x", "block", ME, 10)], ME, fake);
    assert_eq!((shown(&named), &named["blocked"]), (vec![("Marshmallow", "block", "shell")], &json!(true)));
    // A reused pid of another user proves nothing about the row.
    let reused = summary(Action::Reboot, &[row("shutdown", "Tool", "x", "block", ME, 30)], ME, fake);
    assert_eq!((reused["inhibitors"][0]["origin"].as_str(), &reused["inhibitors"][0]["app"]), (Some("app"), &Value::Null));
    let unknown = summary(Action::Reboot, &[row("shutdown", "Tool", "x", "block", ME, 0)], ME, fake);
    assert_eq!(&unknown["inhibitors"][0]["app"], &Value::Null);
}

#[test]
fn logout_lists_only_this_users_shutdown_guards_and_is_not_enforced() {
    let found = summary(Action::Logout, &listing(), ME, fake);
    assert_eq!(found["enforced"], json!(false));
    assert_eq!(shown(&found), [("Text Editor", "block", "app")]);
    assert_eq!(found["blocked"], json!(true));
    let quiet = summary(Action::Logout, &listing()[..3], ME, fake);
    assert_eq!((&quiet["inhibitors"], &quiet["blocked"], &quiet["delayed"]), (&json!([]), &json!(false), &json!(false)));
}

#[test]
fn unknown_modes_are_skipped_and_text_is_bounded() {
    let odd = summary(Action::Reboot, &[row("shutdown", "x", "y", "maybe", ME, 10)], ME, fake);
    assert_eq!((&odd["inhibitors"], &odd["blocked"]), (&json!([]), &json!(false)));
    assert_eq!(label(" Ed\u{202e}itor\n\t", 80), "Editor");
    assert_eq!(label("\u{2066}a\u{200f}b\u{0007}", 80), "ab");
    assert_eq!(label("가나다라", 2), "가나");
    let long = "w".repeat(500);
    let found = summary(Action::Reboot, &[row("shutdown", &long, &long, "delay", ME, 10)], ME, fake);
    assert_eq!(found["inhibitors"][0]["who"].as_str().unwrap().len(), WHO_CHARS);
    assert_eq!(found["inhibitors"][0]["why"].as_str().unwrap().len(), WHY_CHARS);
}

#[test]
fn long_lists_are_cut_after_the_blocks() {
    let mut rows: Vec<Listed> = (0..LIMIT as u32 + 5).map(|n| row("shutdown", &format!("delay {n}"), "", "delay", 0, 0)).collect();
    rows.push(row("shutdown", "late block", "", "block", 0, 0));
    let found = summary(Action::Reboot, &rows, ME, fake);
    let list = found["inhibitors"].as_array().unwrap();
    assert_eq!((list.len(), &found["truncated"], &found["blocked"]), (LIMIT, &json!(true), &json!(true)));
    assert_eq!((list[0]["who"].as_str(), list[1]["who"].as_str()), (Some("late block"), Some("delay 0")));
}

#[test]
fn check_refuses_with_the_list_while_an_app_blocks() {
    let blocked = summary(Action::Reboot, &listing(), ME, fake);
    let refused = verdict(blocked.clone()).unwrap_err();
    assert_eq!(refused.code, "power-inhibited");
    assert_eq!(refused.value, Some(blocked));
    // Delays only hold a request back for a moment: it may go ahead.
    let delayed = summary(Action::Reboot, &listing()[2..3], ME, fake);
    assert_eq!(verdict(delayed.clone()).unwrap(), delayed);
    assert_eq!(verdict(json!({})).unwrap_err().code, "power-inhibited");
}

#[test]
fn an_explicitly_inhibited_capability_is_for_explanation_only_even_without_a_row() {
    for action in [Action::Reboot, Action::PowerOff] {
        for status in ["inhibited", "inhibitor-blocked"] {
            let found = power_summary(action, &[], Some(status), ME, fake).unwrap();
            assert_eq!((found["blocked"].as_bool(), found["allowed"].as_bool()), (Some(true), Some(false)));
            let refused = verdict(found.clone()).unwrap_err();
            assert_eq!(refused.code, "power-inhibited");
            assert_eq!(refused.value, Some(found));
        }
    }
}

#[test]
fn only_yes_can_authorize_power_and_late_block_returns_the_new_reason() {
    for answer in [None, Some("no"), Some("challenge"), Some("na"), Some("challenge-inhibitor-blocked"), Some("other")] {
        let found = power_summary(Action::Reboot, &[], answer, ME, fake).unwrap();
        assert_eq!(found["allowed"], json!(false));
    }
    let allowed = power_summary(Action::Reboot, &listing()[2..3], Some("yes"), ME, fake).unwrap();
    assert_eq!(allowed["allowed"], json!(true));
    assert_eq!(allowed["delayed"], json!(true));
    let changed = power_summary(Action::Reboot, &listing(), Some("yes"), ME, fake).unwrap();
    let refused = verdict(changed).unwrap_err().value.unwrap();
    assert_eq!(refused["allowed"], json!(false));
    assert_eq!(refused["inhibitors"][0]["why"], "Unsaved document");
    assert!(refused["inhibitors"][1].get("why").is_none());
}

#[test]
fn inhibition_after_a_clear_list_reports_a_block_without_guessing_a_holder() {
    let clear = power_summary(Action::Reboot, &[], Some("yes"), ME, fake).unwrap();
    for answer in [Some("inhibited"), Some("inhibitor-blocked")] {
        let refused = verdict(with_power_capability(clear.clone(), answer)).unwrap_err();
        assert_eq!(refused.code, "power-inhibited");
        let found = refused.value.unwrap();
        assert_eq!(found["allowed"], false);
        assert_eq!(found["blocked"], true);
        assert_eq!(found["inhibitors"], json!([]));
    }
    for answer in [Some("challenge"), Some("no"), None] {
        let latest = with_power_capability(clear.clone(), answer);
        assert_eq!(latest["allowed"], false);
        assert_eq!(latest["blocked"], false);
    }
}

#[test]
fn unknown_shutdown_modes_cannot_look_like_a_clear_power_check() {
    let unknown = [row("sleep:shutdown", "Editor", "Saving", "unknown", ME, 10)];
    let other = [row("sleep", "Editor", "Saving", "unknown", ME, 10)];
    assert!(power_summary(Action::PowerOff, &unknown, Some("yes"), ME, fake).is_none());
    assert_eq!(power_summary(Action::PowerOff, &other, Some("yes"), ME, fake).unwrap()["allowed"], json!(true));
}

#[test]
fn logout_ends_only_this_users_own_announced_user_session() {
    let facts = |id: &str, uid, class: &str| Facts { id: id.into(), uid, class: class.into() };
    let own = facts("c2", ME, "user");
    assert!(own_session(&own, ME, "").is_ok());
    assert!(own_session(&own, ME, "c2").is_ok());
    for (case, announced, message) in [
        (facts("c2", 1001, "user"), "c2", FOREIGN.message),
        (facts("c2", 0, "user"), "", FOREIGN.message),
        (own.clone(), "3", MISMATCH.message),
        (facts("", ME, "user"), "", MISMATCH.message),
        (facts("../1", ME, "user"), "", MISMATCH.message),
        (facts("c2", ME, "greeter"), "c2", NOT_USER.message),
        (facts("c2", ME, "background"), "", NOT_USER.message),
    ] {
        let refused = own_session(&case, ME, announced).unwrap_err();
        assert_eq!((refused.code, refused.message), ("logout-unavailable", message), "{case:?} {announced}");
    }
}

#[test]
fn this_process_is_recognized_as_the_daemons_own() {
    let me = probe(std::process::id());
    assert_eq!((me.uid, me.ours), (Some(uid()), true));
    assert!(me.name.is_some_and(|name| !label(&name, NAME_CHARS).is_empty()));
    assert_eq!((probe(0).uid, probe(0).ours), (None, false));
}
