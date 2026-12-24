// SPDX-License-Identifier: MIT
//! Exercise the daemon with a private PATH, supervisor and logind. No real
//! Wayland display, system bus, lock or power command is used.
#[path = "../src/test_support.rs"]
mod support;

use serde_json::{json, Value};
use std::{
    env, ffi::OsStr, fs,
    io::{BufRead, BufReader, Write},
    os::{fd::OwnedFd, unix::{ffi::OsStrExt, fs::PermissionsExt, net::{UnixListener, UnixStream}}},
    path::PathBuf,
    process::{Child, Command, Stdio},
    time::Duration,
};

struct Session(PathBuf);

impl Session {
    fn new(name: &str) -> Self {
        let root = env::temp_dir().join(format!("mm-lock-{name}-{}", std::process::id()));
        fs::create_dir(&root).unwrap();
        fs::set_permissions(&root, fs::Permissions::from_mode(0o700)).unwrap();
        Self(root)
    }

    fn tool(&self, name: &str, body: &str) {
        let path = self.0.join(name);
        support::write_script(&path, &format!("#!/bin/sh\n{body}\n"));
    }

    fn daemon(&self, args: &[&str]) -> Command {
        let mut cmd = Command::new(env!("CARGO_BIN_EXE_marshmallow-daemon"));
        cmd.env_clear()
            .env("PATH", &self.0)
            .env("XDG_RUNTIME_DIR", &self.0)
            .env("DBUS_SYSTEM_BUS_ADDRESS", "unix:path=/dev/null")
            .env("WAYLAND_DISPLAY", "wayland-fixture")
            .env("MARSHMALLOW_COMPOSITOR", "marshmallow")
            .env("MARSHMALLOW_STANDALONE", "1")
            .args(args);
        cmd
    }

    fn supervisor(&self) -> (UnixListener, PathBuf) {
        let dir = self.0.join("mm-session-test");
        fs::create_dir(&dir).unwrap();
        fs::set_permissions(&dir, fs::Permissions::from_mode(0o700)).unwrap();
        let control = dir.join("control");
        let listener = UnixListener::bind(&control).unwrap();
        fs::set_permissions(&control, fs::Permissions::from_mode(0o600)).unwrap();
        (listener, control)
    }
}

impl Drop for Session {
    fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
}

fn reply(command: &mut Command, code: i32) -> Value {
    let output = command.output().unwrap();
    assert_eq!(output.status.code(), Some(code), "{output:?}");
    serde_json::from_slice(&output.stdout).unwrap()
}

const LOCK: &[&str] = &["--helper", "session", "lock"];
const GUARD: &[&str] = &["--native-sleep-guard"];
const INVALID_CHOICE: &[u8] = b"swaylock\xff";
const SWAYLOCK: &str = r#"
echo "$*" >> "$XDG_RUNTIME_DIR/calls"
[ "$*" = "--daemonize --color f9eef1 --ring-color a64368" ] && exit 0
exit 1"#;

#[test]
fn marshmallow_manual_lock_needs_a_successful_swaylock() {
    let session = Session::new("manual");
    assert_eq!(reply(&mut session.daemon(LOCK), 1)["error"], "lock-unavailable");
    session.tool("swaylock", SWAYLOCK);
    for choice in ["kwin", "gtklock", "native", "/tmp/swaylock"] {
        let mut cmd = session.daemon(LOCK);
        cmd.env("MARSHMALLOW_LOCKER", choice);
        assert_eq!(reply(&mut cmd, 1)["error"], "lock-unavailable");
    }
    assert!(!session.0.join("calls").exists());
    assert_eq!(reply(&mut session.daemon(LOCK), 0), json!({"ok":true,"value":null}));
    session.tool("swaylock", "exit 1");
    let mut cmd = session.daemon(LOCK);
    cmd.env("MARSHMALLOW_LOCKER", "swaylock");
    assert_eq!(reply(&mut cmd, 1)["error"], "lock-unconfirmed");
}

