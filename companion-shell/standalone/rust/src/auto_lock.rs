// SPDX-License-Identifier: MIT
//! One-shot automatic lock preflight and request: `--auto-lock check|lock`.
//! Replaces bridge.py's auto-lock verbs. One D-Bus connection per bus instead
//! of one busctl process per property; the checks and replies are unchanged.
//! The reply envelope is BridgeProcess.qml's: {"ok":true,"value":...} or
//! {"ok":false,"error":code,"message":text} with a non-zero exit.
use crate::session_lifecycle::{boolean, owner, session_path};
use serde_json::{json, Value};
use socket2::{Domain, SockAddr, Socket, Type as SocketType};
use std::{env, fs::{File, OpenOptions}, io::{self, Read, Write},
          os::unix::{fs::{FileTypeExt, MetadataExt, OpenOptionsExt}, io::AsRawFd, net::UnixStream,
                     process::CommandExt},
          path::{Path, PathBuf}, process::{Command, Stdio}, time::{Duration, Instant}};
use zbus::{Connection, Proxy, zvariant::OwnedObjectPath};

const MANAGER_PATH: &str = "/org/freedesktop/login1";
const MANAGER: &str = "org.freedesktop.login1.Manager";
const SESSION: &str = "org.freedesktop.login1.Session";
const SCREENSAVER: &str = "org.freedesktop.ScreenSaver";
const DBUS: &str = "org.freedesktop.DBus";
const DBUS_PATH: &str = "/org/freedesktop/DBus";
/// An idle observation is time sensitive: lock only after a prompt preflight.
const PREFLIGHT: Duration = Duration::from_secs(5);
const QUERY_LIMIT: Duration = Duration::from_secs(4);
const AUTHORIZE_LIMIT: Duration = Duration::from_secs(1);
const MANAGED_LIMIT: Duration = Duration::from_secs(1);
const KWIN_CONFIRM: Duration = Duration::from_secs(4);
const KWIN_POLL: Duration = Duration::from_millis(150);
const SWAYLOCK_LIMIT: Duration = Duration::from_secs(8);
// bridge.py lock_standalone() defaults; the automatic lock never passed colors.
const SWAYLOCK_COLOR: &str = "f9eef1";
const SWAYLOCK_RING: &str = "a64368";
const SWAYLOCK_BACKENDS: [&str; 6] = ["marshmallow", "wayfire", "labwc", "hyprland", "niri", "kwin"];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Failure { pub code: &'static str, pub message: &'static str }

const fn failure(code: &'static str, message: &'static str) -> Failure { Failure { code, message } }
const MANAGED_REQUIRED: Failure = failure("auto-lock-unavailable", "관리형 로그인 세션에서 자동 잠금을 사용할 수 있습니다.");
const NO_SESSION: Failure = failure("auto-lock-unavailable", "현재 로그인 세션을 확인하지 못했습니다.");
const POWER_STATE: Failure = failure("auto-lock-unavailable", "로그인 세션의 전원 상태를 확인하세요.");
const LOCKED_UNKNOWN: Failure = failure("auto-lock-unavailable", "화면 잠금 상태를 확인하지 못했습니다.");
const NO_LOCKER: Failure = failure("auto-lock-unavailable", "지원하는 화면 잠금 도구가 필요합니다.");
const UNCONFIRMED: Failure = failure("auto-lock-unavailable", "자동 잠금 요청을 확인하지 못했습니다. 잠금 도구와 세션을 확인하세요.");
const CHANGED: Failure = failure("auto-lock-changed", "로그인 세션 또는 잠금 도구가 바뀌었습니다.");
const EXPIRED: Failure = failure("auto-lock-expired", "자동 잠금 확인 시간이 지났습니다. 다음 유휴 상태에서 다시 확인합니다.");
const RETIRED: Failure = failure("auto-lock-retired", "유휴 상태가 바뀌어 자동 잠금 요청을 취소했습니다.");
const LOCK_SESSION: Failure = failure("lock-unconfirmed", "현재 로그인 세션의 잠금 서비스인지 확인하지 못했습니다.");
const LOCK_STATE: Failure = failure("lock-unconfirmed", "잠금 상태를 확인하지 못했습니다.");
const LOCK_TOOL: Failure = failure("lock-unconfirmed", "잠금 요청을 확인하지 못했습니다. 컴포지터 및 잠금 도구를 확인하세요.");

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Mode<'a> { Check, Lock(&'a str) }

