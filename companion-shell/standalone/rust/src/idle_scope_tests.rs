// SPDX-License-Identifier: MIT
use super::*;
use std::{
    io::{BufRead, BufReader, Read},
    os::unix::net::UnixStream,
    process::{Child, Command, Stdio},
    sync::{Arc, Mutex, atomic::{AtomicBool, AtomicUsize, Ordering}},
};

const TEST_SESSION: &str = "/org/freedesktop/login1/session/_32";
const OTHER_SESSION: &str = "/org/freedesktop/login1/session/_99";

struct PrivateBus { child: Child, address: String }
impl Drop for PrivateBus {
    fn drop(&mut self) { let _ = self.child.kill(); let _ = self.child.wait(); }
}
impl PrivateBus {
    fn start() -> Self {
        let child = Command::new("dbus-daemon")
            .args(["--session", "--nofork", "--nopidfile", "--address=unix:tmpdir=/tmp", "--print-address=1"])
            .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null())
            .spawn().expect("private dbus-daemon required");
        let mut bus = Self { child, address: String::new() };
        let stdout = bus.child.stdout.take().unwrap();
        BufReader::new(stdout).read_line(&mut bus.address).unwrap();
        bus.address = bus.address.trim().to_owned();
        assert!(bus.address.starts_with("unix:"));
        bus
    }
}

#[derive(Clone, Default)]
struct State {
    active: Arc<AtomicBool>,
    remote: Arc<AtomicBool>,
    locked: Arc<AtomicBool>,
    sleeping: Arc<AtomicBool>,
    shutdown: Arc<AtomicBool>,
    switch_during_inhibit: Arc<AtomicBool>,
    calls: Arc<AtomicUsize>,
    peer: Arc<Mutex<Option<UnixStream>>>,
}

#[zbus::interface(name = "org.freedesktop.login1.Manager")]
impl State {
    #[zbus(name = "GetSessionByPID")]
    fn get_session_by_pid(&self, pid: u32) -> OwnedObjectPath {
        OwnedObjectPath::try_from(if pid == std::process::id() { TEST_SESSION } else { "/" }).unwrap()
    }
    #[zbus(property)]
    fn preparing_for_sleep(&self) -> bool { self.sleeping.load(Ordering::SeqCst) }
    #[zbus(property)]
    fn preparing_for_shutdown(&self) -> bool { self.shutdown.load(Ordering::SeqCst) }
    fn inhibit(&self, what: &str, who: &str, why: &str, mode: &str) -> zbus::fdo::Result<OwnedFd> {
        if what != "idle" || who != "Marshmallow" || why.is_empty() || mode != "block" {
            return Err(zbus::fdo::Error::InvalidArgs("unexpected inhibitor".into()));
        }
        let (lease, peer) = UnixStream::pair().map_err(|e| zbus::fdo::Error::Failed(e.to_string()))?;
        peer.set_read_timeout(Some(Duration::from_secs(1))).unwrap();
        *self.peer.lock().unwrap() = Some(peer);
        self.calls.fetch_add(1, Ordering::SeqCst);
        if self.switch_during_inhibit.load(Ordering::SeqCst) {
            self.active.store(false, Ordering::SeqCst);
        }
        Ok(OwnedFd::from(std::os::fd::OwnedFd::from(lease)))
    }
}
struct Session(State);
#[zbus::interface(name = "org.freedesktop.login1.Session")]
impl Session {
    #[zbus(property)]
    fn active(&self) -> bool { self.0.active.load(Ordering::SeqCst) }
    #[zbus(property)]
    fn remote(&self) -> bool { self.0.remote.load(Ordering::SeqCst) }
    #[zbus(property)]
    fn locked_hint(&self) -> bool { self.0.locked.load(Ordering::SeqCst) }
}

async fn fixture(bus: &PrivateBus, state: &State) -> (Connection, Connection) {
    let server = zbus::connection::Builder::address(bus.address.as_str()).unwrap()
        .name(SERVICE).unwrap()
        .serve_at(PATH, state.clone()).unwrap()
        .serve_at(TEST_SESSION, Session(state.clone())).unwrap()
        .build().await.unwrap();
    let client = zbus::connection::Builder::address(bus.address.as_str()).unwrap().build().await.unwrap();
    (server, client)
}

async fn assert_released(state: &State) {
    let mut peer = state.peer.lock().unwrap().take().unwrap();
    // The service may still hold the sent reply's FD briefly. Its tasks share
    // this thread, so a blocking read would keep them from ever closing it.
    peer.set_nonblocking(true).unwrap();
    let released = tokio::time::timeout(Duration::from_secs(3), async {
        loop {
            match peer.read(&mut [0]) {
                Err(error) if error.kind() == io::ErrorKind::WouldBlock => tokio::time::sleep(Duration::from_millis(5)).await,
                result => return result,
            }
        }
    }).await.expect("the inhibitor is released");
    assert_eq!(released.unwrap(), 0);
}

