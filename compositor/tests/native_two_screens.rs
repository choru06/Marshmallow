// SPDX-License-Identifier: GPL-3.0-or-later
//! A native session on one GPU with two displays, driven by real Wayland
//! clients. CI runs it in a QEMU guest whose virtio-gpu device has two heads
//! (`tests/native-two-screens-vm.sh`); the guest helper forces connectors on
//! and off and reads the DRM debugfs state to tell who scans out where.
//!
//! The harness here is a trimmed copy of the one in `multi_output.rs`, plus
//! wl_surface enter/leave tracking and presentation sync outputs. It can be
//! folded back into that file once the open changes to it have landed.
#![cfg(feature = "native-session")]
// Setup failures in tests should abort loudly.
#![allow(clippy::expect_used, clippy::unwrap_used)]

use std::{
    collections::{BTreeMap, BTreeSet},
    fs::{self, File},
    io::{Read as _, Write as _},
    net::Shutdown,
    os::{
        fd::AsFd,
        unix::{fs::PermissionsExt, net::UnixStream},
    },
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::atomic::{AtomicU32, Ordering},
    thread,
    time::{Duration, Instant},
};

use wayland_client::{
    delegate_noop,
    protocol::{
        wl_buffer::WlBuffer,
        wl_compositor::WlCompositor,
        wl_output::{self, WlOutput},
        wl_registry::{self, WlRegistry},
        wl_shm::{self, WlShm},
        wl_shm_pool::WlShmPool,
        wl_surface::{self, WlSurface},
    },
    Connection, Dispatch, EventQueue, Proxy, QueueHandle, WEnum,
};
use wayland_protocols::{
    ext::session_lock::v1::client::{
        ext_session_lock_manager_v1::ExtSessionLockManagerV1,
        ext_session_lock_surface_v1::{self, ExtSessionLockSurfaceV1},
        ext_session_lock_v1::{self, ExtSessionLockV1},
    },
    wp::presentation_time::client::{
        wp_presentation::WpPresentation,
        wp_presentation_feedback::{self, WpPresentationFeedback},
    },
    xdg::shell::client::{
        xdg_surface::{self, XdgSurface},
        xdg_toplevel::{self, XdgToplevel},
        xdg_wm_base::{self, XdgWmBase},
    },
};
use wayland_protocols_wlr::layer_shell::v1::client::{
    zwlr_layer_shell_v1::{self, ZwlrLayerShellV1},
    zwlr_layer_surface_v1::{self, ZwlrLayerSurfaceV1},
};
use wayland_protocols_wlr::output_management::v1::client::{
    zwlr_output_configuration_head_v1::ZwlrOutputConfigurationHeadV1,
    zwlr_output_configuration_v1::{self, ZwlrOutputConfigurationV1},
    zwlr_output_head_v1::{self, ZwlrOutputHeadV1},
    zwlr_output_manager_v1::{self, ZwlrOutputManagerV1},
    zwlr_output_mode_v1::{self, ZwlrOutputModeV1},
};

#[path = "native_two_screens/direct_scanout.rs"]
mod direct_scanout;

#[path = "native_two_screens/secondary_edits.rs"]
mod secondary_edits;

#[path = "native_two_screens/touch_pen.rs"]
mod touch_pen;

#[path = "native_two_screens/keyboard_pointer.rs"]
mod keyboard_pointer;

/// Hotplug, VT switches and modesets on a software GPU in a guest are slower
/// than headless frames.
const TIMEOUT: Duration = Duration::from_secs(20);
const SOCKET: &str = "wayland-test";

static NEXT_ID: AtomicU32 = AtomicU32::new(0);

/// A compositor process on a private XDG_RUNTIME_DIR, its log in a file;
/// killed on drop.
struct Compositor {
    child: Child,
    runtime_dir: PathBuf,
}

impl Compositor {
    fn start(args: &[&str], log: &Path) -> Self {
        let id = NEXT_ID.fetch_add(1, Ordering::SeqCst);
        let runtime_dir =
            std::env::temp_dir().join(format!("mm-two-screens-{}-{id}", std::process::id()));
        let _ = fs::remove_dir_all(&runtime_dir);
        fs::create_dir_all(&runtime_dir).expect("create runtime dir");
        fs::set_permissions(&runtime_dir, fs::Permissions::from_mode(0o700))
            .expect("chmod runtime dir");
        let mut child = Command::new(env!("CARGO_BIN_EXE_marshmallow-compositor"))
            .args(["--backend", "headless", "--socket", SOCKET])
            .args(args)
            .env("XDG_RUNTIME_DIR", &runtime_dir)
            .env_remove("WAYLAND_DISPLAY")
            .env("RUST_LOG", "info")
            .stdin(Stdio::null())
            .stderr(Stdio::from(
                File::create(log).expect("create compositor log"),
            ))
            .spawn()
            .expect("start compositor");
        let socket = runtime_dir.join(SOCKET);
        let deadline = Instant::now() + TIMEOUT;
        while !socket.exists() {
            if let Some(status) = child.try_wait().expect("poll compositor startup") {
                panic!("compositor exited before socket appeared: {status}");
            }
            assert!(
                Instant::now() < deadline,
                "compositor socket did not appear"
            );
            thread::sleep(Duration::from_millis(20));
        }
        Self { child, runtime_dir }
    }

    fn connect(&self) -> (Connection, EventQueue<Client>, Client) {
        let stream =
            UnixStream::connect(self.runtime_dir.join(SOCKET)).expect("connect to compositor");
        let connection = Connection::from_socket(stream).expect("wayland connection");
        let mut queue = connection.new_event_queue();
        let qh = queue.handle();
        connection.display().get_registry(&qh, ());
        let mut client = Client {
            shm_dir: self.runtime_dir.clone(),
            ..Client::default()
        };
        queue.roundtrip(&mut client).expect("registry roundtrip");
        queue.roundtrip(&mut client).expect("output roundtrip");
        (connection, queue, client)
    }

