// SPDX-License-Identifier: GPL-3.0-or-later
//! A keyboard and a mouse through real evdev devices, udev and libinput in
//! the two-screen guest. The devices are uinput fakes made by
//! `tests/uinput-devices.py`; the compositor finds them with `--input-auto`.
//! One client has a window, which holds the keyboard focus, and later covers
//! each display with one overlay layer surface, so the pointer's
//! surface-local coordinates are the display's logical coordinates.
//!
//! One setting is the test's own and not a login session's default:
//! `[input] accel_profile = "flat"` makes libinput pass mouse motion on one
//! to one, so positions can be computed.
//!
//! The cursor is not checked. In this guest the compositor finds no cursor
//! plane for either CRTC and draws its software cursor: the kernel does not
//! list virtio-gpu's cursor planes for an atomic client that has not declared
//! cursor hotspot support. See compositor/NATIVE-TWO-SCREENS-VM.ko.md.

use std::{
    io::{BufRead as _, BufReader},
    process::ChildStdin,
    sync::mpsc::{self, Receiver},
};

use wayland_client::protocol::{
    wl_callback::{self, WlCallback},
    wl_keyboard::{self, WlKeyboard},
    wl_pointer::{self, WlPointer},
    wl_seat::{self, WlSeat},
};

use super::*;

// A child module, so that the touchpad test can use this file's client, rig
// and helper process.
#[path = "touchpad.rs"]
mod touchpad;

const UINPUT_HELPER: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/uinput-devices.py");
/// The compositor's log line for a libinput device it took in; the line
/// ends with `device=<event node>`.
const CONNECTED: &str = "native input device connected";
// evdev codes, as wl_keyboard.key and wl_pointer.button carry them.
const KEY_A: u32 = 30;
const KEY_LEFTSHIFT: u32 = 42;
const KEY_B: u32 = 48;
const KEY_RIGHTSHIFT: u32 = 54;
const KEY_LEFTALT: u32 = 56;
const KEY_LEFTMETA: u32 = 125;
const BTN_LEFT: u32 = 0x110;
const BTN_RIGHT: u32 = 0x111;
const BTN_MIDDLE: u32 = 0x112;
/// Shift in wl_keyboard.modifiers: xkb numbers the eight real modifiers in a
/// fixed order and Shift is the first.
const SHIFT: u32 = 1;
/// The compositor keeps the pointer this far inside the far edges of an
/// output (`clamp_pointer`).
const EDGE: f64 = 1.0 / 1024.0;
/// Logical pixels a pointer position may differ from the computed one:
/// wl_fixed has 1/256 px steps.
const TOLERANCE: f64 = 0.01;

/// The uinput helper as a child process: one command per line on stdin, one
/// JSON acknowledgement per line on stdout. Quitting destroys its devices.
struct FakeDevices {
    child: Child,
    stdin: Option<ChildStdin>,
    lines: Receiver<String>,
    /// Event node ("event7") of each device, by the key commands use.
    nodes: BTreeMap<String, String>,
}

impl FakeDevices {
    fn start(devices: &[&str]) -> Self {
        let mut child = Command::new("python3")
            .arg(UINPUT_HELPER)
            .args(devices)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .expect("start the uinput helper");
        let stdout = child.stdout.take().expect("uinput helper stdout");
        let (sender, lines) = mpsc::channel();
        thread::spawn(move || {
            for line in BufReader::new(stdout).lines() {
                let Ok(line) = line else { break };
                eprintln!("uinput: {line}");
                if sender.send(line).is_err() {
                    break;
                }
            }
        });
        let stdin = child.stdin.take();
        let mut fake = Self {
            child,
            stdin,
            lines,
            nodes: BTreeMap::new(),
        };
        fake.expect("\"event\": \"ready\"", "the devices to be ready");
        assert_eq!(
            fake.nodes.len(),
            devices.len(),
            "the uinput helper did not report every device node"
        );
        fake
    }

    fn expect(&mut self, needle: &str, what: &str) {
        let deadline = Instant::now() + TIMEOUT;
        loop {
            let left = deadline.saturating_duration_since(Instant::now());
            let line = match self.lines.recv_timeout(left) {
                Ok(line) => line,
                Err(err) => panic!("uinput helper: no answer for {what}: {err}"),
            };
            if line.contains("\"event\": \"error\"") {
                panic!("uinput helper failed while waiting for {what}: {line}");
            }
            if line.contains("\"event\": \"created\"") {
                let key = json_string(&line, "key").expect("device key");
                let node = json_string(&line, "devnode").expect("device node");
                let node = node.rsplit('/').next().unwrap_or_default().to_owned();
                self.nodes.insert(key, node);
            }
            if line.contains(needle) {
                return;
            }
        }
    }

    /// Runs one helper command and waits for its acknowledgement.
    fn run(&mut self, command: &str) {
        let stdin = self.stdin.as_mut().expect("uinput helper stdin");
        writeln!(stdin, "{command}").expect("send uinput command");
        stdin.flush().expect("flush uinput command");
        self.expect("\"event\": \"ok\"", command);
    }

    /// Ends the helper, which destroys its devices, and waits for it.
    fn finish(&mut self) -> Option<std::process::ExitStatus> {
        if let Some(mut stdin) = self.stdin.take() {
            let _ = writeln!(stdin, "quit");
        }
        let deadline = Instant::now() + TIMEOUT;
        loop {
            match self.child.try_wait() {
                Ok(Some(status)) => return Some(status),
                Ok(None) if Instant::now() < deadline => thread::sleep(Duration::from_millis(10)),
                _ => {
                    let _ = self.child.kill();
                    let _ = self.child.wait();
                    return None;
                }
            }
        }
    }
}

