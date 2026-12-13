// SPDX-License-Identifier: GPL-3.0-or-later
//! Touch and pen input through real evdev devices, udev and libinput in the
//! two-screen guest. The devices are uinput fakes made by
//! `tests/uinput-devices.py`; the compositor finds them with `--input-auto`.
//! A client covers each display with one overlay layer surface, so
//! surface-local coordinates are the display's logical coordinates, and
//! checks where wl_touch and zwp_tablet_tool_v2 events land.
//!
//! libinput pairs the fake pens with the fake touchscreen and drops touches
//! while a pen is in proximity and shortly after it leaves, so every touch
//! check runs before the first pen comes near.

use std::{
    io::{BufRead as _, BufReader},
    process::ChildStdin,
    sync::mpsc::{self, Receiver},
};

use wayland_client::protocol::{
    wl_callback::{self, WlCallback},
    wl_seat::{self, WlSeat},
    wl_touch::{self, WlTouch},
};
use wayland_protocols::wp::tablet::zv2::client::{
    zwp_tablet_manager_v2::ZwpTabletManagerV2,
    zwp_tablet_pad_v2::ZwpTabletPadV2,
    zwp_tablet_seat_v2::{self, ZwpTabletSeatV2},
    zwp_tablet_tool_v2::{self, ZwpTabletToolV2},
    zwp_tablet_v2::{self, ZwpTabletV2},
};

use super::*;

const UINPUT_HELPER: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/uinput-devices.py");
const TOUCHSCREEN: &str = "Marshmallow Test Touchscreen";
const PEN_DISPLAY: &str = "Marshmallow Test Pen Display";
const PEN_TABLET: &str = "Marshmallow Test Pen Tablet";
/// evdev BTN_STYLUS, the code tablet-v2 reports for the first barrel button.
const BTN_STYLUS: u32 = 0x14b;
/// Logical pixels a mapped position may differ from the computed one: the
/// device axes are quantised and wl_fixed has 1/256 px steps.
const TOLERANCE: f64 = 1.0;

