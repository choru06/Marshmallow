// SPDX-License-Identifier: MIT
//! Private D-Bus and harmless locker tests; no real system power operations.
use super::*;
use std::{
    io::{BufRead, BufReader},
    os::unix::net::UnixStream,
    sync::{Arc, Mutex, atomic::{AtomicBool, AtomicUsize, Ordering}},
};

const TARGET: &str = "/org/freedesktop/login1/session/_1";
struct PrivateBus { child: Child, address: String }
impl Drop for PrivateBus {
    fn drop(&mut self) { let _ = self.child.kill(); let _ = self.child.wait(); }
}
impl PrivateBus {
    fn start() -> Self {
        let child = Command::new("dbus-daemon")
            .args(["--session", "--nofork", "--nopidfile", "--address=unix:tmpdir=/tmp", "--print-address=1"])
            .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().unwrap();
        let mut bus = Self { child, address: String::new() };
        BufReader::new(bus.child.stdout.take().unwrap()).read_line(&mut bus.address).unwrap();
        bus.address = bus.address.trim().to_owned();
        assert!(bus.address.starts_with("unix:"));
        bus
    }
    async fn client(&self) -> Connection {
        zbus::connection::Builder::address(self.address.as_str()).unwrap().build().await.unwrap()
    }
}

#[derive(Clone)]
struct State {
    active: Arc<AtomicBool>,
    sleeping: Arc<AtomicBool>,
    calls: Arc<AtomicUsize>,
    peers: Arc<Mutex<Vec<UnixStream>>>,
    delay: u64,
}
impl State {
    fn new(delay: u64) -> Self {
        Self { active: Arc::new(AtomicBool::new(true)), sleeping: Arc::new(AtomicBool::new(false)),
               calls: Arc::new(AtomicUsize::new(0)), peers: Arc::new(Mutex::new(Vec::new())), delay }
    }
}

struct Manager(State);
#[zbus::interface(name = "org.freedesktop.login1.Manager")]
impl Manager {
    #[zbus(name = "GetSessionByPID")]
    fn get_session_by_pid(&self, pid: u32) -> zbus::fdo::Result<OwnedObjectPath> {
        if pid != std::process::id() { return Err(zbus::fdo::Error::Failed("wrong pid".into())); }
        Ok(OwnedObjectPath::try_from(TARGET).unwrap())
    }
    #[zbus(property)]
    fn preparing_for_sleep(&self) -> bool { self.0.sleeping.load(Ordering::SeqCst) }
    #[zbus(property)]
    fn preparing_for_shutdown(&self) -> bool { false }
    #[zbus(property, name = "InhibitDelayMaxUSec")]
    fn inhibit_delay_max_u_sec(&self) -> u64 { self.0.delay }
    fn inhibit(&self, what: &str, who: &str, why: &str, mode: &str) -> zbus::fdo::Result<OwnedFd> {
        if (what, who, mode) != ("sleep", "Marshmallow", "delay") || why.is_empty() {
            return Err(zbus::fdo::Error::InvalidArgs("unexpected inhibitor".into()));
        }
        let (lease, peer) = UnixStream::pair().map_err(|e| zbus::fdo::Error::Failed(e.to_string()))?;
        peer.set_nonblocking(true).unwrap();
        self.0.peers.lock().unwrap().push(peer);
        self.0.calls.fetch_add(1, Ordering::SeqCst);
        Ok(OwnedFd::from(std::os::fd::OwnedFd::from(lease)))
    }
}

struct Session(State);
#[zbus::interface(name = "org.freedesktop.login1.Session")]
impl Session {
    #[zbus(property)]
    fn active(&self) -> bool { self.0.active.load(Ordering::SeqCst) }
    #[zbus(property)]
    fn remote(&self) -> bool { false }
}

async fn fixture(bus: &PrivateBus, state: &State) -> Connection {
    zbus::connection::Builder::address(bus.address.as_str()).unwrap()
        .name(LOGIN).unwrap().serve_at(PATH, Manager(state.clone())).unwrap()
        .serve_at(TARGET, Session(state.clone())).unwrap().build().await.unwrap()
}

struct FakeLocker { calls: Arc<AtomicUsize>, ready: bool }
impl Locker for FakeLocker {
    fn prepare(&mut self) -> io::Result<()> { self.calls.fetch_add(1, Ordering::SeqCst); Ok(()) }
    fn confirmed(&mut self) -> io::Result<bool> { Ok(self.ready) }
}

async fn event(conn: &Connection, sleeping: bool) {
    conn.emit_signal(None::<&str>, PATH, MANAGER, "PrepareForSleep", &(sleeping,)).await.unwrap();
}

