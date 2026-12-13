// SPDX-License-Identifier: MIT
//! The real `--virtual-keyboard` process without a compositor: it says once
//! that it cannot type and ends, instead of waiting for requests.
use serde_json::{json, Value};
use std::{env, fs, path::PathBuf, process::{Command, Stdio}};

const DAEMON: &str = env!("CARGO_BIN_EXE_marshmallow-daemon");

struct TestDir(PathBuf);
impl Drop for TestDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

/// A runtime directory without a compositor socket.
fn daemon(name: &str) -> (TestDir, Command) {
    let root = TestDir(env::temp_dir().join(format!("mm-virtual-keyboard-{name}-{}", std::process::id())));
    let _ = fs::remove_dir_all(&root.0);
    fs::create_dir_all(&root.0).unwrap();
    let mut command = Command::new(DAEMON);
    command.env("XDG_RUNTIME_DIR", &root.0).env("WAYLAND_DISPLAY", "wayland-absent").env_remove("WAYLAND_SOCKET")
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null());
    (root, command)
}

#[test]
fn a_missing_compositor_is_reported_once_and_ends_the_process() {
    let (_root, mut command) = daemon("absent");
    // The open stdin shows that no request is awaited.
    let child = command.arg("--virtual-keyboard").spawn().unwrap();
    let output = child.wait_with_output().unwrap();
    assert_eq!(output.status.code(), Some(1));
    let records: Vec<Value> = String::from_utf8(output.stdout).unwrap().lines()
        .map(|line| serde_json::from_str(line).unwrap()).collect();
    assert_eq!(records, [json!({"version": 1, "kind": "virtual-keyboard", "ok": false, "error": "unavailable"})]);
}

#[test]
fn extra_arguments_are_refused_without_output() {
    let (_root, mut command) = daemon("arguments");
    let output = command.args(["--virtual-keyboard", "now"]).output().unwrap();
    assert_eq!(output.status.code(), Some(2));
    assert!(output.stdout.is_empty());
}
