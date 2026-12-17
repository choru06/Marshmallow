// SPDX-License-Identifier: MIT
//! Real helper entry point; no personal files, installed timer or session bus.
use serde_json::{json, Value};
use std::{fs, os::unix::fs::symlink, path::Path, process::Command};

fn helper(root: &Path, args: &[&str], code: i32) -> Option<Value> {
    let output = Command::new(env!("CARGO_BIN_EXE_marshmallow-daemon"))
        .env_clear().env("HOME", root).env("PATH", "/usr/bin:/bin")
        .env("XDG_RUNTIME_DIR", root.join("runtime"))
        .env("DBUS_SESSION_BUS_ADDRESS", format!("unix:path={}/no-bus", root.display()))
        .args(["--helper", "file-backup-status"]).args(args).output().unwrap();
    assert_eq!(output.status.code(), Some(code));
    assert!(output.stderr.is_empty());
    assert!(!String::from_utf8_lossy(&output.stdout).contains("private"));
    if output.stdout.is_empty() { None } else { Some(serde_json::from_slice(&output.stdout).unwrap()) }
}

#[test]
fn settings_probe_is_read_only_and_reports_no_paths_or_invented_times() {
    let root = std::env::temp_dir().join(format!("mm-private-backup-probe-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    let ask = || helper(&root, &[], 0).unwrap()["value"].clone();
    assert_eq!(ask(), json!({"configured":false,"schedule":"manual","timer":{"state":"manual","nextTrigger":null},
                              "historyScope":"none","lastSuccess":null,"lastResult":null}));
    assert_eq!(fs::read_dir(&root).unwrap().count(), 0);
    for arg in ["run", "install-timer", "--scheduled", "/private"] {
        assert!(helper(&root, &[arg], 2).is_none());
    }
    let dir = root.join(".config/marshmallow");
    let state = root.join(".local/state/marshmallow");
    fs::create_dir_all(&dir).unwrap();
    fs::create_dir_all(&state).unwrap();
    let config = dir.join("file-backup.json");
    let record = state.join("file-backup-state.json");
    let digest = "8b51414f6e16e8e923e694f951ee5fdc0fe4c27e6d49802665603bebb4e47561";
    let before = json!({"version":1,"sources":["/private/source"],"target":"/private/target","schedule":"weekly",
                        "targetId":"a".repeat(32),"keep":7,"requireMount":true}).to_string();
    fs::write(&config, &before).unwrap();
    let mut history = json!({"version":1,"lastResult":"failure","lastSuccess":"2025-12-05T16:10:30Z","lastReason":"/private"});
    fs::write(&record, history.to_string()).unwrap();
    let prior = json!({"configured":true,"schedule":"weekly","timer":{"state":"timer-missing","nextTrigger":null},
                       "historyScope":"prior","lastSuccess":null,"lastResult":null});
    assert_eq!(ask(), prior); // Legacy record: no proof of coverage.
    history["scope"] = json!(digest);
    fs::write(&record, history.to_string()).unwrap();
    let reply = ask();
    assert_eq!(reply, json!({"configured":true,"schedule":"weekly","timer":{"state":"timer-missing","nextTrigger":null},
                              "historyScope":"current","lastSuccess":"2025-12-05T16:10:30Z","lastResult":"failure"}));
    for (from, to) in [("/private/target", "/private/other"), ("/private/source", "/private/replacement")] {
        fs::write(&config, before.replace(from, to)).unwrap();
        assert_eq!(ask(), prior);
        assert_eq!(fs::read_to_string(&record).unwrap(), history.to_string());
    }
    fs::write(&config, &before).unwrap();
    for success in [Value::Null, json!("2025-12-05T16:10:30Z")] {
        let partial = json!({"version":1,"scope":digest,"lastResult":"partial","lastSuccess":success,
                             "lastFailure":"2025-12-06T16:10:30Z","lastReason":"private",
                             "lastSnapshot":"private"}).to_string();
        fs::write(&record, &partial).unwrap();
        assert_eq!(ask(), json!({"configured":true,"schedule":"weekly","timer":reply["timer"],
                                "historyScope":"current","lastSuccess":success,"lastResult":"partial"}));
        assert_eq!(fs::read_to_string(&record).unwrap(), partial);
    }
    fs::write(&record, r#"{"version":1,"lastResult":"success","lastResult":"failure","lastSuccess":null}"#).unwrap();
    assert_eq!(ask()["lastResult"], "unknown");
    fs::remove_file(&record).unwrap();
    symlink(&config, &record).unwrap();
    let no_history = ask();
    assert_eq!(no_history["historyScope"], "unknown");
    assert_eq!(no_history["lastResult"], "unknown");
    assert_eq!(no_history["schedule"], "weekly");
    assert_eq!(no_history["timer"], reply["timer"]);
    assert_eq!(fs::read_to_string(&config).unwrap(), before);
    assert!(!root.join(".config/systemd").exists());
    fs::write(&config, "private-bad-json").unwrap();
    assert_eq!(helper(&root, &[], 1).unwrap()["error"], "backup-status-unavailable");
    fs::remove_dir_all(root).unwrap();
}