async fn state_record(rx: &mut tokio::sync::mpsc::UnboundedReceiver<Value>, expected: &str) {
    let value = time::timeout(Duration::from_secs(5), rx.recv()).await.unwrap().unwrap();
    assert_eq!(value, record(expected));
}

async fn released(state: &State, index: usize) {
    time::timeout(Duration::from_secs(3), async {
        loop {
            let result = state.peers.lock().unwrap()[index].read(&mut [0; 1]);
            match result {
                Ok(0) => break,
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => time::sleep(Duration::from_millis(10)).await,
                other => panic!("unexpected lease read: {other:?}"),
            }
        }
    }).await.unwrap();
}

#[test]
fn budget_respects_logind_limit_and_local_cap() {
    assert_eq!(lock_budget(200_000), Duration::ZERO);
    assert_eq!(lock_budget(750_000), Duration::from_millis(500));
    assert_eq!(lock_budget(u64::MAX), Duration::from_secs(3));
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon; explicitly run in CI"]
async fn private_bus_release_before_result_and_rearm_only_after_resume() {
    let bus = PrivateBus::start();
    let state = State::new(5_000_000);
    let server = fixture(&bus, &state).await;
    let client = bus.client().await;
    let stranger = bus.client().await;
    let calls = Arc::new(AtomicUsize::new(0));
    let mut locker = FakeLocker { calls: calls.clone(), ready: true };
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    let task = tokio::spawn(async move {
        watch(&client, &mut locker, || async { true }, |v| tx.send(v.clone()).map_err(io::Error::other)).await
    });
    state_record(&mut rx, "armed").await;
    state.sleeping.store(true, Ordering::SeqCst);
    event(&stranger, true).await;
    assert!(time::timeout(Duration::from_millis(100), rx.recv()).await.is_err());
    event(&server, true).await;
    state_record(&mut rx, "lock-confirmed").await;
    released(&state, 0).await;
    event(&server, true).await;
    assert!(time::timeout(Duration::from_millis(100), rx.recv()).await.is_err());
    assert_eq!(calls.load(Ordering::SeqCst), 1);
    assert_eq!(state.calls.load(Ordering::SeqCst), 1);
    state.sleeping.store(false, Ordering::SeqCst);
    event(&server, false).await;
    state_record(&mut rx, "armed").await;
    event(&server, false).await;
    assert!(time::timeout(Duration::from_millis(100), rx.recv()).await.is_err());
    assert_eq!(state.calls.load(Ordering::SeqCst), 2);
    server.release_name(LOGIN).await.unwrap();
    assert!(time::timeout(Duration::from_secs(3), task).await.unwrap().unwrap().is_err());
    released(&state, 1).await;
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon; explicitly run in CI"]
async fn private_bus_recheck_locks_once_for_queued_prepare() {
    recheck_during_sleep(true).await;
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon; explicitly run in CI"]
async fn private_bus_recheck_releases_without_locking_for_property_alone() {
    recheck_during_sleep(false).await;
}

async fn recheck_during_sleep(send_prepare: bool) {
    let bus = PrivateBus::start();
    let state = State::new(5_000_000);
    let server = fixture(&bus, &state).await;
    let client = bus.client().await;
    let calls = Arc::new(AtomicUsize::new(0));
    let mut locker = FakeLocker { calls: calls.clone(), ready: true };
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    let task = tokio::spawn({
        let state = state.clone();
        let server = server.clone();
        async move {
            let probes = AtomicUsize::new(0);
            let probe = || async {
                // The second probe runs inside the first periodic recheck, before scope().
                if probes.fetch_add(1, Ordering::SeqCst) == 1 {
                    state.sleeping.store(true, Ordering::SeqCst);
                    if send_prepare {
                        event(&server, true).await;
                        event(&server, true).await;
                    }
                }
                true
            };
            watch(&client, &mut locker, probe, |v| tx.send(v.clone()).map_err(io::Error::other)).await
        }
    });
    state_record(&mut rx, "armed").await;
    let result = time::timeout(Duration::from_secs(9), rx.recv()).await.unwrap();
    released(&state, 0).await;
    assert_eq!(calls.load(Ordering::SeqCst), usize::from(send_prepare));
    if send_prepare {
        assert_eq!(result, Some(record("lock-confirmed")));
        state.sleeping.store(false, Ordering::SeqCst);
        event(&server, false).await;
        state_record(&mut rx, "armed").await;
        assert_eq!(calls.load(Ordering::SeqCst), 1);
        task.abort();
        assert!(task.await.unwrap_err().is_cancelled());
        released(&state, 1).await;
    } else {
        assert_eq!(result, None);
        assert!(task.await.unwrap().is_err());
    }
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon; explicitly run in CI"]
async fn private_bus_lease_is_not_inherited_by_locker() {
    let bus = PrivateBus::start();
    let state = State::new(5_000_000);
    let _server = fixture(&bus, &state).await;
    let client = bus.client().await;
    let name = owner(&client).await.unwrap();
    let session = session_path(&client, &name).await.unwrap();
    let (lease, _) = arm(&client, &name, &session).await.unwrap();
    // A spawned swaylock must not keep the delay lease open after the guard
    // releases it. zvariant's OwnedFd is an F_DUPFD_CLOEXEC copy; keep it so.
    let info = fs::read_to_string(format!("/proc/self/fdinfo/{}", std::os::fd::AsRawFd::as_raw_fd(&lease))).unwrap();
    let flags = info.lines().find_map(|line| line.strip_prefix("flags:")).unwrap().trim();
    assert_ne!(u32::from_str_radix(flags, 8).unwrap() & 0o2_000_000, 0, "lease must be close-on-exec");
    drop(lease);
    released(&state, 0).await;
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon; explicitly run in CI"]
async fn private_bus_unconfirmed_lock_releases_lease_without_rearming() {
    let bus = PrivateBus::start();
    let state = State::new(1_500_000);
    let server = fixture(&bus, &state).await;
    let client = bus.client().await;
    let calls = Arc::new(AtomicUsize::new(0));
    let mut locker = FakeLocker { calls: calls.clone(), ready: false };
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    let task = tokio::spawn(async move {
        watch(&client, &mut locker, || async { true }, |v| tx.send(v.clone()).map_err(io::Error::other)).await
    });
    state_record(&mut rx, "armed").await;
    state.sleeping.store(true, Ordering::SeqCst);
    event(&server, true).await;
    state_record(&mut rx, "lock-unconfirmed").await;
    released(&state, 0).await;
    assert_eq!(state.calls.load(Ordering::SeqCst), 1);
    assert_eq!(calls.load(Ordering::SeqCst), 1);
    state.sleeping.store(false, Ordering::SeqCst);
    event(&server, false).await;
    state_record(&mut rx, "armed").await;
    task.abort();
    assert!(task.await.unwrap_err().is_cancelled());
    released(&state, 1).await;
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon; explicitly run in CI"]
async fn private_bus_rejects_initial_sleep_or_inactive_session_and_short_budget() {
    for (active, sleeping, delay) in [(false, false, 5_000_000), (true, true, 5_000_000), (true, false, 100_000)] {
        let bus = PrivateBus::start();
        let state = State::new(delay);
        state.active.store(active, Ordering::SeqCst);
        state.sleeping.store(sleeping, Ordering::SeqCst);
        let _server = fixture(&bus, &state).await;
        let client = bus.client().await;
        let calls = Arc::new(AtomicUsize::new(0));
        let mut locker = FakeLocker { calls: calls.clone(), ready: true };
        assert!(watch(&client, &mut locker, || async { true }, |_| panic!("ineligible guard must not arm")).await.is_err());
        assert_eq!(state.calls.load(Ordering::SeqCst), 0);
        assert_eq!(calls.load(Ordering::SeqCst), 0);
    }
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon; explicitly run in CI"]
async fn private_bus_inactive_session_releases_lease_without_locking() {
    let bus = PrivateBus::start();
    let state = State::new(5_000_000);
    let server = fixture(&bus, &state).await;
    let client = bus.client().await;
    let calls = Arc::new(AtomicUsize::new(0));
    let mut locker = FakeLocker { calls: calls.clone(), ready: true };
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    let task = tokio::spawn(async move {
        watch(&client, &mut locker, || async { true }, |v| tx.send(v.clone()).map_err(io::Error::other)).await
    });
    state_record(&mut rx, "armed").await;
    state.active.store(false, Ordering::SeqCst);
    let properties = std::collections::HashMap::from([("Active".to_owned(), OwnedValue::from(false))]);
    server.emit_signal(None::<&str>, TARGET, PROPERTIES, "PropertiesChanged",
                       &(SESSION, properties, Vec::<String>::new())).await.unwrap();
    assert!(time::timeout(Duration::from_secs(3), task).await.unwrap().unwrap().is_err());
    released(&state, 0).await;
    assert_eq!(calls.load(Ordering::SeqCst), 0);
}

struct TestDir(PathBuf);
impl TestDir {
    fn new() -> Self {
        let stamp = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
        let path = env::temp_dir().join(format!("mm-native-guard-{}-{stamp}", std::process::id()));
        fs::create_dir(&path).unwrap();
        fs::set_permissions(&path, fs::Permissions::from_mode(0o700)).unwrap();
        Self(path)
    }
}
impl Drop for TestDir {
    fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
}

#[tokio::test(flavor = "current_thread")]
async fn readiness_file_accepts_only_live_child_and_never_kills_on_timeout() {
    let directory = TestDir::new();
    for (body, expected) in [("printf '\\n'; exec sleep 30", true),
                             ("exit 0", false),
                             ("printf x; exec sleep 30", false),
                             ("exec sleep 30", false)] {
        let executable = directory.0.join("locker");
        fs::write(&executable, format!("#!/bin/sh\n{body}\n")).unwrap();
        fs::set_permissions(&executable, fs::Permissions::from_mode(0o700)).unwrap();
        let mut locker = Swaylock::new(executable, directory.0.clone());
        let budget = if expected { Duration::from_secs(2) } else { Duration::from_millis(300) };
        let result = wait_lock(&mut locker, Instant::now() + budget).await;
        let (mut child, _) = locker.child.take().unwrap();
        let running = child.try_wait().unwrap().is_none();
        if running { child.kill().unwrap(); }
        child.wait().unwrap();
        assert_eq!(result, expected);
        if body != "exit 0" { assert!(running, "guard must not kill a possibly active locker"); }
        assert_eq!(fs::read_dir(&directory.0).unwrap().count(), 1, "readiness file must be unlinked");
    }
}

#[tokio::test(flavor = "current_thread")]
async fn managed_probe_requires_private_socket_and_exact_ready_reply() {
    let runtime = TestDir::new();
    let directory = runtime.0.join("mm-session-test");
    fs::create_dir(&directory).unwrap();
    fs::set_permissions(&directory, fs::Permissions::from_mode(0o700)).unwrap();
    let path = directory.join("control");
    let uid = fs::metadata("/proc/self").unwrap().uid();
    let server = tokio::net::UnixListener::bind(&path).unwrap();
    fs::set_permissions(&path, fs::Permissions::from_mode(0o600)).unwrap();
    let task = tokio::spawn(async move {
        for reply in [b"ready\n", b"stopp\n"] {
            let (mut client, _) = server.accept().await.unwrap();
            let mut request = [0; 6];
            client.read_exact(&mut request).await.unwrap();
            assert_eq!(&request, b"probe\n");
            client.write_all(reply).await.unwrap();
        }
    });
    assert!(probe(&runtime.0, &path, uid).await);
    assert!(!probe(&runtime.0, &path, uid).await);
    task.await.unwrap();
    assert!(!probe(&runtime.0, &path, uid).await);
    fs::remove_file(&path).unwrap();
    let reservation = Reservation::new(path.clone()).unwrap();
    assert!(Reservation::new(path.clone()).is_err());
    drop(reservation);
    assert!(!path.exists());
}

#[test]
fn python_guard_lock_is_exclusive_and_private() {
    const CHILD: &str = "MARSHMALLOW_GUARD_LOCK_TEST_CHILD";
    const COMPLETE: &str = "guard lock assertions completed";
    if env::var_os(CHILD).is_none() {
        // Other tests fork helpers while running in parallel. Their pre-exec
        // copies can briefly retain our flock after this thread closes it.
        // Acquire the lock only in a fresh process with no sibling tests.
        let output = Command::new(env::current_exe().unwrap())
            .args(["--exact", "native_sleep_guard::tests::python_guard_lock_is_exclusive_and_private",
                   "--test-threads=1", "--nocapture"])
            .env(CHILD, "1")
            .output().unwrap();
        let stdout = String::from_utf8_lossy(&output.stdout);
        assert!(output.status.success() && stdout.contains(COMPLETE),
            "isolated lock assertions failed:\n{stdout}\n{}", String::from_utf8_lossy(&output.stderr));
        return;
    }
    let directory = TestDir::new();
    let uid = fs::metadata("/proc/self").unwrap().uid();
    let path = directory.0.join("sleep-guard.lock");
    let held = exclusive(&path, uid).unwrap();
    assert_eq!(fs::metadata(&path).unwrap().mode() & 0o777, 0o600);
    // Separate open file descriptions conflict like the Python guard's flock.
    assert!(exclusive(&path, uid).is_err());
    drop(held);
    drop(exclusive(&path, uid).unwrap());
    let link = directory.0.join("linked.lock");
    std::os::unix::fs::symlink(&path, &link).unwrap();
    assert!(exclusive(&link, uid).is_err());
    println!("{COMPLETE}");
}