/// The logind owner and the caller's own session object on it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct Context { pub owner: String, pub session: String }

#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) enum Locker { Kwin(String), Swaylock(PathBuf) }

#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct Observation { pub context: Context, pub locker: Locker, pub locked: bool }

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Plan { Kwin, Swaylock }

/// Select one known locker kind. Never a desktop-wide logout service, and on
/// KWin never an automatic switch to a second locking service.
fn locker_plan(wayland: &str, choice: &str, backend: &str) -> Option<Plan> {
    if wayland.is_empty() || !matches!(choice, "" | "kwin" | "swaylock") { return None; }
    if choice == "kwin" || (choice.is_empty() && backend == "kwin") {
        return (backend == "kwin").then_some(Plan::Kwin);
    }
    SWAYLOCK_BACKENDS.contains(&backend).then_some(Plan::Swaylock)
}

/// An absent choice selects the default. An invalid provider name must never
/// be interpreted as permission to run the default locker.
pub(crate) fn configured_locker_plan(backend: &str) -> Option<Plan> {
    let display = env::var("WAYLAND_DISPLAY").ok()?;
    let choice = env::var_os("MARSHMALLOW_LOCKER").unwrap_or_default();
    locker_plan(&display, choice.to_str()?, backend)
}

/// Everything the request needs from the session, so the policy is testable.
pub(crate) trait Host {
    fn standalone(&self) -> bool;
    fn managed(&mut self) -> bool;
    fn observe(&mut self) -> Result<Observation, Failure>;
    /// CLOCK_BOOTTIME: an observation from before suspend cannot authorize a post-resume lock.
    fn clock(&mut self) -> Duration;
    fn guard_dir(&self) -> Option<PathBuf>;
    /// Ask the originating shell to consume its live idle observation.
    fn authorize(&mut self, token: &str, limit: Duration) -> bool;
    /// Call `authorize_dispatch` immediately before the request that locks.
    fn lock(&mut self, locker: &Locker, context: &Context, token: &str, deadline: Duration) -> Result<(), Failure>;
}

/// `auto-` and up to 123 lowercase letters, digits or dashes.
fn valid_token(token: &str) -> bool {
    token.strip_prefix("auto-").is_some_and(|rest| (1..=123).contains(&rest.len())
        && rest.bytes().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == b'-'))
}

/// Consume the idle token only at the final dispatch boundary, after any
/// further service discovery or state checks.
fn authorize_dispatch(host: &mut dyn Host, token: &str, deadline: Duration) -> Result<(), Failure> {
    let now = host.clock();
    if now >= deadline { return Err(EXPIRED); }
    let authorized = host.authorize(token, deadline - now);
    if host.clock() >= deadline { return Err(EXPIRED); }
    if authorized { Ok(()) } else { Err(RETIRED) }
}

fn resolve(host: &mut dyn Host) -> Result<Observation, Failure> {
    if !host.standalone() || !host.managed() { return Err(MANAGED_REQUIRED); }
    host.observe()
}

pub(crate) fn request(mode: Mode, host: &mut dyn Host) -> Result<Value, Failure> {
    if matches!(mode, Mode::Lock(token) if !valid_token(token)) { return Err(RETIRED); }
    let deadline = host.clock() + PREFLIGHT;
    let first = resolve(host)?;
    let Mode::Lock(token) = mode else { return Ok(json!({"available": true})); };
    // LockedHint only suppresses another lock; it is not proof of a secure lock.
    if first.locked { return Ok(json!({"requested": false, "alreadyLocked": true})); }
    let dir = host.guard_dir().ok_or(UNCONFIRMED)?;
    let guard = Guard::acquire(&dir).map_err(|_| UNCONFIRMED)?;
    let second = resolve(host)?;
    if second.context != first.context || second.locker != first.locker { return Err(CHANGED); }
    if second.locked { return Ok(json!({"requested": false, "alreadyLocked": true})); }
    host.lock(&first.locker, &first.context, token, deadline)?;
    drop(guard);
    Ok(json!({"requested": true, "alreadyLocked": false}))
}

/// One automatic lock at a time per managed session: an exclusive, private,
/// non-blocking flock beside the supervisor socket. Released on drop.
pub(crate) struct Guard(File);

