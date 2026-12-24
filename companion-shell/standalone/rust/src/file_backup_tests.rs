// SPDX-License-Identifier: MIT
use super::*;

fn metadata() -> Value {
    json!({"version":1,"schedule":"daily","sources":["/private/source"],
           "target":"/private/destination","targetId":null,"requireMount":false,"keep":7})
}

#[test]
fn only_a_valid_configuration_can_claim_a_schedule() {
    assert_eq!(configuration(&metadata()), Some((true, "daily")));
    for (key, bad) in [
        ("schedule", json!("monthly")), ("version", json!(2)),
        ("sources", json!("private")), ("sources", json!(["relative"])),
        ("sources", json!(["/a","/a"])), ("sources", json!(["/a","/a/sub"])),
        ("target", json!("/private")), ("target", json!("/private/source/sub")),
        ("target", json!("/some/../other")), ("target", json!("/some//other")),
        ("target", json!("relative")), ("keep", json!(true)), ("requireMount", json!("yes")),
    ] {
        let mut value = metadata();
        value[key] = bad;
        assert!(configuration(&value).is_none(), "{key}");
    }
}

#[test]
fn history_is_independent_of_the_last_attempt_and_contains_no_private_fields() {
    let record = json!({"version":1,"lastSuccess":"2026-12-01T01:02:03Z",
                        "lastResult":"missing","lastReason":"private path", "lastSnapshot":"private id"});
    assert_eq!(history(&record), Some((Some("missing"), Some("2026-12-01T01:02:03Z"))));
    for bad in ["", "private", "2026-02-29T01:02:03Z", "2026-01-01T01:02:03+00:00"] {
        assert!(history(&json!({"version":1, "lastResult":"success","lastSuccess":bad})).is_none());
    }
    assert!(history(&json!({"version":1,"lastResult":"success","lastSuccess":null})).is_none());
    assert!(history(&json!({"version":1,"lastResult":"a private path","lastSuccess":null})).is_none());
}

#[test]
fn partial_never_uses_the_attempt_time_as_a_success() {
    let mut record = json!({"version":1,"lastResult":"partial","lastSuccess":null,
                            "lastFailure":"2026-12-05T16:10:30Z","lastSnapshot":"private"});
    assert_eq!(history(&record), Some((Some("partial"), None)));
    // The clock can move backwards between the complete and partial runs.
    record["lastSuccess"] = json!("2026-12-05T17:10:30Z");
    assert_eq!(history(&record), Some((Some("partial"), Some("2026-12-05T17:10:30Z"))));
    for bad in [json!(true), json!("2026-02-29T01:02:03Z"), json!("private")] {
        record["lastSuccess"] = bad;
        assert!(history(&record).is_none());
    }
    assert!(history(&json!({"version":1,"lastResult":"partial"})).is_none());
}

#[test]
fn scope_matches_the_python_writer_without_probing_folders() {
    let mut config = metadata();
    config["sources"] = json!(["/한 글", "/notes/😀", "/절대/경로", "/!\""]);
    config["targetId"] = json!("b".repeat(32));
    // Independent hashlib vector: UTF-8, no trailing separator, not JSON text.
    let digest = "86744bf7f600efb5ac965ce6995e4ed87305fa761ae6f3e7f94a7820a5d2425c";
    let record = json!({"version":1, "lastResult":"success", "lastSuccess":"2026-12-01T01:02:03Z", "scope":digest});
    assert_eq!(scope(&config).as_deref(), Some(digest));
    config["sources"].as_array_mut().unwrap().reverse();
    config["schedule"] = json!("weekly");
    config["requireMount"] = json!(true);
    config["keep"] = json!(5);
    assert_eq!(scoped_history(&record, Some(&config)), Some(("current", Some("success"), Some("2026-12-01T01:02:03Z"))));
    let prior = Some(("prior", None, None));
    assert_eq!(scoped_history(&record, None), prior);
    for (key, value) in [
        ("target", json!("/elsewhere")), ("targetId", json!("c".repeat(32))),
        ("targetId", Value::Null), ("sources", json!(["/한 글"])),
        ("sources", json!(["/한 글", "/notes/😀", "/절대/경로", "/!\"", "/added"])),
        ("sources", json!(["/한 글", "/notes/😀", "/절대/경로", "/other"])),
    ] {
        let mut changed = config.clone();
        changed[key] = value;
        assert_eq!(scoped_history(&record, Some(&changed)), prior);
    }
}

