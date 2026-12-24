// SPDX-License-Identifier: MIT
use super::*;

fn row(id: &str, locked: bool) -> Collection { Collection { id: id.into(), label: label("", id), locked } }

#[test]
fn only_collection_paths_of_the_service_are_accepted() {
    assert_eq!(collection_id("/org/freedesktop/secrets/collection/login"), Some("login"));
    assert_eq!(collection_id("/org/freedesktop/secrets/collection/Default_5fkeyring"), Some("Default_5fkeyring"));
    for bad in ["/org/freedesktop/secrets/collection/", "/org/freedesktop/secrets/collection/a/b", "/org/freedesktop/secrets/aliases/default",
                "/org/freedesktop/secrets/collection/로그인", "/org/freedesktop/secrets/collection/a-b", "/", "login"] {
        assert_eq!(collection_id(bad), None, "{bad}");
    }
    assert!(valid_id(&"a".repeat(255)) && !valid_id(&"a".repeat(256)) && !valid_id(""));
}

#[test]
fn labels_are_display_text_only() {
    assert_eq!(label("  로그인\u{202e} ", "login"), "로그인");
    assert_eq!(label("\u{200b}\u{feff}", "login"), "login");
    assert_eq!(label(&"가".repeat(200), "login").chars().count(), 128);
}

#[test]
fn the_default_collection_decides_locked_or_open() {
    let rows = [row("login", true), row("session", false)];
    let locked = status(&rows, Some("login"));
    assert_eq!((locked["state"].as_str(), locked["default"].as_str()), (Some("locked"), Some("login")));
    assert_eq!(locked["collections"], json!([
        {"id": "login", "label": "login", "locked": true, "default": true},
        {"id": "session", "label": "session", "locked": false, "default": false}]));
    assert_eq!(status(&rows, Some("session"))["state"], "unlocked");
    // No default alias, or one naming a collection that is not listed.
    for default in [None, Some("other")] {
        let value = status(&rows, default);
        assert!(value["state"] == "no-default" && value["default"].is_null(), "{default:?}");
        assert!(value["collections"].as_array().unwrap().iter().all(|row| row["default"] == false));
    }
    assert_eq!(status(&[], None), json!({"state": "no-default", "default": null, "collections": []}));
}

#[test]
fn a_missing_service_is_not_a_locked_one() {
    assert_eq!(absent(true), json!({"state": "absent", "default": null, "collections": [], "activatable": true}));
    assert_eq!(absent(false)["state"], "absent");
    assert_ne!(absent(false)["state"], status(&[row("login", true)], Some("login"))["state"]);
}

#[test]
fn an_unknown_collection_is_refused_before_the_bus() {
    for bad in ["", "../login", "a/b", "login\n", "로그인"] {
        assert_eq!(keyring_lock(bad).unwrap_err().code, "keyring-collection", "{bad:?}");
    }
}

#[test]
fn item_requests_are_refused_before_the_bus_or_stdin() {
    for bad in ["", "Rdp", "-x", "--confirm", "rdp--x", "로그인"] {
        assert_eq!(keyring_items(Some(bad)).unwrap_err().code, "keyring-purpose", "{bad:?}");
        assert_eq!(keyring_store(bad, "RDP", false).unwrap_err().code, "keyring-purpose", "{bad:?}");
        assert_eq!(keyring_delete_purpose(bad).unwrap_err().code, "keyring-purpose", "{bad:?}");
    }
    for bad in ["", " RDP", "--replace", "a\u{202e}b"] {
        assert_eq!(keyring_store("rdp", bad, true).unwrap_err().code, "keyring-label", "{bad:?}");
    }
    for bad in ["", "login", "login/", "../login/1", "login/1/2", "/org/freedesktop/secrets/collection/login/1"] {
        assert_eq!(keyring_delete(bad).unwrap_err().code, "keyring-item", "{bad:?}");
    }
}

/// A value that may reach the store tool's stdin and nothing else.
const MARKER: &str = "mm-leak-marker-7f3a9c1e-do-not-print";

/// A stand-in for secret-tool that records its argv, environment and stdin.
/// It gets no environment from the test, so its folder is written into it.
struct FakeTool { dir: std::path::PathBuf }

