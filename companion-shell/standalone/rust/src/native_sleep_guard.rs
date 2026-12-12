// SPDX-License-Identifier: MIT
//! Explicit, experimental logind delay inhibitor. Never requests system sleep.
use crate::auto_lock::{configured_locker_plan, Plan};
use crate::session_lifecycle::{boolean, owner, session_path};
use futures_util::StreamExt;
use serde_json::{json, Value};
use std::{
    env, fs::{self, File, OpenOptions}, future::Future, io::{self, Read},
    os::{fd::AsRawFd, raw::c_int},
    os::unix::{fs::{FileExt, FileTypeExt, MetadataExt, OpenOptionsExt, PermissionsExt},
               net::UnixListener, process::CommandExt},
    path::{Path, PathBuf}, process::{Child, Command, Stdio},
    time::Duration,
};
use tokio::{io::{AsyncReadExt, AsyncWriteExt}, time::{self, Instant}};
use zbus::{Connection, MatchRule, MessageStream, Proxy, message::Type,
           zvariant::{OwnedFd, OwnedObjectPath, OwnedValue}};

const LOGIN: &str = "org.freedesktop.login1";
const PATH: &str = "/org/freedesktop/login1";
const MANAGER: &str = "org.freedesktop.login1.Manager";
const SESSION: &str = "org.freedesktop.login1.Session";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
const QUERY_LIMIT: Duration = Duration::from_secs(3);

fn invalid() -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, "sleep guard scope unavailable")
}

fn record(state: &str) -> Value {
    json!({"version":1,"kind":"sleep-guard","state":state})
}

fn lock_budget(max_micros: u64) -> Duration {
    // Leave a margin for FD release and never wait longer than three seconds.
    Duration::from_micros(max_micros.saturating_sub(250_000)).min(Duration::from_secs(3))
}

async fn scope(conn: &Connection, name: &str, session: &OwnedObjectPath) -> zbus::Result<bool> {
    if matches!(session.as_str(), "/org/freedesktop/login1/session/self" | "/org/freedesktop/login1/session/auto") {
        return Err(zbus::Error::Failure("unresolved session path".into()));
    }
    let (active, remote, shutdown, sleeping) = tokio::join!(
        boolean(conn, name, session.as_str(), SESSION, "Active"),
        boolean(conn, name, session.as_str(), SESSION, "Remote"),
        boolean(conn, name, PATH, MANAGER, "PreparingForShutdown"),
        boolean(conn, name, PATH, MANAGER, "PreparingForSleep")
    );
    if !active? || remote? || shutdown? || owner(conn).await? != name
        || session_path(conn, name).await? != *session {
        return Err(zbus::Error::Failure("sleep guard session changed".into()));
    }
    sleeping
}

async fn arm(conn: &Connection, name: &str, session: &OwnedObjectPath) -> io::Result<(OwnedFd, Duration)> {
    time::timeout(QUERY_LIMIT, async {
        if scope(conn, name, session).await? {
            return Err(zbus::Error::Failure("sleep already preparing".into()));
        }
        let properties = Proxy::new(conn, name, PATH, PROPERTIES).await?;
        let value: OwnedValue = properties.call("Get", &(MANAGER, "InhibitDelayMaxUSec")).await?;
        let micros = u64::try_from(value).map_err(|_| zbus::Error::Failure("invalid inhibitor limit".into()))?;
        let budget = lock_budget(micros);
        if budget.is_zero() {
            return Err(zbus::Error::Failure("no usable inhibitor budget".into()));
        }
        let manager = Proxy::new(conn, name, PATH, MANAGER).await?;
        let fd: OwnedFd = manager.call("Inhibit", &("sleep", "Marshmallow", "Prepare screen lock before sleep", "delay")).await?;
        if scope(conn, name, session).await? {
            return Err(zbus::Error::Failure("sleep raced inhibitor acquisition".into()));
        }
        Ok::<_, zbus::Error>((fd, budget))
    }).await.map_err(io::Error::other)?.map_err(io::Error::other)
}

trait Locker {
    fn prepare(&mut self) -> io::Result<()>;
    fn confirmed(&mut self) -> io::Result<bool>;
    fn reap(&mut self) -> io::Result<()> { Ok(()) }
}

async fn wait_lock(locker: &mut impl Locker, deadline: Instant) -> bool {
    if Instant::now() >= deadline || locker.prepare().is_err() {
        return false;
    }
    loop {
        if Instant::now() >= deadline {
            return false;
        }
        match locker.confirmed() {
            Ok(true) => return true,
            Err(_) => return false,
            Ok(false) => time::sleep_until((Instant::now() + Duration::from_millis(50)).min(deadline)).await,
        }
    }
}

