// SPDX-License-Identifier: MIT
//! The real `--clipboard-watch` process with a disposable `wl-paste`, never a
//! real clipboard.
use serde_json::{json, Value};
use std::{env, fs, io::{BufRead, BufReader, Read, Write}, os::unix::{fs::PermissionsExt, process::CommandExt}, path::PathBuf,
          process::{Child, Command, Stdio}, thread, time::{Duration, Instant}};

const DAEMON: &str = env!("CARGO_BIN_EXE_marshmallow-daemon");

struct TestDir(PathBuf);
impl Drop for TestDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

/// A PATH whose `wl-paste` runs `body`; the directory is also `$ROOT`.
fn fake_paste(name: &str, body: &str) -> (TestDir, Command) {
    let root = TestDir(env::temp_dir().join(format!("mm-clipboard-{name}-{}", std::process::id())));
    let _ = fs::remove_dir_all(&root.0);
    fs::create_dir_all(&root.0).unwrap();
    let tool = root.0.join("wl-paste");
    fs::write(&tool, format!("#!/bin/sh\n{body}")).unwrap();
    fs::set_permissions(&tool, fs::Permissions::from_mode(0o700)).unwrap();
    let mut command = Command::new(DAEMON);
    command.env("PATH", format!("{}:{}", root.0.display(), env::var("PATH").unwrap_or_default()))
        .env("ROOT", &root.0).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
    (root, command)
}

/// Two offers through the arguments `--clipboard-watch` gave `wl-paste`, then
/// a long wait with one event process stalled on its input.
const COPIES: &str = r#"
[ "$1 $2 $3 $5" = "--type text --watch --clipboard-event" ] || exit 9
printf '한글 copy\n' | CLIPBOARD_STATE=data "$4" "$5"
printf 'secret' | CLIPBOARD_STATE=sensitive "$4" "$5"
echo $$ > "$ROOT/pid"
sleep 30
"#;

fn line(reader: &mut impl BufRead) -> Value {
    let mut text = String::new();
    reader.read_line(&mut text).unwrap();
    serde_json::from_str(&text).unwrap()
}

fn alive(pid: libc::pid_t) -> bool {
    // SAFETY: signal 0 only probes.
    unsafe { libc::kill(pid, 0) == 0 }
}

fn gone(pid: libc::pid_t) -> bool {
    let deadline = Instant::now() + Duration::from_secs(5);
    while alive(pid) && Instant::now() < deadline {
        thread::sleep(Duration::from_millis(10));
    }
    !alive(pid)
}

fn started(root: &TestDir) -> libc::pid_t {
    let deadline = Instant::now() + Duration::from_secs(5);
    loop {
        if let Some(pid) = fs::read_to_string(root.0.join("pid")).ok().and_then(|text| text.trim().parse().ok()) {
            return pid;
        }
        assert!(Instant::now() < deadline, "the fake wl-paste did not start");
        thread::sleep(Duration::from_millis(10));
    }
}

fn recording(root: &TestDir, child: &mut Child) -> libc::pid_t {
    let mut output = BufReader::new(child.stdout.take().unwrap());
    assert_eq!(line(&mut output), json!({"ready": true}));
    assert_eq!(line(&mut output), json!({"text": "한글 copy\n"}));
    let pid = started(root);
    child.stdout = Some(output.into_inner());
    pid
}

#[test]
fn copies_arrive_and_sigterm_stops_the_watcher() {
    let (root, mut command) = fake_paste("stop", COPIES);
    command.args(["--clipboard-watch", "30"]);
    for signal in [libc::SIGTERM, libc::SIGINT] {
        let _ = fs::remove_file(root.0.join("pid"));
        let mut child = command.spawn().unwrap();
        let pid = recording(&root, &mut child);
        // SAFETY: signals our own child process.
        unsafe { libc::kill(child.id() as libc::pid_t, signal) };
        let output = child.wait_with_output().unwrap();
        assert_eq!(output.status.code(), Some(0));
        assert_eq!(String::from_utf8_lossy(&output.stdout), "", "nothing follows a stop");
        assert_eq!(String::from_utf8_lossy(&output.stderr), "");
        assert!(gone(pid), "wl-paste survived");
    }
}

#[test]
fn a_killed_daemon_takes_the_watcher_along() {
    let (root, mut command) = fake_paste("kill", COPIES);
    let mut child = command.args(["--clipboard-watch", "0"]).spawn().unwrap();
    let pid = recording(&root, &mut child);
    child.kill().unwrap();
    child.wait().unwrap();
    assert!(gone(pid), "wl-paste kept recording without an owner");
}

#[test]
fn the_shells_death_ends_recording() {
    let (root, command) = fake_paste("orphan", COPIES);
    let mut shell = Command::new("sh");
    shell.args(["-c", "\"$0\" --clipboard-watch 0 & wait", DAEMON]).process_group(0)
        .envs(command.get_envs().filter_map(|(key, value)| value.map(|value| (key, value))))
        .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null());
    let mut shell = shell.spawn().unwrap();
    let pid = recording(&root, &mut shell);
    shell.kill().unwrap();
    shell.wait().unwrap();
    assert!(gone(pid), "recording outlived the shell");
}