#[test]
fn an_unbound_or_malformed_record_cannot_certify_a_snapshot() {
    let config = metadata();
    let mut record = json!({"version":1, "lastResult":"success", "lastSuccess":"2026-12-01T01:02:03Z"});
    assert_eq!(scoped_history(&record, Some(&config)), Some(("prior", None, None)));
    for bad in [Value::Null, json!(true), json!(""), json!("F".repeat(64)), json!("0".repeat(63)), json!("private")] {
        record["scope"] = bad;
        assert!(scoped_history(&record, Some(&config)).is_none());
    }
    // A volume may be missing before the first run assigns its repository ID.
    record["scope"] = json!("12cacdeabf782a62f458b6e309f573cc1aa0039f486df7450656ca37b9e07277");
    for result in [Value::Null, json!("success"), json!("partial"), json!("failure")] {
        record["lastResult"] = result;
        assert!(scoped_history(&record, Some(&config)).is_none());
    }
    record["lastSuccess"] = Value::Null;
    for result in ["failure", "missing"] {
        record["lastResult"] = json!(result);
        assert_eq!(scoped_history(&record, Some(&config)), Some(("current", Some(result), None)));
    }
    record["lastResult"] = json!("partial");
    assert!(scoped_history(&record, Some(&config)).is_none());
    record["lastResult"] = Value::Null;
    assert_eq!(scoped_history(&record, Some(&config)), Some(("none", None, None)));
}

const WHEN: &str = "Tue 2030-01-01 00:00:00 UTC";
fn properties(path: &Path, when: &str) -> String {
    format!("Id={}\nLoadState=loaded\nFragmentPath={}\nDropInPaths=\nNeedDaemonReload=no\n\
             UnitFileState=enabled\nActiveState=active\nSubState=waiting\nNextElapseUSecRealtime={when}\n",
            path.file_name().unwrap().to_str().unwrap(), path.display())
}

#[test]
fn actual_user_manager_state_not_unit_file_presence_confirms_the_next_trigger() {
    let path = Path::new("/x/backup.timer");
    let show = properties(path, WHEN);
    assert_eq!(observe(path, &show, 0), Some(timer("scheduled", Some("2030-01-01T00:00:00Z"))));
    for (before, after, state) in [
        ("enabled","disabled","disabled"), ("=active","=inactive","inactive"),
        ("=loaded","=not-found","not-loaded"), ("Reload=no","Reload=yes","reload-needed"),
        ("Paths=", "Paths=/private", "unit-override"), ("Path=/x","Path=/y","unit-override"),
    ] {
        assert_eq!(observe(path, &show.replace(before, after), 0), Some(timer(state, None)));
    }
    for invalid in ["".to_string(), show.replace("enabled","masked"), show.replace("waiting","running"),
                    show.replace("Id=backup", "Id=another"), show.replace("NeedDaemonReload=no\n",""),
                    show.replace(WHEN,"Tue 2030-02-30 00:00:00 UTC"), show.replace(WHEN,"n/a"),
                    format!("{show}ActiveState=active\n")] {
        assert!(observe(path, &invalid, 0).is_none());
    }
    assert!(observe(path, &show, 1_893_456_000).is_none());
}

#[test]
fn exact_service_and_timer_bytes_match_the_python_writer() {
    // Unit text generated by file_backup.unit_texts, including % and $ escaping.
    let script = Path::new("/opt/한 글/100% $test/file_backup.py");
    let environment = [("XDG_CONFIG_HOME", "/a %$"), ("XDG_STATE_HOME", "/b")];
    let service = service_text(script, "/usr/bin/python3", &environment).unwrap();
    assert!(service.contains("Environment=\"XDG_CONFIG_HOME=/a %%$\"\nEnvironment=\"XDG_STATE_HOME=/b\"\n"));
    assert!(service.ends_with("ExecStart=\"/usr/bin/python3\" \"-B\" \"/opt/한 글/100%% $$test/file_backup.py\" \"run\" \"--scheduled\"\n"));
    assert!(timer_text("weekly").contains("OnCalendar=weekly\n"));
    assert!(service_text(Path::new("/foo\nbar"), "/bin/python3", &[]).is_none());
}

#[test]
fn expected_service_never_comes_from_the_unit_itself() {
    let script = Path::new("/x/file_backup.py");
    let valid = service_text(script, "/usr/bin/python3", &[]).unwrap();
    let other = valid.replace("/usr/bin/python3", "/other/python3");
    assert_eq!(service_state(&valid, &other), Some("unknown"));
    assert_eq!(service_state(&valid, &valid.replace("/x/", "/old/")), Some("service-mismatch"));
    assert_eq!(service_state(&valid, &format!("{valid}Extra=1")), Some("service-mismatch"));
    assert_eq!(service_state(&valid, &valid), None);
}
