// SPDX-License-Identifier: MIT
//! The portal request against a fake Screenshot portal on a private bus.
//! Ported from tests/test_portal_screenshot.py and the screenshot cases of
//! tests/test_portal_picker.py. Never touches the user's session bus.
use super::*;
use std::{
    io::{BufRead, BufReader},
    process::Child,
    sync::{mpsc, Arc, Mutex},
    thread::JoinHandle,
};
use zbus::{message::Header, ObjectServer};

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

/// A newly spawned private D-Bus server; `None` without `dbus-daemon`.
fn private_bus() -> Option<PrivateBus> {
    let child = Command::new("dbus-daemon")
        .args(["--session", "--nofork", "--nopidfile", "--address=unix:tmpdir=/tmp", "--print-address=1"])
        .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null())
        .spawn();
    let Ok(child) = child else {
        eprintln!("SKIP: dbus-daemon is unavailable");
        return None;
    };
    let mut bus = PrivateBus { child, address: String::new() };
    let stdout = bus.child.stdout.take().expect("private bus stdout");
    BufReader::new(stdout).read_line(&mut bus.address).expect("private bus address");
    bus.address = bus.address.trim().to_owned();
    assert!(bus.address.starts_with("unix:"), "private bus did not start");
    Some(bus)
}

#[derive(Clone, Copy, Debug, PartialEq)]
enum Mode {
    Respond(u32),
    Hang,
    WrongHandle,
    BadBody,
    LoseName,
}

#[derive(Default)]
struct World {
    calls: Vec<(String, Option<bool>, String)>,
    closes: usize,
}

struct FakeScreenshot {
    mode: Mode,
    uri: String,
    version: u32,
    world: Arc<Mutex<World>>,
}

struct FakeRequest {
    world: Arc<Mutex<World>>,
}

#[zbus::interface(name = "org.freedesktop.portal.Request")]
impl FakeRequest {
    async fn close(&self) {
        self.world.lock().unwrap().closes += 1;
    }
}

#[zbus::interface(name = "org.freedesktop.portal.Screenshot")]
impl FakeScreenshot {
    async fn screenshot(
        &self,
        #[zbus(header)] header: Header<'_>,
        #[zbus(connection)] conn: &Connection,
        #[zbus(object_server)] server: &ObjectServer,
        parent: String,
        options: HashMap<String, OwnedValue>,
    ) -> zbus::fdo::Result<OwnedObjectPath> {
        let interactive = options.get("interactive").and_then(|value| bool::try_from(&**value).ok());
        let token = options.get("handle_token").and_then(|value| match &**value {
            Variant::Str(token) => Some(token.as_str().to_owned()),
            _ => None,
        }).unwrap_or_default();
        self.world.lock().unwrap().calls.push((parent, interactive, token.clone()));
        let sender = header.sender().map(|sender| sender.to_string()).unwrap_or_default();
        let path = format!("{DESKTOP}/request/{}/{token}", sender.trim_start_matches(':').replace('.', "_"));
        server.at(path.as_str(), FakeRequest { world: self.world.clone() }).await?;
        match self.mode {
            Mode::Respond(code) => {
                let results = HashMap::from([("uri", Variant::from(self.uri.as_str()))]);
                conn.emit_signal(Some(sender.as_str()), path.as_str(), REQUEST, "Response", &(code, results)).await?;
            }
            Mode::BadBody => conn.emit_signal(Some(sender.as_str()), path.as_str(), REQUEST, "Response", &("bad",)).await?,
            Mode::LoseName => drop(conn.release_name(PORTAL).await?),
            Mode::Hang | Mode::WrongHandle => {}
        }
        let path = if self.mode == Mode::WrongHandle { format!("{DESKTOP}/request/other") } else { path };
        Ok(OwnedObjectPath::try_from(path).map_err(zbus::Error::from)?)
    }

    #[zbus(property, name = "version")]
    async fn version(&self) -> u32 {
        self.version
    }
}

/// The fake portal on its own thread and runtime, as a separate bus client.
struct Portal {
    world: Arc<Mutex<World>>,
    stop: Option<tokio::sync::oneshot::Sender<()>>,
    thread: Option<JoinHandle<()>>,
}

