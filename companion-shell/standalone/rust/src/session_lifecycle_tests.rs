// SPDX-License-Identifier: MIT
//! Real private-bus regression tests. Never contact the host's logind.
use super::*;
use std::{
    io::{BufRead, BufReader},
    process::{Child, Command, Stdio},
    sync::{Arc, atomic::{AtomicBool, Ordering}},
};

const TARGET: &str = "/org/freedesktop/login1/session/_1";
const OTHER: &str = "/org/freedesktop/login1/session/_2";

struct PrivateBus {
    child: Child,
    address: String,
}
impl Drop for PrivateBus {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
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
    async fn client(&self) -> Connection {
        zbus::connection::Builder::address(self.address.as_str()).unwrap().build().await.unwrap()
    }
}

#[derive(Clone, Default)]
struct State {
    active: Arc<AtomicBool>,
    remote: Arc<AtomicBool>,
    sleeping: Arc<AtomicBool>,
    locked: Arc<AtomicBool>,
    moved: Arc<AtomicBool>,
}

struct Manager(State);
#[zbus::interface(name = "org.freedesktop.login1.Manager")]
impl Manager {
    #[zbus(name = "GetSessionByPID")]
    fn get_session_by_pid(&self, pid: u32) -> zbus::fdo::Result<OwnedObjectPath> {
        if pid != std::process::id() {
            return Err(zbus::fdo::Error::Failed("wrong pid".into()));
        }
        Ok(OwnedObjectPath::try_from(if self.0.moved.load(Ordering::SeqCst) { OTHER } else { TARGET }).unwrap())
    }

