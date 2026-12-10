// SPDX-License-Identifier: GPL-3.0-or-later
//! Real-socket lifecycle stress and live XKB IPC regressions.
//!
//! Headless has no input injection API. The additional seat-grab test uses
//! real winit host input and must be run explicitly under a private Xvfb:
//! xvfb-run -a -s '-screen 0 1280x800x24 -nolisten tcp' cargo test --locked
//! --manifest-path compositor/Cargo.toml --test protocol_robustness
//! abrupt_client_disconnect_mid_popup_and_toplevel_with_real_seat_grab
//! -- --ignored --exact

#![allow(clippy::expect_used, clippy::unwrap_used)]

use std::{
    fs::{self, File},
    io::Write,
    net::Shutdown,
    os::{
        fd::AsFd,
        unix::{fs::PermissionsExt, net::UnixStream},
    },
    path::PathBuf,
    process::{Child, Command, ExitStatus, Stdio},
    sync::{
        atomic::{AtomicU32, Ordering},
        mpsc,
    },
    thread,
    time::{Duration, Instant},
};

use wayland_client::{
    delegate_noop,
    protocol::{
        wl_buffer::WlBuffer,
        wl_compositor::WlCompositor,
        wl_keyboard::{self, WlKeyboard},
        wl_registry::{self, WlRegistry},
        wl_seat::{self, WlSeat},
        wl_shm::{self, WlShm},
        wl_shm_pool::WlShmPool,
        wl_surface::WlSurface,
    },
    Connection, Dispatch, EventQueue, QueueHandle, WEnum,
};
use wayland_protocols::xdg::shell::client::{
    xdg_popup::{self, XdgPopup},
    xdg_positioner::{self, XdgPositioner},
    xdg_surface::{self, XdgSurface},
    xdg_toplevel::XdgToplevel,
    xdg_wm_base::{self, XdgWmBase},
};

const TIMEOUT: Duration = Duration::from_secs(10);
const CLIENT_LIFETIME: Duration = Duration::from_secs(30);
const SOCKET: &str = "wayland-robustness";
static NEXT_ID: AtomicU32 = AtomicU32::new(0);

/// Kill on unwind, including when a CLI subprocess or startup stalls.
struct Process(Child);

impl Process {
    fn wait_until(&mut self, deadline: Instant) -> ExitStatus {
        loop {
            if let Some(status) = self.0.try_wait().expect("poll child") {
                return status;
            }
            assert!(Instant::now() < deadline, "child {} timed out", self.0.id());
            thread::sleep(Duration::from_millis(10));
        }
    }
}

impl Drop for Process {
    fn drop(&mut self) {
        let _ = self.0.kill();
        // Do not call an unbounded wait(), even during panic cleanup.
        let deadline = Instant::now() + TIMEOUT;
        while Instant::now() < deadline {
            match self.0.try_wait() {
                Ok(Some(_)) | Err(_) => break,
                Ok(None) => thread::sleep(Duration::from_millis(10)),
            }
        }
    }
}

struct Compositor {
    process: Process,
    root: PathBuf,
}

impl Compositor {
    fn start(backend: &str) -> Self {
        let root = std::env::temp_dir().join(format!(
            "mm-robustness-{}-{}",
            std::process::id(),
            NEXT_ID.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&root).expect("unique runtime directory");
        fs::set_permissions(&root, fs::Permissions::from_mode(0o700)).unwrap();
        let config = root.join("compositor.toml");
        fs::write(
            &config,
            "window_animation_ms = 0\n[keyboard]\nlayout = \"us,de\"\n",
        )
        .unwrap();
        let log = File::create(root.join("compositor.log")).unwrap();
        let mut command = Command::new(env!("CARGO_BIN_EXE_marshmallow-compositor"));
        command
            .args(["--backend", backend, "--no-autostart", "--socket", SOCKET])
            .arg("--config")
            .arg(config)
            .env("XDG_RUNTIME_DIR", &root)
            .env("XDG_CONFIG_HOME", &root)
            .env("LIBGL_ALWAYS_SOFTWARE", "1")
            .env("LC_ALL", "C")
            .env_remove("WAYLAND_DISPLAY")
            .env_remove("WAYLAND_SOCKET")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::from(log));
        if backend == "headless" {
            command.env_remove("DISPLAY");
        }
        let mut server = Self {
            process: Process(command.spawn().expect("spawn compositor")),
            root,
        };
        let deadline = Instant::now() + TIMEOUT;
        while !server.root.join(SOCKET).exists()
            || !server
                .root
                .join(format!("marshmallow-compositor-{SOCKET}.sock"))
                .exists()
        {
            server.assert_alive();
            assert!(
                Instant::now() < deadline,
                "server startup timed out: {}",
                server.log()
            );
            thread::sleep(Duration::from_millis(10));
        }
        server
    }