#[test]
fn scope_signal_filter_matches_only_our_session_or_power_transition() {
    for (path, interface, property, expected) in [
        (TEST_SESSION, SESSION, "Active", true),
        (TEST_SESSION, SESSION, "Remote", true),
        (TEST_SESSION, SESSION, "LockedHint", true),
        (OTHER_SESSION, SESSION, "LockedHint", false),
        (OTHER_SESSION, SESSION, "Active", false),
        (TEST_SESSION, SESSION, "IdleHint", false),
        (PATH, INTERFACE, "PreparingForSleep", true),
        (PATH, INTERFACE, "PreparingForShutdown", true),
    ] {
        for invalidated in [false, true] {
            let changed: HashMap<String, OwnedValue> = if invalidated { HashMap::new() } else {
                HashMap::from([(property.into(), OwnedValue::from(false))])
            };
            let invalid: Vec<String> = if invalidated { vec![property.into()] } else { vec![] };
            let msg = Message::signal(path, PROPERTIES, "PropertiesChanged").unwrap()
                .build(&(interface, changed, invalid)).unwrap();
            assert_eq!(scope_changed(&msg, TEST_SESSION), expected);
        }
    }
    for path in [TEST_SESSION, OTHER_SESSION] {
        let msg = Message::signal(path, SESSION, "Lock").unwrap().build(&()).unwrap();
        assert_eq!(scope_changed(&msg, TEST_SESSION), path == TEST_SESSION);
    }
    for member in ["PrepareForSleep", "PrepareForShutdown"] {
        let msg = Message::signal(PATH, INTERFACE, member).unwrap().build(&(true,)).unwrap();
        assert!(scope_changed(&msg, TEST_SESSION));
    }
    for path in [TEST_SESSION, OTHER_SESSION] {
        let msg = Message::signal(PATH, INTERFACE, "SessionRemoved").unwrap()
            .build(&("32", OwnedObjectPath::try_from(path).unwrap())).unwrap();
        assert_eq!(scope_changed(&msg, TEST_SESSION), path == TEST_SESSION);
    }
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon; explicitly run in CI"]
async fn private_bus_idle_scope_denies_invalid_sessions_and_releases_raced_acquisition() {
    let bus = PrivateBus::start();
    let state = State::default();
    let (_server, client) = fixture(&bus, &state).await;
    for (active, remote, sleeping, shutdown) in [(false,false,false,false), (true,true,false,false),
                                                  (true,false,true,false), (true,false,false,true)] {
        state.active.store(active, Ordering::SeqCst);
        state.remote.store(remote, Ordering::SeqCst);
        state.sleeping.store(sleeping, Ordering::SeqCst);
        state.shutdown.store(shutdown, Ordering::SeqCst);
        assert!(scoped_acquire(&client).await.is_err());
        assert_eq!(state.calls.load(Ordering::SeqCst), 0);
    }
    state.shutdown.store(false, Ordering::SeqCst);
    state.locked.store(true, Ordering::SeqCst);
    assert!(scoped_acquire(&client).await.is_err());
    assert_eq!(state.calls.load(Ordering::SeqCst), 0);
    state.locked.store(false, Ordering::SeqCst);
    state.switch_during_inhibit.store(true, Ordering::SeqCst);
    assert!(scoped_acquire(&client).await.is_err());
    assert_eq!(state.calls.load(Ordering::SeqCst), 1);
    assert_released(&state).await;
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon; explicitly run in CI"]
async fn private_bus_idle_scope_releases_on_session_loss_and_periodic_recheck() {
    let bus = PrivateBus::start();
    let state = State::default();
    let (server, client) = fixture(&bus, &state).await;
    for emit in [true, false] {
        state.active.store(true, Ordering::SeqCst);
        let lease = scoped_acquire(&client).await.unwrap();
        let (_send, cancel) = tokio::sync::oneshot::channel();
        state.active.store(false, Ordering::SeqCst);
        if emit {
            let changed = HashMap::from([("Active".to_string(), OwnedValue::from(false))]);
            server.emit_signal(None::<&str>, TEST_SESSION, PROPERTIES, "PropertiesChanged",
                &(SESSION, changed, Vec::<String>::new())).await.unwrap();
        }
        // In the signal case the fallback interval is deliberately much longer.
        let interval = if emit { Duration::from_secs(60) } else { Duration::from_millis(20) };
        let reason = tokio::time::timeout(Duration::from_secs(3),
            hold_scoped(&client, lease, Duration::from_secs(60), cancel, interval)).await.unwrap();
        assert_eq!(reason, "unavailable");
        assert_released(&state).await;
    }
    assert_eq!(state.calls.load(Ordering::SeqCst), 2);
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon; explicitly run in CI"]
async fn private_bus_idle_scope_releases_on_lock_without_waiting_for_hint() {
    let bus=PrivateBus::start();
    let state=State::default();
    state.active.store(true,Ordering::SeqCst);
    let (server,client)=fixture(&bus,&state).await;
    let lease=scoped_acquire(&client).await.unwrap();
    let (_send,cancel)=tokio::sync::oneshot::channel();
    server.emit_signal(None::<&str>,TEST_SESSION,SESSION,"Lock",&()).await.unwrap();
    let reason=tokio::time::timeout(Duration::from_secs(3),hold_scoped(&client,lease,Duration::from_secs(60),cancel,Duration::from_secs(60))).await.unwrap();
    assert_eq!(reason,"unavailable");
    assert_released(&state).await;
    assert_eq!(state.calls.load(Ordering::SeqCst),1);
}