impl Drop for FakeDevices {
    fn drop(&mut self) {
        if self.stdin.is_some() {
            self.finish();
        }
    }
}

/// The string value of `"field": "..."` in one line of the helper's output.
fn json_string(line: &str, field: &str) -> Option<String> {
    let key = format!("\"{field}\": \"");
    let start = line.find(&key)? + key.len();
    let len = line[start..].find('"')?;
    Some(line[start..start + len].to_owned())
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Kbd {
    Enter,
    Leave,
    Key { key: u32, pressed: bool },
    Modifiers { depressed: u32 },
}

#[derive(Debug, Clone, Copy, PartialEq)]
enum Ptr {
    Enter {
        surface: u32,
    },
    Leave {
        surface: u32,
    },
    Button {
        button: u32,
        pressed: bool,
    },
    /// wl_pointer.axis on the vertical axis.
    Scroll(f64),
}

#[derive(Default)]
struct SeatClient {
    shm_dir: PathBuf,
    compositor: Option<WlCompositor>,
    shm: Option<WlShm>,
    wm_base: Option<XdgWmBase>,
    layer_shell: Option<ZwlrLayerShellV1>,
    keyboard: Option<WlKeyboard>,
    pointer: Option<WlPointer>,
    /// wl_output proxies by registry name; names and modes by proxy id.
    outputs: BTreeMap<u32, WlOutput>,
    output_names: BTreeMap<u32, String>,
    output_modes: BTreeMap<u32, (i32, i32)>,
    /// Outputs each surface (by protocol id) has entered and not left.
    surface_outputs: BTreeMap<u32, BTreeSet<u32>>,
    xdg_configured: bool,
    /// Latest configure (serial, width, height) by layer role protocol id.
    layer_configures: BTreeMap<u32, (u32, u32, u32)>,
    frames_done: BTreeSet<u32>,
    /// The surface that has the keyboard focus, if it is one of this client.
    keyboard_focus: Option<u32>,
    /// Keyboard events since the current step began, and all of them.
    keyboard_events: Vec<Kbd>,
    keyboard_log: Vec<Kbd>,
    /// The surface under the pointer and the pointer's position on it.
    pointer_at: Option<(u32, f64, f64)>,
    pointer_events: Vec<Ptr>,
}

impl SeatClient {
    /// Protocol id of the wl_output named `name`.
    fn output_id(&self, name: &str) -> u32 {
        *self
            .output_names
            .iter()
            .find(|(_, value)| value.as_str() == name)
            .unwrap_or_else(|| panic!("no wl_output named {name}: {:?}", self.output_names))
            .0
    }

    fn on_outputs(&self, surface: u32) -> BTreeSet<u32> {
        self.surface_outputs
            .get(&surface)
            .cloned()
            .unwrap_or_default()
    }

    fn buffer(&self, qh: &QueueHandle<Self>, width: i32, height: i32) -> WlBuffer {
        let stride = width * 4;
        let size = stride * height;
        let path = self.shm_dir.join(format!(
            "seat-buffer-{}",
            NEXT_ID.fetch_add(1, Ordering::SeqCst)
        ));
        let mut file = File::options()
            .create(true)
            .truncate(true)
            .read(true)
            .write(true)
            .open(&path)
            .expect("create shm file");
        file.write_all(&vec![0x40; size as usize])
            .expect("fill shm file");
        let _ = fs::remove_file(&path);
        let shm = self.shm.as_ref().expect("compositor advertises wl_shm");
        let pool = shm.create_pool(file.as_fd(), size, qh, ());
        let buffer = pool.create_buffer(0, width, height, stride, wl_shm::Format::Argb8888, qh, ());
        pool.destroy();
        buffer
    }
}

/// A layer surface covering one output.
struct Cover {
    surface: WlSurface,
    role: ZwlrLayerSurfaceV1,
}

impl Cover {
    fn id(&self) -> u32 {
        self.surface.id().protocol_id()
    }

    fn destroy(self) {
        self.role.destroy();
        self.surface.destroy();
    }
}

/// One display: its mode in pixels, which is also its logical size here,
/// and the surface covering it.
struct Screen {
    mode: (i32, i32),
    cover: Cover,
}

/// The client, its queue and the compositor log, for waiting on either.
struct Rig {
    queue: EventQueue<SeatClient>,
    client: SeatClient,
    log: PathBuf,
}

impl Rig {
    fn wait(&mut self, what: &str, done: impl Fn(&SeatClient) -> bool) {
        let deadline = Instant::now() + TIMEOUT;
        while !done(&self.client) {
            assert!(
                Instant::now() < deadline,
                "timed out waiting for {what}; keyboard events {:?}, pointer at {:?}, pointer events {:?}",
                self.client.keyboard_events,
                self.client.pointer_at,
                self.client.pointer_events
            );
            self.queue.roundtrip(&mut self.client).expect("roundtrip");
            thread::sleep(Duration::from_millis(5));
        }
    }

    /// Lines of the compositor log that contain `needle`.
    fn log_lines(&self, needle: &str) -> Vec<String> {
        fs::read_to_string(&self.log)
            .unwrap_or_default()
            .lines()
            .filter(|line| line.contains(needle))
            .map(str::to_owned)
            .collect()
    }

    fn wait_for_log_line(&mut self, needle: &str) {
        let deadline = Instant::now() + TIMEOUT;
        while self.log_lines(needle).is_empty() {
            assert!(
                Instant::now() < deadline,
                "timed out waiting for the compositor log line {needle:?}"
            );
            self.queue.roundtrip(&mut self.client).expect("roundtrip");
            thread::sleep(Duration::from_millis(20));
        }
    }

    /// How many input devices the compositor has announced so far.
    fn announced(&self) -> usize {
        self.log_lines(CONNECTED).len()
    }

    /// Waits until the compositor announced the device on event node `node`
    /// after its first `seen` announcements. The node alone does not tell
    /// devices apart: the kernel gives a destroyed device's node to the
    /// next one, and a VT round trip announces every device again.
    fn wait_for_device(&mut self, node: &str, seen: usize) {
        let field = format!("device={node}");
        let deadline = Instant::now() + TIMEOUT;
        loop {
            let lines = self.log_lines(CONNECTED);
            if lines
                .iter()
                .skip(seen)
                .any(|line| line.trim_end().ends_with(&field))
            {
                return;
            }
            assert!(
                Instant::now() < deadline,
                "the compositor did not announce {node} (after {seen} earlier devices): {lines:?}"
            );
            self.queue.roundtrip(&mut self.client).expect("roundtrip");
            thread::sleep(Duration::from_millis(20));
        }
    }

    /// Makes fake devices and waits until the compositor announced each.
    fn plug(&mut self, devices: &[&str]) -> FakeDevices {
        let seen = self.announced();
        let fake = FakeDevices::start(devices);
        for node in fake.nodes.values() {
            self.wait_for_device(node, seen);
        }
        fake
    }

    /// An overlay layer surface that fills the output named `output`, shown
    /// with a buffer of the configured size, and the facts about that
    /// display the pointer checks need.
    fn screen(&mut self, output: &str) -> Screen {
        let qh = self.queue.handle();
        let id = self.client.output_id(output);
        let wl_output = self
            .client
            .outputs
            .values()
            .find(|proxy| proxy.id().protocol_id() == id)
            .cloned()
            .expect("wl_output to cover");
        let surface = self
            .client
            .compositor
            .as_ref()
            .expect("wl_compositor")
            .create_surface(&qh, ());
        let role = self
            .client
            .layer_shell
            .as_ref()
            .expect("zwlr_layer_shell_v1")
            .get_layer_surface(
                &surface,
                Some(&wl_output),
                zwlr_layer_shell_v1::Layer::Overlay,
                format!("pointer-{output}"),
                &qh,
                (),
            );
        role.set_size(0, 0);
        role.set_anchor(
            zwlr_layer_surface_v1::Anchor::Top
                | zwlr_layer_surface_v1::Anchor::Bottom
                | zwlr_layer_surface_v1::Anchor::Left
                | zwlr_layer_surface_v1::Anchor::Right,
        );
        role.set_exclusive_zone(-1);
        surface.commit();
        let role_id = role.id().protocol_id();
        self.wait("the first configure of a covering surface", |c| {
            c.layer_configures.contains_key(&role_id)
        });
        let (serial, width, height) = self.client.layer_configures[&role_id];
        let size = (width as i32, height as i32);
        let mode = self.client.output_modes[&id];
        // Unscaled and unrotated: the pointer checks compute positions from
        // the mode.
        assert_eq!(
            size, mode,
            "the surface covering {output} is not the size of its mode"
        );
        role.ack_configure(serial);
        let buffer = self.client.buffer(&qh, size.0, size.1);
        surface.attach(Some(&buffer), 0, 0);
        surface.damage_buffer(0, 0, size.0, size.1);
        let frame = NEXT_ID.fetch_add(1, Ordering::SeqCst);
        surface.frame(&qh, frame);
        surface.commit();
        self.wait("a covering surface drawn", |c| {
            c.frames_done.contains(&frame)
        });
        Screen {
            mode,
            cover: Cover { surface, role },
        }
    }

    /// Runs one helper command and waits until the keyboard events since
    /// then satisfy `found`.
    fn keys_after(
        &mut self,
        devices: &mut FakeDevices,
        command: &str,
        what: &str,
        found: impl Fn(&[Kbd]) -> bool,
    ) {
        self.client.keyboard_events.clear();
        devices.run(command);
        self.wait(what, |c| found(&c.keyboard_events));
    }

    /// Presses or releases the key named `name` on the fake keyboard and
    /// waits for the wl_keyboard.key event with `code`.
    fn key(&mut self, devices: &mut FakeDevices, name: &str, code: u32, pressed: bool) {
        let wanted = Kbd::Key { key: code, pressed };
        self.keys_after(
            devices,
            &format!("kbd key {name} {}", u8::from(pressed)),
            &format!("{wanted:?} for {name}"),
            |events| events.contains(&wanted),
        );
    }

    /// The same for a modifier key: also waits until the depressed
    /// modifiers the client was told about satisfy `modifiers`.
    fn modifier(
        &mut self,
        devices: &mut FakeDevices,
        name: &str,
        code: u32,
        pressed: bool,
        modifiers: impl Fn(u32) -> bool,
    ) {
        let wanted = Kbd::Key { key: code, pressed };
        self.keys_after(
            devices,
            &format!("kbd key {name} {}", u8::from(pressed)),
            &format!("{wanted:?} for {name} and its modifiers event"),
            |events| events.contains(&wanted) && last_modifiers(events).is_some_and(&modifiers),
        );
    }

    /// Runs one mouse command and waits until the pointer is on `screen`'s
    /// cover at a position `there` accepts. Clears the pointer events first.
    fn point(
        &mut self,
        devices: &mut FakeDevices,
        command: &str,
        screen: &Screen,
        what: &str,
        there: impl Fn((f64, f64)) -> bool,
    ) {
        let surface = screen.cover.id();
        self.client.pointer_events.clear();
        devices.run(command);
        self.wait(what, |c| {
            c.pointer_at
                .is_some_and(|(at, x, y)| at == surface && there((x, y)))
        });
    }
}

/// The depressed modifiers of the latest wl_keyboard.modifiers in `events`.
fn last_modifiers(events: &[Kbd]) -> Option<u32> {
    events.iter().rev().find_map(|event| match event {
        Kbd::Modifiers { depressed } => Some(*depressed),
        _ => None,
    })
}

/// The wl_keyboard.key events in `events`, in order.
fn key_events(events: &[Kbd]) -> Vec<(u32, bool)> {
    events
        .iter()
        .filter_map(|event| match event {
            Kbd::Key { key, pressed } => Some((*key, *pressed)),
            _ => None,
        })
        .collect()
}

/// Checks what a client saw around an event that released two held keys
/// for it: both releases first, in either order (the compositor keeps held
/// keys in a hash set), no modifier left down, then exactly the keys
/// `later`, and no change of keyboard focus anywhere.
fn assert_released_then(events: &[Kbd], held: [u32; 2], later: &[(u32, bool)], what: &str) {
    let keys = key_events(events);
    assert!(keys.len() >= 2, "{what}: only {keys:?}");
    let (released, rest) = keys.split_at(2);
    let mut released = released.to_vec();
    released.sort_unstable();
    let mut expected = [(held[0], false), (held[1], false)];
    expected.sort_unstable();
    assert_eq!(
        released, expected,
        "{what}: the held keys were not released first: {events:?}"
    );
    assert_eq!(rest, later, "{what}: keys after the releases: {events:?}");
    assert_eq!(
        last_modifiers(events),
        Some(0),
        "{what}: a modifier stayed down for the client: {events:?}"
    );
    assert!(
        !events.contains(&Kbd::Leave) && !events.contains(&Kbd::Enter),
        "{what}: the keyboard focus changed: {events:?}"
    );
}

fn near(actual: (f64, f64), expected: (f64, f64)) -> bool {
    (actual.0 - expected.0).abs() <= TOLERANCE && (actual.1 - expected.1).abs() <= TOLERANCE
}

/// `"x"` and `"y"` of the entry named `name` in the IPC `outputs` reply.
fn ipc_output_origin(reply: &str, name: &str) -> (i32, i32) {
    let start = reply
        .find(&format!("\"name\":\"{name}\""))
        .unwrap_or_else(|| panic!("no output {name} in {reply}"));
    let number = |field: &str| -> i32 {
        let key = format!("\"{field}\":");
        let from = start + reply[start..].find(&key).expect("output field") + key.len();
        let len = reply[from..]
            .find(|c: char| c != '-' && !c.is_ascii_digit())
            .expect("end of number");
        reply[from..from + len].parse().expect("output coordinate")
    };
    (number("x"), number("y"))
}

/// A fake keyboard and mouse on two screens. Covers, in order: the
/// compositor announces both devices, and a key press, a release and Shift
/// (as a key and as a modifiers event) reach the focused window; the real
/// keys Super+Alt+Shift+] and [ move that window to the other display and
/// back, and the client sees the three modifier keys but neither edge of
/// the bracket; relative motion moves the pointer one to one, stops it at
/// the outer edges and takes it across the shared edge in both directions
/// (leave and enter with the right coordinates); three buttons and the
/// wheel arrive; keys held across a VT switch are released for the client
/// when the session is suspended, the late physical releases after the
/// return say nothing, and fresh keys and motion work; keys held on a
/// keyboard that is destroyed are released once, and a new keyboard and the
/// remaining one work.
#[test]
#[ignore = "requires a seat daemon on an active VT, a DRM device with two connected displays, /dev/uinput, udev and MARSHMALLOW_TEST_NATIVE_CONTROL"]
fn native_keyboard_and_mouse_reach_the_session() {
    let device = std::env::var("MARSHMALLOW_TEST_NATIVE_DEVICE").expect("set DRM primary node");
    let render = std::env::var("MARSHMALLOW_TEST_RENDER_NODE").expect("set render node");
    let dir =
        std::env::temp_dir().join(format!("mm-keyboard-pointer-files-{}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).expect("test directory");
    let log = dir.join("compositor.log");
    let _dump = LogOnPanic(log.clone());
    let config = dir.join("compositor.toml");
    fs::write(&config, "[input]\naccel_profile = \"flat\"\n").expect("write config");
    let config_arg = config.to_string_lossy().into_owned();
    let compositor = Compositor::start(
        &[
            "--native-output",
            &device,
            "auto",
            "--headless-gles",
            "--render-node",
            &render,
            "--input-auto",
            "--native-resume",
            "--config",
            &config_arg,
            "--exit-after",
            "300",
        ],
        &log,
    );
    let stream =
        UnixStream::connect(compositor.runtime_dir.join(SOCKET)).expect("connect to compositor");
    let connection = Connection::from_socket(stream).expect("wayland connection");
    let queue = connection.new_event_queue();
    let qh = queue.handle();
    connection.display().get_registry(&qh, ());
    let mut rig = Rig {
        queue,
        client: SeatClient {
            shm_dir: compositor.runtime_dir.clone(),
            ..SeatClient::default()
        },
        log: log.clone(),
    };
    rig.wait(
        "two named wl_outputs with modes, a keyboard and a pointer",
        |c| {
            c.output_names.len() == 2
                && c.output_modes.len() == 2
                && c.keyboard.is_some()
                && c.pointer.is_some()
        },
    );
    // The guest's own input devices (the ones QEMU gives it) exist before
    // the compositor starts and nobody touches them. The compositor takes
    // them in at start-up, before any input event and before the first
    // fake device appears.
    rig.wait_for_log_line(CONNECTED);
    let primary_name = ipc_primary_output(&compositor.ipc("outputs"));
    let other_name = rig
        .client
        .output_names
        .values()
        .find(|name| **name != primary_name)
        .expect("a second output")
        .clone();
    // A window: it opens on one display and gets the keyboard focus.
    let window = rig
        .client
        .compositor
        .as_ref()
        .expect("wl_compositor")
        .create_surface(&qh, ());
    let xdg_surface = rig
        .client
        .wm_base
        .as_ref()
        .expect("xdg_wm_base")
        .get_xdg_surface(&window, &qh, ());
    let toplevel = xdg_surface.get_toplevel(&qh, ());
    toplevel.set_title("keyboard and pointer".into());
    window.commit();
    rig.wait("the window's first configure", |c| c.xdg_configured);
    let buffer = rig.client.buffer(&qh, 320, 240);
    window.attach(Some(&buffer), 0, 0);
    window.damage_buffer(0, 0, 320, 240);
    window.commit();
    let window_id = window.id().protocol_id();
    rig.wait("the window on one display, with keyboard focus", |c| {
        c.on_outputs(window_id).len() == 1 && c.keyboard_focus == Some(window_id)
    });
    let primary_output = rig.client.output_id(&primary_name);
    let other_output = rig.client.output_id(&other_name);
    let start = *rig
        .client
        .on_outputs(window_id)
        .iter()
        .next()
        .expect("the window's display");
    let target = if start == primary_output {
        other_output
    } else {
        primary_output
    };

    // 1. The compositor announces the fake keyboard and mouse, and keys
    //    reach the focused window with their evdev codes. Shift is a key
    //    and a modifiers event; a key under Shift keeps its code.
    let mut devices = rig.plug(&["kbd=keyboard", "mouse=mouse"]);
    rig.key(&mut devices, "a", KEY_A, true);
    rig.key(&mut devices, "a", KEY_A, false);
    rig.modifier(&mut devices, "leftshift", KEY_LEFTSHIFT, true, |mods| {
        mods & SHIFT != 0
    });
    rig.key(&mut devices, "a", KEY_A, true);
    rig.key(&mut devices, "a", KEY_A, false);
    rig.modifier(&mut devices, "leftshift", KEY_LEFTSHIFT, false, |mods| {
        mods == 0
    });

    // 2. The default shortcuts for moving the focused window to the next
    //    and the previous display, typed on the keyboard. The compositor
    //    forwards the modifier keys and keeps both edges of the key that
    //    completes the shortcut.
    for (bracket, destination, what) in [
        (
            "rightbrace",
            target,
            "Super+Alt+Shift+] moving the window to the other display",
        ),
        (
            "leftbrace",
            start,
            "Super+Alt+Shift+[ moving the window back",
        ),
    ] {
        rig.client.keyboard_events.clear();
        for name in ["leftmeta", "leftalt", "leftshift", bracket] {
            devices.run(&format!("kbd key {name} 1"));
        }
        rig.wait(what, |c| {
            c.on_outputs(window_id) == BTreeSet::from([destination])
        });
        for name in [bracket, "leftshift", "leftalt", "leftmeta"] {
            devices.run(&format!("kbd key {name} 0"));
        }
        rig.wait("the shortcut's modifiers released", |c| {
            c.keyboard_events.contains(&Kbd::Key {
                key: KEY_LEFTMETA,
                pressed: false,
            }) && last_modifiers(&c.keyboard_events) == Some(0)
        });
        let events = rig.client.keyboard_events.clone();
        assert_eq!(
            key_events(&events),
            [
                (KEY_LEFTMETA, true),
                (KEY_LEFTALT, true),
                (KEY_LEFTSHIFT, true),
                (KEY_LEFTSHIFT, false),
                (KEY_LEFTALT, false),
                (KEY_LEFTMETA, false),
            ],
            "{what}: the client saw other keys than the three modifiers: {events:?}"
        );
        assert!(
            events.iter().any(|event| matches!(event,
                Kbd::Modifiers { depressed } if depressed & SHIFT != 0 && depressed.count_ones() == 3)),
            "{what}: no modifiers event with Shift and two more held: {events:?}"
        );
        assert_eq!(
            rig.client.keyboard_focus,
            Some(window_id),
            "{what}: the window lost the keyboard focus"
        );
    }

    // 3. Relative motion. The displays sit side by side, the adopted one
    //    to the right with the tops aligned (`next_output_position`).
    let primary = rig.screen(&primary_name);
    let other = rig.screen(&other_name);
    let layout = compositor.ipc("outputs");
    let primary_origin = ipc_output_origin(&layout, &primary_name);
    assert_eq!(
        ipc_output_origin(&layout, &other_name),
        (primary_origin.0 + primary.mode.0, primary_origin.1),
        "the second display is not right of the first with the tops aligned: {layout}"
    );
    let (primary_width, other_width) = (f64::from(primary.mode.0), f64::from(other.mode.0));
    let other_height = f64::from(other.mode.1);
    // A row inside both displays, away from the hot corner at the top left.
    let row = primary.mode.1.min(other.mode.1) / 2;
    let row_y = f64::from(row) - EDGE;
    // Right across both displays and down by the second one's height: the
    // pointer stops in the last pixel of that display's outer corner, and
    // stays there when the mouse goes on. The moves are no longer than the
    // displays: the compositor takes a position outside every display to
    // the nearest point of any display, so one jump far below the shorter
    // display would end on the bottom edge of the taller one.
    devices.run(&format!("mouse rel {} 0", primary.mode.0 + other.mode.0));
    rig.point(
        &mut devices,
        &format!("mouse rel 0 {}", other.mode.1),
        &other,
        "the pointer stopped in the outer corner of the second display",
        |(x, y)| {
            x >= other_width - 1.0 && x < other_width && y >= other_height - 1.0 && y < other_height
        },
    );
    devices.run("mouse rel 500 500");
    // Back by a known amount: nothing piled up beyond the edge, and a
    // device unit is a logical pixel.
    rig.point(
        &mut devices,
        &format!("mouse rel -100 -{}", other.mode.1 - row),
        &other,
        "the pointer 100 px left of the outer edge",
        |at| near(at, (other_width - 100.0 - EDGE, row_y)),
    );
    // Across the shared edge onto the first display.
    rig.point(
        &mut devices,
        &format!("mouse rel -{} 0", other.mode.0),
        &primary,
        "the pointer on the first display after crossing the shared edge",
        |at| near(at, (primary_width - 100.0 - EDGE, row_y)),
    );
    let crossing = rig.client.pointer_events.clone();
    assert!(
        crossing.contains(&Ptr::Leave {
            surface: other.cover.id()
        }) && crossing.contains(&Ptr::Enter {
            surface: primary.cover.id()
        }),
        "crossing to the first display: {crossing:?}"
    );
    // The outer edge of the first display, then back in by a known amount.
    rig.point(
        &mut devices,
        &format!("mouse rel -{} 0", primary.mode.0 + other.mode.0),
        &primary,
        "the pointer stopped at the outer edge of the first display",
        |at| near(at, (0.0, row_y)),
    );
    devices.run("mouse rel -500 0");
    rig.point(
        &mut devices,
        "mouse rel 150 0",
        &primary,
        "the pointer 150 px right of the outer edge",
        |at| near(at, (150.0, row_y)),
    );
    // And across the shared edge the other way.
    rig.point(
        &mut devices,
        &format!("mouse rel {} 0", primary.mode.0),
        &other,
        "the pointer on the second display after crossing back",
        |at| near(at, (150.0, row_y)),
    );
    let crossing = rig.client.pointer_events.clone();
    assert!(
        crossing.contains(&Ptr::Leave {
            surface: primary.cover.id()
        }) && crossing.contains(&Ptr::Enter {
            surface: other.cover.id()
        }),
        "crossing back to the second display: {crossing:?}"
    );

    // 4. Buttons and the wheel go to the surface under the pointer, and a
    //    click on a surface that takes no keyboard focus leaves the focus
    //    with the window.
    for (name, button) in [
        ("left", BTN_LEFT),
        ("right", BTN_RIGHT),
        ("middle", BTN_MIDDLE),
    ] {
        for pressed in [true, false] {
            let wanted = Ptr::Button { button, pressed };
            rig.client.pointer_events.clear();
            devices.run(&format!("mouse button {name} {}", u8::from(pressed)));
            rig.wait(&format!("{wanted:?}"), |c| {
                c.pointer_events.contains(&wanted)
            });
        }
    }
    // REL_WHEEL counts clicks away from the user; wl_pointer.axis is
    // positive towards the user.
    for (clicks, down) in [(-1, true), (1, false)] {
        rig.client.pointer_events.clear();
        devices.run(&format!("mouse wheel {clicks}"));
        rig.wait(&format!("a wheel click, down: {down}"), |c| {
            c.pointer_events
                .iter()
                .any(|event| matches!(event, Ptr::Scroll(value) if (*value > 0.0) == down && *value != 0.0))
        });
    }
    assert_eq!(
        rig.client.pointer_at.map(|(surface, _, _)| surface),
        Some(other.cover.id()),
        "the pointer left the surface it clicked"
    );
    assert_eq!(
        rig.client.keyboard_focus,
        Some(window_id),
        "a click on the covering surface took the keyboard focus"
    );

    // 5. Shift and A held across a VT switch. When the session is
    //    suspended the compositor releases every held key for the client
    //    and the modifiers go back to none; the window keeps the keyboard
    //    focus. For the return the compositor makes a new libinput context,
    //    which opens the devices again and never saw these keys go down, so
    //    letting go of them tells the client nothing, and fresh keys work.
    //    The devices are taken in again as soon as the session resumes, so
    //    their settings hold for the very first event.
    rig.modifier(&mut devices, "leftshift", KEY_LEFTSHIFT, true, |mods| {
        mods & SHIFT != 0
    });
    rig.key(&mut devices, "a", KEY_A, true);
    let seen = rig.announced();
    let mark = rig.client.keyboard_log.len();
    rig.client.keyboard_events.clear();
    control(&["vt-away"]);
    rig.wait_for_log_line("native session suspended");
    rig.wait("the held keys released when the session left its VT", |c| {
        key_events(&c.keyboard_events).len() == 2 && last_modifiers(&c.keyboard_events) == Some(0)
    });
    control(&["vt-back"]);
    rig.wait_for_log_line("native session resumed with fresh KMS buffers");
    // The compositor takes the devices in again on its own: nothing is
    // pressed or moved until every fake device has been announced.
    for node in devices.nodes.values() {
        rig.wait_for_device(node, seen);
    }
    // The first event after the return is a mouse motion. The `[input]`
    // settings were applied when the device was taken in, so the motion is
    // one to one from where the pointer was. Under libinput's default
    // profile this small motion would arrive shortened.
    rig.point(
        &mut devices,
        "mouse rel -10 5",
        &other,
        "the first pointer motion after the VT round trip",
        |at| near(at, (140.0, row_y + 5.0)),
    );
    devices.run("kbd key a 0");
    devices.run("kbd key leftshift 0");
    rig.key(&mut devices, "b", KEY_B, true);
    rig.key(&mut devices, "b", KEY_B, false);
    rig.key(&mut devices, "a", KEY_A, true);
    rig.key(&mut devices, "a", KEY_A, false);
    let round_trip = &rig.client.keyboard_log[mark..];
    eprintln!("keyboard events over the VT round trip: {round_trip:?}");
    assert_released_then(
        round_trip,
        [KEY_A, KEY_LEFTSHIFT],
        &[(KEY_B, true), (KEY_B, false), (KEY_A, true), (KEY_A, false)],
        "keys held across a VT switch",
    );
    assert_eq!(
        rig.client.keyboard_focus,
        Some(window_id),
        "the window lost the keyboard focus over the VT round trip"
    );

    // 6. A second keyboard destroyed with Shift and B held: both are
    //    released for the client, once, the modifiers go back to none and
    //    the window keeps the keyboard focus. A keyboard plugged in
    //    afterwards and the first one work.
    let mut doomed = rig.plug(&["kbd=keyboard"]);
    rig.modifier(&mut doomed, "rightshift", KEY_RIGHTSHIFT, true, |mods| {
        mods & SHIFT != 0
    });
    rig.key(&mut doomed, "b", KEY_B, true);
    let mark = rig.client.keyboard_log.len();
    rig.client.keyboard_events.clear();
    let status = doomed.finish().expect("the uinput helper exits");
    assert!(status.success(), "uinput helper: {status}");
    rig.wait("the keys held on the removed keyboard released", |c| {
        key_events(&c.keyboard_events).len() == 2 && last_modifiers(&c.keyboard_events) == Some(0)
    });
    let mut replacement = rig.plug(&["kbd=keyboard"]);
    rig.key(&mut replacement, "b", KEY_B, true);
    rig.key(&mut replacement, "b", KEY_B, false);
    rig.key(&mut devices, "a", KEY_A, true);
    rig.key(&mut devices, "a", KEY_A, false);
    let unplug = &rig.client.keyboard_log[mark..];
    eprintln!("keyboard events around the removed keyboard: {unplug:?}");
    assert_released_then(
        unplug,
        [KEY_B, KEY_RIGHTSHIFT],
        &[(KEY_B, true), (KEY_B, false), (KEY_A, true), (KEY_A, false)],
        "keys held on a removed keyboard",
    );

    for mut helper in [replacement, devices] {
        let status = helper.finish().expect("the uinput helper exits");
        assert!(status.success(), "uinput helper: {status}");
    }
    primary.cover.destroy();
    other.cover.destroy();
    toplevel.destroy();
    xdg_surface.destroy();
    window.destroy();
    rig.queue
        .roundtrip(&mut rig.client)
        .expect("final roundtrip");
    drop(compositor);
    let _ = fs::remove_dir_all(&dir);
}

impl Dispatch<WlRegistry, ()> for SeatClient {
    fn event(
        state: &mut Self,
        registry: &WlRegistry,
        event: wl_registry::Event,
        _: &(),
        _: &Connection,
        qh: &QueueHandle<Self>,
    ) {
        match event {
            wl_registry::Event::Global {
                name,
                interface,
                version,
            } => match interface.as_str() {
                "wl_compositor" => {
                    state.compositor = Some(registry.bind(name, version.min(6), qh, ()))
                }
                "wl_shm" => state.shm = Some(registry.bind(name, 1, qh, ())),
                "xdg_wm_base" => state.wm_base = Some(registry.bind(name, version.min(5), qh, ())),
                "zwlr_layer_shell_v1" => {
                    state.layer_shell = Some(registry.bind(name, version.min(4), qh, ()))
                }
                "wl_seat" => {
                    // Its keyboard and pointer are made when it tells its
                    // capabilities.
                    let _: WlSeat = registry.bind(name, version.min(7), qh, ());
                }
                "wl_output" => {
                    let output: WlOutput = registry.bind(name, version.min(4), qh, ());
                    state.outputs.insert(name, output);
                }
                _ => {}
            },
            wl_registry::Event::GlobalRemove { name } => {
                if let Some(output) = state.outputs.remove(&name) {
                    let id = output.id().protocol_id();
                    state.output_names.remove(&id);
                    state.output_modes.remove(&id);
                    output.release();
                }
            }
            _ => {}
        }
    }
}

impl Dispatch<WlOutput, ()> for SeatClient {
    fn event(
        state: &mut Self,
        output: &WlOutput,
        event: wl_output::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let id = output.id().protocol_id();
        match event {
            wl_output::Event::Name { name } => {
                state.output_names.insert(id, name);
            }
            wl_output::Event::Mode {
                flags: WEnum::Value(flags),
                width,
                height,
                ..
            } if flags.contains(wl_output::Mode::Current) => {
                state.output_modes.insert(id, (width, height));
            }
            _ => {}
        }
    }
}

impl Dispatch<WlSeat, ()> for SeatClient {
    fn event(
        state: &mut Self,
        seat: &WlSeat,
        event: wl_seat::Event,
        _: &(),
        _: &Connection,
        qh: &QueueHandle<Self>,
    ) {
        if let wl_seat::Event::Capabilities {
            capabilities: WEnum::Value(capabilities),
        } = event
        {
            if capabilities.contains(wl_seat::Capability::Keyboard) && state.keyboard.is_none() {
                state.keyboard = Some(seat.get_keyboard(qh, ()));
            }
            if capabilities.contains(wl_seat::Capability::Pointer) && state.pointer.is_none() {
                state.pointer = Some(seat.get_pointer(qh, ()));
            }
        }
    }
}

impl Dispatch<WlKeyboard, ()> for SeatClient {
    fn event(
        client: &mut Self,
        _: &WlKeyboard,
        event: wl_keyboard::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let event = match event {
            wl_keyboard::Event::Enter { surface, .. } => {
                client.keyboard_focus = Some(surface.id().protocol_id());
                Kbd::Enter
            }
            wl_keyboard::Event::Leave { .. } => {
                client.keyboard_focus = None;
                Kbd::Leave
            }
            wl_keyboard::Event::Key {
                key,
                state: WEnum::Value(state),
                ..
            } => Kbd::Key {
                key,
                pressed: state == wl_keyboard::KeyState::Pressed,
            },
            wl_keyboard::Event::Modifiers { mods_depressed, .. } => Kbd::Modifiers {
                depressed: mods_depressed,
            },
            _ => return,
        };
        client.keyboard_events.push(event);
        client.keyboard_log.push(event);
    }
}

impl Dispatch<WlPointer, ()> for SeatClient {
    fn event(
        client: &mut Self,
        _: &WlPointer,
        event: wl_pointer::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let event = match event {
            wl_pointer::Event::Enter {
                surface,
                surface_x,
                surface_y,
                ..
            } => {
                let surface = surface.id().protocol_id();
                client.pointer_at = Some((surface, surface_x, surface_y));
                Ptr::Enter { surface }
            }
            wl_pointer::Event::Leave { surface, .. } => {
                client.pointer_at = None;
                Ptr::Leave {
                    surface: surface.id().protocol_id(),
                }
            }
            wl_pointer::Event::Motion {
                surface_x,
                surface_y,
                ..
            } => {
                if let Some((_, x, y)) = client.pointer_at.as_mut() {
                    (*x, *y) = (surface_x, surface_y);
                }
                return;
            }
            wl_pointer::Event::Button {
                button,
                state: WEnum::Value(state),
                ..
            } => Ptr::Button {
                button,
                pressed: state == wl_pointer::ButtonState::Pressed,
            },
            wl_pointer::Event::Axis {
                axis: WEnum::Value(wl_pointer::Axis::VerticalScroll),
                value,
                ..
            } => Ptr::Scroll(value),
            _ => return,
        };
        client.pointer_events.push(event);
    }
}

impl Dispatch<WlSurface, ()> for SeatClient {
    fn event(
        state: &mut Self,
        surface: &WlSurface,
        event: wl_surface::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let outputs = state
            .surface_outputs
            .entry(surface.id().protocol_id())
            .or_default();
        match event {
            wl_surface::Event::Enter { output } => {
                outputs.insert(output.id().protocol_id());
            }
            wl_surface::Event::Leave { output } => {
                outputs.remove(&output.id().protocol_id());
            }
            _ => {}
        }
    }
}

impl Dispatch<XdgWmBase, ()> for SeatClient {
    fn event(
        _: &mut Self,
        wm_base: &XdgWmBase,
        event: xdg_wm_base::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let xdg_wm_base::Event::Ping { serial } = event {
            wm_base.pong(serial);
        }
    }
}

/// Every configure is acknowledged at once: the window never changes size.
impl Dispatch<XdgSurface, ()> for SeatClient {
    fn event(
        state: &mut Self,
        surface: &XdgSurface,
        event: xdg_surface::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let xdg_surface::Event::Configure { serial } = event {
            surface.ack_configure(serial);
            state.xdg_configured = true;
        }
    }
}

impl Dispatch<ZwlrLayerSurfaceV1, ()> for SeatClient {
    fn event(
        state: &mut Self,
        role: &ZwlrLayerSurfaceV1,
        event: zwlr_layer_surface_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let zwlr_layer_surface_v1::Event::Configure {
            serial,
            width,
            height,
        } = event
        {
            state
                .layer_configures
                .insert(role.id().protocol_id(), (serial, width, height));
        }
    }
}

impl Dispatch<WlCallback, u32> for SeatClient {
    fn event(
        state: &mut Self,
        _: &WlCallback,
        event: wl_callback::Event,
        frame: &u32,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let wl_callback::Event::Done { .. } = event {
            state.frames_done.insert(*frame);
        }
    }
}

delegate_noop!(SeatClient: ignore WlCompositor);
delegate_noop!(SeatClient: ignore WlShm);
delegate_noop!(SeatClient: ignore WlShmPool);
delegate_noop!(SeatClient: ignore WlBuffer);
delegate_noop!(SeatClient: ignore XdgToplevel);
delegate_noop!(SeatClient: ignore ZwlrLayerShellV1);