    fn log(&self) -> String {
        fs::read_to_string(self.root.join("compositor.log")).unwrap_or_default()
    }

    fn assert_alive(&mut self) {
        assert!(
            self.process.0.try_wait().unwrap().is_none(),
            "compositor exited: {}",
            self.log()
        );
    }

    fn msg(&mut self, args: &[&str]) -> String {
        self.assert_alive();
        let mut command = Command::new(env!("CARGO_BIN_EXE_marshmallow-compositor"));
        command
            .arg("msg")
            .args(args)
            .env("XDG_RUNTIME_DIR", &self.root)
            .env("WAYLAND_DISPLAY", SOCKET)
            .env_remove("WAYLAND_SOCKET");
        let reply = self.run_command(command);
        assert!(
            reply.contains("\"ok\":true"),
            "IPC {args:?} failed: {reply}"
        );
        reply
    }

    // Files avoid pipe backpressure; try_wait provides a deadline before reading.
    fn run_command(&self, mut command: Command) -> String {
        let id = NEXT_ID.fetch_add(1, Ordering::Relaxed);
        let stdout = self.root.join(format!("command-{id}.out"));
        let stderr = self.root.join(format!("command-{id}.err"));
        command
            .stdin(Stdio::null())
            .stdout(Stdio::from(File::create(&stdout).unwrap()))
            .stderr(Stdio::from(File::create(&stderr).unwrap()));
        let mut process = Process(command.spawn().expect("spawn bounded command"));
        let status = process.wait_until(Instant::now() + TIMEOUT);
        assert!(
            status.success(),
            "command failed ({status}): {}\n{}",
            fs::read_to_string(stderr).unwrap(),
            self.log()
        );
        fs::read_to_string(stdout).unwrap()
    }

    fn wait_status(&mut self, what: &str, done: impl Fn(&str) -> bool) -> String {
        let deadline = Instant::now() + TIMEOUT;
        loop {
            let status = self.msg(&["status"]);
            if done(&status) {
                return status;
            }
            assert!(
                Instant::now() < deadline,
                "{what}: last status {status}\n{}",
                self.log()
            );
            thread::sleep(Duration::from_millis(10));
        }
    }

    fn connect(&self) -> Client {
        Client::connect(
            UnixStream::connect(self.root.join(SOCKET)).expect("connect real socket"),
            self.root.clone(),
        )
    }
}

impl Drop for Compositor {
    fn drop(&mut self) {
        let _ = self.process.0.kill();
        // Reap before removing files so the child cannot recreate them.
        let deadline = Instant::now() + TIMEOUT;
        while Instant::now() < deadline {
            match self.process.0.try_wait() {
                Ok(Some(_)) | Err(_) => break,
                Ok(None) => thread::sleep(Duration::from_millis(10)),
            }
        }
        let _ = fs::remove_dir_all(&self.root);
    }
}

/// A wall-clock deadline on the socket itself also bounds libwayland's internal
/// blocking poll in roundtrip(). SO_RCVTIMEO alone would not bound that poll.
struct SocketDeadline {
    cancel: mpsc::Sender<()>,
    socket: UnixStream,
}

impl SocketDeadline {
    fn new(stream: UnixStream) -> Self {
        let (cancel, receiver) = mpsc::channel();
        let socket = stream.try_clone().unwrap();
        let _worker = thread::spawn(move || {
            if matches!(
                receiver.recv_timeout(CLIENT_LIFETIME),
                Err(mpsc::RecvTimeoutError::Timeout)
            ) {
                let _ = stream.shutdown(Shutdown::Both);
            }
        });
        Self { cancel, socket }
    }
}