impl Drop for Portal {
    fn drop(&mut self) {
        let _ = self.stop.take().map(|stop| stop.send(()));
        let _ = self.thread.take().map(JoinHandle::join);
    }
}

fn serve(bus: &PrivateBus, mode: Mode, uri: &str, version: u32) -> Portal {
    let world = Arc::new(Mutex::new(World::default()));
    let fake = FakeScreenshot { mode, uri: uri.to_owned(), version, world: world.clone() };
    let address = bus.address.clone();
    let (ready, started) = mpsc::channel();
    let (stop, stopped) = tokio::sync::oneshot::channel::<()>();
    let thread = thread::spawn(move || {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        runtime.block_on(async move {
            let conn = zbus::connection::Builder::address(address.as_str()).unwrap()
                .name(PORTAL).unwrap().serve_at(DESKTOP, fake).unwrap().build().await.unwrap();
            ready.send(()).unwrap();
            let _ = stopped.await;
            drop(conn);
        });
    });
    started.recv_timeout(Duration::from_secs(5)).expect("fake portal started");
    Portal { world, stop: Some(stop), thread: Some(thread) }
}

fn outcome(result: Outcome<PathBuf>) -> String {
    match result {
        Ok(path) => path.display().to_string(),
        Err(Fail::Cancelled) => "cancelled".into(),
        Err(Fail::Refused(code, _)) => code.into(),
        Err(Fail::Io(error)) => format!("io: {error}"),
    }
}

const NOW: Duration = Duration::from_secs(5);

#[test]
fn interactive_request_returns_the_decoded_local_path() {
    let Some(bus) = private_bus() else { return };
    let portal = serve(&bus, Mode::Respond(0), "file:///tmp/Screenshot%20%ED%95%9C.png", 2);
    let result = request_screenshot(Some(&bus.address), &|| false, NOW);
    assert_eq!(outcome(result), "/tmp/Screenshot 한.png");
    let world = portal.world.lock().unwrap();
    assert_eq!(world.calls.len(), 1);
    let (parent, interactive, token) = &world.calls[0];
    // No invented target: the portal asks the user, with no parent window.
    assert_eq!((parent.as_str(), *interactive), ("", Some(true)));
    assert!(token.len() == 35 && token.starts_with("mm_") && token[3..].bytes().all(|byte| byte.is_ascii_hexdigit()), "{token}");
    assert_eq!(world.closes, 0);
}

#[test]
fn cancel_and_denial_are_not_retried_or_closed() {
    let Some(bus) = private_bus() else { return };
    for (code, expected) in [(1, "cancelled"), (2, "capture-failed")] {
        let portal = serve(&bus, Mode::Respond(code), "file:///tmp/x.png", 2);
        assert_eq!(outcome(request_screenshot(Some(&bus.address), &|| false, NOW)), expected);
        let world = portal.world.lock().unwrap();
        assert_eq!((world.calls.len(), world.closes), (1, 0), "{code}");
    }
}

#[test]
fn version_one_missing_portal_and_missing_bus_are_unavailable_before_submitting() {
    let Some(bus) = private_bus() else { return };
    assert_eq!(outcome(request_screenshot(Some(&bus.address), &|| false, NOW)), "unavailable");
    assert_eq!(outcome(request_screenshot(None, &|| false, NOW)), "unavailable");
    assert_eq!(outcome(request_screenshot(Some(""), &|| false, NOW)), "unavailable");
    let portal = serve(&bus, Mode::Respond(0), "file:///tmp/x.png", 1);
    assert_eq!(outcome(request_screenshot(Some(&bus.address), &|| false, NOW)), "unavailable");
    assert!(portal.world.lock().unwrap().calls.is_empty());
}

#[test]
fn cancellation_before_the_request_never_submits() {
    let Some(bus) = private_bus() else { return };
    let portal = serve(&bus, Mode::Respond(0), "file:///tmp/x.png", 2);
    assert_eq!(outcome(request_screenshot(Some(&bus.address), &|| true, NOW)), "cancelled");
    assert!(portal.world.lock().unwrap().calls.is_empty());
}

#[test]
fn cancellation_while_waiting_closes_its_own_request() {
    let Some(bus) = private_bus() else { return };
    let portal = serve(&bus, Mode::Hang, "", 2);
    let started = Instant::now();
    let cancelled = move || started.elapsed() > Duration::from_millis(300);
    assert_eq!(outcome(request_screenshot(Some(&bus.address), &cancelled, NOW)), "cancelled");
    assert!(started.elapsed() < Duration::from_secs(3));
    assert_eq!(portal.world.lock().unwrap().closes, 1);
}