/// The uinput helper as a child process: one command per line on stdin, one
/// JSON acknowledgement per line on stdout. Quitting destroys its devices.
struct FakeDevices {
    child: Child,
    stdin: Option<ChildStdin>,
    lines: Receiver<String>,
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
        };
        fake.expect("\"event\": \"ready\"", "the devices to be ready");
        fake
    }

    fn expect(&mut self, needle: &str, what: &str) {
        let deadline = Instant::now() + TIMEOUT;
        loop {
            let left = deadline.saturating_duration_since(Instant::now());
            match self.lines.recv_timeout(left) {
                Ok(line) if line.contains("\"event\": \"error\"") => {
                    panic!("uinput helper failed while waiting for {what}: {line}")
                }
                Ok(line) if line.contains(needle) => return,
                Ok(_) => {}
                Err(err) => panic!("uinput helper: no answer for {what}: {err}"),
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

#[derive(Debug, Clone, Copy, PartialEq)]
enum Touch {
    Down {
        surface: u32,
        id: i32,
        x: f64,
        y: f64,
    },
    Motion {
        id: i32,
        x: f64,
        y: f64,
    },
    Up {
        id: i32,
    },
    Cancel,
}

#[derive(Debug, Clone, PartialEq)]
enum Tool {
    In { tablet: String, surface: u32 },
    Out,
    Down,
    Up,
    Motion { x: f64, y: f64 },
    Pressure(u32),
    Button { button: u32, pressed: bool },
}

#[derive(Default)]
struct InputClient {
    shm_dir: PathBuf,
    compositor: Option<WlCompositor>,
    shm: Option<WlShm>,
    layer_shell: Option<ZwlrLayerShellV1>,
    tablet_manager: Option<ZwpTabletManagerV2>,
    seat: Option<WlSeat>,
    touch: Option<WlTouch>,
    tablet_seat: Option<ZwpTabletSeatV2>,
    /// wl_output proxies by registry name, and their names by proxy id.
    output_globals: BTreeMap<u32, WlOutput>,
    output_names: BTreeMap<u32, String>,
    output_modes: BTreeMap<u32, (i32, i32)>,
    /// Latest configure (serial, width, height) by layer role protocol id.
    layer_configures: BTreeMap<u32, (u32, u32, u32)>,
    frames_done: BTreeSet<u32>,
    touch_events: Vec<Touch>,
    tablet_names: BTreeMap<u32, String>,
    tool_events: Vec<Tool>,
}

impl InputClient {
    fn output(&self, name: &str) -> Option<WlOutput> {
        let id = self
            .output_names
            .iter()
            .find(|(_, value)| value.as_str() == name)?
            .0;
        self.output_globals
            .values()
            .find(|output| output.id().protocol_id() == *id)
            .cloned()
    }

    fn buffer(&self, qh: &QueueHandle<Self>, width: i32, height: i32) -> WlBuffer {
        let stride = width * 4;
        let size = stride * height;
        let path = self.shm_dir.join(format!(
            "input-buffer-{}",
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

/// The client, its queue and the compositor log, for waiting on either.
struct Rig {
    queue: EventQueue<InputClient>,
    client: InputClient,
    log: PathBuf,
}

impl Rig {
    fn wait(&mut self, what: &str, done: impl Fn(&InputClient) -> bool) {
        let deadline = Instant::now() + TIMEOUT;
        while !done(&self.client) {
            assert!(Instant::now() < deadline, "timed out waiting for {what}");
            self.queue.roundtrip(&mut self.client).expect("roundtrip");
            thread::sleep(Duration::from_millis(5));
        }
    }

    /// Lines of the compositor log that contain every needle.
    fn log_lines(&self, needles: &[&str]) -> Vec<String> {
        fs::read_to_string(&self.log)
            .unwrap_or_default()
            .lines()
            .filter(|line| needles.iter().all(|needle| line.contains(needle)))
            .map(str::to_owned)
            .collect()
    }

    fn wait_for_log_lines(&mut self, needles: &[&str], count: usize) -> Vec<String> {
        let deadline = Instant::now() + TIMEOUT;
        loop {
            let lines = self.log_lines(needles);
            if lines.len() >= count {
                return lines;
            }
            assert!(
                Instant::now() < deadline,
                "timed out waiting for {count} compositor log lines with {needles:?}"
            );
            self.queue.roundtrip(&mut self.client).expect("roundtrip");
            thread::sleep(Duration::from_millis(20));
        }
    }

    /// The output the compositor announced for the `count`-th device named
    /// `name` ("direct input device mapped ... output=NAME").
    fn mapped_output(&mut self, name: &str, count: usize) -> String {
        let name_field = format!("name={name} ");
        let lines = self.wait_for_log_lines(&["direct input device mapped", &name_field], count);
        let line = &lines[count - 1];
        let start = line.find(" output=").expect("output field") + " output=".len();
        line[start..]
            .split_whitespace()
            .next()
            .unwrap_or_default()
            .to_owned()
    }

    /// An overlay layer surface that fills the output named `output`.
    fn cover(&mut self, output: &str) -> Cover {
        let qh = self.queue.handle();
        let wl_output = self.client.output(output).expect("wl_output to cover");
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
                format!("input-{output}"),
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
        let mut cover = Cover {
            surface,
            role,
            acked: None,
            size: (0, 0),
        };
        self.show(
            &mut cover,
            "the first configure of a covering surface",
            |_| true,
        );
        cover
    }

    /// Waits for a configure that `accept`s its size, then acks it, attaches
    /// a buffer of that size and waits until the compositor drew a frame
    /// with it.
    fn show(&mut self, cover: &mut Cover, what: &str, accept: impl Fn((i32, i32)) -> bool) {
        let role = cover.role.id().protocol_id();
        let acked = cover.acked;
        self.wait(what, |c| {
            c.layer_configures
                .get(&role)
                .is_some_and(|(serial, width, height)| {
                    Some(*serial) != acked && accept((*width as i32, *height as i32))
                })
        });
        let (serial, width, height) = self.client.layer_configures[&role];
        let size = (width as i32, height as i32);
        assert!(size.0 > 0 && size.1 > 0, "{what}: configured as {size:?}");
        cover.role.ack_configure(serial);
        cover.acked = Some(serial);
        cover.size = size;
        let qh = self.queue.handle();
        let buffer = self.client.buffer(&qh, size.0, size.1);
        cover.surface.attach(Some(&buffer), 0, 0);
        cover.surface.damage_buffer(0, 0, size.0, size.1);
        let frame = NEXT_ID.fetch_add(1, Ordering::SeqCst);
        cover.surface.frame(&qh, frame);
        cover.surface.commit();
        self.wait(&format!("{what}: a frame drawn"), |c| {
            c.frames_done.contains(&frame)
        });
    }

    fn touch_after(
        &mut self,
        devices: &mut FakeDevices,
        command: &str,
        what: &str,
        found: impl Fn(&Touch) -> bool,
    ) -> Touch {
        self.client.touch_events.clear();
        devices.run(command);
        self.wait(what, |c| c.touch_events.iter().any(&found));
        *self
            .client
            .touch_events
            .iter()
            .find(|event| found(event))
            .expect("touch event")
    }

    fn tool_after(
        &mut self,
        devices: &mut FakeDevices,
        command: &str,
        what: &str,
        found: impl Fn(&[Tool]) -> bool,
    ) -> Vec<Tool> {
        self.client.tool_events.clear();
        devices.run(command);
        self.wait(what, |c| found(&c.tool_events));
        self.client.tool_events.clone()
    }
}

/// A layer surface covering one output.
struct Cover {
    surface: WlSurface,
    role: ZwlrLayerSurfaceV1,
    acked: Option<u32>,
    size: (i32, i32),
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

/// Where a normalised device position (u, v) lands on an output of logical
/// size `size`, in output-local logical coordinates. A wl_output transform
/// of 90 rotates the content a quarter turn counter-clockwise on the panel,
/// so the panel's top-left corner shows the logical top-right corner, and
/// a device fixed to the panel has to go the same way:
/// (u, v) -> ((1 - v) * width, u * height). This is the inverse output
/// transform followed by the logical size, as `input_mapping` documents.
fn landing(rotated: bool, size: (i32, i32), (u, v): (f64, f64)) -> (f64, f64) {
    let (width, height) = (f64::from(size.0), f64::from(size.1));
    if rotated {
        ((1.0 - v) * width, u * height)
    } else {
        (u * width, v * height)
    }
}

fn near(actual: (f64, f64), expected: (f64, f64)) -> bool {
    (actual.0 - expected.0).abs() <= TOLERANCE && (actual.1 - expected.1).abs() <= TOLERANCE
}

fn assert_near(actual: (f64, f64), expected: (f64, f64), what: &str) {
    assert!(
        near(actual, expected),
        "{what}: at {actual:?}, expected {expected:?}"
    );
}

/// One touch contact on `key`: down at `start`, a move to `end`, up. The
/// down must land on `cover` at `landing(rotated, ..)`, and so must the
/// motion.
fn stroke(
    rig: &mut Rig,
    devices: &mut FakeDevices,
    key: &str,
    cover: &Cover,
    rotated: bool,
    start: (f64, f64),
    end: (f64, f64),
    what: &str,
) {
    let down = rig.touch_after(
        devices,
        &format!("{key} down 0 {} {}", start.0, start.1),
        &format!("{what}: wl_touch.down"),
        |event| matches!(event, Touch::Down { .. }),
    );
    let Touch::Down { surface, id, x, y } = down else {
        unreachable!()
    };
    assert_eq!(
        surface,
        cover.id(),
        "{what}: the touch went to another surface"
    );
    assert_near(
        (x, y),
        landing(rotated, cover.size, start),
        &format!("{what}: down"),
    );
    let motion = rig.touch_after(
        devices,
        &format!("{key} move 0 {} {}", end.0, end.1),
        &format!("{what}: wl_touch.motion"),
        |event| matches!(event, Touch::Motion { id: moved, .. } if *moved == id),
    );
    let Touch::Motion { x, y, .. } = motion else {
        unreachable!()
    };
    assert_near(
        (x, y),
        landing(rotated, cover.size, end),
        &format!("{what}: motion"),
    );
    rig.touch_after(
        devices,
        &format!("{key} up 0"),
        &format!("{what}: wl_touch.up"),
        |event| matches!(event, Touch::Up { id: up } if *up == id),
    );
}

fn pressure_near(events: &[Tool], expected: f64, what: &str) {
    let pressure = events
        .iter()
        .rev()
        .find_map(|event| match event {
            Tool::Pressure(value) => Some(f64::from(*value) / 65535.0),
            _ => None,
        })
        .unwrap_or_else(|| panic!("{what}: no pressure event in {events:?}"));
    // libinput normalises the raw axis; allow for its rounding only.
    assert!(
        (pressure - expected).abs() <= 0.03,
        "{what}: pressure {pressure}, expected about {expected}"
    );
}

fn last_motion(events: &[Tool], what: &str) -> (f64, f64) {
    events
        .iter()
        .rev()
        .find_map(|event| match event {
            Tool::Motion { x, y } => Some((*x, *y)),
            _ => None,
        })
        .unwrap_or_else(|| panic!("{what}: no motion in {events:?}"))
}

/// A whole pen stroke with a barrel-button click on `key`, checked on
/// `cover`: proximity in, tip down with pressure, a move with new pressure,
/// button press and release, tip up, proximity out.
fn pen_stroke(
    rig: &mut Rig,
    devices: &mut FakeDevices,
    key: &str,
    tablet: &str,
    cover: &Cover,
    rotated: bool,
    what: &str,
) {
    // One full in/out cycle first; see the helper's notes on "prime".
    rig.tool_after(
        devices,
        &format!("{key} prime"),
        &format!("{what}: priming proximity out"),
        |events| events.contains(&Tool::Out),
    );
    let (start, end) = ((0.25, 0.375), (0.625, 0.75));
    let events = rig.tool_after(
        devices,
        &format!("{key} in {} {}", start.0, start.1),
        &format!("{what}: proximity in and motion"),
        |events| {
            events.iter().any(|event| matches!(event, Tool::In { .. }))
                && events
                    .iter()
                    .any(|event| matches!(event, Tool::Motion { .. }))
        },
    );
    let entered = events
        .iter()
        .find_map(|event| match event {
            Tool::In { tablet, surface } => Some((tablet.clone(), *surface)),
            _ => None,
        })
        .expect("proximity in");
    assert_eq!(
        entered,
        (tablet.to_owned(), cover.id()),
        "{what}: proximity in on the wrong tablet or surface"
    );
    assert_near(
        last_motion(&events, what),
        landing(rotated, cover.size, start),
        &format!("{what}: hover"),
    );
    let events = rig.tool_after(
        devices,
        &format!("{key} down 0.8"),
        &format!("{what}: tip down"),
        |events| {
            events.contains(&Tool::Down)
                && events
                    .iter()
                    .any(|event| matches!(event, Tool::Pressure(_)))
        },
    );
    pressure_near(&events, 0.8, &format!("{what}: tip down"));
    let events = rig.tool_after(
        devices,
        &format!("{key} move {} {} 0.4", end.0, end.1),
        &format!("{what}: motion with pressure"),
        |events| {
            events
                .iter()
                .any(|event| matches!(event, Tool::Motion { .. }))
                && events
                    .iter()
                    .any(|event| matches!(event, Tool::Pressure(_)))
        },
    );
    pressure_near(&events, 0.4, &format!("{what}: drawing"));
    // libinput smooths tablet positions over the last few reports, so one
    // jump lands only part of the way (a quarter here). A pen held still
    // keeps reporting; send that, with one device unit of jitter because
    // the kernel drops repeated values, until the position settles.
    let target = landing(rotated, cover.size, end);
    for step in 0..6 {
        let jitter = if step % 2 == 0 { 0.0001 } else { 0.0 };
        devices.run(&format!("{key} move {} {}", end.0 + jitter, end.1));
    }
    rig.wait(&format!("{what}: the pen to settle at {target:?}"), |c| {
        c.tool_events.iter().rev().find_map(|event| match event {
            Tool::Motion { x, y } => Some(near((*x, *y), target)),
            _ => None,
        }) == Some(true)
    });
    let events = rig.client.tool_events.clone();
    assert!(
        !events.contains(&Tool::Up) && !events.contains(&Tool::Out),
        "{what}: the stroke broke: {events:?}"
    );
    assert_near(
        last_motion(&events, what),
        target,
        &format!("{what}: drawing"),
    );
    for pressed in [true, false] {
        let button = Tool::Button {
            button: BTN_STYLUS,
            pressed,
        };
        rig.tool_after(
            devices,
            &format!("{key} button 1 {}", u8::from(pressed)),
            &format!("{what}: {button:?}"),
            |events| events.contains(&button),
        );
    }
    rig.tool_after(
        devices,
        &format!("{key} up"),
        &format!("{what}: tip up"),
        |events| events.contains(&Tool::Up),
    );
    rig.tool_after(
        devices,
        &format!("{key} out"),
        &format!("{what}: proximity out"),
        |events| events.contains(&Tool::Out),
    );
}

fn write_config(path: &Path, other: &str, rotate_other: bool) {
    let mut config = String::new();
    if rotate_other {
        config.push_str(&format!(
            "[[output]]\nname = \"{other}\"\ntransform = \"90\"\nscale = 2.0\n\n\
             [[input_device]]\nname = \"{PEN_DISPLAY}\"\nmap_to_output = \"{other}\"\n\n"
        ));
    }
    config.push_str(&format!(
        "[[input_device]]\nname = \"{TOUCHSCREEN}\"\nmap_to_output = \"{other}\"\n"
    ));
    fs::write(path, config).expect("write config");
}

/// Asks for a config reload and waits until it was applied: the IPC reply
/// only confirms the request, and the compositor applies it later.
fn reload(rig: &mut Rig, compositor: &Compositor) {
    let applied = rig.log_lines(&["config reloaded"]).len();
    let reply = compositor.ipc("reload");
    assert!(reply.contains("\"ok\":true"), "reload: {reply}");
    rig.wait_for_log_lines(&["config reloaded"], applied + 1);
}

/// Fake touchscreen, pen display and pen tablet on two screens. Covers, in
/// order: the default mapping of every device to the primary display (log
/// and events: a touch's down, motion and up and a second contact land on
/// the primary at the device's position); a device destroyed while a
/// contact is held ends that contact; `[[input_device]] map_to_output`
/// sends the touchscreen to the other display; with that display rotated
/// (transform 90) and scaled (2) the touch follows the rotation; unplugging
/// that display sends touches to the primary and replugging brings them
/// back, rotation included; a pen display mapped to the rotated display
/// and the pen tablet on the primary report proximity, tip, pressure,
/// barrel button and position on the right surface.
#[test]
#[ignore = "requires a seat daemon on an active VT, a DRM device with two connected displays, /dev/uinput, udev and MARSHMALLOW_TEST_NATIVE_CONTROL"]
fn native_touch_and_pen_map_to_the_right_screen() {
    let device = std::env::var("MARSHMALLOW_TEST_NATIVE_DEVICE").expect("set DRM primary node");
    let render = std::env::var("MARSHMALLOW_TEST_RENDER_NODE").expect("set render node");
    let dir = std::env::temp_dir().join(format!("mm-touch-pen-files-{}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).expect("test directory");
    let log = dir.join("compositor.log");
    let _dump = LogOnPanic(log.clone());
    let config = dir.join("compositor.toml");
    fs::write(&config, "").expect("write config");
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
        client: InputClient {
            shm_dir: compositor.runtime_dir.clone(),
            ..InputClient::default()
        },
        log: log.clone(),
    };
    rig.wait(
        "two named wl_outputs with modes, a touch-capable seat and a tablet seat",
        |c| {
            c.output_names.len() == 2
                && c.output_modes.len() == 2
                && c.touch.is_some()
                && c.tablet_seat.is_some()
        },
    );
    let primary = ipc_primary_output(&compositor.ipc("outputs"));
    let other = rig
        .client
        .output_names
        .values()
        .find(|name| **name != primary)
        .expect("a second output")
        .clone();

    // 1. Default mapping: every device the compositor announces goes to the
    //    primary display, and a touch lands there at the device position.
    let mut devices = FakeDevices::start(&["touch=touch", "display=pen-display", "tablet=pen"]);
    for name in [TOUCHSCREEN, PEN_DISPLAY, PEN_TABLET] {
        assert_eq!(
            rig.mapped_output(name, 1),
            primary,
            "default output of {name}"
        );
    }
    let on_primary = rig.cover(&primary);
    let mut on_other = rig.cover(&other);
    stroke(
        &mut rig,
        &mut devices,
        "touch",
        &on_primary,
        false,
        (0.25, 0.375),
        (0.625, 0.75),
        "default touch",
    );
    // A second contact while the first is held.
    let first = rig.touch_after(
        &mut devices,
        "touch down 0 0.25 0.375",
        "first contact",
        |event| matches!(event, Touch::Down { .. }),
    );
    let second = rig.touch_after(
        &mut devices,
        "touch down 1 0.75 0.25",
        "second contact",
        |event| matches!(event, Touch::Down { .. }),
    );
    let (
        Touch::Down { id: first_id, .. },
        Touch::Down {
            surface,
            id: second_id,
            x,
            y,
        },
    ) = (first, second)
    else {
        unreachable!()
    };
    assert_ne!(first_id, second_id, "two contacts share a touch id");
    assert_eq!(
        surface,
        on_primary.id(),
        "the second contact went to another surface"
    );
    assert_near(
        (x, y),
        landing(false, on_primary.size, (0.75, 0.25)),
        "second contact",
    );
    rig.touch_after(
        &mut devices,
        "touch move 1 0.5 0.5",
        "second contact motion",
        |event| matches!(event, Touch::Motion { id, .. } if *id == second_id),
    );
    rig.touch_after(
        &mut devices,
        "touch up 1",
        "second contact up",
        |event| matches!(event, Touch::Up { id } if *id == second_id),
    );
    rig.touch_after(
        &mut devices,
        "touch up 0",
        "first contact up",
        |event| matches!(event, Touch::Up { id } if *id == first_id),
    );

    // 2. A touchscreen destroyed while a finger is down: the contact ends
    //    (cancel, or an up for it) and the next touch works normally.
    let mut doomed = FakeDevices::start(&["touch=touch"]);
    assert_eq!(
        rig.mapped_output(TOUCHSCREEN, 2),
        primary,
        "default output of the second touchscreen"
    );
    let held = rig.touch_after(
        &mut doomed,
        "touch down 0 0.5 0.5",
        "a held contact",
        |event| matches!(event, Touch::Down { .. }),
    );
    let Touch::Down { id: held_id, .. } = held else {
        unreachable!()
    };
    rig.client.touch_events.clear();
    let status = doomed.finish().expect("the uinput helper exits");
    assert!(status.success(), "uinput helper: {status}");
    rig.wait("the held contact to end with its device", |c| {
        c.touch_events
            .iter()
            .any(|event| *event == Touch::Cancel || *event == Touch::Up { id: held_id })
    });
    stroke(
        &mut rig,
        &mut devices,
        "touch",
        &on_primary,
        false,
        (0.25, 0.375),
        (0.625, 0.75),
        "touch after a removed device",
    );

    // 3. map_to_output sends the touchscreen to the other display.
    write_config(&config, &other, false);
    reload(&mut rig, &compositor);
    stroke(
        &mut rig,
        &mut devices,
        "touch",
        &on_other,
        false,
        (0.25, 0.375),
        (0.625, 0.75),
        "touch mapped to the other display",
    );

    // 4. The other display rotated a quarter turn and scaled by two: its
    //    logical size swaps and halves, and touches follow the rotation.
    let other_mode = rig.client.output_modes[&rig
        .client
        .output(&other)
        .expect("other output")
        .id()
        .protocol_id()];
    let rotated_size = (other_mode.1 / 2, other_mode.0 / 2);
    write_config(&config, &other, true);
    reload(&mut rig, &compositor);
    rig.show(
        &mut on_other,
        "the covering surface reconfigured for the rotated display",
        |size| size == rotated_size,
    );
    stroke(
        &mut rig,
        &mut devices,
        "touch",
        &on_other,
        true,
        (0.25, 0.375),
        (0.625, 0.75),
        "touch on the rotated display",
    );

    // 5. Unplugging the display the touchscreen is mapped to sends touches
    //    to the primary; plugging it back brings them back, rotated again.
    on_other.destroy();
    control(&["unplug", &other]);
    rig.wait_for_log_lines(
        &[
            "connector disconnected; removing output",
            &format!("output={other}"),
        ],
        1,
    );
    rig.wait("the unplugged display's wl_output to go away", |c| {
        !c.output_names.values().any(|name| *name == other)
    });
    stroke(
        &mut rig,
        &mut devices,
        "touch",
        &on_primary,
        false,
        (0.25, 0.375),
        (0.625, 0.75),
        "touch with its display unplugged",
    );
    control(&["replug", &other]);
    rig.wait("the replugged display's wl_output", |c| {
        c.output_names
            .iter()
            .any(|(id, name)| *name == other && c.output_modes.contains_key(id))
    });
    let mut on_other = rig.cover(&other);
    if on_other.size != rotated_size {
        rig.show(
            &mut on_other,
            "the covering surface on the replugged display, rotated",
            |size| size == rotated_size,
        );
    }
    stroke(
        &mut rig,
        &mut devices,
        "touch",
        &on_other,
        true,
        (0.25, 0.375),
        (0.625, 0.75),
        "touch on the replugged display",
    );

    // 6. Pens, after every touch check (see the module notes): the pen
    //    display follows its map_to_output rule onto the rotated display,
    //    the pen tablet without a display covers the whole primary.
    pen_stroke(
        &mut rig,
        &mut devices,
        "display",
        PEN_DISPLAY,
        &on_other,
        true,
        "pen display on the rotated display",
    );
    pen_stroke(
        &mut rig,
        &mut devices,
        "tablet",
        PEN_TABLET,
        &on_primary,
        false,
        "pen tablet on the primary display",
    );

    let status = devices.finish().expect("the uinput helper exits");
    assert!(status.success(), "uinput helper: {status}");
    on_other.destroy();
    on_primary.destroy();
    rig.queue
        .roundtrip(&mut rig.client)
        .expect("final roundtrip");
}

impl Dispatch<WlRegistry, ()> for InputClient {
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
                "wl_seat" => state.seat = Some(registry.bind(name, version.min(7), qh, ())),
                "zwlr_layer_shell_v1" => {
                    state.layer_shell = Some(registry.bind(name, version.min(4), qh, ()))
                }
                "zwp_tablet_manager_v2" => {
                    state.tablet_manager = Some(registry.bind(name, 1, qh, ()))
                }
                "wl_output" => {
                    let output: WlOutput = registry.bind(name, version.min(4), qh, ());
                    state.output_globals.insert(name, output);
                }
                _ => {}
            },
            wl_registry::Event::GlobalRemove { name } => {
                if let Some(output) = state.output_globals.remove(&name) {
                    let id = output.id().protocol_id();
                    state.output_names.remove(&id);
                    state.output_modes.remove(&id);
                    output.release();
                }
            }
            _ => {}
        }
        if state.tablet_seat.is_none() {
            if let (Some(manager), Some(seat)) = (&state.tablet_manager, &state.seat) {
                let tablet_seat = manager.get_tablet_seat(seat, qh, ());
                state.tablet_seat = Some(tablet_seat);
            }
        }
    }
}

impl Dispatch<WlOutput, ()> for InputClient {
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

impl Dispatch<WlSeat, ()> for InputClient {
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
            if capabilities.contains(wl_seat::Capability::Touch) && state.touch.is_none() {
                state.touch = Some(seat.get_touch(qh, ()));
            }
        }
    }
}

impl Dispatch<WlTouch, ()> for InputClient {
    fn event(
        state: &mut Self,
        _: &WlTouch,
        event: wl_touch::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let event = match event {
            wl_touch::Event::Down {
                surface, id, x, y, ..
            } => Touch::Down {
                surface: surface.id().protocol_id(),
                id,
                x,
                y,
            },
            wl_touch::Event::Motion { id, x, y, .. } => Touch::Motion { id, x, y },
            wl_touch::Event::Up { id, .. } => Touch::Up { id },
            wl_touch::Event::Cancel => Touch::Cancel,
            _ => return,
        };
        state.touch_events.push(event);
    }
}

impl Dispatch<ZwlrLayerSurfaceV1, ()> for InputClient {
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

impl Dispatch<WlCallback, u32> for InputClient {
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

impl Dispatch<ZwpTabletSeatV2, ()> for InputClient {
    fn event(
        _: &mut Self,
        _: &ZwpTabletSeatV2,
        _: zwp_tablet_seat_v2::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
    }

    wayland_client::event_created_child!(InputClient, ZwpTabletSeatV2, [
        zwp_tablet_seat_v2::EVT_TABLET_ADDED_OPCODE => (ZwpTabletV2, ()),
        zwp_tablet_seat_v2::EVT_TOOL_ADDED_OPCODE => (ZwpTabletToolV2, ()),
        zwp_tablet_seat_v2::EVT_PAD_ADDED_OPCODE => (ZwpTabletPadV2, ())
    ]);
}

impl Dispatch<ZwpTabletV2, ()> for InputClient {
    fn event(
        state: &mut Self,
        tablet: &ZwpTabletV2,
        event: zwp_tablet_v2::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let zwp_tablet_v2::Event::Name { name } = event {
            state.tablet_names.insert(tablet.id().protocol_id(), name);
        }
    }
}

impl Dispatch<ZwpTabletToolV2, ()> for InputClient {
    fn event(
        state: &mut Self,
        _: &ZwpTabletToolV2,
        event: zwp_tablet_tool_v2::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let event = match event {
            zwp_tablet_tool_v2::Event::ProximityIn {
                tablet, surface, ..
            } => Tool::In {
                tablet: state
                    .tablet_names
                    .get(&tablet.id().protocol_id())
                    .cloned()
                    .unwrap_or_default(),
                surface: surface.id().protocol_id(),
            },
            zwp_tablet_tool_v2::Event::ProximityOut => Tool::Out,
            zwp_tablet_tool_v2::Event::Down { .. } => Tool::Down,
            zwp_tablet_tool_v2::Event::Up => Tool::Up,
            zwp_tablet_tool_v2::Event::Motion { x, y } => Tool::Motion { x, y },
            zwp_tablet_tool_v2::Event::Pressure { pressure } => Tool::Pressure(pressure),
            zwp_tablet_tool_v2::Event::Button {
                button,
                state: WEnum::Value(pressed),
                ..
            } => Tool::Button {
                button,
                pressed: pressed == zwp_tablet_tool_v2::ButtonState::Pressed,
            },
            _ => return,
        };
        state.tool_events.push(event);
    }
}

delegate_noop!(InputClient: ignore WlCompositor);
delegate_noop!(InputClient: ignore WlShm);
delegate_noop!(InputClient: ignore WlShmPool);
delegate_noop!(InputClient: ignore WlBuffer);
delegate_noop!(InputClient: ignore WlSurface);
delegate_noop!(InputClient: ignore ZwlrLayerShellV1);
delegate_noop!(InputClient: ignore ZwpTabletManagerV2);
delegate_noop!(InputClient: ignore ZwpTabletPadV2);