impl Drop for SocketDeadline {
    fn drop(&mut self) {
        let _ = self.socket.shutdown(Shutdown::Both);
        let _ = self.cancel.send(());
    }
}

struct Client {
    connection: Connection,
    queue: EventQueue<ClientState>,
    state: ClientState,
    root: PathBuf,
    // Kept until all client proxies/queue are dropped, not just connect().
    _deadline: SocketDeadline,
}

impl Client {
    fn connect(stream: UnixStream, root: PathBuf) -> Self {
        let deadline = SocketDeadline::new(stream.try_clone().unwrap());
        let connection = Connection::from_socket(stream).expect("Wayland connection");
        let queue = connection.new_event_queue();
        let _registry = connection.display().get_registry(&queue.handle(), ());
        let mut client = Self {
            connection,
            queue,
            state: ClientState::default(),
            root,
            _deadline: deadline,
        };
        client.sync();
        client.sync();
        assert!(
            client.state.compositor.is_some()
                && client.state.shm.is_some()
                && client.state.wm.is_some()
        );
        client
    }

    fn sync(&mut self) {
        self.queue
            .roundtrip(&mut self.state)
            .expect("bounded Wayland roundtrip");
    }

    fn wait(&mut self, what: &str, done: impl Fn(&ClientState) -> bool) {
        let deadline = Instant::now() + TIMEOUT;
        while !done(&self.state) {
            assert!(Instant::now() < deadline, "timed out waiting for {what}");
            self.sync();
            thread::sleep(Duration::from_millis(5));
        }
    }

    fn toplevel(&self, title: &str) -> Toplevel {
        let qh = self.queue.handle();
        let surface = self
            .state
            .compositor
            .as_ref()
            .unwrap()
            .create_surface(&qh, ());
        let xdg = self
            .state
            .wm
            .as_ref()
            .unwrap()
            .get_xdg_surface(&surface, &qh, ());
        let role = xdg.get_toplevel(&qh, ());
        role.set_title(title.to_owned());
        role.set_app_id(title.to_owned());
        surface.commit();
        Toplevel { surface, xdg, role }
    }

    fn map(&mut self, surface: &WlSurface, xdg: &XdgSurface, size: (i32, i32)) -> WlBuffer {
        self.wait("surface-specific initial configure", |s| {
            s.configured.contains(xdg)
        });
        let buffer = self.buffer(size);
        surface.attach(Some(&buffer), 0, 0);
        surface.damage_buffer(0, 0, size.0, size.1);
        surface.commit();
        buffer
    }

    fn buffer(&self, (width, height): (i32, i32)) -> WlBuffer {
        let path = self
            .root
            .join(format!("shm-{}", NEXT_ID.fetch_add(1, Ordering::Relaxed)));
        let mut file = File::options()
            .read(true)
            .write(true)
            .create_new(true)
            .open(&path)
            .unwrap();
        fs::remove_file(path).unwrap();
        let size = width * height * 4;
        let pixels: Vec<_> = 0xff_36_75_a9_u32
            .to_ne_bytes()
            .into_iter()
            .cycle()
            .take(size as usize)
            .collect();
        file.write_all(&pixels).unwrap();
        let qh = self.queue.handle();
        let pool = self
            .state
            .shm
            .as_ref()
            .unwrap()
            .create_pool(file.as_fd(), size, &qh, ());
        let buffer = pool.create_buffer(
            0,
            width,
            height,
            width * 4,
            wl_shm::Format::Argb8888,
            &qh,
            (),
        );
        pool.destroy();
        buffer
    }
}

struct Toplevel {
    surface: WlSurface,
    xdg: XdgSurface,
    role: XdgToplevel,
}

impl Toplevel {
    fn destroy(&self) {
        self.role.destroy();
        self.xdg.destroy();
        self.surface.destroy();
    }
}