    #[zbus(property)]
    fn preparing_for_sleep(&self) -> bool { self.0.sleeping.load(Ordering::SeqCst) }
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

async fn fixture(bus: &PrivateBus, state: &State) -> Connection {
    zbus::connection::Builder::address(bus.address.as_str()).unwrap()
        .name(LOGIN).unwrap()
        .serve_at(MANAGER_PATH, Manager(state.clone())).unwrap()
        .serve_at(TARGET, Session(state.clone())).unwrap()
        .serve_at(OTHER, Session(state.clone())).unwrap()
        .build().await.unwrap()
}

async fn event(conn: &Connection, sleeping: bool) {
    conn.emit_signal(None::<&str>, MANAGER_PATH, MANAGER, "PrepareForSleep", &(sleeping,)).await.unwrap();
}

async fn changed(conn: &Connection, path: &str, key: &str, value: bool) {
    let properties = std::collections::HashMap::from([(key.to_owned(), OwnedValue::from(value))]);
    conn.emit_signal(None::<&str>, path, PROPERTIES, "PropertiesChanged",
                     &(SESSION, properties, Vec::<String>::new())).await.unwrap();
}

async fn next(rx: &mut tokio::sync::mpsc::UnboundedReceiver<Value>) -> Value {
    tokio::time::timeout(Duration::from_secs(3), rx.recv()).await.unwrap().unwrap()
}

#[tokio::test(flavor = "current_thread")]
async fn private_bus_reports_sleep_resume_and_active_changes_without_duplicates() {
    let bus = PrivateBus::start();
    let state = State::default();
    state.active.store(true, Ordering::SeqCst);
    let server = fixture(&bus, &state).await;
    let client = bus.client().await;
    let stranger = bus.client().await;
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    let task = tokio::spawn(async move {
        stream(&client, |value| tx.send(value.clone()).map_err(io::Error::other)).await
    });
    let initial = next(&mut rx).await;
    assert_eq!(initial, json!({"version":1,"kind":"session-lifecycle","available":true,
                              "active":true,"preparingForSleep":false,"lockedHint":false}));
    // A different bus sender or session cannot update the observed state.
    state.sleeping.store(true, Ordering::SeqCst);
    event(&stranger, true).await;
    changed(&server, OTHER, "Active", false).await;
    assert!(tokio::time::timeout(Duration::from_millis(100), rx.recv()).await.is_err());
    event(&server, true).await;
    assert_eq!(next(&mut rx).await["preparingForSleep"], true);
    event(&server, true).await;
    assert!(tokio::time::timeout(Duration::from_millis(100), rx.recv()).await.is_err());
    state.sleeping.store(false, Ordering::SeqCst);
    event(&server, false).await;
    assert_eq!(next(&mut rx).await["preparingForSleep"], false);
    state.active.store(false, Ordering::SeqCst);
    changed(&server, TARGET, "Active", false).await;
    assert_eq!(next(&mut rx).await["active"], false);
    state.locked.store(true, Ordering::SeqCst);
    changed(&server, TARGET, "LockedHint", true).await;
    assert_eq!(next(&mut rx).await["lockedHint"], true);
    server.release_name(LOGIN).await.unwrap();
    assert!(tokio::time::timeout(Duration::from_secs(3), task).await.unwrap().unwrap().is_err());
}

#[tokio::test(flavor = "current_thread")]
async fn private_bus_forwards_only_this_sessions_lock_and_unlock_requests() {
    let bus = PrivateBus::start();
    let state = State::default();
    state.active.store(true, Ordering::SeqCst);
    let server = fixture(&bus, &state).await;
    let client = bus.client().await;
    let stranger = bus.client().await;
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    let task = tokio::spawn(async move {
        stream(&client, |value| tx.send(value.clone()).map_err(io::Error::other)).await
    });
    assert_eq!(next(&mut rx).await["available"], true);
    // Another sender, another session or another interface is not a request.
    stranger.emit_signal(None::<&str>, TARGET, SESSION, "Unlock", &()).await.unwrap();
    server.emit_signal(None::<&str>, OTHER, SESSION, "Unlock", &()).await.unwrap();
    server.emit_signal(None::<&str>, TARGET, MANAGER, "Unlock", &()).await.unwrap();
    assert!(tokio::time::timeout(Duration::from_millis(100), rx.recv()).await.is_err());
    server.emit_signal(None::<&str>, TARGET, SESSION, "Lock", &()).await.unwrap();
    assert_eq!(next(&mut rx).await, json!({"version":1,"kind":"session-request","request":"lock"}));
    server.emit_signal(None::<&str>, TARGET, SESSION, "Unlock", &()).await.unwrap();
    assert_eq!(next(&mut rx).await, json!({"version":1,"kind":"session-request","request":"unlock"}));
    task.abort();
}

#[tokio::test(flavor = "current_thread")]
async fn remote_or_changed_session_is_not_adopted() {
    let bus = PrivateBus::start();
    let state = State::default();
    let server = fixture(&bus, &state).await;
    let client = bus.client().await;
    state.remote.store(true, Ordering::SeqCst);
    assert!(stream(&client, |_| panic!("remote state must not be published")).await.is_err());
    state.remote.store(false, Ordering::SeqCst);
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    let task = tokio::spawn(async move {
        stream(&client, |value| tx.send(value.clone()).map_err(io::Error::other)).await
    });
    assert_eq!(next(&mut rx).await["available"], true);
    state.moved.store(true, Ordering::SeqCst);
    event(&server, true).await;
    assert!(tokio::time::timeout(Duration::from_secs(3), task).await.unwrap().unwrap().is_err());
    assert!(rx.try_recv().is_err());
}

#[tokio::test(flavor = "current_thread")]
async fn private_bus_session_removal_ends_stream_even_if_object_remains() {
    let bus = PrivateBus::start();
    let state = State::default();
    let server = fixture(&bus, &state).await;
    let client = bus.client().await;
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    let task = tokio::spawn(async move {
        stream(&client, |value| tx.send(value.clone()).map_err(io::Error::other)).await
    });
    next(&mut rx).await;
    server.emit_signal(None::<&str>, MANAGER_PATH, MANAGER, "SessionRemoved",
                       &("2", OwnedObjectPath::try_from(OTHER).unwrap())).await.unwrap();
    assert!(tokio::time::timeout(Duration::from_millis(100), rx.recv()).await.is_err());
    server.emit_signal(None::<&str>, MANAGER_PATH, MANAGER, "SessionRemoved",
                       &("1", OwnedObjectPath::try_from(TARGET).unwrap())).await.unwrap();
    assert!(tokio::time::timeout(Duration::from_secs(3), task).await.unwrap().unwrap().is_err());
}

#[test]
fn unavailable_never_reports_stale_state_or_claims_lock_confirmation() {
    assert_eq!(unavailable(), json!({"version":1,"kind":"session-lifecycle","available":false}));
}

#[tokio::test(flavor = "current_thread")]
async fn private_bus_observer_recovers_after_logind_owner_replacement() {
    let bus = PrivateBus::start();
    let state = State::default();
    let server = fixture(&bus, &state).await;
    let address = bus.address.clone();
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    let task = tokio::spawn(async move {
        observe_loop(|| {
            let address = address.clone();
            async move { zbus::connection::Builder::address(address.as_str())?.build().await }
        }, |value| tx.send(value.clone()).map_err(io::Error::other)).await
    });
    assert_eq!(next(&mut rx).await["available"], true);
    server.release_name(LOGIN).await.unwrap();
    assert_eq!(next(&mut rx).await, unavailable());
    // Multiple failed attempts do not keep publishing identical unavailable records.
    assert!(tokio::time::timeout(Duration::from_millis(600), rx.recv()).await.is_err());
    state.active.store(true, Ordering::SeqCst);
    let replacement = fixture(&bus, &state).await;
    let current = next(&mut rx).await;
    assert_eq!(current["available"], true);
    assert_eq!(current["active"], true);
    state.locked.store(true, Ordering::SeqCst);
    changed(&replacement, TARGET, "LockedHint", true).await;
    assert_eq!(next(&mut rx).await["lockedHint"], true);
    task.abort();
}

#[tokio::test(flavor = "current_thread")]
async fn private_bus_observer_never_adopts_different_login_session() {
    let bus = PrivateBus::start();
    let state = State::default();
    let server = fixture(&bus, &state).await;
    let address = bus.address.clone();
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    let task = tokio::spawn(async move {
        observe_loop(|| {
            let address = address.clone();
            async move { zbus::connection::Builder::address(address.as_str())?.build().await }
        }, |value| tx.send(value.clone()).map_err(io::Error::other)).await
    });
    assert_eq!(next(&mut rx).await["available"], true);
    server.release_name(LOGIN).await.unwrap();
    assert_eq!(next(&mut rx).await, unavailable());
    state.moved.store(true, Ordering::SeqCst);
    let _replacement = fixture(&bus, &state).await;
    assert!(tokio::time::timeout(Duration::from_secs(3), task).await.unwrap().unwrap().is_ok());
    assert!(rx.try_recv().is_err());
}

#[tokio::test(flavor = "current_thread")]
async fn private_bus_observer_retires_explicitly_removed_session() {
    let bus = PrivateBus::start();
    let state = State::default();
    let server = fixture(&bus, &state).await;
    let address = bus.address.clone();
    let (tx, mut rx) = tokio::sync::mpsc::unbounded_channel();
    let task = tokio::spawn(async move {
        observe_loop(|| {
            let address = address.clone();
            async move { zbus::connection::Builder::address(address.as_str())?.build().await }
        }, |value| tx.send(value.clone()).map_err(io::Error::other)).await
    });
    assert_eq!(next(&mut rx).await["available"], true);
    server.emit_signal(None::<&str>, MANAGER_PATH, MANAGER, "SessionRemoved",
                       &("1", OwnedObjectPath::try_from(TARGET).unwrap())).await.unwrap();
    assert_eq!(next(&mut rx).await, unavailable());
    assert!(tokio::time::timeout(Duration::from_secs(3), task).await.unwrap().unwrap().is_ok());
    assert!(rx.try_recv().is_err());
}