#[test]
fn invalid_locker_name_does_not_fall_back_to_swaylock() {
    let session = Session::new("invalid");
    session.tool("swaylock", SWAYLOCK);
    let (_listener, control) = session.supervisor();
    let command = |args: &[&str]| {
        let mut cmd = session.daemon(args);
        cmd.env("MARSHMALLOW_SESSION_CONTROL", &control)
            .env("MARSHMALLOW_LOCKER", OsStr::from_bytes(INVALID_CHOICE));
        cmd
    };
    assert_eq!(reply(&mut command(LOCK), 1)["error"], "lock-unavailable");
    assert_eq!(reply(&mut command(GUARD), 2)["state"], "unavailable");
    assert!(!session.0.join("calls").exists());
}

#[test]
fn explicit_guard_refuses_python_guard_and_other_providers() {
    let session = Session::new("guard");
    session.tool("swaylock", SWAYLOCK);
    let (_listener, control) = session.supervisor();
    for (name, value) in [
        ("MARSHMALLOW_SLEEP_GUARD", "1"),
        ("MARSHMALLOW_LOCKER", "gtklock"),
        ("MARSHMALLOW_LOCKER", "kwin"),
        ("MARSHMALLOW_COMPOSITOR", "kwin"),
        ("MARSHMALLOW_COMPOSITOR", "unknown"),
        ("MARSHMALLOW_STANDALONE", "0"),
        ("WAYLAND_DISPLAY", ""),
    ] {
        let mut cmd = session.daemon(GUARD);
        cmd.env("MARSHMALLOW_SESSION_CONTROL", &control)
            .env("MARSHMALLOW_LOCKER", "swaylock").env(name, value);
        assert_eq!(reply(&mut cmd, 2)["state"], "unavailable");
    }
    assert!(!session.0.join("calls").exists());
}