async fn watch<F, Fut>(conn: &Connection, locker: &mut impl Locker, valid_runtime: F,
                       mut emit: impl FnMut(&Value) -> io::Result<()>) -> io::Result<()>
where F: Fn() -> Fut, Fut: Future<Output = bool> {
    let setup = async {
        let rule = MatchRule::builder().msg_type(Type::Signal)
            .sender("org.freedesktop.DBus")?.interface("org.freedesktop.DBus")?
            .member("NameOwnerChanged")?.arg(0, LOGIN)?.build();
        let owners = MessageStream::for_match_rule(rule, conn, Some(16)).await?;
        let name = owner(conn).await?;
        let rule = MatchRule::builder().msg_type(Type::Signal).sender(name.as_str())?.build();
        let signals = MessageStream::for_match_rule(rule, conn, Some(64)).await?;
        let session = session_path(conn, &name).await?;
        Ok::<_, zbus::Error>((owners, name, signals, session))
    };
    let (mut owners, name, mut signals, session) = time::timeout(QUERY_LIMIT, setup)
        .await.map_err(io::Error::other)?.map_err(io::Error::other)?;
    if !valid_runtime().await { return Err(invalid()); }
    let mut lease = Some(arm(conn, &name, &session).await?);
    emit(&record("armed"))?;
    let mut recheck = time::interval_at(Instant::now() + Duration::from_secs(5), Duration::from_secs(5));
    let mut expect_prepare = false;
    loop {
        tokio::select! {
            biased;
            event = owners.next() => {
                // Any ownership notification for logind invalidates the guard.
                // Do not silently follow a replacement service.
                event.ok_or_else(invalid)?.map_err(io::Error::other)?;
                return Err(invalid());
            }
            event = signals.next() => {
                let message = event.ok_or_else(invalid)?.map_err(io::Error::other)?;
                let header = message.header();
                if header.sender().map(|s| s.as_str()) != Some(name.as_str()) { continue; }
                let path = header.path().map(|p| p.as_str()).unwrap_or("");
                let interface = header.interface().map(|i| i.as_str()).unwrap_or("");
                let member = header.member().map(|m| m.as_str()).unwrap_or("");
                if path == PATH && interface == MANAGER {
                    match member {
                        "PrepareForSleep" => {
                            let (sleeping,) = message.body().deserialize::<(bool,)>().map_err(io::Error::other)?;
                            if sleeping {
                                let Some((fd, budget)) = lease.take() else { continue; };
                                expect_prepare = false;
                                // The delay FD is retained only while the bounded
                                // preparation runs. Never send Suspend ourselves.
                                let deadline = Instant::now() + budget;
                                let preparation = async {
                                    if !valid_runtime().await || !matches!(scope(conn, &name, &session).await, Ok(true)) {
                                        return false;
                                    }
                                    wait_lock(locker, deadline).await
                                        && matches!(scope(conn, &name, &session).await, Ok(true))
                                        && Instant::now() < deadline
                                        && locker.confirmed().unwrap_or(false)
                                };
                                let confirmed = tokio::select! {
                                    biased;
                                    _ = owners.next() => return Err(invalid()),
                                    result = time::timeout_at(deadline, preparation) => result.unwrap_or(false),
                                };
                                drop(fd);
                                emit(&record(if confirmed { "lock-confirmed" } else { "lock-unconfirmed" }))?;
                            } else if lease.is_none() {
                                if !valid_runtime().await { return Err(invalid()); }
                                lease = Some(arm(conn, &name, &session).await?);
                                emit(&record("armed"))?;
                            }
                        }
                        "PrepareForShutdown" => {
                            let (shutdown,) = message.body().deserialize::<(bool,)>().map_err(io::Error::other)?;
                            if shutdown { return Err(invalid()); }
                        }
                        "SessionRemoved" => {
                            let (_, removed) = message.body().deserialize::<(String, OwnedObjectPath)>().map_err(io::Error::other)?;
                            if removed == session { return Err(invalid()); }
                        }
                        _ => ()
                    }
                } else if path == session.as_str() && interface == PROPERTIES && member == "PropertiesChanged" {
                    let (iface, changed, invalidated) = message.body()
                        .deserialize::<(String, std::collections::HashMap<String, OwnedValue>, Vec<String>)>()
                        .map_err(io::Error::other)?;
                    if iface == SESSION && ["Active", "Remote"].iter().any(|key|
                        changed.contains_key(*key) || invalidated.iter().any(|item| item == *key)) {
                        // Revalidate only changes that can revoke eligibility.
                        time::timeout(Duration::from_secs(1), scope(conn, &name, &session))
                            .await.map_err(io::Error::other)?.map_err(io::Error::other)?;
                    }
                }
            }
            // The biased select drains signals queued during the recheck first.
            // Without a matching prepare, release the stale lease without locking.
            _ = std::future::ready(()), if expect_prepare => return Err(invalid()),
            _ = recheck.tick() => {
                if !valid_runtime().await { return Err(invalid()); }
                locker.reap()?;
                let sleeping = time::timeout(Duration::from_secs(1), scope(conn, &name, &session))
                    .await.map_err(io::Error::other)?.map_err(io::Error::other)?;
                expect_prepare = sleeping && lease.is_some();
            }
        }
    }
}