    /// One request on the compositor's IPC socket; the JSON reply.
    fn ipc(&self, request: &str) -> String {
        let path = self
            .runtime_dir
            .join(format!("marshmallow-compositor-{SOCKET}.sock"));
        let mut stream = UnixStream::connect(&path).expect("connect to compositor IPC");
        stream
            .set_read_timeout(Some(Duration::from_secs(5)))
            .expect("IPC timeout");
        stream
            .write_all(format!("{request}\n").as_bytes())
            .expect("send IPC request");
        stream
            .shutdown(Shutdown::Write)
            .expect("finish IPC request");
        let mut reply = String::new();
        stream.read_to_string(&mut reply).expect("read IPC reply");
        reply
    }
}

impl Drop for Compositor {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
        let _ = fs::remove_dir_all(&self.runtime_dir);
    }
}

#[derive(Default)]
struct Client {
    shm_dir: PathBuf,
    compositor: Option<WlCompositor>,
    shm: Option<WlShm>,
    wm_base: Option<XdgWmBase>,
    layer_shell: Option<ZwlrLayerShellV1>,
    lock_manager: Option<ExtSessionLockManagerV1>,
    presentation: Option<WpPresentation>,
    /// wl_output proxies by protocol id, with their names and current modes.
    outputs: BTreeMap<u32, WlOutput>,
    /// Advertised registry name -> protocol id. A removed proxy may live on.
    output_globals: BTreeMap<u32, u32>,
    draft: secondary_edits::Draft,
    output_names: BTreeMap<u32, String>,
    output_modes: BTreeMap<u32, (i32, i32, i32)>,
    /// Outputs each surface (by protocol id) has entered and not left.
    surface_outputs: BTreeMap<u32, BTreeSet<u32>>,
    xdg_configure: Option<(XdgSurface, u32)>,
    // This client has one xdg_toplevel. Its state takes effect at the
    // following xdg_surface.configure, not the role event alone.
    pending_fullscreen: Option<(i32, i32)>,
    configured_fullscreen: Option<(i32, i32)>,
    layer_configure: Option<(u32, u32, u32)>,
    lock_configure: Option<(u32, u32, u32)>,
    locked: bool,
    lock_finished: bool,
    /// sync_output of each presentation feedback not yet answered.
    feedback_sync: BTreeMap<u32, u32>,
    /// (surface id, output it was presented on) for every presented feedback.
    presented: Vec<(u32, Option<u32>)>,
    discarded: usize,
    feedback_requested: usize,
    /// wlr-output-management state: heads and modes by protocol id.
    output_manager: Option<ZwlrOutputManagerV1>,
    output_manager_serial: Option<u32>,
    heads: BTreeMap<u32, Head>,
    modes: BTreeMap<u32, HeadMode>,
    configuration_result: Option<&'static str>,
}

#[derive(Default)]
struct Head {
    proxy: Option<ZwlrOutputHeadV1>,
    name: String,
    modes: Vec<u32>,
    current: Option<u32>,
}

#[derive(Default)]
struct HeadMode {
    proxy: Option<ZwlrOutputModeV1>,
    size: (i32, i32),
    refresh: i32,
    preferred: bool,
}

impl Client {
    fn global<T: Clone>(value: &Option<T>, name: &str) -> T {
        value
            .clone()
            .unwrap_or_else(|| panic!("compositor does not advertise {name}"))
    }

    /// An shm buffer filled with one ARGB colour.
    fn buffer(&self, qh: &QueueHandle<Self>, width: i32, height: i32, argb: u32) -> WlBuffer {
        let stride = width * 4;
        let size = stride * height;
        let path = self
            .shm_dir
            .join(format!("buffer-{}", NEXT_ID.fetch_add(1, Ordering::SeqCst)));
        let mut file = File::options()
            .create(true)
            .truncate(true)
            .read(true)
            .write(true)
            .open(&path)
            .expect("create shm file");
        let pixel = argb.to_le_bytes();
        let data: Vec<u8> = pixel.iter().copied().cycle().take(size as usize).collect();
        file.write_all(&data).expect("fill shm file");
        let _ = fs::remove_file(&path);
        let pool = Self::global(&self.shm, "wl_shm").create_pool(file.as_fd(), size, qh, ());
        let buffer = pool.create_buffer(0, width, height, stride, wl_shm::Format::Argb8888, qh, ());
        pool.destroy();
        buffer
    }

    fn output_named(&self, name: &str) -> u32 {
        *self
            .output_names
            .iter()
            .find(|(_, value)| value.as_str() == name)
            .unwrap_or_else(|| panic!("no wl_output named {name}: {:?}", self.output_names))
            .0
    }

    fn on_outputs(&self, surface: &WlSurface) -> BTreeSet<u32> {
        self.surface_outputs
            .get(&surface.id().protocol_id())
            .cloned()
            .unwrap_or_default()
    }

    /// The output-management head named `name` (the wl_output name).
    fn head_named(&self, name: &str) -> &Head {
        self.heads
            .values()
            .find(|head| head.name == name)
            .unwrap_or_else(|| panic!("no output-management head named {name}"))
    }

    /// Size of the current mode of the head named `name`, as the
    /// output-management protocol reports it.
    fn head_mode_size(&self, name: &str) -> Option<(i32, i32)> {
        let head = self.heads.values().find(|head| head.name == name)?;
        head.current
            .and_then(|mode| self.modes.get(&mode))
            .map(|mode| mode.size)
    }