impl Guard {
    pub(crate) fn acquire(dir: &Path) -> io::Result<Self> {
        let file = OpenOptions::new().read(true).write(true).create(true).mode(0o600)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK | libc::O_CLOEXEC)
            .open(dir.join("auto-lock.lock"))?;
        let info = file.metadata()?;
        // SAFETY: getuid has no preconditions.
        let uid = unsafe { libc::getuid() };
        if !info.file_type().is_file() || info.uid() != uid || info.nlink() != 1 || info.mode() & 0o077 != 0 {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "invalid auto-lock guard"));
        }
        // SAFETY: the descriptor is owned by `file` for the whole call.
        if unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(Self(file))
    }
}

impl Drop for Guard {
    fn drop(&mut self) {
        // flock belongs to the open file description. A concurrent fork can
        // temporarily retain it even with CLOEXEC; release our lock before
        // closing our descriptor. Only a successfully acquired Guard gets here.
        loop {
            // SAFETY: self owns a live descriptor until Drop returns.
            if unsafe { libc::flock(self.0.as_raw_fd(), libc::LOCK_UN) } == 0
                || io::Error::last_os_error().kind() != io::ErrorKind::Interrupted {
                break;
            }
        }
    }
}

/// Only the supervisor socket inherited from the generated session counts:
/// a private `mm-session-*` directory directly in the runtime directory.
pub(crate) fn managed_endpoint(runtime: &Path, endpoint: &Path) -> Option<PathBuf> {
    if runtime.as_os_str().is_empty() || !endpoint.is_absolute()
        || endpoint.file_name().map_or(true, |name| name != "control") { return None; }
    let parent = endpoint.parent()?;
    if !parent.file_name().and_then(|name| name.to_str()).is_some_and(|name| name.starts_with("mm-session-"))
        || parent.parent() != Some(runtime) { return None; }
    let linked = |path: &Path| path.symlink_metadata().map_or(true, |info| info.file_type().is_symlink());
    if linked(parent) || linked(endpoint) { return None; }
    // SAFETY: getuid has no preconditions.
    let uid = unsafe { libc::getuid() };
    let (dir, socket) = (parent.metadata().ok()?, endpoint.metadata().ok()?);
    if dir.uid() != uid || dir.mode() & 0o077 != 0 || socket.uid() != uid || !socket.file_type().is_socket() {
        return None;
    }
    Some(endpoint.to_path_buf())
}

fn peer_uid(stream: &UnixStream) -> io::Result<libc::uid_t> {
    let mut cred = libc::ucred { pid: 0, uid: 0, gid: 0 };
    let mut size = std::mem::size_of::<libc::ucred>() as libc::socklen_t;
    // SAFETY: `cred` and `size` describe a writable ucred for this call only.
    let result = unsafe { libc::getsockopt(stream.as_raw_fd(), libc::SOL_SOCKET, libc::SO_PEERCRED,
        (&mut cred as *mut libc::ucred).cast(), &mut size) };
    if result != 0 { return Err(io::Error::last_os_error()); }
    Ok(cred.uid)
}

/// `probe` → `ready` from the session supervisor, within one second in total.
pub(crate) fn managed_ready(runtime: &Path, endpoint: &Path) -> bool {
    managed_request(runtime, endpoint, "probe", b"ready\n")
}

/// The session's state, for diagnostics.
pub(crate) fn managed_status(runtime: &Path, endpoint: &Path) -> &'static str {
    if endpoint.as_os_str().is_empty() { return "unmanaged"; }
    match managed_reply(runtime, endpoint, "status").as_deref() {
        Some(b"ready\n") => "ready",
        Some(b"stopping\n") => "stopping",
        Some(b"stalled\n") => "stalled",
        _ => "unavailable",
    }
}

/// Whether the supervisor gave exactly the `expected` reply.
pub(crate) fn managed_request(runtime: &Path, endpoint: &Path, command: &str, expected: &[u8]) -> bool {
    managed_reply(runtime, endpoint, command).is_some_and(|reply| reply == expected)
}