#[derive(Default)]
struct ClientState {
    compositor: Option<WlCompositor>,
    shm: Option<WlShm>,
    wm: Option<XdgWmBase>,
    seat: Option<WlSeat>,
    keyboard: Option<WlKeyboard>,
    configured: Vec<XdgSurface>,
    keyboard_focus: Option<WlSurface>,
    keyboard_enter_serial: Option<u32>,
    key_serial: Option<u32>,
    dismissed_popups: Vec<XdgPopup>,
    popup_geometry: Option<(i32, i32, i32, i32)>,
    layout_group: Option<u32>,
}

impl Dispatch<WlRegistry, ()> for ClientState {
    fn event(
        s: &mut Self,
        registry: &WlRegistry,
        event: wl_registry::Event,
        _: &(),
        _: &Connection,
        qh: &QueueHandle<Self>,
    ) {
        if let wl_registry::Event::Global {
            name,
            interface,
            version,
        } = event
        {
            match interface.as_str() {
                "wl_compositor" => s.compositor = Some(registry.bind(name, version.min(5), qh, ())),
                "wl_shm" => s.shm = Some(registry.bind(name, 1, qh, ())),
                "xdg_wm_base" => s.wm = Some(registry.bind(name, version.min(6), qh, ())),
                "wl_seat" => s.seat = Some(registry.bind(name, version.min(7), qh, ())),
                _ => {}
            }
        }
    }
}

impl Dispatch<WlSeat, ()> for ClientState {
    fn event(
        s: &mut Self,
        seat: &WlSeat,
        event: wl_seat::Event,
        _: &(),
        _: &Connection,
        qh: &QueueHandle<Self>,
    ) {
        if let wl_seat::Event::Capabilities {
            capabilities: WEnum::Value(caps),
        } = event
        {
            if caps.contains(wl_seat::Capability::Keyboard) && s.keyboard.is_none() {
                s.keyboard = Some(seat.get_keyboard(qh, ()));
            }
        }
    }
}

impl Dispatch<WlKeyboard, ()> for ClientState {
    fn event(
        s: &mut Self,
        _: &WlKeyboard,
        event: wl_keyboard::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match event {
            wl_keyboard::Event::Enter {
                surface, serial, ..
            } => {
                s.keyboard_focus = Some(surface);
                s.keyboard_enter_serial = Some(serial);
            }
            wl_keyboard::Event::Leave { .. } => s.keyboard_focus = None,
            wl_keyboard::Event::Key {
                serial,
                state: WEnum::Value(wl_keyboard::KeyState::Pressed),
                ..
            } => s.key_serial = Some(serial),
            wl_keyboard::Event::Modifiers { group, .. } => s.layout_group = Some(group),
            // Close the supplied keymap fd immediately; no mapping/unsafe needed.
            wl_keyboard::Event::Keymap { fd, .. } => drop(fd),
            _ => {}
        }
    }
}

impl Dispatch<XdgWmBase, ()> for ClientState {
    fn event(
        _: &mut Self,
        wm: &XdgWmBase,
        event: xdg_wm_base::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let xdg_wm_base::Event::Ping { serial } = event {
            wm.pong(serial);
        }
    }
}

impl Dispatch<XdgSurface, ()> for ClientState {
    fn event(
        s: &mut Self,
        xdg: &XdgSurface,
        event: xdg_surface::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let xdg_surface::Event::Configure { serial } = event {
            xdg.ack_configure(serial);
            if !s.configured.contains(xdg) {
                s.configured.push(xdg.clone());
            }
        }
    }
}

impl Dispatch<XdgPopup, ()> for ClientState {
    fn event(
        s: &mut Self,
        popup: &XdgPopup,
        event: xdg_popup::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match event {
            xdg_popup::Event::Configure {
                x,
                y,
                width,
                height,
            } => s.popup_geometry = Some((x, y, width, height)),
            xdg_popup::Event::PopupDone => s.dismissed_popups.push(popup.clone()),
            _ => {}
        }
    }
}

delegate_noop!(ClientState: ignore WlCompositor);
delegate_noop!(ClientState: ignore WlShm);
delegate_noop!(ClientState: ignore WlShmPool);
delegate_noop!(ClientState: ignore WlBuffer);
delegate_noop!(ClientState: ignore WlSurface);
delegate_noop!(ClientState: ignore XdgToplevel);
delegate_noop!(ClientState: ignore XdgPositioner);