    fn presented_on(&self, surface: &WlSurface, output: u32) -> usize {
        let id = surface.id().protocol_id();
        self.presented
            .iter()
            .filter(|(tag, sync)| *tag == id && *sync == Some(output))
            .count()
    }
}

fn wait_until(
    queue: &mut EventQueue<Client>,
    client: &mut Client,
    what: &str,
    done: impl Fn(&Client) -> bool,
) {
    let deadline = Instant::now() + TIMEOUT;
    while !done(client) {
        assert!(Instant::now() < deadline, "timed out waiting for {what}");
        queue.roundtrip(client).expect("roundtrip");
        thread::sleep(Duration::from_millis(10));
    }
}

impl Dispatch<WlRegistry, ()> for Client {
    fn event(
        state: &mut Self,
        registry: &WlRegistry,
        event: wl_registry::Event,
        _: &(),
        _: &Connection,
        qh: &QueueHandle<Self>,
    ) {
        if let wl_registry::Event::GlobalRemove { name } = event {
            if let Some(id) = state.output_globals.remove(&name) {
                state.output_names.remove(&id);
                state.output_modes.remove(&id);
            }
            return;
        }
        let wl_registry::Event::Global {
            name,
            interface,
            version,
        } = event
        else {
            return;
        };
        match interface.as_str() {
            "wl_compositor" => state.compositor = Some(registry.bind(name, version.min(6), qh, ())),
            "wl_shm" => state.shm = Some(registry.bind(name, 1, qh, ())),
            "xdg_wm_base" => state.wm_base = Some(registry.bind(name, version.min(5), qh, ())),
            "zwlr_layer_shell_v1" => {
                state.layer_shell = Some(registry.bind(name, version.min(4), qh, ()))
            }
            "wl_seat" => state.draft.seat = Some(registry.bind(name, version.min(7), qh, ())),
            "zwp_virtual_keyboard_manager_v1" => {
                state.draft.manager = Some(registry.bind(name, 1, qh, ()));
            }
            "wl_output" => {
                let output: WlOutput = registry.bind(name, version.min(4), qh, ());
                state.output_globals.insert(name, output.id().protocol_id());
                state.outputs.insert(output.id().protocol_id(), output);
            }
            "wp_presentation" => state.presentation = Some(registry.bind(name, 1, qh, ())),
            "zwlr_output_manager_v1" => {
                state.output_manager = Some(registry.bind(name, version.min(4), qh, ()))
            }
            "ext_session_lock_manager_v1" => {
                state.lock_manager = Some(registry.bind(name, 1, qh, ()))
            }
            _ => {}
        }
    }
}

impl Dispatch<WlOutput, ()> for Client {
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
                refresh,
            } if flags.contains(wl_output::Mode::Current) => {
                state.output_modes.insert(id, (width, height, refresh));
            }
            _ => {}
        }
    }
}

impl Dispatch<WlSurface, ()> for Client {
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

impl Dispatch<XdgWmBase, ()> for Client {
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

impl Dispatch<XdgSurface, ()> for Client {
    fn event(
        state: &mut Self,
        surface: &XdgSurface,
        event: xdg_surface::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let xdg_surface::Event::Configure { serial } = event {
            state.configured_fullscreen = state.pending_fullscreen;
            state.xdg_configure = Some((surface.clone(), serial));
        }
    }
}

impl Dispatch<ZwlrLayerSurfaceV1, ()> for Client {
    fn event(
        state: &mut Self,
        _: &ZwlrLayerSurfaceV1,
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
            state.layer_configure = Some((serial, width, height));
        }
    }
}

impl Dispatch<ExtSessionLockV1, ()> for Client {
    fn event(
        state: &mut Self,
        _: &ExtSessionLockV1,
        event: ext_session_lock_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match event {
            ext_session_lock_v1::Event::Locked => state.locked = true,
            ext_session_lock_v1::Event::Finished => state.lock_finished = true,
            _ => {}
        }
    }
}

impl Dispatch<ExtSessionLockSurfaceV1, ()> for Client {
    fn event(
        state: &mut Self,
        _: &ExtSessionLockSurfaceV1,
        event: ext_session_lock_surface_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let ext_session_lock_surface_v1::Event::Configure {
            serial,
            width,
            height,
        } = event
        {
            state.lock_configure = Some((serial, width, height));
        }
    }
}

/// The user data is the protocol id of the surface the feedback is for.
impl Dispatch<WpPresentationFeedback, u32> for Client {
    fn event(
        state: &mut Self,
        feedback: &WpPresentationFeedback,
        event: wp_presentation_feedback::Event,
        surface: &u32,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let id = feedback.id().protocol_id();
        match event {
            wp_presentation_feedback::Event::SyncOutput { output } => {
                state.feedback_sync.insert(id, output.id().protocol_id());
            }
            wp_presentation_feedback::Event::Presented { .. } => {
                let sync = state.feedback_sync.remove(&id);
                state.presented.push((*surface, sync));
            }
            wp_presentation_feedback::Event::Discarded => {
                state.feedback_sync.remove(&id);
                state.discarded += 1;
            }
            _ => {}
        }
    }
}

impl Dispatch<ZwlrOutputManagerV1, ()> for Client {
    fn event(
        state: &mut Self,
        _: &ZwlrOutputManagerV1,
        event: zwlr_output_manager_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match event {
            zwlr_output_manager_v1::Event::Head { head } => {
                state.heads.insert(
                    head.id().protocol_id(),
                    Head {
                        proxy: Some(head),
                        ..Head::default()
                    },
                );
            }
            zwlr_output_manager_v1::Event::Done { serial } => {
                state.output_manager_serial = Some(serial)
            }
            _ => {}
        }
    }