#[test]
fn timeout_closes_the_request_and_fails() {
    let Some(bus) = private_bus() else { return };
    let portal = serve(&bus, Mode::Hang, "", 2);
    let started = Instant::now();
    assert_eq!(outcome(request_screenshot(Some(&bus.address), &|| false, Duration::from_millis(300))), "capture-failed");
    assert!(started.elapsed() < Duration::from_secs(3));
    assert_eq!(portal.world.lock().unwrap().closes, 1);
}

#[test]
fn owner_loss_wrong_handle_and_malformed_response_fail_and_close() {
    let Some(bus) = private_bus() else { return };
    for mode in [Mode::LoseName, Mode::WrongHandle, Mode::BadBody] {
        let portal = serve(&bus, mode, "file:///tmp/x.png", 2);
        assert_eq!(outcome(request_screenshot(Some(&bus.address), &|| false, NOW)), "capture-failed", "{mode:?}");
        assert_eq!(portal.world.lock().unwrap().closes, 1, "{mode:?}");
    }
}

struct FakeChooser {
    results: Vec<&'static str>,
    filters: Arc<Mutex<Vec<String>>>,
    /// The filters' labels and globs, as debug text.
    offered: Arc<Mutex<Vec<String>>>,
}

#[zbus::interface(name = "org.freedesktop.portal.FileChooser")]
impl FakeChooser {
    async fn open_file(
        &self,
        #[zbus(header)] header: Header<'_>,
        #[zbus(connection)] conn: &Connection,
        parent: String,
        title: String,
        options: HashMap<String, OwnedValue>,
    ) -> zbus::fdo::Result<OwnedObjectPath> {
        let Some(Variant::Str(token)) = options.get("handle_token").map(|value| &**value) else { panic!("no token") };
        let sender = header.sender().map(|sender| sender.to_string()).unwrap_or_default();
        let path = format!("{DESKTOP}/request/{}/{token}", sender.trim_start_matches(':').replace('.', "_"));
        self.filters.lock().unwrap().push(format!("{parent}|{title}|{}", options["filters"].value_signature()));
        self.offered.lock().unwrap().push(format!("{:?}", options["filters"]));
        let results = HashMap::from([("uris", Variant::from(self.results.clone()))]);
        conn.emit_signal(Some(sender.as_str()), path.as_str(), REQUEST, "Response", &(0u32, results)).await?;
        Ok(OwnedObjectPath::try_from(path).map_err(zbus::Error::from)?)
    }

    #[zbus(property, name = "version")]
    async fn version(&self) -> u32 {
        1
    }
}

#[test]
fn exactly_one_local_picture_can_be_chosen() {
    let Some(bus) = private_bus() else { return };
    assert_eq!(outcome(request_image(Some(&bus.address), "사진", false, NOW)), "unavailable");
    for (results, expected) in [(vec!["file:///a%20b.png"], "/a b.png"), (vec![], "capture-failed"),
                                (vec!["file:///a", "file:///b"], "capture-failed"), (vec!["https://a/b.png"], "capture-failed")] {
        let filters = Arc::new(Mutex::new(Vec::new()));
        let fake = FakeChooser { results, filters: filters.clone(), offered: Arc::default() };
        let address = bus.address.clone();
        let (ready, started) = mpsc::channel();
        let (stop, stopped) = tokio::sync::oneshot::channel::<()>();
        let thread = thread::spawn(move || {
            tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap().block_on(async move {
                let conn = zbus::connection::Builder::address(address.as_str()).unwrap()
                    .name(PORTAL).unwrap().serve_at(DESKTOP, fake).unwrap().build().await.unwrap();
                ready.send(()).unwrap();
                let _ = stopped.await;
                drop(conn);
            });
        });
        started.recv_timeout(Duration::from_secs(5)).expect("fake portal started");
        assert_eq!(outcome(request_image(Some(&bus.address), "사진", false, NOW)), expected);
        assert_eq!(*filters.lock().unwrap(), ["|사진|a(sa(us))"]);
        let _ = stop.send(());
        thread.join().unwrap();
    }
    let patterns = image_patterns(false);
    assert!(["*.png", "*.PNG", "*.JpEg", "*.webp"].iter().all(|glob| patterns.iter().any(|known| known == glob)));
    assert_eq!((patterns.len(), image_patterns(true).len()), (64, 72));
}