// Fields asserted here have deliberately simple ASCII values; reject a numeric
// prefix match (e.g. 2 must not match 20) without adding a JSON parser dependency.
fn number_field(json: &str, key: &str) -> Option<usize> {
    let rest = json.split_once(&format!("\"{key}\":"))?.1.trim_start();
    let end = rest.find(|c: char| !c.is_ascii_digit())?;
    rest[..end].parse().ok()
}

fn string_field<'a>(json: &'a str, key: &str) -> Option<&'a str> {
    json.split_once(&format!("\"{key}\":\""))?
        .1
        .split('"')
        .next()
}

#[test]
fn rapid_toplevel_burst_open_unmap_destroy_keeps_compositor_healthy() {
    let mut compositor = Compositor::start("headless");
    let mut client = compositor.connect();
    // Queue the entire creation burst before waiting for any configure.
    let windows: Vec<_> = (0..20)
        .map(|i| client.toplevel(&format!("burst-{i}")))
        .collect();
    client.wait("all twenty initial configures", |s| {
        s.configured.len() == 20
    });
    let buffers: Vec<_> = windows
        .iter()
        .map(|w| client.map(&w.surface, &w.xdg, (160, 120)))
        .collect();
    client.sync();
    compositor.wait_status("twenty mapped windows", |s| {
        number_field(s, "window_count") == Some(20)
    });
    let listing = compositor.msg(&["windows"]);
    for i in 0..20 {
        assert!(
            listing.contains(&format!("\"title\":\"burst-{i}\"")),
            "{listing}"
        );
    }

    for window in windows.iter().step_by(2) {
        window.surface.attach(None, 0, 0);
        window.surface.commit();
    }
    client.sync();
    compositor.wait_status("half the windows unmapped", |s| {
        number_field(s, "window_count") == Some(10)
    });
    // Destroy unmapped roles first in reverse order, then still-mapped roles.
    for index in (0..20)
        .rev()
        .filter(|i| i % 2 == 0)
        .chain((0..20).rev().filter(|i| i % 2 == 1))
    {
        windows[index].destroy();
    }
    for buffer in buffers {
        buffer.destroy();
    }
    client.sync();
    compositor.wait_status("all burst windows pruned", |s| {
        number_field(s, "window_count") == Some(0)
    });
    assert!(compositor.msg(&["windows"]).contains("\"windows\":[]"));
}