fn managed_reply(runtime: &Path, endpoint: &Path, command: &str) -> Option<Vec<u8>> {
    let path = managed_endpoint(runtime, endpoint)?;
    let exchange = || -> io::Result<Vec<u8>> {
        let expires = Instant::now() + MANAGED_LIMIT;
        let socket = Socket::new(Domain::UNIX, SocketType::STREAM, None)?;
        // A full listen queue must fail rather than block the request.
        socket.set_nonblocking(true)?;
        socket.connect(&SockAddr::unix(&path)?)?;
        socket.set_nonblocking(false)?;
        let mut stream: UnixStream = socket.into();
        // The endpoint is private; also verify the connected peer.
        // SAFETY: getuid has no preconditions.
        if peer_uid(&stream)? != unsafe { libc::getuid() } {
            return Err(io::Error::new(io::ErrorKind::PermissionDenied, "foreign supervisor"));
        }
        stream.set_write_timeout(Some(MANAGED_LIMIT))?;
        stream.write_all(format!("{command}\n").as_bytes())?;
        let mut reply = Vec::new();
        while reply.len() < 32 && !reply.contains(&b'\n') {
            let remaining = expires.saturating_duration_since(Instant::now());
            if remaining.is_zero() { return Err(io::ErrorKind::TimedOut.into()); }
            stream.set_read_timeout(Some(remaining))?;
            let mut chunk = [0u8; 32];
            let read = stream.read(&mut chunk[..32 - reply.len()])?;
            if read == 0 { break; }
            reply.extend_from_slice(&chunk[..read]);
        }
        Ok(reply)
    };
    exchange().ok()
}

pub(crate) fn boottime() -> Duration {
    let mut now = libc::timespec { tv_sec: 0, tv_nsec: 0 };
    // SAFETY: `now` is a valid timespec for the duration of the call.
    if unsafe { libc::clock_gettime(libc::CLOCK_BOOTTIME, &mut now) } != 0 {
        // Without a suspend-aware clock, no preflight may count as prompt.
        return Duration::MAX / 2;
    }
    Duration::new(now.tv_sec as u64, now.tv_nsec as u32)
}

fn executable(name: &str) -> Option<PathBuf> {
    env::split_paths(&env::var_os("PATH")?).map(|dir| dir.join(name)).find(|path| {
        path.metadata().is_ok_and(|info| info.is_file() && info.mode() & 0o111 != 0)
    })
}

pub(crate) async fn timed<T>(future: impl std::future::Future<Output = zbus::Result<T>>) -> zbus::Result<T> {
    tokio::time::timeout(QUERY_LIMIT, future).await
        .unwrap_or_else(|_| Err(zbus::Error::Failure("D-Bus request timed out".into())))
}

struct Live {
    runtime: tokio::runtime::Runtime,
    system: Option<Connection>,
    user: Option<Connection>,
    /// The running shell's entry file, for its IPC.
    shell: PathBuf,
}

impl Live {
    fn system(&mut self) -> zbus::Result<Connection> {
        if self.system.is_none() { self.system = Some(self.runtime.block_on(timed(Connection::system()))?); }
        Ok(self.system.clone().expect("system bus connected"))
    }
    fn user(&mut self) -> zbus::Result<Connection> {
        if self.user.is_none() { self.user = Some(self.runtime.block_on(timed(Connection::session()))?); }
        Ok(self.user.clone().expect("session bus connected"))
    }
}

/// The active, local session this process belongs to, on one logind owner.
pub(crate) async fn local_session(system: &Connection) -> zbus::Result<Option<Context>> {
    let name = owner(system).await?;
    let path = session_path(system, &name).await?;
    let (active, remote) = tokio::join!(
        boolean(system, &name, path.as_str(), SESSION, "Active"),
        boolean(system, &name, path.as_str(), SESSION, "Remote"));
    Ok((active? && !remote?).then(|| Context { owner: name, session: path.as_str().to_owned() }))
}

/// Resolve the running screensaver service to the same logind session as this shell.
async fn screensaver_binding(user: &Connection, system: &Connection, context: &Context) -> zbus::Result<Option<String>> {
    let bus = Proxy::new(user, DBUS, DBUS_PATH, DBUS).await?;
    let name: String = bus.call("GetNameOwner", &(SCREENSAVER,)).await?;
    let unique = name.strip_prefix(':').and_then(|rest| rest.split_once('.'))
        .is_some_and(|(a, b)| !a.is_empty() && !b.is_empty()
            && a.bytes().all(|c| c.is_ascii_digit()) && b.bytes().all(|c| c.is_ascii_digit()));
    if !unique { return Ok(None); }
    let pid: u32 = bus.call("GetConnectionUnixProcessID", &(name.as_str(),)).await?;
    if pid == 0 { return Ok(None); }
    let manager = Proxy::new(system, context.owner.as_str(), MANAGER_PATH, MANAGER).await?;
    let path: OwnedObjectPath = manager.call("GetSessionByPID", &(pid,)).await?;
    Ok((path.as_str() == context.session).then_some(name))
}