    wayland_client::event_created_child!(Client, ZwlrOutputManagerV1, [
        zwlr_output_manager_v1::EVT_HEAD_OPCODE => (ZwlrOutputHeadV1, ()),
    ]);
}

impl Dispatch<ZwlrOutputHeadV1, ()> for Client {
    fn event(
        state: &mut Self,
        proxy: &ZwlrOutputHeadV1,
        event: zwlr_output_head_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let id = proxy.id().protocol_id();
        match event {
            zwlr_output_head_v1::Event::Finished => {
                state.heads.remove(&id);
                return;
            }
            zwlr_output_head_v1::Event::Mode { mode } => {
                let mode_id = mode.id().protocol_id();
                state.modes.insert(
                    mode_id,
                    HeadMode {
                        proxy: Some(mode),
                        ..HeadMode::default()
                    },
                );
                state.heads.entry(id).or_default().modes.push(mode_id);
            }
            zwlr_output_head_v1::Event::Name { name } => {
                state.heads.entry(id).or_default().name = name
            }
            zwlr_output_head_v1::Event::CurrentMode { mode } => {
                state.heads.entry(id).or_default().current = Some(mode.id().protocol_id());
            }
            _ => {}
        }
    }

    wayland_client::event_created_child!(Client, ZwlrOutputHeadV1, [
        zwlr_output_head_v1::EVT_MODE_OPCODE => (ZwlrOutputModeV1, ()),
    ]);
}

impl Dispatch<ZwlrOutputModeV1, ()> for Client {
    fn event(
        state: &mut Self,
        proxy: &ZwlrOutputModeV1,
        event: zwlr_output_mode_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let id = proxy.id().protocol_id();
        match event {
            zwlr_output_mode_v1::Event::Size { width, height } => {
                state.modes.entry(id).or_default().size = (width, height)
            }
            zwlr_output_mode_v1::Event::Refresh { refresh } => {
                state.modes.entry(id).or_default().refresh = refresh
            }
            zwlr_output_mode_v1::Event::Preferred => {
                state.modes.entry(id).or_default().preferred = true
            }
            zwlr_output_mode_v1::Event::Finished => {
                state.modes.remove(&id);
            }
            _ => {}
        }
    }
}

impl Dispatch<ZwlrOutputConfigurationV1, ()> for Client {
    fn event(
        state: &mut Self,
        _: &ZwlrOutputConfigurationV1,
        event: zwlr_output_configuration_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        state.configuration_result = Some(match event {
            zwlr_output_configuration_v1::Event::Succeeded => "succeeded",
            zwlr_output_configuration_v1::Event::Failed => "failed",
            zwlr_output_configuration_v1::Event::Cancelled => "cancelled",
            _ => "unknown",
        });
    }
}

delegate_noop!(Client: ignore ZwlrOutputConfigurationHeadV1);
delegate_noop!(Client: ignore WpPresentation);
delegate_noop!(Client: ignore WlCompositor);
delegate_noop!(Client: ignore WlShm);
delegate_noop!(Client: ignore WlShmPool);
delegate_noop!(Client: ignore WlBuffer);
delegate_noop!(Client: ignore ZwlrLayerShellV1);
delegate_noop!(Client: ignore ExtSessionLockManagerV1);

/// Commits one buffer with presentation feedback and waits until it was
/// presented with `output` as its sync output: a real page flip on that
/// display's CRTC.
fn present_on(
    queue: &mut EventQueue<Client>,
    client: &mut Client,
    surface: &WlSurface,
    size: (i32, i32),
    argb: u32,
    output: u32,
    what: &str,
) {
    let qh = queue.handle();
    let before = client.presented_on(surface, output);
    let buffer = client.buffer(&qh, size.0, size.1, argb);
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, size.0, size.1);
    let _feedback = Client::global(&client.presentation, "wp_presentation").feedback(
        surface,
        &qh,
        surface.id().protocol_id(),
    );
    client.feedback_requested += 1;
    surface.commit();
    wait_until(queue, client, what, |c| {
        c.presented_on(surface, output) > before
    });
}

/// Waits until every requested presentation feedback was answered, so that a
/// late `presented` cannot be taken for a frame after the next step.
fn settle_feedback(queue: &mut EventQueue<Client>, client: &mut Client) {
    wait_until(queue, client, "outstanding presentation feedback", |c| {
        c.presented.len() + c.discarded == c.feedback_requested
    });
}

/// Runs the guest helper: `vt-away`, `vt-back`, `unplug NAME`, `replug NAME`,
/// `scanout NAME` (waits until the compositor's framebuffer is on an active
/// CRTC driving that connector) or `dark NAME` (waits until nothing is).
fn control(args: &[&str]) {
    let helper =
        std::env::var("MARSHMALLOW_TEST_NATIVE_CONTROL").expect("set native control helper");
    let status = Command::new(&helper)
        .args(args)
        .status()
        .expect("run native control helper");
    assert!(status.success(), "native control {args:?} failed: {status}");
}

/// Prints the compositor log when an assertion fails, before cleanup.
struct LogOnPanic(PathBuf);

impl Drop for LogOnPanic {
    fn drop(&mut self) {
        if thread::panicking() {
            eprintln!(
                "--- compositor log {} ---\n{}",
                self.0.display(),
                fs::read_to_string(&self.0).unwrap_or_default()
            );
        }
    }
}

/// Waits until the compositor log has `needle` at least `count` times, while
/// keeping the client connection serviced.
fn wait_for_log(
    queue: &mut EventQueue<Client>,
    client: &mut Client,
    log: &Path,
    needle: &str,
    count: usize,
) {
    let deadline = Instant::now() + TIMEOUT;
    while fs::read_to_string(log)
        .unwrap_or_default()
        .matches(needle)
        .count()
        < count
    {
        assert!(
            Instant::now() < deadline,
            "timed out waiting for compositor log: {needle}"
        );
        queue.roundtrip(client).expect("compositor connection");
        thread::sleep(Duration::from_millis(20));
    }
}