fn disconnect_popup_client(
    compositor: &mut Compositor,
    grab_serial: impl FnOnce(&Compositor, &mut Client) -> Option<u32>,
) {
    {
        let mut first = compositor.connect();
        let parent = first.toplevel("client-a");
        let _parent_buffer = first.map(&parent.surface, &parent.xdg, (320, 240));
        first.wait("client A focused", |s| {
            s.keyboard_focus.as_ref() == Some(&parent.surface)
        });
        compositor.wait_status("client A mapped", |s| {
            number_field(s, "window_count") == Some(1)
        });
        let serial = grab_serial(compositor, &mut first);
        let qh = first.queue.handle();
        let wm = first.state.wm.as_ref().unwrap();
        let positioner = wm.create_positioner(&qh, ());
        positioner.set_size(100, 80);
        positioner.set_anchor_rect(10, 10, 20, 20);
        positioner.set_anchor(xdg_positioner::Anchor::BottomRight);
        positioner.set_gravity(xdg_positioner::Gravity::BottomRight);
        let surface = first
            .state
            .compositor
            .as_ref()
            .unwrap()
            .create_surface(&qh, ());
        let xdg = wm.get_xdg_surface(&surface, &qh, ());
        let popup = xdg.get_popup(Some(&parent.xdg), &positioner, &qh, ());
        if let Some(serial) = serial {
            popup.grab(first.state.seat.as_ref().unwrap(), serial);
        }
        surface.commit();
        let _popup_buffer = first.map(&surface, &xdg, (100, 80));
        first.sync();
        assert!(
            first.state.popup_geometry.is_some(),
            "popup configured before disconnect"
        );
        assert!(
            !first.state.dismissed_popups.contains(&popup),
            "popup grab must not be rejected/dismissed"
        );
        if serial.is_some() {
            first.wait("accepted popup keyboard grab", |s| {
                s.keyboard_focus.as_ref() == Some(&surface)
            });
        } else {
            // Headless cannot mint genuine input authority. Keep the first
            // popup mapped and exercise a real (correctly refused) grab request
            // on a second popup before disconnecting all live objects.
            let rejected_surface = first
                .state
                .compositor
                .as_ref()
                .unwrap()
                .create_surface(&qh, ());
            let rejected_xdg =
                first
                    .state
                    .wm
                    .as_ref()
                    .unwrap()
                    .get_xdg_surface(&rejected_surface, &qh, ());
            let rejected_popup = rejected_xdg.get_popup(Some(&xdg), &positioner, &qh, ());
            rejected_popup.grab(
                first.state.seat.as_ref().unwrap(),
                first
                    .state
                    .keyboard_enter_serial
                    .expect("parent keyboard enter serial"),
            );
            rejected_surface.commit();
            first.wait("untrusted popup grab refused", |s| {
                s.dismissed_popups.contains(&rejected_popup)
            });
            assert!(
                !first.state.dismissed_popups.contains(&popup),
                "rejection must preserve the mapped parent popup"
            );
        }
        // Force EOF while every live protocol object still exists. No destroy
        // request is sent, and the next client connects without a grace sleep.
        first.connection.flush().unwrap();
        drop(first);
    }
    let mut second = compositor.connect();
    let survivor = second.toplevel("client-b");
    let _buffer = second.map(&survivor.surface, &survivor.xdg, (240, 180));
    second.wait("client B receives keyboard focus", |s| {
        s.keyboard_focus.as_ref() == Some(&survivor.surface)
    });
    compositor.wait_status("only client B survives and owns focus", |s| {
        number_field(s, "window_count") == Some(1)
            && string_field(s, "focused_app_id") == Some("client-b")
            && string_field(s, "focused_title") == Some("client-b")
    });
    let listing = compositor.msg(&["windows"]);
    assert!(listing.contains("\"title\":\"client-b\""), "{listing}");
    assert!(
        !listing.contains("client-a"),
        "disconnected client's window leaked: {listing}"
    );
    survivor.destroy();
    second.sync();
    compositor.wait_status("survivor destroyed", |s| {
        number_field(s, "window_count") == Some(0)
    });
    assert!(compositor.msg(&["windows"]).contains("\"windows\":[]"));
}

#[test]
fn abrupt_client_disconnect_mid_popup_and_toplevel_does_not_crash_compositor() {
    let mut compositor = Compositor::start("headless");
    disconnect_popup_client(&mut compositor, |_, _| None);
}

#[test]
#[ignore = "requires private Xvfb, Mesa software GLES and xdotool for a genuine seat input serial"]
fn abrupt_client_disconnect_mid_popup_and_toplevel_with_real_seat_grab() {
    assert!(std::env::var("DISPLAY").unwrap().starts_with(':'));
    let mut compositor = Compositor::start("winit");
    disconnect_popup_client(&mut compositor, |compositor, client| {
        let mut search = Command::new("xdotool");
        search.args([
            "search",
            "--sync",
            "--onlyvisible",
            "--name",
            "^Marshmallow compositor \\(nested\\)$",
        ]);
        let host = compositor.run_command(search).trim().to_owned();
        assert!(
            !host.contains('\n'),
            "expected one nested compositor on private Xvfb"
        );
        let mut focus = Command::new("xdotool");
        focus.args(["windowfocus", "--sync", &host]);
        compositor.run_command(focus);
        let mut key = Command::new("xdotool");
        key.args(["key", "F6"]);
        compositor.run_command(key);
        client.wait("real seat key press serial", |s| s.key_serial.is_some());
        client.state.key_serial
    });
}