async fn screensaver_active(user: &Connection, name: &str) -> zbus::Result<bool> {
    Proxy::new(user, name, "/ScreenSaver", SCREENSAVER).await?.call("GetActive", &()).await
}

impl Live {
    fn kwin_locker(&mut self, context: &Context) -> Option<Locker> {
        let (user, system) = (self.user().ok()?, self.system().ok()?);
        self.runtime.block_on(async {
            let name = timed(screensaver_binding(&user, &system, context)).await.ok()??;
            timed(screensaver_active(&user, &name)).await.ok()?;
            Some(Locker::Kwin(name))
        })
    }
    fn kwin_lock(&mut self, name: &str, context: &Context, token: &str, deadline: Duration) -> Result<(), Failure> {
        let user = self.user().map_err(|_| LOCK_TOOL)?;
        let system = self.system().map_err(|_| LOCK_TOOL)?;
        let active = self.runtime.block_on(async {
            let bound = timed(screensaver_binding(&user, &system, context)).await.ok().flatten();
            if bound.as_deref() != Some(name) { return Err(LOCK_SESSION); }
            timed(screensaver_active(&user, name)).await.map_err(|_| LOCK_TOOL)
        })?;
        if active { return Ok(()); }
        authorize_dispatch(self, token, deadline)?;
        self.runtime.block_on(async {
            let bound = |user: Connection, system: Connection| async move {
                timed(screensaver_binding(&user, &system, context)).await.ok().flatten()
            };
            let proxy = Proxy::new(&user, name, "/ScreenSaver", SCREENSAVER).await.map_err(|_| LOCK_TOOL)?;
            timed(proxy.call::<_, _, ()>("Lock", &())).await.map_err(|_| LOCK_TOOL)?;
            let deadline = tokio::time::Instant::now() + KWIN_CONFIRM;
            while tokio::time::Instant::now() < deadline {
                if bound(user.clone(), system.clone()).await.as_deref() == Some(name)
                    && timed(screensaver_active(&user, name)).await.map_err(|_| LOCK_TOOL)? {
                    return Ok(());
                }
                tokio::time::sleep(KWIN_POLL).await;
            }
            Err(LOCK_STATE)
        })
    }
}

/// swaylock --daemonize returns only after the compositor locks. Its output
/// is never piped: the detached locker could inherit those descriptors.
pub(crate) fn swaylock(path: &Path, background: &str, ring: &str) -> Result<(), Failure> {
    let mut command = Command::new(path);
    command.args(["--daemonize", "--color", background, "--ring-color", ring])
        .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    // SAFETY: setsid is async-signal-safe and touches no parent state.
    unsafe {
        command.pre_exec(|| if libc::setsid() == -1 { Err(io::Error::last_os_error()) } else { Ok(()) });
    }
    let mut child = command.spawn().map_err(|_| LOCK_TOOL)?;
    let deadline = Instant::now() + SWAYLOCK_LIMIT;
    loop {
        match child.try_wait() {
            Ok(Some(status)) if status.success() => return Ok(()),
            Ok(Some(_)) | Err(_) => return Err(LOCK_TOOL),
            Ok(None) if Instant::now() >= deadline => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(LOCK_TOOL);
            }
            Ok(None) => std::thread::sleep(Duration::from_millis(20)),
        }
    }
}

/// Recheck the originating shell's live idle observation, exactly once.
fn authorized(qs: &Path, shell: &Path, token: &str, limit: Duration) -> bool {
    let expires = Instant::now() + limit;
    let Ok(mut child) = Command::new(qs).args(["ipc", "--path"]).arg(shell)
        .args(["call", "marshmallow", "autoLockAuthorized", token])
        .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn() else { return false; };
    // The helper must exit successfully within the deadline. A reply larger
    // than the pipe can make the child block; the same deadline bounds that.
    let finished = loop {
        match child.try_wait() {
            Ok(Some(status)) => break status.success(),
            Ok(None) if Instant::now() < expires => std::thread::sleep(Duration::from_millis(5)),
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                break false;
            }
        }
    };
    if !finished || Instant::now() >= expires { return false; }
    let Some(mut output) = child.stdout.take() else { return false; };
    // The exited helper may have left a descendant holding stdout. Do not
    // wait for that writer, and do not accept a prefix of a longer reply.
    let fd = output.as_raw_fd();
    // SAFETY: fd is owned by output; F_GETFL takes no extra argument.
    let flags = unsafe { libc::fcntl(fd, libc::F_GETFL) };
    // SAFETY: F_SETFL takes the integer status flags for this live descriptor.
    if flags < 0 || unsafe { libc::fcntl(fd, libc::F_SETFL, flags | libc::O_NONBLOCK) } < 0 {
        return false;
    }
    let mut reply = [0u8; 65];
    let mut used = 0;
    loop {
        if Instant::now() >= expires || used == reply.len() { return false; }
        match output.read(&mut reply[used..]) {
            Ok(0) => return Instant::now() < expires
                && std::str::from_utf8(&reply[..used]).is_ok_and(|text| text.trim() == "authorized"),
            Ok(n) => used += n,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(_) => return false,
        }
    }
}

