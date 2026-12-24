// SPDX-License-Identifier: MIT
//! Session verbs of `--helper`: lock, lock and suspend, log out, restart and
//! power off, and what the control center may offer. KWin keeps bridge.py.
//! Suspend requires a fresh lock confirmation and a bounded final eligibility check.
//! Inhibitors, the confirmed unmanaged logout and `--check` are in session_end.rs.
//! Switching user (lock, then the display manager's login screen) is in session_switch.rs.
use super::{add_session_blocked, capability, shell_helpers::{on_bus, refusal, which, Refusal, Reply}, LOGIN_MANAGER, LOGIN_PATH};
use crate::{auto_lock::{boottime, configured_locker_plan, local_session, managed_endpoint, managed_ready, managed_request, swaylock, timed, Context, Plan}, capture};
use crate::session_lifecycle::boolean;
use futures_util::StreamExt;
use serde_json::{json, Value};
use std::{collections::HashMap, env, ffi::CString, fs::{File, OpenOptions}, io, os::{fd::{AsRawFd, FromRawFd}, unix::{fs::{FileExt, MetadataExt, OpenOptionsExt},
          process::CommandExt}}, path::{Path, PathBuf}, process::{Child, Command, Stdio}, thread, time::{Duration, Instant}};
use zbus::{Connection, MatchRule, Message, MessageStream, Proxy, message::Type,
           zvariant::{OwnedObjectPath, OwnedValue}};

#[path = "session_end.rs"]
mod session_end;
use session_end::Action;
#[path = "session_switch.rs"]
mod session_switch;

const NO_LOCKER: Refusal = refusal("lock-unavailable", "이 세션에서 사용할 수 있는 잠금 도구를 찾지 못했습니다.");
const NO_LOCK: Refusal = refusal("lock-unconfirmed", "잠금 요청을 확인하지 못했습니다. 컴포지터 및 잠금 도구를 확인하세요.");
const NO_SUSPEND: Refusal = refusal("suspend-unavailable", "현재 세션에서 절전 권한을 확인하지 못했습니다.");
const SUSPEND_CHANGED: Refusal = refusal("suspend-unavailable", "잠금 확인 중 세션 또는 전원 상태가 바뀌어 절전하지 않았습니다. 잠금은 유지될 수 있습니다.");
const SUSPEND_FAILED: Refusal = refusal("suspend-unconfirmed", "절전 요청을 확인하지 못했습니다. 잠금은 유지될 수 있습니다.");
const NO_POWER: Refusal = refusal("power-unavailable", "현재 로컬 세션에서 전원 제어 권한을 확인하지 못했습니다.");
const POWER_UNCONFIRMED: Refusal = refusal("power-unconfirmed", "전원 요청을 확인하지 못했습니다. 잠시 후 다시 시도하세요.");
const NO_LOGOUT: Refusal = refusal("session-unsupported", "독립 세션 종료 기능을 사용할 수 없습니다.");

fn variable(name: &str) -> String { env::var(name).unwrap_or_default() }

pub(super) fn control() -> (PathBuf, PathBuf) {
    (variable("XDG_RUNTIME_DIR").into(), variable("MARSHMALLOW_SESSION_CONTROL").into())
}

pub(super) fn managed() -> bool { let (runtime, endpoint) = control(); managed_ready(&runtime, &endpoint) }

fn locker() -> Option<PathBuf> {
    let plan = configured_locker_plan(&variable("MARSHMALLOW_COMPOSITOR"));
    if plan == Some(Plan::Swaylock) { which("swaylock") } else { None }
}

/// `#rrggbb` without its hash.
fn color(value: &str) -> Option<&str> {
    let value = value.strip_prefix('#').unwrap_or(value);
    (value.len() == 6 && value.bytes().all(|byte| byte.is_ascii_hexdigit())).then_some(value)
}

/// Keep an explicit inhibitor distinguishable from denied or unknown access.
async fn can(conn: &Connection, context: &Context, method: &str) -> Option<String> {
    timed(async {
        let manager = Proxy::new(conn, context.owner.as_str(), LOGIN_PATH, LOGIN_MANAGER).await?;
        manager.call::<_, _, String>(format!("Can{method}"), &()).await
    }).await.ok()
}

/// The caller's session if logind allows `method` in it.
async fn allowed(conn: &Connection, method: &str) -> Option<Context> {
    let context = timed(local_session(conn)).await.ok().flatten()?;
    capability(can(conn, &context, method).await.as_deref()).then_some(context)
}