#[test]
fn failures_report_only_unavailable() {
    let (root, mut command) = fake_paste("missing", "exit 3\n");
    let failed = command.args(["--clipboard-watch", "15"]).output().unwrap();
    assert_eq!(failed.status.code(), Some(3));
    assert_eq!(String::from_utf8_lossy(&failed.stdout), "{\"ready\":true}\n");
    let missing = Command::new(DAEMON).args(["--clipboard-watch", "15"]).env("PATH", root.0.join("none")).output().unwrap();
    assert_eq!(missing.status.code(), Some(1));
    assert_eq!(serde_json::from_slice::<Value>(&missing.stdout).unwrap(), json!({"ok": false, "error": "unavailable"}));
    for args in [&["--clipboard-watch"][..], &["--clipboard-watch", "7"], &["--clipboard-event", "extra"]] {
        let invalid = Command::new(DAEMON).args(args).output().unwrap();
        assert_eq!((invalid.status.code(), invalid.stdout.is_empty()), (Some(2), true), "{args:?}");
    }
}

#[test]
fn a_stalled_copy_is_dropped_within_its_limit() {
    let mut child = Command::new(DAEMON).arg("--clipboard-event").env("CLIPBOARD_STATE", "data")
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn().unwrap();
    let mut input = child.stdin.take().unwrap();
    input.write_all(b"incomplete private text").unwrap();
    let begun = Instant::now();
    let (mut out, mut err) = (String::new(), String::new());
    child.stdout.take().unwrap().read_to_string(&mut out).unwrap();
    child.stderr.take().unwrap().read_to_string(&mut err).unwrap();
    assert_eq!(child.wait().unwrap().code(), Some(0));
    assert!(begun.elapsed() < Duration::from_secs(4));
    assert_eq!((out.as_str(), err.as_str()), ("", ""));
    drop(input);
}

// ---- the gate that keeps a copy behind the ready record --------------------------

use std::os::fd::{AsRawFd, FromRawFd, OwnedFd, RawFd};

fn pipe() -> (OwnedFd, OwnedFd) {
    let mut ends = [0; 2];
    // SAFETY: a valid array for two descriptors, which are owned here.
    unsafe {
        assert_eq!(libc::pipe2(ends.as_mut_ptr(), libc::O_CLOEXEC), 0);
        (OwnedFd::from_raw_fd(ends[0]), OwnedFd::from_raw_fd(ends[1]))
    }
}

/// `--clipboard-event` with one complete copy on its input and `gate` as the
/// value of MARSHMALLOW_CLIPBOARD_GATE; `inherit` stays open in the child.
fn event(gate: &str, inherit: Option<RawFd>) -> Child {
    let mut command = Command::new(DAEMON);
    command.arg("--clipboard-event").env("CLIPBOARD_STATE", "data").env("MARSHMALLOW_CLIPBOARD_GATE", gate)
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped());
    if let Some(fd) = inherit {
        // SAFETY: fcntl is async-signal-safe.
        unsafe {
            command.pre_exec(move || {
                if libc::fcntl(fd, libc::F_SETFD, 0) < 0 { Err(std::io::Error::last_os_error()) } else { Ok(()) }
            });
        }
    }
    let mut child = command.spawn().unwrap();
    child.stdin.take().unwrap().write_all(b"gated copy").unwrap();
    child
}

const GATED: &str = "{\"text\":\"gated copy\"}\n";

#[test]
fn a_copy_stays_behind_a_closed_gate() {
    let (gate, open) = pipe();
    let mut child = event(&gate.as_raw_fd().to_string(), Some(gate.as_raw_fd()));
    drop(gate);
    // Its input is complete: only the gate holds the record back.
    thread::sleep(Duration::from_millis(500));
    assert_eq!(child.try_wait().unwrap(), None, "the copy did not wait for the gate");
    drop(open);
    let output = child.wait_with_output().unwrap();
    assert_eq!((output.status.code(), &*String::from_utf8_lossy(&output.stdout)), (Some(0), GATED));
    assert_eq!(String::from_utf8_lossy(&output.stderr), "");
}

#[test]
fn a_gate_that_never_opens_holds_a_copy_only_for_the_limit() {
    let (gate, _open) = pipe();
    let begun = Instant::now();
    let child = event(&gate.as_raw_fd().to_string(), Some(gate.as_raw_fd()));
    let output = child.wait_with_output().unwrap();
    assert!(begun.elapsed() >= Duration::from_millis(1500), "the copy did not wait");
    assert!(begun.elapsed() < Duration::from_secs(20));
    assert_eq!((output.status.code(), &*String::from_utf8_lossy(&output.stdout)), (Some(0), GATED));
}

#[test]
fn an_unusable_gate_does_not_lose_a_copy() {
    // Not a number, standard streams, and a descriptor that is not open.
    for gate in ["", "gate", "-1", "1", "2", "1000000"] {
        let output = event(gate, None).wait_with_output().unwrap();
        assert_eq!((output.status.code(), &*String::from_utf8_lossy(&output.stdout)), (Some(0), GATED), "{gate:?}");
    }
}