/// The value of `"name"` in the IPC `outputs` reply's entry that is
/// `"primary":true`.
fn ipc_primary_output(reply: &str) -> String {
    let end = reply
        .find("\"primary\":true")
        .unwrap_or_else(|| panic!("no primary output in {reply}"));
    let start = reply[..end].rfind("\"name\":\"").expect("output name") + "\"name\":\"".len();
    let len = reply[start..].find('"').expect("end of output name");
    reply[start..start + len].to_owned()
}

/// Lines of a marker file the session's start-up commands append to.
fn marker_lines(path: &Path) -> Vec<String> {
    fs::read_to_string(path)
        .unwrap_or_default()
        .lines()
        .map(str::to_owned)
        .collect()
}

/// The pid a marker line ends with (`autostart 123`).
fn marker_pid(line: &str) -> u32 {
    line.rsplit(' ')
        .next()
        .and_then(|pid| pid.parse().ok())
        .unwrap_or_else(|| panic!("no pid in marker line {line:?}"))
}

/// One session, two displays on one GPU. Covers, in order: both displays lit
/// at start (a wl_output with a mode each, a frame presented on each, the
/// compositor's framebuffers on two active CRTCs); a window moved from one
/// display to the other and presented there; unplugging the primary display
/// (its window and a shell layer surface move to the other display, which
/// also takes the lock surface) and plugging it back (the window returns);
/// a mode chosen through output management kept across another replug and
/// a VT round trip; and the config's autostart having run exactly once,
/// before `--spawn`, through all of that and a config reload.
#[test]
#[ignore = "requires a seat daemon on an active VT, a DRM device with two connected displays and MARSHMALLOW_TEST_NATIVE_CONTROL"]
fn native_two_screens_share_one_session() {
    exercise_two_screens(None);
}

#[test]
#[ignore = "requires the isolated two-screen GBM guest and its hotplug helper"]
fn native_gbm_secondary_transfer() {
    exercise_two_screens(Some(direct_scanout::Policy::Observe));
}

#[test]
#[ignore = "requires a two-screen fixture capable of client direct scanout on both heads"]
fn native_gbm_secondary_require_direct() {
    exercise_two_screens(Some(direct_scanout::Policy::RequireDirect));
}