struct Process(Child);
impl Drop for Process {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

struct Manager(PathBuf);

#[zbus::interface(name = "org.freedesktop.login1.Manager")]
impl Manager {
    #[zbus(name = "GetSessionByPID")]
    fn session(&self, _pid: u32) -> zbus::zvariant::OwnedObjectPath {
        "/org/freedesktop/login1/session/_1".try_into().unwrap()
    }
    #[zbus(property)]
    fn preparing_for_sleep(&self) -> bool { self.0.join("sleeping").exists() }
    #[zbus(property)]
    fn preparing_for_shutdown(&self) -> zbus::fdo::Result<bool> {
        if self.0.join("missing-power-state").exists() {
            return Err(zbus::fdo::Error::Failed("unavailable in fixture".into()));
        }
        Ok(self.0.join("shutting-down").exists())
    }
    #[zbus(property, name = "InhibitDelayMaxUSec")]
    fn delay(&self) -> u64 { 5_000_000 }
    fn inhibit(&self, _what: &str, _who: &str, _why: &str, _mode: &str) -> zbus::zvariant::OwnedFd {
        OwnedFd::from(fs::File::open("/dev/null").unwrap()).into()
    }
    fn can_suspend(&self) -> String {
        if self.0.join("no-suspend-permission").exists() { "no".into() } else { "yes".into() }
    }
    async fn suspend(&self, interactive: bool,
                     #[zbus(signal_context)] signal: zbus::object_server::SignalContext<'_>) -> zbus::fdo::Result<()> {
        if interactive || suspend_guard_is_free(&self.0) {
            return Err(zbus::fdo::Error::Failed("unexpected call or missing guard in fixture".into()));
        }
        fs::OpenOptions::new().create(true).append(true).open(self.0.join("suspend-request"))
            .unwrap().write_all(b"recorded\n").unwrap();
        // The prepare caused by this accepted call is not a stale observation.
        signal.connection().emit_signal(None::<&str>, signal.path(), "org.freedesktop.login1.Manager",
                                        "PrepareForSleep", &(true,)).await
            .map_err(|error| zbus::fdo::Error::Failed(error.to_string()))
    }
}

struct Login(PathBuf);

#[zbus::interface(name = "org.freedesktop.login1.Session")]
impl Login {
    #[zbus(property)]
    fn active(&self) -> bool { !self.0.join("inactive").exists() }
    #[zbus(property)]
    fn remote(&self) -> bool { false }
    #[zbus(property)]
    fn locked_hint(&self) -> bool { false }
}

async fn managed(session: &Session) -> (Process, zbus::Connection, impl Fn(&[&str]) -> Command + '_) {
    let mut bus = Process(Command::new("dbus-daemon")
        .args(["--session", "--nofork", "--nopidfile", "--address=unix:tmpdir=/tmp", "--print-address=1"])
        .stdout(Stdio::piped()).spawn().unwrap());
    let mut address = String::new();
    BufReader::new(bus.0.stdout.take().unwrap()).read_line(&mut address).unwrap();
    assert!(address.starts_with("unix:"));
    let server = zbus::connection::Builder::address(address.trim()).unwrap()
        .name("org.freedesktop.login1").unwrap()
        .serve_at("/org/freedesktop/login1", Manager(session.0.clone())).unwrap()
        .serve_at("/org/freedesktop/login1/session/_1", Login(session.0.clone())).unwrap()
        .build().await.unwrap();
    let (listener, control) = session.supervisor();
    listener.set_nonblocking(true).unwrap();
    let listener = tokio::net::UnixListener::from_std(listener).unwrap();
    let deny = session.0.join("supervisor-denied");
    tokio::spawn(async move {
        use tokio::io::{AsyncReadExt, AsyncWriteExt};
        while let Ok((mut socket, _)) = listener.accept().await {
            let mut probe = [0; 6];
            socket.read_exact(&mut probe).await.unwrap();
            assert_eq!(&probe, b"probe\n");
            let reply = if deny.exists() { b"denied\n".as_slice() } else { b"ready\n".as_slice() };
            socket.write_all(reply).await.unwrap();
        }
    });
    let command = move |args: &[&str]| {
        let mut cmd = session.daemon(args);
        cmd.env("DBUS_SYSTEM_BUS_ADDRESS", address.trim())
            .env("MARSHMALLOW_SESSION_CONTROL", &control);
        cmd
    };
    (bus, server, command)
}

// Keep serving the private bus and supervisor while the daemon is running.
async fn invoke(mut cmd: Command, code: i32) -> Value {
    tokio::task::spawn_blocking(move || reply(&mut cmd, code)).await.unwrap()
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon"]
async fn private_bus_marshmallow_auto_lock_checks_authorization_and_confirmation() {
    let session = Session::new("auto");
    let (_bus, _server, command) = managed(&session).await;
    session.tool("swaylock", SWAYLOCK);
    let args = ["--auto-lock", "lock", "auto-test", "/test/shell.qml"];
    let check_args = ["--auto-lock", "check"];
    let mut check = command(&check_args);
    check.env("MARSHMALLOW_LOCKER", OsStr::from_bytes(INVALID_CHOICE));
    assert_eq!(invoke(check, 1).await["error"], "auto-lock-unavailable");
    assert_eq!(invoke(command(&check_args), 0).await["value"], json!({"available":true}));
    let calls = session.0.join("calls");
    session.tool("qs", "echo retired");
    assert_eq!(invoke(command(&args), 1).await["error"], "auto-lock-retired");
    assert!(!calls.exists());
    session.tool("qs", r#"[ "$*" = "ipc --path /test/shell.qml call marshmallow autoLockAuthorized auto-test" ] && echo authorized"#);
    let result = invoke(command(&args), 0).await;
    assert_eq!(result["value"], json!({"requested":true,"alreadyLocked":false}));
    assert_eq!(fs::read_to_string(&calls).unwrap().lines().count(), 1);
    session.tool("swaylock", "exit 1");
    assert_eq!(invoke(command(&args), 1).await["error"], "lock-unconfirmed");
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon"]
async fn private_bus_marshmallow_suspend_rejects_exit_without_ready_signal() {
    let session = Session::new("suspend");
    let (_bus, _server, command) = managed(&session).await;
    session.tool("swaylock", "exit 0");
    let cmd = command(&["--helper", "session", "suspend"]);
    assert_eq!(invoke(cmd, 1).await["error"], "lock-unconfirmed");
    assert!(!session.0.join("suspend-request").exists());
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon and a non-root session"]
async fn private_bus_marshmallow_explicit_guard_reports_unconfirmed_lock() {
    use tokio::io::{AsyncBufReadExt, BufReader};
    use tokio::time::timeout;
    let session = Session::new("explicit");
    let (_bus, server, command) = managed(&session).await;
    session.tool("swaylock", SWAYLOCK);
    let (reader, writer) = UnixStream::pair().unwrap();
    reader.set_nonblocking(true).unwrap();
    let mut lines = BufReader::new(tokio::net::UnixStream::from_std(reader).unwrap()).lines();
    let _child = Process(command(GUARD).stdin(Stdio::piped()).stdout(OwnedFd::from(writer)).spawn().unwrap());
    for expected in ["armed", "lock-unconfirmed"] {
        let line = timeout(Duration::from_secs(5), lines.next_line()).await.unwrap().unwrap().unwrap();
        assert_eq!(serde_json::from_str::<Value>(&line).unwrap()["state"], expected);
        if expected == "armed" {
            assert!(!session.0.join("calls").exists());
            fs::write(session.0.join("sleeping"), "").unwrap();
            server.emit_signal(None::<&str>, "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                               "PrepareForSleep", &(true,)).await.unwrap();
        }
    }
    assert_eq!(fs::read_to_string(session.0.join("calls")).unwrap().lines().count(), 1);
    assert!(!session.0.join("suspend-request").exists());
}

const SUSPEND_LOCKED: &[&str] = &["--helper", "session", "suspend-locked", "/test/shell.qml"];
const QS_LOCK_STATE: &str = r#"
[ "$*" = "ipc --path /test/shell.qml call marshmallow lockState" ] || exit 3
if [ -f "$XDG_RUNTIME_DIR/observe-lock" ]; then
    : > "$XDG_RUNTIME_DIR/last-lock-check"
    if [ -f "$XDG_RUNTIME_DIR/wait-on-lock" ]; then
        while [ ! -f "$XDG_RUNTIME_DIR/continue-lock" ]; do /bin/sleep .01; done
    fi
fi
printf 'secure\n'
: > "$XDG_RUNTIME_DIR/observe-lock"
"#;

// The manager also checks that the process still holds this candidate's
// transaction lock while asking for a recording receipt. No bus action is
// forwarded to any other service.
fn suspend_guard_is_free(root: &std::path::Path) -> bool {
    use std::os::fd::AsRawFd;
    let path = root.join("mm-session-test/suspend.lock");
    let file = fs::File::open(path).unwrap();
    // SAFETY: file owns a live descriptor and both flags are defined by flock.
    if unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } == 0 {
        return true;
    }
    assert_eq!(std::io::Error::last_os_error().raw_os_error(), Some(libc::EWOULDBLOCK));
    false
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon; explicitly run in CI"]
async fn private_bus_marshmallow_manual_suspend_checks_preparing_before_lock() {
    let session = Session::new("manual-preparing");
    let (_bus, _server, command) = managed(&session).await;
    session.tool("qs", QS_LOCK_STATE);
    let request = session.0.join("suspend-request");
    let first = session.0.join("observe-lock");
    let last = session.0.join("last-lock-check");
    assert_eq!(invoke(command(SUSPEND_LOCKED), 0).await, json!({"ok":true,"value":null}));
    assert!(first.is_file() && last.is_file());
    assert_eq!(fs::read(&request).unwrap(), b"recorded\n");
    assert!(suspend_guard_is_free(&session.0), "reply must release the transaction");
    for path in [&first, &last, &request] { fs::remove_file(path).unwrap(); }
    for marker in ["sleeping", "shutting-down", "missing-power-state"] {
        fs::write(session.0.join(marker), "").unwrap();
        assert_eq!(invoke(command(SUSPEND_LOCKED), 1).await["error"], "suspend-unavailable", "{marker}");
        assert!(!first.exists() && !last.exists() && !request.exists(), "{marker} triggered work");
        fs::remove_file(session.0.join(marker)).unwrap();
    }
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon; explicitly run in CI"]
async fn private_bus_marshmallow_manual_suspend_rejects_stale_final_lock_observation() {
    use tokio::time::{sleep, timeout};
    let session = Session::new("manual-late-preparing");
    let (_bus, manager, command) = managed(&session).await;
    session.tool("qs", QS_LOCK_STATE);
    fs::write(session.0.join("wait-on-lock"), "").unwrap();
    let first = session.0.join("observe-lock");
    let last = session.0.join("last-lock-check");
    let release = session.0.join("continue-lock");
    let receipt = session.0.join("suspend-request");
    for (marker, signal, completed) in [
        ("sleeping", Some("PrepareForSleep"), false),
        ("sleeping", Some("PrepareForSleep"), true),
        ("shutting-down", Some("PrepareForShutdown"), false),
        ("no-suspend-permission", None, false),
        ("inactive", None, false),
        ("supervisor-denied", None, false),
    ] {
        let cmd = command(SUSPEND_LOCKED).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().unwrap();
        let mut helper = Process(cmd);
        timeout(Duration::from_secs(4), async {
            while !last.is_file() {
                assert!(helper.0.try_wait().unwrap().is_none(), "helper exited before lock proof");
                sleep(Duration::from_millis(5)).await;
            }
        }).await.expect("the final lock observation must start");
        assert!(first.is_file());
        assert!(!suspend_guard_is_free(&session.0), "two manual transactions must not overlap");
        assert!(!receipt.exists(), "guard must remain observation-only");
        let marker = session.0.join(marker);
        fs::write(&marker, "").unwrap();
        if let Some(signal) = signal {
            manager.emit_signal(None::<&str>, "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                                signal, &(true,)).await.unwrap();
            if completed {
                fs::remove_file(&marker).unwrap();
                manager.emit_signal(None::<&str>, "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                                    signal, &(false,)).await.unwrap();
            }
        }
        fs::write(&release, "").unwrap();
        let status = timeout(Duration::from_secs(8), async {
            loop {
                if let Some(status) = helper.0.try_wait().unwrap() { break status; }
                sleep(Duration::from_millis(5)).await;
            }
        }).await.expect("stale requests must stop promptly");
        assert_eq!(status.code(), Some(1));
        let mut raw = String::new();
        BufReader::new(helper.0.stdout.take().unwrap()).read_line(&mut raw).unwrap();
        let json: Value = serde_json::from_str(&raw).unwrap();
        assert_eq!(json["error"], "suspend-unavailable", "{json}");
        assert!(!receipt.exists(), "stale request reached the fake write method");
        assert!(suspend_guard_is_free(&session.0), "refused request must release the transaction");
        for path in [&first, &last, &release] { fs::remove_file(path).unwrap(); }
        if !completed { fs::remove_file(marker).unwrap(); }
    }
    // Retirement applies to the old helper only. An explicitly new request
    // after clearing all fixture transitions may ask once again.
    fs::remove_file(session.0.join("wait-on-lock")).unwrap();
    assert_eq!(invoke(command(SUSPEND_LOCKED), 0).await["ok"], true);
    assert_eq!(fs::read(&receipt).unwrap(), b"recorded\n");
    assert!(suspend_guard_is_free(&session.0));
}