fn private_directory(path: &Path, uid: u32) -> bool {
    fs::symlink_metadata(path).is_ok_and(|m| m.is_dir() && m.uid() == uid && m.mode() & 0o077 == 0)
}

fn control_valid(runtime: &Path, control: &Path, uid: u32) -> bool {
    let Some(parent) = control.parent() else { return false; };
    runtime.is_absolute() && control.is_absolute()
        && parent.parent() == Some(runtime)
        && parent.file_name().and_then(|p| p.to_str()).is_some_and(|p| p.starts_with("mm-session-"))
        && control.file_name().is_some_and(|p| p == "control")
        && private_directory(runtime, uid) && private_directory(parent, uid)
        && fs::symlink_metadata(control).is_ok_and(|m| m.file_type().is_socket() && m.uid() == uid && m.mode() & 0o077 == 0)
}

async fn probe(runtime: &Path, control: &Path, uid: u32) -> bool {
    if !control_valid(runtime, control, uid) { return false; }
    matches!(time::timeout(Duration::from_millis(250), async {
        let mut socket = tokio::net::UnixStream::connect(control).await?;
        if socket.peer_cred()?.uid() != uid { return Ok::<_, io::Error>(false); }
        socket.write_all(b"probe\n").await?;
        let mut reply = [0; 6];
        socket.read_exact(&mut reply).await?;
        let mut extra = [0; 1];
        Ok(&reply == b"ready\n" && socket.read(&mut extra).await? == 0)
    }).await, Ok(Ok(true)))
}

extern "C" {
    fn flock(fd: c_int, operation: c_int) -> c_int;
}
const LOCK_EX: c_int = 2;
const LOCK_NB: c_int = 4;

// Hold the Python guard's singleton lock (sleep_guard.py) for the whole run so
// the swayidle guard and this guard never lock the same session together.
fn exclusive(path: &Path, uid: u32) -> io::Result<File> {
    let file = OpenOptions::new().read(true).write(true).create(true).mode(0o600).open(path)?;
    let meta = file.metadata()?;
    if !fs::symlink_metadata(path).is_ok_and(|m| m.is_file() && m.dev() == meta.dev() && m.ino() == meta.ino())
        || meta.uid() != uid || meta.nlink() != 1 || meta.mode() & 0o077 != 0 {
        return Err(invalid());
    }
    // SAFETY: flock only operates on this open descriptor; no memory is shared.
    if unsafe { flock(file.as_raw_fd(), LOCK_EX | LOCK_NB) } != 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(file)
}

// A private socket reserves one native guard for this supervisor directory.
// A stale reservation is refused rather than removed on startup.
struct Reservation { path: PathBuf, _socket: UnixListener, dev: u64, ino: u64 }
impl Reservation {
    fn new(path: PathBuf) -> io::Result<Self> {
        let socket = UnixListener::bind(&path)?;
        let meta = fs::symlink_metadata(&path)?;
        Ok(Self { path, _socket: socket, dev: meta.dev(), ino: meta.ino() })
    }
}
impl Drop for Reservation {
    fn drop(&mut self) {
        if fs::symlink_metadata(&self.path).is_ok_and(|m| m.dev() == self.dev && m.ino() == self.ino) {
            let _ = fs::remove_file(&self.path);
        }
    }
}