#[test]
fn one_file_of_the_named_kinds_can_be_chosen() {
    let Some(bus) = private_bus() else { return };
    let patterns = case_patterns(&["ovpn", "conf"]);
    assert_eq!(patterns.len(), 32);
    assert_eq!(outcome(request_file(Some(&bus.address), "VPN", "VPN 프로필", &patterns, NOW)), "unavailable");
    let (filters, offered) = (Arc::new(Mutex::new(Vec::new())), Arc::new(Mutex::new(Vec::new())));
    let fake = FakeChooser { results: vec!["file:///home/u/office.ovpn"], filters: filters.clone(), offered: offered.clone() };
    let address = bus.address.clone();
    let (ready, started) = mpsc::channel();
    let (stop, stopped) = tokio::sync::oneshot::channel::<()>();
    let thread = thread::spawn(move || {
        tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap().block_on(async move {
            let conn = zbus::connection::Builder::address(address.as_str()).unwrap()
                .name(PORTAL).unwrap().serve_at(DESKTOP, fake).unwrap().build().await.unwrap();
            ready.send(()).unwrap();
            let _ = stopped.await;
            drop(conn);
        });
    });
    started.recv_timeout(Duration::from_secs(5)).expect("fake portal started");
    assert_eq!(request_file(Some(&bus.address), "VPN", "VPN 프로필", &patterns, NOW).ok(), Some(PathBuf::from("/home/u/office.ovpn")));
    assert_eq!(*filters.lock().unwrap(), ["|VPN|a(sa(us))"]);
    let offered = offered.lock().unwrap().join("");
    for part in ["VPN 프로필", "*.ovpn", "*.OVPN", "*.conf"] { assert!(offered.contains(part), "{part} in {offered}"); }
    assert!(!offered.contains("Images") && !offered.contains("*.png"));
    let _ = stop.send(());
    thread.join().unwrap();
}

#[test]
fn remote_or_malformed_result_uris_are_rejected() {
    let Some(bus) = private_bus() else { return };
    for uri in ["https://example.com/x.png", "file://host/x.png", "file:///x.png?y", "relative.png"] {
        let portal = serve(&bus, Mode::Respond(0), uri, 2);
        assert_eq!(outcome(request_screenshot(Some(&bus.address), &|| false, NOW)), "capture-failed", "{uri}");
        assert_eq!(portal.world.lock().unwrap().closes, 0);
    }
}

#[test]
fn local_uri_matches_the_python_parser() {
    for (uri, path) in [("file:///a/b.png", "/a/b.png"), ("FILE:///a", "/a"), ("file://localhost/a%20b", "/a b"),
                        ("file:/a", "/a"), ("file:///%ED%95%9C", "/한")] {
        assert_eq!(local_uri(uri), Some(PathBuf::from(path)), "{uri}");
    }
    for uri in ["file://host/a", "file:///a?x", "file:///a#x", "file:///a%2", "file:///a%zz", "file:///a%00", "file:///a%ff",
                "file:", "file://", "relative", " file:///a", "file:///a\n", "http:///a", "file:a", "fil", ""] {
        assert_eq!(local_uri(uri), None, "{uri:?}");
    }
    assert!(unique_name(":1.42"));
    for name in ["1.42", ":1", ":1.", ":a.1", ":1.2.3", "org.freedesktop.portal.Desktop"] {
        assert!(!unique_name(name), "{name}");
    }
}

#[test]
fn availability_probe_reads_the_version_without_requesting() {
    let Some(bus) = private_bus() else { return };
    assert!(!screenshot_available(Some(&bus.address)), "no portal on the bus");
    assert!(!screenshot_available(None));
    for (version, expected) in [(1, false), (2, true)] {
        let portal = serve(&bus, Mode::Respond(0), "file:///tmp/x.png", version);
        assert_eq!(screenshot_available(Some(&bus.address)), expected, "version {version}");
        assert!(portal.world.lock().unwrap().calls.is_empty(), "a probe never asks the user");
    }
}