/// Ask logind once, never interactively.
async fn request(conn: &Connection, context: &Context, method: &'static str) -> zbus::Result<()> {
    let manager = Proxy::new(conn, context.owner.as_str(), LOGIN_PATH, LOGIN_MANAGER).await?;
    tokio::time::timeout(Duration::from_secs(10), manager.call(method, &(false,))).await
        .unwrap_or_else(|_| Err(zbus::Error::Failure("no reply".into())))
}

fn power(method: &'static str) -> Reply<Value> {
    on_bus(Duration::from_secs(25), async {
        let conn = Connection::system().await?;
        let Some(context) = allowed(&conn, method).await else { return Ok(Err(NO_POWER)) };
        Ok(request(&conn, &context, method).await.map(|()| Value::Null)
            .map_err(|_| POWER_UNCONFIRMED))
    }).unwrap_or(Err(NO_POWER))
}

fn logout() -> Reply<Value> {
    let (runtime, endpoint) = control();
    if managed_request(&runtime, &endpoint, "logout", b"accepted\n") { Ok(Value::Null) } else { Err(NO_LOGOUT) }
}

fn lock(background: &str, ring: &str) -> Reply<Value> {
    let (background, ring) = color(background).zip(color(ring)).ok_or(NO_LOCK)?;
    let locker = locker().ok_or(NO_LOCKER)?;
    swaylock(&locker, background, ring).map(|()| Value::Null).map_err(|_| NO_LOCK)
}

/// One suspend transaction at a time, beside the supervisor socket.
fn suspend_guard() -> Option<File> {
    let (runtime, endpoint) = control();
    let endpoint = managed_endpoint(&runtime, &endpoint)?;
    let file = OpenOptions::new().read(true).write(true).create(true).truncate(false).mode(0o600)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(endpoint.parent()?.join("suspend.lock")).ok()?;
    let info = file.metadata().ok()?;
    // SAFETY: no arguments; then an owned descriptor.
    let uid = unsafe { libc::getuid() };
    if !info.is_file() || info.uid() != uid || info.nlink() != 1 || info.mode() & 0o077 != 0 { return None; }
    (unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } == 0).then_some(file)
}

/// An unlinked file, not a pipe: a late write must not kill a locker that may
/// already hold the screen.
fn ready_file() -> io::Result<File> {
    let name = CString::new("mm-lock-ready")?;
    // SAFETY: a valid C string; the new descriptor is owned below. Only
    // the intended child clears CLOEXEC in pre_exec, never the parent.
    let fd = unsafe { libc::memfd_create(name.as_ptr(), libc::MFD_CLOEXEC) };
    if fd < 0 { return Err(io::Error::last_os_error()); }
    // SAFETY: just created and owned by nobody else.
    Ok(unsafe { File::from_raw_fd(fd) })
}