struct Swaylock {
    executable: PathBuf,
    directory: PathBuf,
    child: Option<(Child, File)>,
    sequence: u64,
}
impl Swaylock {
    fn new(executable: PathBuf, directory: PathBuf) -> Self {
        Self { executable, directory, child: None, sequence: 0 }
    }
    fn readiness_file(&mut self) -> io::Result<File> {
        self.sequence = self.sequence.checked_add(1).ok_or_else(invalid)?;
        let path = self.directory.join(format!("native-sleep-ready-{}-{}", std::process::id(), self.sequence));
        let file = OpenOptions::new().read(true).write(true).create_new(true).mode(0o600).open(&path)?;
        fs::remove_file(path)?;
        Ok(file)
    }
}
impl Locker for Swaylock {
    fn prepare(&mut self) -> io::Result<()> {
        self.reap()?;
        if self.child.is_some() { return Ok(()); }
        // Anonymous regular file instead of a pipe: a late ready write cannot
        // SIGPIPE an already active locker when this watcher exits.
        let ready = self.readiness_file()?;
        let child = Command::new(&self.executable)
            .args(["--config", "/dev/null", "--ready-fd", "1", "--color", "f9eef1", "--ring-color", "a64368"])
            .stdin(Stdio::null()).stdout(Stdio::from(ready.try_clone()?)).stderr(Stdio::null())
            .process_group(0).spawn()?;
        self.child = Some((child, ready));
        Ok(())
    }
    fn confirmed(&mut self) -> io::Result<bool> {
        let (child, ready) = self.child.as_mut().ok_or_else(invalid)?;
        if child.try_wait()?.is_some() { return Err(invalid()); }
        let mut bytes = [0; 2];
        match ready.read_at(&mut bytes, 0)? {
            0 => Ok(false),
            1 if bytes[0] == b'\n' => Ok(child.try_wait()?.is_none()),
            _ => Err(invalid()),
        }
    }
    fn reap(&mut self) -> io::Result<()> {
        if let Some((child, _)) = &mut self.child {
            if child.try_wait()?.is_some() { self.child = None; }
        }
        Ok(())
    }
}
// Child::drop deliberately does not kill a possibly locked screen.

fn executable() -> Option<PathBuf> {
    env::split_paths(&env::var_os("PATH")?).filter(|path| path.is_absolute())
        .map(|path| path.join("swaylock"))
        .find(|path| fs::metadata(path).is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0))
}

pub fn run(emit: fn(&Value) -> io::Result<()>) -> io::Result<u8> {
    let backend = env::var("MARSHMALLOW_COMPOSITOR").unwrap_or_default();
    let enabled = env::var("MARSHMALLOW_STANDALONE").ok().as_deref() == Some("1")
        && backend != "kwin" && configured_locker_plan(&backend) == Some(Plan::Swaylock)
        && env::var("MARSHMALLOW_SLEEP_GUARD").ok().as_deref() != Some("1");
    let uid = fs::metadata("/proc/self")?.uid();
    let runtime = PathBuf::from(env::var_os("XDG_RUNTIME_DIR").unwrap_or_default());
    let control = PathBuf::from(env::var_os("MARSHMALLOW_SESSION_CONTROL").unwrap_or_default());
    let Some(locker_path) = executable().filter(|_| enabled && uid != 0 && control_valid(&runtime, &control, uid)) else {
        emit(&record("unavailable"))?;
        return Ok(2);
    };
    let directory = control.parent().ok_or_else(invalid)?.to_path_buf();
    let Ok(_reservation) = Reservation::new(directory.join("native-sleep-guard.sock")) else {
        emit(&record("unavailable"))?;
        return Ok(2);
    };
    let Ok(_python_guard) = exclusive(&directory.join("sleep-guard.lock"), uid) else {
        emit(&record("unavailable"))?;
        return Ok(2);
    };
    let mut locker = Swaylock::new(locker_path, directory);
    let (send, cancel) = tokio::sync::oneshot::channel();
    std::thread::spawn(move || {
        let _ = io::stdin().read(&mut [0u8; 1]);
        let _ = send.send(());
    });
    let rt = tokio::runtime::Builder::new_current_thread().enable_all().build()?;
    rt.block_on(async {
        let work = async {
            let conn = time::timeout(QUERY_LIMIT, Connection::system()).await.map_err(io::Error::other)?.map_err(io::Error::other)?;
            watch(&conn, &mut locker, || probe(&runtime, &control, uid), emit).await
        };
        tokio::select! {
            biased;
            _ = cancel => { emit(&record("cancelled"))?; Ok(0) }
            _ = work => { emit(&record("unavailable"))?; Ok(1) }
        }
    })
}

#[cfg(test)]
#[path = "native_sleep_guard_tests.rs"]
mod tests;