impl Host for Live {
    fn standalone(&self) -> bool { env::var("MARSHMALLOW_STANDALONE").ok().as_deref() == Some("1") }
    fn managed(&mut self) -> bool {
        let runtime = env::var_os("XDG_RUNTIME_DIR").unwrap_or_default();
        let endpoint = env::var_os("MARSHMALLOW_SESSION_CONTROL").unwrap_or_default();
        managed_ready(Path::new(&runtime), Path::new(&endpoint))
    }
    fn observe(&mut self) -> Result<Observation, Failure> {
        let system = self.system().map_err(|_| NO_SESSION)?;
        let context = self.runtime.block_on(timed(local_session(&system)))
            .ok().flatten().ok_or(NO_SESSION)?;
        let (sleeping, shutdown, locked) = self.runtime.block_on(async {
            tokio::join!(
                timed(boolean(&system, &context.owner, MANAGER_PATH, MANAGER, "PreparingForSleep")),
                timed(boolean(&system, &context.owner, MANAGER_PATH, MANAGER, "PreparingForShutdown")),
                timed(boolean(&system, &context.owner, &context.session, SESSION, "LockedHint")))
        });
        if sleeping.map_err(|_| UNCONFIRMED)? || shutdown.map_err(|_| UNCONFIRMED)? { return Err(POWER_STATE); }
        let locked = locked.map_err(|_| LOCKED_UNKNOWN)?;
        let backend = env::var("MARSHMALLOW_COMPOSITOR").unwrap_or_default();
        let locker = match configured_locker_plan(&backend) {
            Some(Plan::Kwin) => self.kwin_locker(&context),
            Some(Plan::Swaylock) => executable("swaylock").map(Locker::Swaylock),
            None => None,
        }.ok_or(NO_LOCKER)?;
        Ok(Observation { context, locker, locked })
    }
    fn clock(&mut self) -> Duration { boottime() }
    fn guard_dir(&self) -> Option<PathBuf> {
        Some(PathBuf::from(env::var_os("MARSHMALLOW_SESSION_CONTROL")?).parent()?.to_path_buf())
    }
    fn authorize(&mut self, token: &str, limit: Duration) -> bool {
        authorized(Path::new("qs"), &self.shell, token, limit.min(AUTHORIZE_LIMIT))
    }
    fn lock(&mut self, locker: &Locker, context: &Context, token: &str, deadline: Duration) -> Result<(), Failure> {
        match locker {
            Locker::Kwin(name) => self.kwin_lock(name, context, token, deadline),
            Locker::Swaylock(path) => {
                authorize_dispatch(self, token, deadline)?;
                swaylock(path, SWAYLOCK_COLOR, SWAYLOCK_RING)
            }
        }
    }
}

pub(crate) fn reply(result: Result<Value, Failure>) -> (Value, u8) {
    match result {
        Ok(value) => (json!({"ok": true, "value": value}), 0),
        Err(error) => (json!({"ok": false, "error": error.code, "message": error.message}), 1),
    }
}

/// `check`, or `lock TOKEN SHELL` with the idle token and the shell's entry file.
pub fn run(args: &[String], emit: fn(&Value) -> io::Result<()>) -> io::Result<u8> {
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    let (mode, shell) = match args[..] {
        ["check"] => (Mode::Check, ""),
        ["lock", token, shell] => (Mode::Lock(token), shell),
        _ => return Ok(2),
    };
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build()?;
    let mut host = Live { runtime, system: None, user: None, shell: shell.into() };
    let (record, code) = reply(request(mode, &mut host));
    emit(&record)?;
    Ok(code)
}

#[cfg(test)]
#[path = "auto_lock_tests.rs"]
mod tests;