/// Lock in the foreground and wait for the compositor's confirmation. The
/// child is returned so that its life can be checked, and is never stopped:
/// an uncertain locker may already have locked the session.
fn start_locker(executable: &Path, background: &str, ring: &str, limit: Duration) -> Reply<Child> {
    const UNREADY: Refusal = refusal("lock-unconfirmed", "잠금 도구의 준비 신호를 확인하지 못했습니다.");
    let (background, ring) = color(background).zip(color(ring)).ok_or(UNREADY)?;
    let expired = refusal("lock-unconfirmed", "잠금 준비 시간이 초과되었습니다. 잠금은 유지될 수 있습니다.");
    if limit.is_zero() { return Err(expired); }
    let deadline = Instant::now() + limit;
    let boot_deadline = boottime() + limit;
    let in_time = || Instant::now() < deadline && boottime() < boot_deadline;
    let ready = ready_file().map_err(|_| UNREADY)?;
    let ready_fd = ready.as_raw_fd();
    let mut command = Command::new(executable);
    // No user config: it could daemonize or move the readiness descriptor.
    command.args(["--config", "/dev/null", "--ready-fd", &ready_fd.to_string(), "--color", background, "--ring-color", ring])
        .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    // SAFETY: setsid and fcntl are async-signal-safe. The descriptor is
    // live through spawn, and clearing CLOEXEC affects only this child.
    unsafe {
        command.pre_exec(move || {
            if libc::setsid() == -1 || libc::fcntl(ready_fd, libc::F_SETFD, 0) == -1 {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        });
    }
    if !in_time() { return Err(expired); }
    let mut child = command.spawn().map_err(|_| UNREADY)?;
    loop {
        if !in_time() { return Err(expired); }
        if !alive(&mut child) { return Err(refusal("lock-unconfirmed", "잠금 도구가 준비 신호를 보내기 전에 종료했습니다.")); }
        let mut signal = [0; 2];
        match ready.read_at(&mut signal, 0) {
            Ok(0) => (),
            Ok(1) if signal[0] == b'\n' && alive(&mut child) => {
                return if in_time() { Ok(child) } else { Err(expired) };
            }
            _ => return Err(refusal("lock-unconfirmed", "잠금 준비 신호를 확인하지 못했습니다.")),
        }
        if !in_time() { return Err(expired); }
        thread::sleep(Duration::from_millis(50));
    }
}

fn alive(child: &mut Child) -> bool { matches!(child.try_wait(), Ok(None)) }

/// The shell's own lock screen: only a compositor-confirmed lock is "secure".
fn shell_locked(shell: &Path) -> bool {
    let Some(qs) = which("qs") else { return false };
    let mut command = Command::new(qs);
    command.args(["ipc", "--path"]).arg(shell).args(["call", "marshmallow", "lockState"]).stdin(Stdio::null());
    matches!(super::shell_helpers::run_tool(command, Duration::from_secs(3), 4096),
        Some((0, raw)) if String::from_utf8_lossy(&raw).trim() == "secure")
}

// Short-lived observation for one explicit gesture. A false snapshot after a
// prepare/resume cycle is not evidence that the previous gesture is current.
struct SuspendScope {
    context: Context,
    owners: MessageStream,
    signals: MessageStream,
}

impl SuspendScope {
    async fn new(conn: &Connection) -> zbus::Result<Option<Self>> {
        let owners = crate::idle::watch_owner(conn).await?;
        let Some(context) = local_session(conn).await? else { return Ok(None); };
        let rule = MatchRule::builder().msg_type(Type::Signal).sender(context.owner.as_str())?
            .path_namespace(LOGIN_PATH)?.build();
        let signals = MessageStream::for_match_rule(rule, conn, Some(32)).await?;
        let mut scope = Self { context, owners, signals };
        Ok(if scope.current(conn).await? { Some(scope) } else { None })
    }

    async fn current(&mut self, conn: &Connection) -> zbus::Result<bool> {
        let context = &self.context;
        let read = async {
            let (eligible, sleeping, shutdown) = tokio::join!(
                allowed(conn, "Suspend"),
                boolean(conn, &context.owner, LOGIN_PATH, LOGIN_MANAGER, "PreparingForSleep"),
                boolean(conn, &context.owner, LOGIN_PATH, LOGIN_MANAGER, "PreparingForShutdown"),
            );
            Ok(eligible.as_ref() == Some(context) && !sleeping? && !shutdown?)
        };
        tokio::pin!(read);
        loop {
            tokio::select! {
                biased;
                // The owner stream matches only the well-known logind name.
                _ = self.owners.next() => return Ok(false),
                event = self.signals.next() => match event {
                    Some(Ok(message)) if !suspend_scope_changed(&message, &context.session) => (),
                    _ => return Ok(false),
                },
                observed = &mut read => return observed,
            }
        }
    }
}

fn suspend_scope_changed(message: &Message, session: &str) -> bool {
    let header = message.header();
    let path = header.path().map(|value| value.as_str()).unwrap_or("");
    let interface = header.interface().map(|value| value.as_str()).unwrap_or("");
    let member = header.member().map(|value| value.as_str()).unwrap_or("");
    if path == LOGIN_PATH && interface == LOGIN_MANAGER {
        return match member {
            "PrepareForSleep" | "PrepareForShutdown" => true,
            "SessionRemoved" => message.body().deserialize::<(String, OwnedObjectPath)>()
                .map_or(true, |(_, removed)| removed.as_str() == session),
            _ => false,
        };
    }
    if path != session || interface != "org.freedesktop.DBus.Properties" || member != "PropertiesChanged" {
        return false;
    }
    let Ok((interface, changed, invalidated)) =
        message.body().deserialize::<(String, HashMap<String, OwnedValue>, Vec<String>)>() else { return true; };
    // Locking may legitimately change LockedHint. It isn't lock authority and
    // must not retire this gesture. Only eligibility changes do so here.
    interface == "org.freedesktop.login1.Session" && ["Active", "Remote"].iter()
        .any(|key| changed.contains_key(*key) || invalidated.iter().any(|value| value == key))
}

/// Recheck both the lock and the authority for this one explicit suspend request.
fn suspend(mut secure: impl FnMut() -> Reply<()>, mut still_secure: impl FnMut() -> Reply<()>) -> Reply<Value> {
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().map_err(|_| SUSPEND_FAILED)?;
    // zbus signal streams schedule match-rule removal in Drop. Keep the
    // Tokio context entered until scope and connection are dropped, including
    // every early refusal below. The guard must outlive both of them.
    let _entered = runtime.enter();
    let conn = runtime.block_on(timed(Connection::system())).map_err(|_| NO_SUSPEND)?;
    let mut scope = runtime.block_on(timed(SuspendScope::new(&conn))).ok().flatten().ok_or(NO_SUSPEND)?;
    let _guard = suspend_guard().ok_or(SUSPEND_FAILED)?;
    secure()?;
    still_secure()?;
    // The last lock observation can itself wait on IPC. Bound both checks
    // of eligibility after it so an old lock receipt cannot linger through a
    // slow supervisor or logind. These observations are not one atomic call.
    const LIMIT: Duration = Duration::from_secs(2);
    let deadline = boottime() + LIMIT;
    if !managed() { return Err(SUSPEND_CHANGED); }
    let eligible = runtime.block_on(async {
        let remaining = deadline.saturating_sub(boottime());
        !remaining.is_zero() && matches!(tokio::time::timeout(remaining, scope.current(&conn)).await, Ok(Ok(true)))
    });
    if !eligible || boottime() >= deadline { return Err(SUSPEND_CHANGED); }
    // Eligibility ignores LockedHint, so an unlock while logind was slow is
    // only visible here. Never submit the request on the older lock receipt.
    still_secure()?;
    if boottime() >= deadline { return Err(SUSPEND_CHANGED); }
    // Any prepare signal resulting from this one submitted request is not
    // a cancellation or permission to retry it.
    runtime.block_on(request(&conn, &scope.context, "Suspend"))
        .map(|()| Value::Null).map_err(|_| SUSPEND_FAILED)
}

fn lock_and_suspend(background: &str, ring: &str) -> Reply<Value> {
    let locker = locker().filter(|_| managed()).ok_or(refusal("suspend-unavailable", "관리 세션과 지원되는 잠금 도구가 필요합니다."))?;
    let child = std::cell::RefCell::new(None);
    suspend(|| {
        *child.borrow_mut() = Some(start_locker(&locker, background, ring, Duration::from_secs(8))?);
        Ok(())
    }, || {
        if child.borrow_mut().as_mut().is_some_and(alive) { Ok(()) }
        else { Err(refusal("suspend-unconfirmed", "절전 직전에 잠금 도구가 종료되었습니다.")) }
    })
}

/// After the shell locked itself (LockRouter.qml).
fn suspend_locked(shell: &Path) -> Reply<Value> {
    if !managed() { return Err(refusal("suspend-unavailable", "관리 세션에서만 잠금 후 절전할 수 있습니다.")); }
    let confirm = |failed: Refusal| if shell_locked(shell) { Ok(()) } else { Err(failed) };
    suspend(|| confirm(refusal("suspend-unconfirmed", "잠금 상태를 확인하지 못해 절전하지 않았습니다.")),
            || confirm(refusal("suspend-unconfirmed", "절전 직전에 잠금 상태를 확인하지 못했습니다.")))
}

/// Lock with the locker, then hand the seat to the display manager's login screen.
fn switch_user(background: &str, ring: &str) -> Reply<Value> {
    let locker = locker().ok_or(NO_LOCKER)?;
    let child = std::cell::RefCell::new(None);
    session_switch::switch(|| {
        *child.borrow_mut() = Some(start_locker(&locker, background, ring, Duration::from_secs(8))?);
        Ok(())
    }, || child.borrow_mut().as_mut().is_some_and(alive))
}

/// After the shell locked itself (LockRouter.qml): only a compositor-confirmed lock counts.
fn switch_user_locked(shell: &Path) -> Reply<Value> {
    session_switch::switch(|| if shell_locked(shell) { Ok(()) } else { Err(session_switch::LOCK_UNCONFIRMED) }, || shell_locked(shell))
}

/// What can be offered now; every action checks again when chosen.
fn capabilities() -> Value {
    let (managed, capture, powers) = thread::scope(|scope| {
        let managed = scope.spawn(managed);
        let capture = scope.spawn(capture::available);
        let powers = on_bus(Duration::from_secs(9), async {
            let conn = Connection::system().await?;
            let Some(context) = timed(local_session(&conn)).await? else { return Ok([None, None, None]) };
            let (suspend, reboot, off) = tokio::join!(can(&conn, &context, "Suspend"), can(&conn, &context, "Reboot"), can(&conn, &context, "PowerOff"));
            if timed(local_session(&conn)).await?.as_ref() != Some(&context) { return Ok([None, None, None]); }
            Ok([suspend, reboot, off])
        }).unwrap_or_default();
        (managed.join().unwrap_or(false), capture.join().unwrap_or(false), powers)
    });
    let [suspend, reboot, power_off] = &powers;
    let mut result = offer(managed, capture, [suspend, reboot, power_off].map(|v| capability(v.as_deref())), locker().is_some());
    add_session_blocked(&mut result, reboot.as_deref(), power_off.as_deref());
    result
}

fn offer(managed: bool, capture: bool, [suspend, reboot, off]: [bool; 3], locker: bool) -> Value {
    // Suspending needs the managed session's guard.
    let suspend = suspend && managed;
    let session: Vec<&str> = [("lock", locker), ("logout", managed), ("suspend", suspend && locker), ("reboot", reboot), ("poweroff", off)]
        .into_iter().filter_map(|(name, offered)| offered.then_some(name)).collect();
    json!({"shortcuts": [], "homeAction": "", "session": session, "nativeSuspend": suspend, "capture": capture, "modules": [],
           "pairing": false, "notifications": false, "windowState": false, "pending": []})
}

pub(super) fn dispatch(args: &[&str]) -> Option<Reply<Value>> {
    const PAPER: &str = "f9eef1";
    const BERRY: &str = "a64368";
    if env::var("MARSHMALLOW_STANDALONE").as_deref() != Ok("1") || variable("MARSHMALLOW_COMPOSITOR") == "kwin" { return None; }
    Some(match args {
        ["capabilities"] => Ok(capabilities()),
        ["session", "lock"] => lock(PAPER, BERRY),
        ["session", "lock", background, ring] => lock(background, ring),
        ["session", "suspend"] => lock_and_suspend(PAPER, BERRY),
        ["session", "suspend", background, ring] => lock_and_suspend(background, ring),
        ["session", "suspend-locked", shell] => suspend_locked(Path::new(shell)),
        ["session", "switch-user", "--check"] => session_switch::check(locker().is_some()),
        ["session", "switch-user", "--confirm"] => switch_user(PAPER, BERRY),
        ["session", "switch-user-locked", shell, "--confirm"] => switch_user_locked(Path::new(shell)),
        ["session", "logout"] => logout(),
        ["session", "logout", "--confirm"] => session_end::confirmed_logout(),
        ["session", "reboot"] => power("Reboot"),
        ["session", "reboot", "--check"] => session_end::checked_power(Action::Reboot),
        ["session", "poweroff"] => power("PowerOff"),
        ["session", "poweroff", "--check"] => session_end::checked_power(Action::PowerOff),
        ["session-inhibitors", "logout"] => session_end::inhibitors(Action::Logout),
        ["session-inhibitors", "reboot"] => session_end::inhibitors(Action::Reboot),
        ["session-inhibitors", "poweroff"] => session_end::inhibitors(Action::PowerOff),
        ["session-inhibitors", "suspend"] => session_end::inhibitors(Action::Suspend),
        _ => return None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;


    #[test]
    fn suspend_scope_retires_on_prepare_or_eligibility_not_lock_hint() {
        const MINE: &str = "/org/freedesktop/login1/session/_1";
        const OTHER: &str = "/org/freedesktop/login1/session/_2";
        let belongs = |message: &Message| suspend_scope_changed(message, MINE);
        for member in ["PrepareForSleep", "PrepareForShutdown"] {
            for value in [true, false] {
                let prepare = |path| Message::signal(path, LOGIN_MANAGER, member).unwrap().build(&(value,)).unwrap();
                assert!(belongs(&prepare(LOGIN_PATH)));
                assert!(!belongs(&prepare(OTHER)));
            }
        }
        for (path, expected) in [(MINE, true), (OTHER, false)] {
            let removed = Message::signal(LOGIN_PATH, LOGIN_MANAGER, "SessionRemoved").unwrap()
                .build(&("1", OwnedObjectPath::try_from(path).unwrap())).unwrap();
            assert_eq!(belongs(&removed), expected);
        }
        for (path, key, expected) in [
            (MINE, "Active", true), (MINE, "Remote", true), (MINE, "LockedHint", false), (OTHER, "Active", false),
        ] {
            for invalidate in [true, false] {
                let changed = if invalidate { HashMap::new() } else { HashMap::from([(key, OwnedValue::from(false))]) };
                let invalidated = if invalidate { vec![key] } else { vec![] };
                let message = Message::signal(path, "org.freedesktop.DBus.Properties", "PropertiesChanged").unwrap()
                    .build(&("org.freedesktop.login1.Session", changed, invalidated)).unwrap();
                assert_eq!(belongs(&message), expected, "{path} {key} invalidate={invalidate}");
            }
        }
    }

    #[test]
    fn only_possible_actions_are_offered() {
        let all = offer(true, true, [true; 3], true);
        assert_eq!(all["session"], json!(["lock", "logout", "suspend", "reboot", "poweroff"]));
        assert_eq!((&all["nativeSuspend"], &all["capture"], &all["pending"]), (&json!(true), &json!(true), &json!([])));
        // The shell's own lock can suspend without swaylock.
        let native = offer(true, false, [true, false, false], false);
        assert_eq!((&native["session"], &native["nativeSuspend"]), (&json!(["logout"]), &json!(true)));
        let unmanaged = offer(false, false, [true; 3], true);
        assert_eq!((&unmanaged["session"], &unmanaged["nativeSuspend"]), (&json!(["lock", "reboot", "poweroff"]), &json!(false)));
    }

    /// The confirmed logout of an unmanaged session is a separate request:
    /// the offer and its keys stay as they were.
    #[test]
    fn the_offer_keeps_its_keys_and_unmanaged_logout_is_not_offered() {
        let offered = offer(false, false, [true; 3], true);
        let mut keys: Vec<&str> = offered.as_object().unwrap().keys().map(String::as_str).collect();
        keys.sort_unstable();
        let mut expected = ["shortcuts", "homeAction", "session", "nativeSuspend", "capture", "modules", "pairing", "notifications", "windowState", "pending"];
        expected.sort_unstable();
        assert_eq!(keys, expected);
        assert_eq!(offer(false, true, [false; 3], false)["session"], json!([]));
    }

    #[test]
    fn colors_are_six_hex_digits() {
        assert_eq!(color("#f9eef1"), Some("f9eef1"));
        for bad in ["", "#", "fff", "#ff00ff00", "--color", "gggggg"] { assert_eq!(color(bad), None, "{bad}"); }
    }

    /// Stands in for swaylock: `$4` is the readiness descriptor.
    fn script(name: &str, body: &str) -> PathBuf {
        let path = env::temp_dir().join(format!("mm-locker-{name}-{}", std::process::id()));
        crate::test_support::write_script(&path, &format!("#!/bin/sh\n{body}\n"));
        path
    }
    fn start(name: &str, body: &str) -> Reply<Child> {
        let path = script(name, body);
        let result = start_locker(&path, "f9eef1", "#a64368", Duration::from_secs(1));
        fs::remove_file(path).unwrap();
        result
    }

    #[test]
    fn readiness_file_is_close_on_exec_in_parent() {
        let ready = ready_file().unwrap();
        // SAFETY: ready owns this descriptor.
        let flags = unsafe { libc::fcntl(ready.as_raw_fd(), libc::F_GETFD) };
        assert!(flags >= 0 && flags & libc::FD_CLOEXEC != 0);
    }

    #[test]
    fn expired_locker_request_never_launches() {
        let path = script("expired", "rm -- \"$0\"; exec sleep 2");
        let result = start_locker(&path, "f9eef1", "#a64368", Duration::ZERO);
        assert_eq!(result.unwrap_err().code, "lock-unconfirmed");
        assert!(path.exists(), "expired request launched the locker");
        fs::remove_file(path).unwrap();
    }

    #[test]
    fn a_locker_counts_only_once_it_reports_the_lock_and_still_runs() {
        let mut child = start("ready", "eval \"echo >/proc/self/fd/$4\"; exec sleep 5").unwrap();
        assert!(alive(&mut child));
        child.kill().unwrap();
        child.wait().unwrap();
        assert!(!alive(&mut child));
        for (name, body) in [("dead", "exit 0"), ("wrong", "eval \"echo no >/proc/self/fd/$4\"; exec sleep 2"), ("silent", "exec sleep 2")] {
            assert_eq!(start(name, body).unwrap_err().code, "lock-unconfirmed", "{name}");
        }
        assert!(start_locker(Path::new("/missing"), "f9eef1", "a64368", Duration::from_secs(1)).is_err());
    }
}