fn exercise_two_screens(dmabuf: Option<direct_scanout::Policy>) {
    let device = std::env::var("MARSHMALLOW_TEST_NATIVE_DEVICE").expect("set DRM primary node");
    let connectors = std::env::var("MARSHMALLOW_TEST_NATIVE_CONNECTORS")
        .expect("set two comma-separated connectors");
    let connectors: Vec<&str> = connectors.split(',').collect();
    assert_eq!(
        connectors.len(),
        2,
        "two connectors expected: {connectors:?}"
    );
    let render = std::env::var("MARSHMALLOW_TEST_RENDER_NODE").expect("set render node");

    let dir = std::env::temp_dir().join(format!("mm-two-screens-files-{}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).expect("test directory");
    let log = dir.join("compositor.log");
    let _dump = LogOnPanic(log.clone());
    let autostart_marker = dir.join("autostart");
    let spawn_marker = dir.join("spawn");
    let config = dir.join("compositor.toml");
    let spawn = format!("echo spawn $$ >> {}", spawn_marker.display());
    let config_arg = config.to_string_lossy().into_owned();
    let mut args = vec![
        "--native-output",
        &device,
        "auto",
        "--headless-gles",
        "--render-node",
        &render,
        "--native-resume",
        "--config",
        &config_arg,
        "--exit-after",
        "300",
    ];
    if dmabuf.is_some() {
        // No entry animation should disqualify the first client buffer.
        fs::write(
            &config,
            "window_animation_ms = 0\nviewport_animation_ms = 0\n",
        )
        .expect("write GBM fixture config");
        args.extend(["--native-gbm", "--no-autostart"]);
    } else {
        fs::write(
            &config,
            format!(
                "autostart = [[\"sh\", \"-c\", \"echo autostart $$ >> {}\"]]\n",
                autostart_marker.display()
            ),
        )
        .expect("write config");
        args.extend(["--spawn", &spawn]);
    }
    let compositor = Compositor::start(&args, &log);
    let (connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();

    // 1. Both displays light up: a wl_output with a current mode each, the
    //    compositor's framebuffers on two active CRTCs, and a frame
    //    presented on each display.
    wait_until(
        &mut queue,
        &mut client,
        "two wl_outputs with names and modes",
        |c| c.output_names.len() == 2 && c.output_modes.len() == 2,
    );
    // The primary output keeps the backend's own name; a display adopted
    // next to it is named after its connector.
    let primary_name = ipc_primary_output(&compositor.ipc("outputs"));
    let primary = client.output_named(&primary_name);
    let (other, other_name) = client
        .output_names
        .iter()
        .find(|(id, _)| **id != primary)
        .map(|(id, name)| (*id, name.clone()))
        .unwrap();
    assert!(
        connectors.contains(&other_name.as_str()),
        "the second output {other_name} is not one of {connectors:?}"
    );
    let primary_connector =
        (*connectors.iter().find(|name| **name != other_name).unwrap()).to_owned();
    let other_connector = other_name.clone();
    for (id, connector) in [(primary, &primary_connector), (other, &other_connector)] {
        let (width, height, refresh) = client.output_modes[&id];
        assert!(
            width > 0 && height > 0 && refresh > 0,
            "the output on {connector} has no usable mode: {:?}",
            client.output_modes[&id]
        );
        control(&["scanout", connector]);
    }
    // Logical width of each display, as its layer surfaces are configured.
    let mut strip_widths = BTreeMap::new();
    for (id, name) in [(primary, &primary_name), (other, &other_name)] {
        let output = client.outputs[&id].clone();
        let surface = Client::global(&client.compositor, "wl_compositor").create_surface(&qh, ());
        let layer = Client::global(&client.layer_shell, "zwlr_layer_shell_v1").get_layer_surface(
            &surface,
            Some(&output),
            zwlr_layer_shell_v1::Layer::Top,
            format!("strip-{name}"),
            &qh,
            (),
        );
        layer.set_size(0, 40);
        layer.set_anchor(
            zwlr_layer_surface_v1::Anchor::Top
                | zwlr_layer_surface_v1::Anchor::Left
                | zwlr_layer_surface_v1::Anchor::Right,
        );
        surface.commit();
        wait_until(&mut queue, &mut client, "per-output layer configure", |c| {
            c.layer_configure.is_some()
        });
        let (serial, width, height) = client.layer_configure.take().unwrap();
        assert!(
            width > 0 && height == 40,
            "layer surface on {name} configured as {width}x{height}"
        );
        strip_widths.insert(id, width);
        layer.ack_configure(serial);
        present_on(
            &mut queue,
            &mut client,
            &surface,
            (width as i32, height as i32),
            0xff_00_ff_00,
            id,
            "a frame presented on each display",
        );
        layer.destroy();
        surface.destroy();
    }

    // 2. A window moves from the display it opened on to the other one and
    //    is presented there, then comes back.
    let surface = Client::global(&client.compositor, "wl_compositor").create_surface(&qh, ());
    let xdg_surface =
        Client::global(&client.wm_base, "xdg_wm_base").get_xdg_surface(&surface, &qh, ());
    let toplevel: XdgToplevel = xdg_surface.get_toplevel(&qh, ());
    toplevel.set_title("two screens".into());
    surface.commit();
    wait_until(&mut queue, &mut client, "initial xdg configure", |c| {
        c.xdg_configure.is_some()
    });
    let (_, serial) = client.xdg_configure.take().unwrap();
    xdg_surface.ack_configure(serial);
    let size = (320, 240);
    let buffer = client.buffer(&qh, size.0, size.1, 0xff_ff_00_00);
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, size.0, size.1);
    surface.commit();
    wait_until(
        &mut queue,
        &mut client,
        "the window entering one display",
        |c| c.on_outputs(&surface).len() == 1,
    );
    let start = *client.on_outputs(&surface).iter().next().unwrap();
    let target = if start == primary { other } else { primary };
    present_on(
        &mut queue,
        &mut client,
        &surface,
        size,
        0xff_ff_80_00,
        start,
        "the window presented where it opened",
    );
    let deadline = Instant::now() + TIMEOUT;
    while !compositor.ipc("windows").contains("\"focused\":true") {
        assert!(Instant::now() < deadline, "the new window never got focus");
        queue.roundtrip(&mut client).expect("roundtrip");
        thread::sleep(Duration::from_millis(20));
    }
    // In the dedicated GBM guest begin the hotplug test on the secondary,
    // even when the window opened there. The original test always moves.
    if dmabuf.is_none() || start != other {
        let moved = compositor.ipc("action move-to-output-next");
        assert!(
            moved.contains("\"ok\":true"),
            "move-to-output-next: {moved}"
        );
        wait_until(
            &mut queue,
            &mut client,
            "the window on the other display",
            |c| c.on_outputs(&surface) == BTreeSet::from([target]),
        );
        present_on(
            &mut queue,
            &mut client,
            &surface,
            size,
            0xff_00_80_ff,
            target,
            "the moved window presented on the other display",
        );
    }
    if let Some(policy) = dmabuf {
        assert_eq!(client.on_outputs(&surface), BTreeSet::from([other]));
        let probe = direct_scanout::Probe::new(
            &connection,
            &mut queue,
            &mut client,
            &render,
            primary,
            policy,
        );
        secondary_edits::verify(
            &mut queue,
            &mut client,
            (&surface, &toplevel),
            size,
            (&primary_connector, &other_connector),
            primary,
            Some(&probe),
        );
        settle_feedback(&mut queue, &mut client);
        drop(compositor);
        let _ = fs::remove_dir_all(&dir);
        return;
    }
    let moved = compositor.ipc("action move-to-output-previous");
    assert!(
        moved.contains("\"ok\":true"),
        "move-to-output-previous: {moved}"
    );
    wait_until(
        &mut queue,
        &mut client,
        "the window back where it opened",
        |c| c.on_outputs(&surface) == BTreeSet::from([start]),
    );
    present_on(
        &mut queue,
        &mut client,
        &surface,
        size,
        0xff_80_00_ff,
        start,
        "the window presented after moving back",
    );
    if start != primary {
        let moved = compositor.ipc("action move-to-output-next");
        assert!(
            moved.contains("\"ok\":true"),
            "move-to-output-next: {moved}"
        );
        wait_until(
            &mut queue,
            &mut client,
            "the window on the primary display",
            |c| c.on_outputs(&surface) == BTreeSet::from([primary]),
        );
        present_on(
            &mut queue,
            &mut client,
            &surface,
            size,
            0xff_ff_00_80,
            primary,
            "the window presented on the primary display",
        );
    }

    // 3. Unplugging the primary display hands the session to the other one:
    //    the window and a shell surface that named no output move there and
    //    are presented there, nothing is scanned out on the unplugged
    //    connector, and a lock is confirmed with its surface on the other
    //    display. Plugging it back brings the window home.
    let bar_surface = Client::global(&client.compositor, "wl_compositor").create_surface(&qh, ());
    let bar = Client::global(&client.layer_shell, "zwlr_layer_shell_v1").get_layer_surface(
        &bar_surface,
        None,
        zwlr_layer_shell_v1::Layer::Top,
        "shell-bar".into(),
        &qh,
        (),
    );
    bar.set_size(0, 40);
    bar.set_anchor(
        zwlr_layer_surface_v1::Anchor::Top
            | zwlr_layer_surface_v1::Anchor::Left
            | zwlr_layer_surface_v1::Anchor::Right,
    );
    bar.set_exclusive_zone(40);
    bar_surface.commit();
    wait_until(&mut queue, &mut client, "shell bar configure", |c| {
        c.layer_configure.is_some()
    });
    let (serial, width, height) = client.layer_configure.take().unwrap();
    bar.ack_configure(serial);
    present_on(
        &mut queue,
        &mut client,
        &bar_surface,
        (width as i32, height as i32),
        0xff_20_20_80,
        primary,
        "the shell bar on the primary display",
    );
    settle_feedback(&mut queue, &mut client);
    control(&["unplug", &primary_connector]);
    wait_for_log(
        &mut queue,
        &mut client,
        &log,
        "primary display disconnected",
        1,
    );
    control(&["dark", &primary_connector]);
    wait_until(
        &mut queue,
        &mut client,
        "the window moved off the unplugged display",
        |c| c.on_outputs(&surface) == BTreeSet::from([other]),
    );
    present_on(
        &mut queue,
        &mut client,
        &surface,
        size,
        0xff_00_ff_80,
        other,
        "the evacuated window presented on the remaining display",
    );
    wait_until(
        &mut queue,
        &mut client,
        "the shell bar moved off the unplugged display",
        |c| c.on_outputs(&bar_surface) == BTreeSet::from([other]),
    );
    let other_width = strip_widths[&other];
    if other_width != width {
        wait_until(
            &mut queue,
            &mut client,
            "the moved shell bar configured for the remaining display",
            |c| {
                c.layer_configure
                    .is_some_and(|(_, width, _)| width == other_width)
            },
        );
    }
    let bar_height = match client.layer_configure.take() {
        Some((serial, _, height)) => {
            bar.ack_configure(serial);
            height
        }
        None => height,
    };
    present_on(
        &mut queue,
        &mut client,
        &bar_surface,
        (other_width as i32, bar_height as i32),
        0xff_80_20_20,
        other,
        "the shell bar presented on the remaining display",
    );
    control(&["scanout", &other_connector]);
    let lock = Client::global(&client.lock_manager, "ext_session_lock_manager_v1").lock(&qh, ());
    wait_until(
        &mut queue,
        &mut client,
        "lock confirmed with the primary display unplugged",
        |c| c.locked,
    );
    let lock_surface = Client::global(&client.compositor, "wl_compositor").create_surface(&qh, ());
    let lock_role = lock.get_lock_surface(&lock_surface, &client.outputs[&other].clone(), &qh, ());
    wait_until(&mut queue, &mut client, "lock surface configure", |c| {
        c.lock_configure.is_some()
    });
    let (serial, lock_width, lock_height) = client.lock_configure.take().unwrap();
    lock_role.ack_configure(serial);
    present_on(
        &mut queue,
        &mut client,
        &lock_surface,
        (lock_width as i32, lock_height as i32),
        0xff_20_20_20,
        other,
        "the lock surface presented on the remaining display",
    );
    assert!(!client.lock_finished, "the lock was dropped");
    lock_role.destroy();
    lock.unlock_and_destroy();
    queue.roundtrip(&mut client).expect("unlock roundtrip");
    settle_feedback(&mut queue, &mut client);
    control(&["replug", &primary_connector]);
    wait_for_log(
        &mut queue,
        &mut client,
        &log,
        "primary display reconnected",
        1,
    );
    wait_until(
        &mut queue,
        &mut client,
        "the window back on the replugged display",
        |c| c.on_outputs(&surface) == BTreeSet::from([primary]),
    );
    present_on(
        &mut queue,
        &mut client,
        &surface,
        size,
        0xff_ff_ff_00,
        primary,
        "the window presented on the replugged display",
    );
    control(&["scanout", &primary_connector]);
    control(&["scanout", &other_connector]);

    // 4. A mode chosen through output management that is not the display's
    //    preferred one is kept when the primary display is unplugged and
    //    plugged back in: the wl_output, the output-management head and the
    //    CRTC all show it again. Step 5 checks it across a VT round trip.
    wait_until(&mut queue, &mut client, "output-management heads", |c| {
        c.output_manager_serial.is_some()
            && c.heads.len() == 2
            && c.head_mode_size(&primary_name).is_some()
    });
    let current_size = client.head_mode_size(&primary_name).unwrap();
    let (chosen, chosen_size) = {
        let head = client.head_named(&primary_name);
        let candidates: Vec<(u32, (i32, i32))> = head
            .modes
            .iter()
            .filter_map(|id| client.modes.get(id).map(|mode| (*id, mode)))
            .filter(|(_, mode)| !mode.preferred && mode.size != current_size && mode.refresh > 0)
            .map(|(id, mode)| (id, mode.size))
            .collect();
        *candidates
            .iter()
            .find(|(_, size)| *size == (1024, 768))
            .or_else(|| candidates.first())
            .unwrap_or_else(|| panic!("{primary_name} offers no other mode than {current_size:?}"))
    };
    let manager = Client::global(&client.output_manager, "zwlr_output_manager_v1");
    let configuration =
        manager.create_configuration(client.output_manager_serial.unwrap(), &qh, ());
    for head in client.heads.values() {
        let config_head = configuration.enable_head(head.proxy.as_ref().unwrap(), &qh, ());
        if head.name == primary_name {
            config_head.set_mode(client.modes[&chosen].proxy.as_ref().unwrap());
        }
    }
    client.configuration_result = None;
    configuration.apply();
    wait_until(
        &mut queue,
        &mut client,
        "output configuration result",
        |c| c.configuration_result.is_some(),
    );
    assert_eq!(
        client.configuration_result,
        Some("succeeded"),
        "switching {primary_name} to {chosen_size:?}"
    );
    configuration.destroy();
    let mode_arg = format!("{}x{}", chosen_size.0, chosen_size.1);
    let mode_is_chosen = |c: &Client| {
        c.output_modes.get(&primary).map(|mode| (mode.0, mode.1)) == Some(chosen_size)
            && c.head_mode_size(&primary_name) == Some(chosen_size)
    };
    wait_until(
        &mut queue,
        &mut client,
        "the chosen mode on the primary output",
        mode_is_chosen,
    );
    control(&["mode", &primary_connector, &mode_arg]);
    present_on(
        &mut queue,
        &mut client,
        &surface,
        size,
        0xff_40_ff_40,
        primary,
        "the window presented in the chosen mode",
    );
    settle_feedback(&mut queue, &mut client);
    control(&["unplug", &primary_connector]);
    wait_for_log(
        &mut queue,
        &mut client,
        &log,
        "primary display disconnected",
        2,
    );
    control(&["dark", &primary_connector]);
    control(&["replug", &primary_connector]);
    wait_for_log(
        &mut queue,
        &mut client,
        &log,
        "primary display reconnected",
        2,
    );
    control(&["mode", &primary_connector, &mode_arg]);
    wait_until(
        &mut queue,
        &mut client,
        "the chosen mode kept across the replug",
        mode_is_chosen,
    );
    wait_until(
        &mut queue,
        &mut client,
        "the window back on the replugged display",
        |c| c.on_outputs(&surface) == BTreeSet::from([primary]),
    );
    present_on(
        &mut queue,
        &mut client,
        &surface,
        size,
        0xff_ff_40_40,
        primary,
        "the window presented in the chosen mode after the replug",
    );

    // 5. A VT round trip with two displays: both are scanned out by the
    //    compositor again afterwards, in the same modes, and the window is
    //    presented on each.
    settle_feedback(&mut queue, &mut client);
    control(&["vt-away"]);
    wait_for_log(&mut queue, &mut client, &log, "native session suspended", 1);
    control(&["vt-back"]);
    wait_for_log(
        &mut queue,
        &mut client,
        &log,
        "native session resumed with fresh KMS buffers",
        1,
    );
    present_on(
        &mut queue,
        &mut client,
        &surface,
        size,
        0xff_00_ff_ff,
        primary,
        "the window presented after the VT round trip",
    );
    let moved = compositor.ipc("action move-to-output-next");
    assert!(
        moved.contains("\"ok\":true"),
        "move-to-output-next: {moved}"
    );
    wait_until(
        &mut queue,
        &mut client,
        "the window on the other display after the VT round trip",
        |c| c.on_outputs(&surface) == BTreeSet::from([other]),
    );
    present_on(
        &mut queue,
        &mut client,
        &surface,
        size,
        0xff_ff_ff_ff,
        other,
        "the window presented on the other display after the VT round trip",
    );
    control(&["scanout", &primary_connector]);
    control(&["scanout", &other_connector]);
    control(&["mode", &primary_connector, &mode_arg]);
    wait_until(
        &mut queue,
        &mut client,
        "the chosen mode kept across the VT round trip",
        mode_is_chosen,
    );

    // 6. The config's autostart ran exactly once, and was launched before
    //    the `--spawn` command, through the VT round trip, the hotplug cycle
    //    and a config reload.
    let reloaded = compositor.ipc("reload");
    assert!(reloaded.contains("\"ok\":true"), "reload: {reloaded}");
    wait_for_log(
        &mut queue,
        &mut client,
        &log,
        "config reloaded; autostart remains startup-only",
        1,
    );
    let deadline = Instant::now() + TIMEOUT;
    while marker_lines(&spawn_marker).is_empty() || marker_lines(&autostart_marker).is_empty() {
        assert!(Instant::now() < deadline, "autostart or --spawn never ran");
        thread::sleep(Duration::from_millis(20));
    }
    let autostart = marker_lines(&autostart_marker);
    let spawned = marker_lines(&spawn_marker);
    assert_eq!(
        autostart.len(),
        1,
        "autostart ran more than once: {autostart:?}"
    );
    assert_eq!(spawned.len(), 1, "--spawn ran more than once: {spawned:?}");
    let text = fs::read_to_string(&log).expect("compositor log");
    let launched = |pid: u32| {
        text.find(&format!("spawned pid={pid}\n"))
            .unwrap_or_else(|| panic!("no launch of pid {pid} in the log"))
    };
    assert!(
        launched(marker_pid(&autostart[0])) < launched(marker_pid(&spawned[0])),
        "--spawn was launched before autostart"
    );
    assert_eq!(
        text.matches("starting config autostart").count(),
        1,
        "autostart was started more than once"
    );

    // 7–8. The very same mapped window is still on the secondary display.
    // Unlike primary handover, losing that connector destroys the global.
    secondary_edits::verify(
        &mut queue,
        &mut client,
        (&surface, &toplevel),
        size,
        (&primary_connector, &other_connector),
        primary,
        None,
    );
    settle_feedback(&mut queue, &mut client);
    drop(compositor);
    let _ = fs::remove_dir_all(&dir);
}

#[path = "native_two_screens/explicit_sync.rs"]
mod explicit_sync;