impl FakeTool {
    fn new(then: &str) -> Self {
        use std::{os::unix::fs::PermissionsExt, sync::atomic::{AtomicUsize, Ordering}};
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let dir = std::env::temp_dir().join(format!("mm-keyring-tool-{}-{}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)));
        std::fs::create_dir_all(&dir).unwrap();
        let script = format!("#!/bin/sh\nd='{}'\nprintf '%s\\n' \"$@\" > \"$d/argv\"\nenv > \"$d/env\"\ncat > \"$d/stdin\"\n{then}\n",
                             dir.display());
        let tool = dir.join("secret-tool");
        std::fs::write(&tool, script).unwrap();
        std::fs::set_permissions(&tool, std::fs::Permissions::from_mode(0o755)).unwrap();
        Self { dir }
    }

    fn plan(&self) -> ToolPlan {
        items::tool_plan(&self.dir.join("secret-tool"), "원격 데스크톱", &[(items::SCHEMA_KEY, items::SCHEMA), (items::PURPOSE_KEY, "rdp")],
                         |name| (name == "DBUS_SESSION_BUS_ADDRESS").then(|| "unix:path=/nonexistent/bus".into()))
    }

    /// One run; a fresh script can be briefly busy while another test forks.
    fn run(&self, secret: &Secret, limit: Duration) -> Option<(i32, Vec<u8>)> {
        let plan = self.plan();
        for _ in 0..20 {
            let ran = run_store_tool(&plan, secret, limit);
            if ran.is_some() || self.dir.join("argv").exists() { return ran; }
            std::thread::sleep(Duration::from_millis(50));
        }
        None
    }

    fn read(&self, name: &str) -> String { String::from_utf8_lossy(&std::fs::read(self.dir.join(name)).unwrap_or_default()).into_owned() }
}

impl Drop for FakeTool {
    fn drop(&mut self) { let _ = std::fs::remove_dir_all(&self.dir); }
}

fn marker_secret() -> Secret { items::read_secret(&mut format!("{MARKER}\n").as_bytes()).unwrap() }

#[test]
fn the_store_tool_gets_the_secret_on_stdin_only() {
    let tool = FakeTool::new("exit 0");
    let secret = marker_secret();
    let (code, output) = tool.run(&secret, Duration::from_secs(20)).expect("the fake tool ran");
    assert_eq!(items::tool_end(Some((code, output.as_slice())), &secret), ToolEnd::Done);
    // Exactly the value, without the newline that framed it on this helper's stdin.
    assert_eq!(tool.read("stdin"), MARKER);
    let (argv, env) = (tool.read("argv"), tool.read("env"));
    assert_eq!(argv.lines().collect::<Vec<_>>(), ["store", "--label=원격 데스크톱", "xdg:schema", "org.marshmallow.Secret", "purpose", "rdp"]);
    // Nothing of this process's environment but the names passed on; the shell adds its own few.
    for line in env.lines() {
        let name = line.split('=').next().unwrap_or_default();
        assert!(["LC_ALL", "PATH", "DBUS_SESSION_BUS_ADDRESS", "PWD", "OLDPWD", "SHLVL", "_"].contains(&name), "{line}");
    }
    assert!(env.lines().any(|line| line == "DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent/bus"), "{env}");
    for text in [&argv, &env, &String::from_utf8_lossy(&output).into_owned(), &format!("{:?}", tool.plan())] {
        assert!(!text.contains(MARKER) && !text.contains("leak-marker"), "{text}");
    }
}

#[test]
fn the_store_tools_messages_are_classified_but_never_trusted_with_the_secret() {
    let tool = FakeTool::new("echo 'secret-tool: Cannot create an item in a locked collection' >&2\nexit 1");
    let secret = marker_secret();
    let (code, output) = tool.run(&secret, Duration::from_secs(20)).expect("the fake tool ran");
    assert_eq!((code, items::tool_end(Some((code, output.as_slice())), &secret)), (1, ToolEnd::Locked), "stderr is read");
    // A tool that prints what it was given: that output is not read at all.
    let hostile = FakeTool::new("cat \"$d/stdin\" >&2\necho ' is locked' >&2\nexit 1");
    let (code, output) = hostile.run(&secret, Duration::from_secs(20)).expect("the fake tool ran");
    assert!(String::from_utf8_lossy(&output).contains(MARKER), "the fake did print it");
    assert_eq!(items::tool_end(Some((code, output.as_slice())), &secret), ToolEnd::Failed);
}

#[test]
fn a_hung_store_tool_is_killed_at_its_deadline() {
    let tool = FakeTool::new("exec sleep 30");
    let started = Instant::now();
    let ran = tool.run(&marker_secret(), Duration::from_millis(300));
    assert!(ran.is_none() && started.elapsed() < Duration::from_secs(10));
    assert_eq!(items::tool_end(None, &marker_secret()), ToolEnd::Unfinished);
}
