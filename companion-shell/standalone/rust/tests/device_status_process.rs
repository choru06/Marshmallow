// SPDX-License-Identifier: MIT
//! The real `--device-status` process with a disposable `wpctl` and no buses.
use serde_json::{json, Value};
use std::{env, fs, os::unix::fs::PermissionsExt, path::{Path, PathBuf}, process::{Command, Output}, time::{Duration, Instant}};

struct TestDir(PathBuf);
impl Drop for TestDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn root(name: &str, wpctl: &str) -> TestDir {
    let root = TestDir(env::temp_dir().join(format!("mm-device-status-{name}-{}", std::process::id())));
    let _ = fs::remove_dir_all(&root.0);
    fs::create_dir_all(&root.0).unwrap();
    if !wpctl.is_empty() {
        let tool = root.0.join("wpctl");
        fs::write(&tool, format!("#!/bin/sh\n{wpctl}\n")).unwrap();
        fs::set_permissions(&tool, fs::Permissions::from_mode(0o700)).unwrap();
    }
    root
}

fn run(root: &Path, args: &[&str]) -> Output {
    let missing = format!("unix:path={}", root.join("no-bus").display());
    Command::new(env!("CARGO_BIN_EXE_marshmallow-daemon")).arg("--device-status").args(args)
        .env("PATH", root).env("ROOT", root)
        .env("DBUS_SYSTEM_BUS_ADDRESS", &missing).env("DBUS_SESSION_BUS_ADDRESS", &missing)
        .output().unwrap()
}

fn value(output: &Output) -> Value {
    assert!(output.status.success(), "{output:?}");
    let reply: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(reply["ok"], true);
    reply["value"].clone()
}

const VOLUMES: &str = r#"
echo "$*" >> "$ROOT/calls"
case $2 in
    @DEFAULT_AUDIO_SINK@) echo "Volume: 0.55";;
    @DEFAULT_AUDIO_SOURCE@) echo "Volume: 0.40 [MUTED]";;
esac"#;

#[test]
fn a_full_status_has_every_field_the_shell_requires() {
    let root = root("full", VOLUMES);
    let status = value(&run(&root.0, &["status"]));
    let mut keys: Vec<_> = status.as_object().unwrap().keys().map(String::as_str).collect();
    keys.sort_unstable();
    assert_eq!(keys, ["bluetooth", "brightness", "dnd", "mic", "notifier", "sound", "wifi"]);
    assert_eq!(status["sound"], json!({"value": 55, "muted": false}));
    assert_eq!(status["mic"], json!({"available": true, "value": 40, "muted": true}));
    // Unreachable buses are unknown, never an error for the whole snapshot.
    for key in ["wifi", "bluetooth", "dnd"] {
        assert_eq!(status[key], Value::Null, "{key}");
    }
    assert_eq!(status["notifier"], "");
}

#[test]
fn live_fields_are_not_read_again() {
    let root = root("live", VOLUMES);
    let status = value(&run(&root.0, &["status", "wifi", "bluetooth", "sound"]));
    assert_eq!(status["sound"], Value::Null);
    assert_eq!(status["mic"]["value"], 40);
    assert_eq!(fs::read_to_string(root.0.join("calls")).unwrap(), "get-volume @DEFAULT_AUDIO_SOURCE@\n");
    // A glance starts no tool at all.
    assert_eq!(value(&run(&root.0, &["glance"])), json!({"wifi": null, "dnd": null}));
    assert_eq!(fs::read_to_string(root.0.join("calls")).unwrap().lines().count(), 1);
}

#[test]
fn a_missing_or_stuck_mixer_is_bounded_and_unknown() {
    for (name, body) in [("missing", ""), ("stuck", "exec /bin/sleep 30")] {
        let root = root(name, body);
        let started = Instant::now();
        let status = value(&run(&root.0, &["status"]));
        assert!(started.elapsed() < Duration::from_secs(8), "{name}");
        assert_eq!(status["sound"], Value::Null, "{name}");
        assert_eq!(status["mic"], json!({"available": false, "muted": false}), "{name}");
    }
}

#[test]
fn unknown_arguments_are_rejected_without_output() {
    let root = root("invalid", VOLUMES);
    for args in [&[][..], &["status", "mic"], &["status-live", "wifi"]] {
        let output = run(&root.0, args);
        assert_eq!(output.status.code(), Some(2), "{args:?}");
        assert!(output.stdout.is_empty());
    }
    assert!(!root.0.join("calls").exists());
}