#[test]
fn switch_keyboard_layout_cycles_live_xkb_layout_over_ipc() {
    let mut compositor = Compositor::start("headless");
    let mut client = compositor.connect();
    let window = client.toplevel("layout-observer");
    let _buffer = client.map(&window.surface, &window.xdg, (240, 180));
    client.wait("initial US layout delivered to focused keyboard", |s| {
        s.keyboard_focus.as_ref() == Some(&window.surface) && s.layout_group == Some(0)
    });
    let initial = compositor.msg(&["status"]);
    let us = string_field(&initial, "keyboard_layout")
        .expect("status keyboard_layout is a string")
        .to_owned();
    assert!(
        us.contains("English") && us.contains("US"),
        "unexpected us layout: {initial}"
    );
    compositor.msg(&["action", "switch-keyboard-layout"]);
    let german = compositor.msg(&["status"]);
    let de = string_field(&german, "keyboard_layout").expect("German layout name");
    assert!(de.contains("German"), "unexpected de layout: {german}");
    assert_ne!(us, de);
    // Status alone could be stale or fabricated: verify the live wl_keyboard
    // modifiers group as well, without recreating/reloading the client/keymap.
    client.wait("live German XKB group", |s| s.layout_group == Some(1));
    compositor.msg(&["action", "switch-keyboard-layout"]);
    let wrapped = compositor.msg(&["status"]);
    assert_eq!(
        string_field(&wrapped, "keyboard_layout"),
        Some(us.as_str()),
        "{wrapped}"
    );
    client.wait("live XKB group wraps to US", |s| s.layout_group == Some(0));
}

#[test]
fn positioner_slides_far_outside_popup_back_inside_output_bounds() {
    let mut compositor = Compositor::start("headless");
    let mut client = compositor.connect();
    let parent = client.toplevel("positioner-parent");
    let _parent_buffer = client.map(&parent.surface, &parent.xdg, (320, 240));
    client.wait("positioner parent focused", |s| {
        s.keyboard_focus.as_ref() == Some(&parent.surface)
    });
    let windows = compositor.msg(&["windows"]);
    let parent_x = i64::try_from(number_field(&windows, "x").unwrap()).unwrap();
    let parent_y = i64::try_from(number_field(&windows, "y").unwrap()).unwrap();
    let outputs = compositor.msg(&["outputs"]);
    let output_width = i64::try_from(number_field(&outputs, "width").unwrap()).unwrap();
    let output_height = i64::try_from(number_field(&outputs, "height").unwrap()).unwrap();
    let qh = client.queue.handle();
    let wm = client.state.wm.as_ref().unwrap();
    let positioner = wm.create_positioner(&qh, ());
    positioner.set_size(180, 100);
    positioner.set_anchor_rect(310, 230, 10, 10);
    positioner.set_anchor(xdg_positioner::Anchor::BottomRight);
    positioner.set_gravity(xdg_positioner::Gravity::BottomRight);
    positioner.set_offset(10_000, 10_000);
    positioner.set_constraint_adjustment(
        xdg_positioner::ConstraintAdjustment::SlideX | xdg_positioner::ConstraintAdjustment::SlideY,
    );
    let surface = client
        .state
        .compositor
        .as_ref()
        .unwrap()
        .create_surface(&qh, ());
    let xdg = wm.get_xdg_surface(&surface, &qh, ());
    let popup = xdg.get_popup(Some(&parent.xdg), &positioner, &qh, ());
    surface.commit();
    let _popup_buffer = client.map(&surface, &xdg, (180, 100));
    client.sync();
    let (x, y, width, height) = client.state.popup_geometry.expect("positioner configure");
    assert_eq!(
        (width, height),
        (180, 100),
        "sliding must preserve popup size"
    );
    let global_x = parent_x + i64::from(x);
    let global_y = parent_y + i64::from(y);
    assert!(
        global_x >= 0 && global_x + i64::from(width) <= output_width,
        "popup horizontal bounds escaped output: {global_x}+{width}/{output_width}"
    );
    assert!(
        global_y >= 0 && global_y + i64::from(height) <= output_height,
        "popup vertical bounds escaped output: {global_y}+{height}/{output_height}"
    );
    assert!(!client.state.dismissed_popups.contains(&popup));
    popup.destroy();
    xdg.destroy();
    surface.destroy();
    positioner.destroy();
    parent.destroy();
    client.sync();
    compositor.wait_status("positioner windows cleaned up", |s| {
        number_field(s, "window_count") == Some(0)
    });
}
