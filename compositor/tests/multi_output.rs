// SPDX-License-Identifier: GPL-3.0-or-later
//! Black-box protocol tests: start the compositor binary with the headless
//! backend on a private socket and drive it with a real Wayland client.

// Setup failures in tests should abort loudly.
#![allow(clippy::expect_used, clippy::unwrap_used)]

use std::{
    fs::{self, File},
    io::Write as _,
    os::{fd::AsFd, unix::{fs::PermissionsExt, net::UnixStream}},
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
        wl_callback::{self, WlCallback},
        wl_compositor::WlCompositor,
        wl_keyboard::{self, WlKeyboard},
        wl_output::{self, WlOutput},
        wl_registry::{self, WlRegistry},
        wl_seat::{self, WlSeat},
        wl_shm::{self, WlShm},
        wl_shm_pool::WlShmPool,
        wl_surface::WlSurface,
    },
    Connection, Dispatch, EventQueue, Proxy, QueueHandle, WEnum,
};
use wayland_protocols::{
    ext::{
        foreign_toplevel_list::v1::client::{
            ext_foreign_toplevel_handle_v1::{self, ExtForeignToplevelHandleV1},
            ext_foreign_toplevel_list_v1::{self, ExtForeignToplevelListV1},
        },
        workspace::v1::client::{
            ext_workspace_manager_v1 as workspace_manager,
            ext_workspace_group_handle_v1 as workspace_group,
            ext_workspace_handle_v1 as workspace_handle,
        },
        session_lock::v1::client::{
            ext_session_lock_manager_v1::ExtSessionLockManagerV1,
            ext_session_lock_surface_v1::{self, ExtSessionLockSurfaceV1},
            ext_session_lock_v1::{self, ExtSessionLockV1},
        },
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

mod membership_protocol {
    use wayland_client;
    pub mod __interfaces {
        wayland_scanner::generate_interfaces!("../protocols/marshmallow-window-workspace-v1.xml");
    }
    use self::__interfaces::*;
    wayland_scanner::generate_client_code!("../protocols/marshmallow-window-workspace-v1.xml");
}
use membership_protocol::marshmallow_window_workspace_manager_v1 as membership;
#[path = "multi_output/per_screen_windows.rs"]
mod per_screen_windows;

const OUTPUT_SIZE: (i32, i32) = (1280, 800);
const TIMEOUT: Duration = Duration::from_secs(10);

static NEXT_ID: AtomicU32 = AtomicU32::new(0);

/// A compositor process on a private XDG_RUNTIME_DIR; killed on drop.
struct Compositor {
    child: Child,
    runtime_dir: PathBuf,
    socket: PathBuf,
}

impl Compositor {
    fn start(extra_args: &[&str]) -> Self {
        Self::spawn(extra_args, None)
    }

    /// Like `start`, but with info-level logs written to `log` so a test can
    /// wait for backend state changes that have no protocol-visible event.
    #[cfg(feature = "native-session")]
    fn start_logged(extra_args: &[&str], log: &Path) -> Self {
        Self::spawn(extra_args, Some(log))
    }

    fn spawn(extra_args: &[&str], log: Option<&Path>) -> Self {
        let id = NEXT_ID.fetch_add(1, Ordering::SeqCst);
        let runtime_dir =
            std::env::temp_dir().join(format!("mm-compositor-test-{}-{id}", std::process::id()));
        let _ = fs::remove_dir_all(&runtime_dir);
        fs::create_dir_all(&runtime_dir).expect("create runtime dir");
        fs::set_permissions(&runtime_dir, fs::Permissions::from_mode(0o700)).expect("chmod runtime dir");
        let size = format!("{}x{}", OUTPUT_SIZE.0, OUTPUT_SIZE.1);
        let mut child = Command::new(env!("CARGO_BIN_EXE_marshmallow-compositor"))
            .args(["--backend", "headless", "--socket", "wayland-test", "--size", &size])
            .args(["--no-autostart", "--config", "/nonexistent/compositor.toml"])
            .args(["--exit-after", "60"])
            .args(extra_args)
            .env("XDG_RUNTIME_DIR", &runtime_dir)
            .env_remove("WAYLAND_DISPLAY")
            .env("RUST_LOG", if log.is_some() { "info" } else { "warn" })
            .stdin(Stdio::null())
            .stderr(match log {
                Some(path) => Stdio::from(File::create(path).expect("create compositor log")),
                None => Stdio::inherit(),
            })
            .spawn()
            .expect("start compositor");
        let socket = runtime_dir.join("wayland-test");
        let deadline = Instant::now() + TIMEOUT;
        while !socket.exists() {
            if let Some(status) = child.try_wait().expect("poll compositor startup") {
                let _ = fs::remove_dir_all(&runtime_dir);
                panic!("compositor exited before socket appeared: {status}");
            }
            assert!(Instant::now() < deadline, "compositor socket did not appear");
            thread::sleep(Duration::from_millis(20));
        }
        Self {
            child,
            runtime_dir,
            socket,
        }
    }

    fn connect(&self) -> (Connection, EventQueue<Client>, Client) {
        let stream = UnixStream::connect(&self.socket).expect("connect to compositor");
        let connection = Connection::from_socket(stream).expect("wayland connection");
        let mut queue = connection.new_event_queue();
        let qh = queue.handle();
        connection.display().get_registry(&qh, ());
        let mut client = Client {
            shm_dir: self.runtime_dir.clone(),
            ..Client::default()
        };
        queue.roundtrip(&mut client).expect("registry roundtrip");
        queue.roundtrip(&mut client).expect("seat roundtrip");
        (connection, queue, client)
    }

    /// Waits for the process to exit (after `--exit-after`).
    fn wait(mut self) {
        let deadline = Instant::now() + TIMEOUT;
        loop {
            if let Some(status) = self.child.try_wait().expect("poll child") {
                assert!(status.success(), "compositor exited unsuccessfully: {status}");
                return;
            }
            assert!(Instant::now() < deadline, "compositor did not exit");
            thread::sleep(Duration::from_millis(50));
        }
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
    seat: Option<WlSeat>,
    keyboard: Option<WlKeyboard>,
    wm_base: Option<XdgWmBase>,
    layer_shell: Option<ZwlrLayerShellV1>,
    lock_manager: Option<ExtSessionLockManagerV1>,
    output: Option<WlOutput>,
    outputs: Vec<WlOutput>,
    output_names: std::collections::BTreeMap<u32, String>,
    output_modes: std::collections::BTreeMap<u32, (i32, i32, i32)>,
    toplevel_list: Option<ExtForeignToplevelListV1>,
    workspace_manager: Option<workspace_manager::ExtWorkspaceManagerV1>,
    workspace_handles: std::collections::BTreeMap<u32, workspace_handle::ExtWorkspaceHandleV1>,
    workspace_ids: std::collections::BTreeMap<u32, String>,
    workspace_active: std::collections::BTreeMap<u32, bool>,
    workspace_committed: Vec<String>,
    workspace_done: usize,
    membership_manager: Option<membership::MarshmallowWindowWorkspaceManagerV1>,
    membership_pending: std::collections::BTreeMap<String,u32>,
    membership_rows: std::collections::BTreeMap<String,u32>,
    membership_can_move: bool,

    keyboard_focus: Option<WlSurface>,
    /// Last xdg_surface configure serial not yet acknowledged.
    xdg_configure: Option<(XdgSurface, u32)>,
    toplevel_size: Option<(i32, i32)>,
    toplevel_states: Vec<xdg_toplevel::State>,
    layer_configure: Option<(u32, u32, u32)>,
    lock_configure: Option<(u32, u32, u32)>,
    locked: bool,
    #[cfg(feature = "native-session")]
    lock_finished: bool,
    frame_callbacks: usize,
    presentation: Option<WpPresentation>,
    presentation_sequences: Vec<u64>,
    presentation_refreshes: Vec<u32>,
    #[cfg(feature = "native-session")]
    presentation_discarded: usize,
    #[cfg(feature = "native-session")]
    feedback_requested: usize,
    #[cfg(feature = "native-session")]
    presentation_output: Option<WlOutput>,
    foreign_titles: Vec<String>,
    pending_title: Option<String>,
}

impl Client {
    fn global<T: Clone>(value: &Option<T>, name: &str) -> T {
        value.clone().unwrap_or_else(|| panic!("compositor does not advertise {name}"))
    }

    /// An shm buffer filled with one ARGB colour.
    fn buffer(&self, qh: &QueueHandle<Self>, width: i32, height: i32, argb: u32) -> WlBuffer {
        let stride = width * 4;
        let size = stride * height;
        let path: PathBuf = self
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
        let shm = Self::global(&self.shm, "wl_shm");
        let pool = shm.create_pool(file.as_fd(), size, qh, ());
        let buffer = pool.create_buffer(0, width, height, stride, wl_shm::Format::Argb8888, qh, ());
        pool.destroy();
        buffer
    }
}

fn wait_until(queue: &mut EventQueue<Client>, client: &mut Client, what: &str, done: impl Fn(&Client) -> bool) {
    let deadline = Instant::now() + TIMEOUT;
    while !done(client) {
        assert!(Instant::now() < deadline, "timed out waiting for {what}");
        queue.roundtrip(client).expect("roundtrip");
        thread::sleep(Duration::from_millis(10));
    }
}

impl Dispatch<WlRegistry, ()> for Client {
    fn event(state: &mut Self, registry: &WlRegistry, event: wl_registry::Event, _: &(), _: &Connection, qh: &QueueHandle<Self>) {
        let wl_registry::Event::Global { name, interface, version } = event else {
            return;
        };
        match interface.as_str() {
            "wl_compositor" => state.compositor = Some(registry.bind(name, version.min(6), qh, ())),
            "wl_shm" => state.shm = Some(registry.bind(name, 1, qh, ())),
            "wl_seat" => state.seat = Some(registry.bind(name, version.min(7), qh, ())),
            "xdg_wm_base" => state.wm_base = Some(registry.bind(name, version.min(5), qh, ())),
            "zwlr_layer_shell_v1" => state.layer_shell = Some(registry.bind(name, version.min(4), qh, ())),
            "wl_output" => {
                let output: WlOutput = registry.bind(name, version.min(4), qh, ());
                if state.output.is_none() { state.output = Some(output.clone()); }
                state.outputs.push(output);
            }
            "wp_presentation" => state.presentation = Some(registry.bind(name, 1, qh, ())),
            "ext_session_lock_manager_v1" => state.lock_manager = Some(registry.bind(name, 1, qh, ())),
            "ext_foreign_toplevel_list_v1" => state.toplevel_list = Some(registry.bind(name, 1, qh, ())),
            "ext_workspace_manager_v1" => state.workspace_manager = Some(registry.bind(name, 1, qh, ())),
            "marshmallow_window_workspace_manager_v1" => state.membership_manager = Some(registry.bind(name, 1, qh, ())),
            _ => {}
        }
    }
}

impl Dispatch<WlSeat, ()> for Client {
    fn event(state: &mut Self, seat: &WlSeat, event: wl_seat::Event, _: &(), _: &Connection, qh: &QueueHandle<Self>) {
        if let wl_seat::Event::Capabilities { capabilities: WEnum::Value(caps) } = event {
            if caps.contains(wl_seat::Capability::Keyboard) && state.keyboard.is_none() {
                state.keyboard = Some(seat.get_keyboard(qh, ()));
            }
        }
    }
}

impl Dispatch<WlKeyboard, ()> for Client {
    fn event(state: &mut Self, _: &WlKeyboard, event: wl_keyboard::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            wl_keyboard::Event::Enter { surface, .. } => state.keyboard_focus = Some(surface),
            wl_keyboard::Event::Leave { .. } => state.keyboard_focus = None,
            _ => {}
        }
    }
}

impl Dispatch<XdgWmBase, ()> for Client {
    fn event(_: &mut Self, wm_base: &XdgWmBase, event: xdg_wm_base::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_wm_base::Event::Ping { serial } = event {
            wm_base.pong(serial);
        }
    }
}

impl Dispatch<XdgSurface, ()> for Client {
    fn event(state: &mut Self, surface: &XdgSurface, event: xdg_surface::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_surface::Event::Configure { serial } = event {
            state.xdg_configure = Some((surface.clone(), serial));
        }
    }
}

impl Dispatch<XdgToplevel, ()> for Client {
    fn event(state: &mut Self, _: &XdgToplevel, event: xdg_toplevel::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_toplevel::Event::Configure { width, height, states } = event {
            state.toplevel_size = Some((width, height));
            state.toplevel_states = states
                .chunks_exact(4)
                .filter_map(|raw| {
                    let value = u32::from_ne_bytes([raw[0], raw[1], raw[2], raw[3]]);
                    xdg_toplevel::State::try_from(value).ok()
                })
                .collect();
        }
    }
}

impl Dispatch<ZwlrLayerSurfaceV1, ()> for Client {
    fn event(state: &mut Self, _: &ZwlrLayerSurfaceV1, event: zwlr_layer_surface_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let zwlr_layer_surface_v1::Event::Configure { serial, width, height } = event {
            state.layer_configure = Some((serial, width, height));
        }
    }
}

impl Dispatch<ExtSessionLockV1, ()> for Client {
    fn event(state: &mut Self, _: &ExtSessionLockV1, event: ext_session_lock_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            ext_session_lock_v1::Event::Locked => state.locked = true,
            #[cfg(feature = "native-session")]
            ext_session_lock_v1::Event::Finished => state.lock_finished = true,
            _ => {}
        }
    }
}

impl Dispatch<ExtSessionLockSurfaceV1, ()> for Client {
    fn event(state: &mut Self, _: &ExtSessionLockSurfaceV1, event: ext_session_lock_surface_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let ext_session_lock_surface_v1::Event::Configure { serial, width, height } = event {
            state.lock_configure = Some((serial, width, height));
        }
    }
}

impl Dispatch<ExtForeignToplevelListV1, ()> for Client {
    fn event(_: &mut Self, _: &ExtForeignToplevelListV1, _: ext_foreign_toplevel_list_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {}

    wayland_client::event_created_child!(Client, ExtForeignToplevelListV1, [
        ext_foreign_toplevel_list_v1::EVT_TOPLEVEL_OPCODE => (ExtForeignToplevelHandleV1, ()),
    ]);
}

impl Dispatch<ExtForeignToplevelHandleV1, ()> for Client {
    fn event(state: &mut Self, _: &ExtForeignToplevelHandleV1, event: ext_foreign_toplevel_handle_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            ext_foreign_toplevel_handle_v1::Event::Title { title } => state.pending_title = Some(title),
            ext_foreign_toplevel_handle_v1::Event::Done => {
                if let Some(title) = state.pending_title.take() {
                    state.foreign_titles.push(title);
                }
            }
            _ => {}
        }
    }
}

impl Dispatch<membership::MarshmallowWindowWorkspaceManagerV1, ()> for Client {
    fn event(state: &mut Self, _: &membership::MarshmallowWindowWorkspaceManagerV1, event: membership::Event,
             _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            membership::Event::Begin { available, can_move } => {
                assert_eq!(available,1);
                state.membership_pending.clear();
                state.membership_can_move = can_move == 1;
            }
            membership::Event::Member { identifier, workspace } => {
                assert!(state.membership_pending.insert(identifier,workspace).is_none());
            }
            membership::Event::Done => state.membership_rows = std::mem::take(&mut state.membership_pending),
        }
    }
}

impl Dispatch<workspace_manager::ExtWorkspaceManagerV1, ()> for Client {
    fn event(state: &mut Self, _: &workspace_manager::ExtWorkspaceManagerV1, event: workspace_manager::Event,
             _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            workspace_manager::Event::Workspace { workspace } => {
                state.workspace_handles.insert(workspace.id().protocol_id(), workspace);
            }
            workspace_manager::Event::Done => {
                state.workspace_done += 1;
                state.workspace_committed = state.workspace_active.iter()
                    .filter_map(|(id, active)| if *active { state.workspace_ids.get(id).cloned() } else { None })
                    .collect();
            }
            _ => {}
        }
    }
    wayland_client::event_created_child!(Client, workspace_manager::ExtWorkspaceManagerV1, [
        workspace_manager::EVT_WORKSPACE_GROUP_OPCODE => (workspace_group::ExtWorkspaceGroupHandleV1, ()),
        workspace_manager::EVT_WORKSPACE_OPCODE => (workspace_handle::ExtWorkspaceHandleV1, ()),
    ]);
}

impl Dispatch<workspace_handle::ExtWorkspaceHandleV1, ()> for Client {
    fn event(state: &mut Self, proxy: &workspace_handle::ExtWorkspaceHandleV1, event: workspace_handle::Event,
             _: &(), _: &Connection, _: &QueueHandle<Self>) {
        let key = proxy.id().protocol_id();
        match event {
            workspace_handle::Event::Id { id } => { state.workspace_ids.insert(key, id); }
            workspace_handle::Event::State { state: WEnum::Value(flags) } => {
                state.workspace_active.insert(key, flags.contains(workspace_handle::State::Active));
            }
            _ => {}
        }
    }
}
impl Dispatch<workspace_group::ExtWorkspaceGroupHandleV1, ()> for Client {
    fn event(_: &mut Self, _: &workspace_group::ExtWorkspaceGroupHandleV1, _: workspace_group::Event,
             _: &(), _: &Connection, _: &QueueHandle<Self>) {}
}

impl Dispatch<WlCallback, ()> for Client {
    fn event(state: &mut Self, _: &WlCallback, event: wl_callback::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            wl_callback::Event::Done { .. } => state.frame_callbacks += 1,
            _ => {}
        }
    }
}

impl Dispatch<WpPresentationFeedback, ()> for Client {
    fn event(state: &mut Self, _: &WpPresentationFeedback, event: wp_presentation_feedback::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            wp_presentation_feedback::Event::Presented { seq_hi, seq_lo, refresh, .. } => {
                state.presentation_sequences.push((u64::from(seq_hi) << 32) | u64::from(seq_lo));
                state.presentation_refreshes.push(refresh);
            }
            #[cfg(feature = "native-session")]
            wp_presentation_feedback::Event::Discarded => state.presentation_discarded += 1,
            #[cfg(feature = "native-session")]
            wp_presentation_feedback::Event::SyncOutput { output } => state.presentation_output = Some(output),
            _ => {}
        }
    }
}

delegate_noop!(Client: ignore WpPresentation);
delegate_noop!(Client: ignore WlCompositor);
delegate_noop!(Client: ignore WlSurface);
delegate_noop!(Client: ignore WlShm);
delegate_noop!(Client: ignore WlShmPool);
delegate_noop!(Client: ignore WlBuffer);
impl Dispatch<WlOutput, ()> for Client {
    fn event(state: &mut Self, output: &WlOutput, event: wl_output::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        let id = output.id().protocol_id();
        match event {
            wl_output::Event::Name { name } => { state.output_names.insert(id, name); }
            wl_output::Event::Mode { flags: WEnum::Value(flags), width, height, refresh } if flags.contains(wl_output::Mode::Current) => {
                state.output_modes.insert(id, (width,height,refresh));
            }
            _ => {}
        }
    }
}
delegate_noop!(Client: ignore ZwlrLayerShellV1);
delegate_noop!(Client: ignore ExtSessionLockManagerV1);

const BAR_HEIGHT: u32 = 40;

/// A top-layer bar anchored to the top edge with an exclusive zone, mapped.
fn create_bar(queue: &mut EventQueue<Client>, client: &mut Client, height: u32, argb: u32) -> (WlSurface, ZwlrLayerSurfaceV1) {
    let qh = queue.handle();
    let surface = Client::global(&client.compositor, "wl_compositor").create_surface(&qh, ());
    let bar = Client::global(&client.layer_shell, "zwlr_layer_shell_v1").get_layer_surface(
        &surface,
        None,
        zwlr_layer_shell_v1::Layer::Top,
        "test-bar".into(),
        &qh,
        (),
    );
    bar.set_size(0, height);
    bar.set_anchor(
        zwlr_layer_surface_v1::Anchor::Top
            | zwlr_layer_surface_v1::Anchor::Left
            | zwlr_layer_surface_v1::Anchor::Right,
    );
    bar.set_exclusive_zone(height as i32);
    surface.commit();
    wait_until(queue, client, "layer configure", |c| c.layer_configure.is_some());
    let (serial, width, configured_height) = client.layer_configure.take().unwrap_or_default();
    assert_eq!((width, configured_height), (OUTPUT_SIZE.0 as u32, height));
    bar.ack_configure(serial);
    let buffer = client.buffer(&qh, width as i32, height as i32, argb);
    surface.attach(Some(&buffer), 0, 0);
    surface.commit();
    queue.roundtrip(client).expect("roundtrip");
    (surface, bar)
}

struct Toplevel {
    surface: WlSurface,
    xdg_surface: XdgSurface,
    _toplevel: XdgToplevel,
}

fn create_toplevel(client: &Client, qh: &QueueHandle<Client>, title: &str) -> Toplevel {
    let surface = Client::global(&client.compositor, "wl_compositor").create_surface(qh, ());
    let xdg_surface = Client::global(&client.wm_base, "xdg_wm_base").get_xdg_surface(&surface, qh, ());
    let toplevel = xdg_surface.get_toplevel(qh, ());
    toplevel.set_title(title.to_owned());
    Toplevel {
        surface,
        xdg_surface,
        _toplevel: toplevel,
    }
}

/// Initial commit, ack of the first configure, then a buffer: the window maps.
fn map_toplevel(queue: &mut EventQueue<Client>, client: &mut Client, window: &Toplevel, size: (i32, i32), argb: u32) {
    let qh = queue.handle();
    client.xdg_configure = None;
    window.surface.commit();
    wait_until(queue, client, "initial xdg configure", |c| c.xdg_configure.is_some());
    if let Some((xdg_surface, serial)) = client.xdg_configure.take() {
        assert_eq!(xdg_surface, window.xdg_surface);
        xdg_surface.ack_configure(serial);
    }
    let buffer = client.buffer(&qh, size.0, size.1, argb);
    window.surface.attach(Some(&buffer), 0, 0);
    window.surface.damage_buffer(0, 0, size.0, size.1);
    window.surface.commit();
}

#[test]
#[ignore = "requires surfaceless EGL; enabled in the dedicated Mesa CI step"]
fn gles_screenshot_shows_window_contents() {
    assert_scene_pixels(&["--headless-gles"]);
}

fn assert_scene_pixels(renderer_args: &[&str]) {
    let id = NEXT_ID.fetch_add(1, Ordering::SeqCst);
    let dir = std::env::temp_dir().join(format!("mm-compositor-shot-{}-{id}", std::process::id()));
    fs::create_dir_all(&dir).expect("screenshot dir");
    let path = dir.join("shot.png");
    let _ = fs::remove_file(&path);
    let path_arg = path.to_string_lossy().into_owned();
    let mut args = vec!["--screenshot", &path_arg, "--screenshot-after", "1.5"];
    args.extend_from_slice(renderer_args);
    let compositor = Compositor::start(&args);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();

    let _bar = create_bar(&mut queue, &mut client, BAR_HEIGHT, 0xff_00_00_ff);
    let window = create_toplevel(&client, &qh, "red");
    map_toplevel(&mut queue, &mut client, &window, (400, 300), 0xff_ff_00_00);
    queue.roundtrip(&mut client).expect("roundtrip");

    let deadline = Instant::now() + TIMEOUT;
    while !path.exists() {
        assert!(Instant::now() < deadline, "screenshot was not written");
        queue.roundtrip(&mut client).expect("roundtrip");
        thread::sleep(Duration::from_millis(50));
    }
    thread::sleep(Duration::from_millis(200));
    drop(compositor);

    let image = read_png(&path);
    assert_eq!((image.width, image.height), (OUTPUT_SIZE.0 as u32, OUTPUT_SIZE.1 as u32));
    assert_eq!(image.pixel(image.width / 2, image.height / 2), [255, 0, 0, 255], "centred window should be red");
    assert_eq!(image.pixel(10, 10), [0, 0, 255, 255], "top bar should be blue (image not flipped)");
    assert_ne!(image.pixel(10, image.height - 10), [0, 0, 255, 255], "bottom must not show the bar");
    let _ = fs::remove_dir_all(&dir);
}

struct Png {
    width: u32,
    height: u32,
    rgba: Vec<u8>,
}

impl Png {
    fn pixel(&self, x: u32, y: u32) -> [u8; 4] {
        let offset = ((y * self.width + x) * 4) as usize;
        let mut pixel = [0; 4];
        pixel.copy_from_slice(&self.rgba[offset..offset + 4]);
        pixel
    }
}

fn read_png(path: &Path) -> Png {
    let decoder = png::Decoder::new(File::open(path).expect("open screenshot"));
    let mut reader = decoder.read_info().expect("png header");
    let mut rgba = vec![0; reader.output_buffer_size()];
    let info = reader.next_frame(&mut rgba).expect("png frame");
    assert_eq!(info.color_type, png::ColorType::Rgba);
    Png {
        width: info.width,
        height: info.height,
        rgba,
    }
}

#[test]
#[ignore = "requires a dedicated unused VKMS device"]
fn vkms_scanout_presents_real_wayland_commits() {
    assert_vkms_commits(&[]);
}

#[test]
#[ignore = "requires VKMS PRIME export and an EGL device able to render into its DMA-BUFs"]
fn vkms_direct_dmabuf_presents_real_wayland_commits() {
    let render_node = std::env::var("MARSHMALLOW_TEST_RENDER_NODE").ok();
    let mut args = vec!["--headless-gles", "--vkms-direct"];
    if let Some(path) = render_node.as_deref() {
        args.extend_from_slice(&["--render-node", path]);
    }
    assert_vkms_commits(&args);
}

fn assert_vkms_commits(extra: &[&str]) {
    let device = std::env::var("MARSHMALLOW_TEST_VKMS_DEVICE").expect("set VKMS device");
    let connector = std::env::var("MARSHMALLOW_TEST_VKMS_CONNECTOR").expect("set VKMS connector");
    let mut args = vec!["--vkms-output", &device, &connector, "--exit-after", "8"];
    args.extend_from_slice(extra);
    let compositor = Compositor::start(&args);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let presentation = Client::global(&client.presentation, "wp_presentation");
    let window = create_toplevel(&client, &qh, "VKMS scanout");
    map_toplevel(&mut queue, &mut client, &window, (320, 240), 0xff_ff_00_00);
    for (index, color) in [0xff_00_ff_00, 0xff_00_00_ff, 0xff_ff_00_00].into_iter().enumerate() {
        let buffer = client.buffer(&qh, 320, 240, color);
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.damage_buffer(0, 0, 320, 240);
        let _callback = window.surface.frame(&qh, ());
        let _feedback = presentation.feedback(&window.surface, &qh, ());
        window.surface.commit();
        wait_until(&mut queue, &mut client, "VKMS scene frame and completion", |c| {
            c.frame_callbacks == index + 1 && c.presentation_sequences.len() == index + 1
        });
    }
    assert!(client.presentation_sequences.windows(2).all(|pair| pair[0] < pair[1]));
    compositor.wait();
}

#[test]
fn lease_output_rejects_host_without_an_offer() {
    let host = Compositor::start(&[]);
    // The headless host advertises no DRM lease devices. This must fail
    // before opening the supplied render node or creating a nested socket.
    let output = Command::new(env!("CARGO_BIN_EXE_marshmallow-compositor"))
        .args(["--backend", "headless", "--no-autostart", "--headless-gles",
            "--render-node", "/nonexistent/render-node", "--lease-output"])
        .arg(&host.socket)
        .arg("DP-1")
        .env("XDG_RUNTIME_DIR", &host.runtime_dir)
        .env_remove("WAYLAND_DISPLAY")
        .env_remove("WAYLAND_SOCKET")
        .output()
        .expect("run lease client");
    assert!(!output.status.success());
    assert!(String::from_utf8_lossy(&output.stderr).contains("host did not offer connector DP-1"),
        "unexpected failure: {}", String::from_utf8_lossy(&output.stderr));
}

#[test]
#[ignore = "requires a host compositor with an offered physical DRM lease and render node"]
fn leased_output_presents_wayland_commits() {
    let host = std::env::var("MARSHMALLOW_TEST_LEASE_SOCKET").expect("set host socket");
    let connector = std::env::var("MARSHMALLOW_TEST_LEASE_CONNECTOR").expect("set leased connector");
    let render = std::env::var("MARSHMALLOW_TEST_RENDER_NODE").expect("set GPU render node");
    let compositor = Compositor::start(&["--lease-output", &host, &connector, "--headless-gles",
        "--render-node", &render, "--exit-after", "8"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let presentation = Client::global(&client.presentation, "wp_presentation");
    let window = create_toplevel(&client, &qh, "leased output");
    map_toplevel(&mut queue, &mut client, &window, (320, 240), 0xff_ff_00_00);
    for (index, color) in [0xff_00_ff_00, 0xff_00_00_ff, 0xff_ff_00_00].into_iter().enumerate() {
        let buffer = client.buffer(&qh, 320, 240, color);
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.damage_buffer(0, 0, 320, 240);
        let _callback = window.surface.frame(&qh, ());
        let _feedback = presentation.feedback(&window.surface, &qh, ());
        window.surface.commit();
        wait_until(&mut queue, &mut client, "leased output completion", |c| {
            c.frame_callbacks == index + 1 && c.presentation_sequences.len() == index + 1
        });
    }
    assert!(client.presentation_sequences.windows(2).all(|pair| pair[0] < pair[1]));
    compositor.wait();
}

#[cfg(not(feature = "native-session"))]
#[test]
fn native_output_requires_opt_in_build_feature() {
    let output = Command::new(env!("CARGO_BIN_EXE_marshmallow-compositor"))
        .args(["--backend", "headless", "--no-autostart", "--headless-gles",
            "--render-node", "/nonexistent/render", "--native-output", "/nonexistent/card", "DP-1"])
        .output().expect("run compositor");
    assert!(!output.status.success());
    assert!(String::from_utf8_lossy(&output.stderr).contains("requires a build with --features native-session"));
}

#[cfg(feature = "native-session")]
#[test]
#[ignore = "requires an active dedicated native libseat session and unused DRM device"]
fn native_output_presents_wayland_commits() {
    assert_native_commits(&[]);
}

#[cfg(feature = "native-session")]
#[test]
#[ignore = "requires active dedicated native session and GBM/EGL/KMS modifier support"]
fn native_gbm_presents_wayland_commits() {
    assert_native_commits(&["--native-gbm"]);
}

#[cfg(feature = "native-session")]
fn assert_native_commits(extra: &[&str]) {
    let device = std::env::var("MARSHMALLOW_TEST_NATIVE_DEVICE").expect("set DRM primary node");
    let connector = std::env::var("MARSHMALLOW_TEST_NATIVE_CONNECTOR").expect("set native connector");
    let render = std::env::var("MARSHMALLOW_TEST_RENDER_NODE").expect("set GPU render node");
    let mut args = vec!["--native-output", &device, &connector, "--headless-gles",
        "--render-node", &render, "--exit-after", "8"];
    args.extend_from_slice(extra);
    let compositor = Compositor::start(&args);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let presentation = Client::global(&client.presentation, "wp_presentation");
    let window = create_toplevel(&client, &qh, "native output");
    map_toplevel(&mut queue, &mut client, &window, (320, 240), 0xff_ff_00_00);
    for (index, color) in [0xff_00_ff_00, 0xff_00_00_ff, 0xff_ff_00_00].into_iter().enumerate() {
        let buffer = client.buffer(&qh, 320, 240, color);
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.damage_buffer(0, 0, 320, 240);
        let _callback = window.surface.frame(&qh, ());
        let _feedback = presentation.feedback(&window.surface, &qh, ());
        window.surface.commit();
        wait_until(&mut queue, &mut client, "native output completion", |c| {
            c.frame_callbacks == index + 1 && c.presentation_sequences.len() == index + 1
        });
    }
    assert!(client.presentation_sequences.windows(2).all(|pair| pair[0] < pair[1]));
    compositor.wait();
}

/// Runs one step of the native-session scenario through the harness's
/// privileged helper (`vt-away`, `vt-back`, `unplug`, `replug`). The helper
/// owns VT switching and connector forcing; this test only drives clients.
#[cfg(feature = "native-session")]
fn native_control(action: &str) {
    let helper = std::env::var("MARSHMALLOW_TEST_NATIVE_CONTROL").expect("set native control helper");
    let status = Command::new(&helper).arg(action).status().expect("run native control helper");
    assert!(status.success(), "native control {action} failed: {status}");
}

/// Prints the compositor log when an assertion fails, before cleanup.
#[cfg(feature = "native-session")]
struct LogOnPanic(PathBuf);

#[cfg(feature = "native-session")]
impl Drop for LogOnPanic {
    fn drop(&mut self) {
        if thread::panicking() {
            eprintln!("--- compositor log {} ---\n{}", self.0.display(), fs::read_to_string(&self.0).unwrap_or_default());
        }
    }
}

/// Waits until the compositor log has `needle` at least `count` times, while
/// keeping the client connection serviced.
#[cfg(feature = "native-session")]
fn wait_for_log(queue: &mut EventQueue<Client>, client: &mut Client, log: &Path, needle: &str, count: usize) {
    let deadline = Instant::now() + TIMEOUT;
    while fs::read_to_string(log).unwrap_or_default().matches(needle).count() < count {
        assert!(Instant::now() < deadline, "timed out waiting for compositor log: {needle}");
        queue.roundtrip(client).expect("compositor connection");
        thread::sleep(Duration::from_millis(20));
    }
}

/// Keeps the connection serviced for `duration` and asserts that nothing was
/// presented meanwhile: a paused or disconnected output must not scan out.
#[cfg(feature = "native-session")]
fn assert_nothing_presented(queue: &mut EventQueue<Client>, client: &mut Client, duration: Duration, why: &str) {
    let before = client.presentation_sequences.len();
    let deadline = Instant::now() + duration;
    while Instant::now() < deadline {
        queue.roundtrip(client).expect("compositor connection");
        thread::sleep(Duration::from_millis(20));
    }
    assert_eq!(client.presentation_sequences.len(), before, "{why}");
}

#[cfg(feature = "native-session")]
fn present_color(queue: &mut EventQueue<Client>, client: &mut Client, surface: &WlSurface, size: (i32, i32), argb: u32) {
    let qh = queue.handle();
    let buffer = client.buffer(&qh, size.0, size.1, argb);
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, size.0, size.1);
    let _feedback = Client::global(&client.presentation, "wp_presentation").feedback(surface, &qh, ());
    client.feedback_requested += 1;
    surface.commit();
}

/// Waits until every requested presentation feedback was answered, so a
/// late `presented` event cannot be mistaken for a frame shown after the
/// next VT switch or unplug.
#[cfg(feature = "native-session")]
fn settle_feedback(queue: &mut EventQueue<Client>, client: &mut Client) {
    wait_until(queue, client, "outstanding presentation feedback", |c| {
        c.presentation_sequences.len() + c.presentation_discarded == c.feedback_requested
    });
}

/// Stands in for logind on a private bus, so the test can announce system
/// sleep (`PrepareForSleep`) to the compositor it starts next.
#[cfg(feature = "native-session")]
struct FakeLogind {
    daemon: Child,
    runtime: tokio::runtime::Runtime,
    connection: Option<zbus::Connection>,
}

#[cfg(feature = "native-session")]
impl FakeLogind {
    fn start() -> Self {
        use std::io::{BufRead, BufReader};
        let mut daemon = Command::new("dbus-daemon")
            .args(["--session", "--nofork", "--print-address=1"])
            .stdout(Stdio::piped())
            .spawn()
            .expect("start dbus-daemon for the fake logind");
        let mut line = String::new();
        BufReader::new(daemon.stdout.take().expect("dbus-daemon stdout")).read_line(&mut line).expect("dbus-daemon address");
        let address = line.trim().to_owned();
        assert!(!address.is_empty(), "dbus-daemon printed no address");
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().expect("tokio runtime");
        let connection = runtime.block_on(async {
            zbus::connection::Builder::address(address.as_str())?.name("org.freedesktop.login1")?.build().await
        }).expect("own org.freedesktop.login1 on the private bus");
        // A compositor started after this follows the private bus instead of
        // the system bus (the test runs single-threaded).
        std::env::set_var("MARSHMALLOW_LOGIND_BUS_ADDRESS", &address);
        Self { daemon, runtime, connection: Some(connection) }
    }

    fn prepare_for_sleep(&self, start: bool) {
        let connection = self.connection.as_ref().expect("fake logind connection");
        self.runtime.block_on(connection.emit_signal(None::<&str>, "/org/freedesktop/login1",
            "org.freedesktop.login1.Manager", "PrepareForSleep", &start)).expect("emit PrepareForSleep");
    }
}

#[cfg(feature = "native-session")]
impl Drop for FakeLogind {
    fn drop(&mut self) {
        std::env::remove_var("MARSHMALLOW_LOGIND_BUS_ADDRESS");
        {
            let _context = self.runtime.enter();
            self.connection.take();
        }
        let _ = self.daemon.kill();
        let _ = self.daemon.wait();
    }
}

/// The CRTC the native test drives still shows a framebuffer the
/// compositor made, read from the DRM debugfs state the harness exports.
#[cfg(feature = "native-session")]
fn crtc_shows_compositor_framebuffer() -> bool {
    let Ok(path) = std::env::var("MM_VM_STATE") else { return true };
    let state = fs::read_to_string(path).unwrap_or_default();
    state.contains("active=1") && state.lines().any(|line| line.contains("allocated by") && line.contains("marshmallow"))
}

/// Regression scenario for native start-up takeover, VT round trips, session
/// lock across VT switches and simulated sleep, and primary connector
/// unplug/replug. CI runs it in a QEMU guest on virtio-gpu
/// (`tests/native-session-vm.sh`), where fbcon leaves the CRTC active at start
/// and again whenever the session returns to its VT.
#[cfg(feature = "native-session")]
#[test]
#[ignore = "requires a seat daemon on an active VT, a test DRM device and MARSHMALLOW_TEST_NATIVE_CONTROL"]
fn native_session_survives_vt_switches_lock_hotplug_and_sleep() {
    let device = std::env::var("MARSHMALLOW_TEST_NATIVE_DEVICE").expect("set DRM primary node");
    let connector = std::env::var("MARSHMALLOW_TEST_NATIVE_CONNECTOR").expect("set native connector");
    let render = std::env::var("MARSHMALLOW_TEST_RENDER_NODE").expect("set render node");
    let log = std::env::temp_dir().join(format!("mm-native-session-{}.log", std::process::id()));
    let _dump = LogOnPanic(log.clone());
    let logind = FakeLogind::start();
    let compositor = Compositor::start_logged(&["--native-output", &device, &connector, "--headless-gles",
        "--render-node", &render, "--native-resume", "--exit-after", "300"], &log);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let window = create_toplevel(&client, &qh, "native session");
    map_toplevel(&mut queue, &mut client, &window, (320, 240), 0xff_ff_00_00);

    // 1. Start-up (taking over whatever the console left on the CRTC).
    for (index, color) in [0xff_00_ff_00, 0xff_00_00_ff].into_iter().enumerate() {
        present_color(&mut queue, &mut client, &window.surface, (320, 240), color);
        wait_until(&mut queue, &mut client, "start-up presentation", |c| c.presentation_sequences.len() > index);
    }

    // 2. Two VT round trips. Away, nothing is scanned out; back, the
    //    compositor takes the CRTC over from the console again.
    for round in 1..=2 {
        settle_feedback(&mut queue, &mut client);
        native_control("vt-away");
        wait_for_log(&mut queue, &mut client, &log, "native session suspended", round);
        present_color(&mut queue, &mut client, &window.surface, (320, 240), 0xff_ff_ff_00);
        assert_nothing_presented(&mut queue, &mut client, Duration::from_millis(800), "presented while the VT was away");
        let presented = client.presentation_sequences.len();
        native_control("vt-back");
        wait_for_log(&mut queue, &mut client, &log, "native session resumed with fresh KMS buffers", round);
        present_color(&mut queue, &mut client, &window.surface, (320, 240), 0xff_00_ff_ff);
        wait_until(&mut queue, &mut client, "presentation after VT return", |c| c.presentation_sequences.len() > presented);
    }

    // 3. A lock requested while the VT is away is confirmed only after the
    //    session is back and a locked frame was shown; a VT round trip while
    //    locked keeps the lock.
    let lock_manager = Client::global(&client.lock_manager, "ext_session_lock_manager_v1");
    settle_feedback(&mut queue, &mut client);
    native_control("vt-away");
    wait_for_log(&mut queue, &mut client, &log, "native session suspended", 3);
    let lock = lock_manager.lock(&qh, ());
    assert_nothing_presented(&mut queue, &mut client, Duration::from_millis(800), "presented while the VT was away");
    assert!(!client.locked, "lock confirmed while the VT was away");
    native_control("vt-back");
    wait_until(&mut queue, &mut client, "lock confirmed after VT return", |c| c.locked);
    let output = Client::global(&client.output, "wl_output");
    let lock_surface = Client::global(&client.compositor, "wl_compositor").create_surface(&qh, ());
    let lock_role = lock.get_lock_surface(&lock_surface, &output, &qh, ());
    wait_until(&mut queue, &mut client, "lock surface configure", |c| c.lock_configure.is_some());
    let (serial, width, height) = client.lock_configure.take().unwrap();
    lock_role.ack_configure(serial);
    let lock_size = (width as i32, height as i32);
    let presented = client.presentation_sequences.len();
    present_color(&mut queue, &mut client, &lock_surface, lock_size, 0xff_20_20_20);
    wait_until(&mut queue, &mut client, "lock surface presented", |c| c.presentation_sequences.len() > presented);
    settle_feedback(&mut queue, &mut client);
    native_control("vt-away");
    wait_for_log(&mut queue, &mut client, &log, "native session suspended", 4);
    native_control("vt-back");
    wait_for_log(&mut queue, &mut client, &log, "native session resumed with fresh KMS buffers", 4);
    let presented = client.presentation_sequences.len();
    present_color(&mut queue, &mut client, &lock_surface, lock_size, 0xff_40_40_40);
    wait_until(&mut queue, &mut client, "lock surface presented after VT return", |c| c.presentation_sequences.len() > presented);
    assert!(!client.lock_finished, "session lock was dropped across the VT switch");
    assert_eq!(
        client.keyboard_focus.as_ref(), Some(&lock_surface), "lock lost keyboard focus after VT return"
    );

    // Keep this very same confirmed lock across a simulated sleep. Settle
    // previous feedback, then request receipts only on the lock surface.
    // A generic status bit or the receipt from before sleep is not enough.
    assert_eq!(
        client.outputs.as_slice(), std::slice::from_ref(&output), "expected a single native output"
    );
    settle_feedback(&mut queue, &mut client);
    logind.prepare_for_sleep(true);
    wait_for_log(&mut queue, &mut client, &log, "system is going to sleep", 1);
    logind.prepare_for_sleep(false);
    wait_for_log(&mut queue, &mut client, &log, "outputs refreshed after system sleep outputs=1", 1);
    let presented = client.presentation_sequences.len();
    let callbacks = client.frame_callbacks;
    client.presentation_output = None;
    let _callback = lock_surface.frame(&qh, ());
    present_color(&mut queue, &mut client, &lock_surface, lock_size, 0xff_60_60_60);
    wait_until(&mut queue, &mut client, "lock surface frame and presentation after simulated sleep", |c| {
        c.frame_callbacks == callbacks + 1 && c.presentation_sequences.len() == presented + 1
    });
    assert!(
        client.locked && !client.lock_finished, "the confirmed lock must survive the simulated wake"
    );
    assert_eq!(
        client.keyboard_focus.as_ref(), Some(&lock_surface), "lock lost keyboard focus after simulated wake"
    );
    assert_eq!(
        client.presentation_output.as_ref(), Some(&output), "lock did not present on its native output"
    );
    println!("The confirmed lock surface presented a fresh frame after simulated wake");
    lock_role.destroy();
    lock.unlock_and_destroy();
    queue.roundtrip(&mut client).expect("unlock roundtrip");

    // 4. Unplugging the primary display keeps the session: nothing is
    //    presented, a lock is still confirmed without a screen, and the same
    //    display coming back is driven again.
    settle_feedback(&mut queue, &mut client);
    native_control("unplug");
    wait_for_log(&mut queue, &mut client, &log, "primary display disconnected", 1);
    present_color(&mut queue, &mut client, &window.surface, (320, 240), 0xff_ff_00_ff);
    assert_nothing_presented(&mut queue, &mut client, Duration::from_millis(800), "presented while the display was unplugged");
    client.locked = false;
    let lock = lock_manager.lock(&qh, ());
    wait_until(&mut queue, &mut client, "lock confirmed without a display", |c| c.locked);
    lock.unlock_and_destroy();
    queue.roundtrip(&mut client).expect("unlock roundtrip");
    let presented = client.presentation_sequences.len();
    native_control("replug");
    wait_for_log(&mut queue, &mut client, &log, "primary display reconnected", 1);
    present_color(&mut queue, &mut client, &window.surface, (320, 240), 0xff_00_00_ff);
    wait_until(&mut queue, &mut client, "presentation after replug", |c| c.presentation_sequences.len() > presented);

    // 5. One more VT round trip after the hotplug cycle.
    settle_feedback(&mut queue, &mut client);
    native_control("vt-away");
    wait_for_log(&mut queue, &mut client, &log, "native session suspended", 5);
    native_control("vt-back");
    wait_for_log(&mut queue, &mut client, &log, "native session resumed with fresh KMS buffers", 5);
    let presented = client.presentation_sequences.len();
    present_color(&mut queue, &mut client, &window.surface, (320, 240), 0xff_ff_ff_ff);
    wait_until(&mut queue, &mut client, "final presentation", |c| c.presentation_sequences.len() > presented);

    // 6. Two simulated system sleeps, as logind announces them. The session
    //    stays active across a suspend, so the wake is the only hint that the
    //    display may have lost its state: the lit output gets a full modeset
    //    with its last frame and keeps presenting new ones.
    for round in 2..=3 {
        settle_feedback(&mut queue, &mut client);
        logind.prepare_for_sleep(true);
        wait_for_log(&mut queue, &mut client, &log, "system is going to sleep", round);
        thread::sleep(Duration::from_millis(500));
        logind.prepare_for_sleep(false);
        wait_for_log(&mut queue, &mut client, &log, "outputs refreshed after system sleep outputs=1", round);
        let presented = client.presentation_sequences.len();
        present_color(&mut queue, &mut client, &window.surface, (320, 240), 0xff_80_40_20);
        wait_until(&mut queue, &mut client, "presentation after system sleep", |c| c.presentation_sequences.len() > presented);
        assert!(crtc_shows_compositor_framebuffer(), "the CRTC does not show the compositor's frame after the wake");
    }
    assert!(client.presentation_sequences.windows(2).all(|pair| pair[0] < pair[1]), "presentation sequence went backwards");
    drop(compositor);
    drop(logind);
    let _ = fs::remove_file(&log);
}

#[test]
fn virtual_output_has_own_mode_layer_presentation_and_pixels() {
    let dir = std::env::temp_dir().join(format!("mm-multi-shot-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::create_dir_all(&dir).expect("screenshot directory");
    let path = dir.join("secondary.png");
    let compositor = Compositor::start(&["--headless-output", "800x600@144000", "--screenshot-output", "2",
        "--screenshot", path.to_str().unwrap(), "--screenshot-after", "3"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    wait_until(&mut queue, &mut client, "two output names and modes", |c| c.output_names.len() == 2 && c.output_modes.len() == 2);
    let id = *client.output_names.iter().find(|(_, name)| *name == "HEADLESS-2").unwrap().0;
    assert_eq!(client.output_modes[&id], (800,600,144000));
    let output = client.outputs.iter().find(|output| output.id().protocol_id() == id).unwrap().clone();
    let _primary_bar = create_bar(&mut queue, &mut client, BAR_HEIGHT, 0xff_ff_00_00);
    let surface = Client::global(&client.compositor, "wl_compositor").create_surface(&qh, ());
    let bar = Client::global(&client.layer_shell, "zwlr_layer_shell_v1").get_layer_surface(
        &surface, Some(&output), zwlr_layer_shell_v1::Layer::Top, "secondary-bar".into(), &qh, ());
    bar.set_size(0, 40);
    bar.set_anchor(zwlr_layer_surface_v1::Anchor::Top | zwlr_layer_surface_v1::Anchor::Left | zwlr_layer_surface_v1::Anchor::Right);
    surface.commit();
    wait_until(&mut queue, &mut client, "secondary configure", |c| c.layer_configure.is_some());
    let (serial,width,height) = client.layer_configure.take().unwrap();
    assert_eq!((width,height), (800,40));
    bar.ack_configure(serial);
    let buffer = client.buffer(&qh, 800, 40, 0xff_00_ff_00);
    let _callback = surface.frame(&qh, ());
    let _feedback = Client::global(&client.presentation, "wp_presentation").feedback(&surface, &qh, ());
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, 800, 40);
    surface.commit();
    wait_until(&mut queue, &mut client, "secondary frame and presentation", |c| c.frame_callbacks == 1 && c.presentation_sequences.len() == 1);
    assert_eq!(client.presentation_refreshes, vec![6_944_445]);
    let deadline = Instant::now() + TIMEOUT;
    while !path.exists() {
        assert!(Instant::now() < deadline, "secondary screenshot missing");
        thread::sleep(Duration::from_millis(50));
    }
    thread::sleep(Duration::from_millis(200));
    let png = read_png(&path);
    assert_eq!((png.width,png.height), (800,600));
    assert_eq!(png.pixel(10,10), [0,255,0,255]);
    assert_ne!(png.pixel(10,590), [0,255,0,255]);
    drop(compositor);
    let _ = fs::remove_dir_all(dir);
}

#[test]
fn each_virtual_output_has_its_own_workspace_group() {
    let compositor = Compositor::start(&["--headless-output", "800x600@144000"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    wait_until(&mut queue, &mut client, "a workspace group per display", |c| {
        c.workspace_ids.len() == 18
            && c.workspace_committed == ["marshmallow:HEADLESS-1:1", "marshmallow:HEADLESS-2:1"]
    });
    // Activating a workspace of the second display leaves the first as it is.
    let key = *client.workspace_ids.iter().find(|(_, id)| id.as_str() == "marshmallow:HEADLESS-2:3").unwrap().0;
    client.workspace_handles.get(&key).unwrap().activate();
    Client::global(&client.workspace_manager, "ext_workspace_manager_v1").commit();
    wait_until(&mut queue, &mut client, "only the second display switches", |c| {
        c.workspace_committed == ["marshmallow:HEADLESS-1:1", "marshmallow:HEADLESS-2:3"]
    });
}

#[test]
fn virtual_output_lock_hides_contents_without_its_own_surface() {
    let dir = std::env::temp_dir().join(format!("mm-multi-lock-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::create_dir_all(&dir).expect("screenshot directory");
    let path = dir.join("locked.png");
    let compositor = Compositor::start(&["--headless-output", "800x600@1000", "--screenshot-output", "2",
        "--screenshot", path.to_str().unwrap(), "--screenshot-after", "4", "--exit-after", "5"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    wait_until(&mut queue, &mut client, "secondary output name", |c| c.output_names.len() == 2);
    let id = *client.output_names.iter().find(|(_, name)| *name == "HEADLESS-2").unwrap().0;
    let output = client.outputs.iter().find(|output| output.id().protocol_id() == id).unwrap().clone();
    let surface = Client::global(&client.compositor, "wl_compositor").create_surface(&qh, ());
    let bar = Client::global(&client.layer_shell, "zwlr_layer_shell_v1").get_layer_surface(
        &surface, Some(&output), zwlr_layer_shell_v1::Layer::Top, "secret-secondary".into(), &qh, ());
    bar.set_size(0, 40);
    bar.set_anchor(zwlr_layer_surface_v1::Anchor::Top | zwlr_layer_surface_v1::Anchor::Left | zwlr_layer_surface_v1::Anchor::Right);
    surface.commit();
    wait_until(&mut queue, &mut client, "secret configure", |c| c.layer_configure.is_some());
    let (serial,width,height) = client.layer_configure.take().unwrap();
    bar.ack_configure(serial);
    let buffer = client.buffer(&qh, width as i32, height as i32, 0xff_ff_00_00);
    let _feedback = Client::global(&client.presentation, "wp_presentation").feedback(&surface, &qh, ());
    surface.attach(Some(&buffer), 0, 0);
    surface.commit();
    wait_until(&mut queue, &mut client, "secret actually presented", |c| c.presentation_sequences.len() == 1);
    let _lock = Client::global(&client.lock_manager, "ext_session_lock_manager_v1").lock(&qh, ());
    wait_until(&mut queue, &mut client, "all virtual outputs locked", |c| c.locked);
    compositor.wait();
    let image = read_png(&path);
    assert_eq!(image.pixel(10, 10), [0, 0, 0, 255]);
    assert_eq!(image.pixel(image.width / 2, image.height / 2), [0, 0, 0, 255]);
    let _ = fs::remove_dir_all(dir);
}

#[test]
#[ignore = "requires an idle multi-connector VKMS device"]
fn multi_vkms_live_outputs_present_independently_and_lock() {
    let device = std::env::var("MARSHMALLOW_TEST_VKMS_DEVICE").expect("set VKMS device");
    let connectors = std::env::var("MARSHMALLOW_TEST_VKMS_CONNECTORS").expect("set two comma-separated VKMS connectors");
    assert_eq!(connectors.split(',').count(), 2);
    assert_multi_output_commits(&["--vkms-multi-output", &device, &connectors, "--exit-after", "12"], ["VKMS-1", "VKMS-2"]);
}

#[cfg(feature = "native-session")]
#[test]
#[ignore = "requires an active dedicated native session with two idle GBM-compatible displays"]
fn multi_native_gbm_outputs_present_independently_and_lock() {
    let device = std::env::var("MARSHMALLOW_TEST_NATIVE_DEVICE").expect("set DRM primary node");
    let connectors = std::env::var("MARSHMALLOW_TEST_NATIVE_CONNECTORS").expect("set two comma-separated native connectors");
    let render = std::env::var("MARSHMALLOW_TEST_RENDER_NODE").expect("set matching GPU render node");
    let names: Vec<_> = connectors.split(',').collect();
    assert_eq!(names.len(), 2);
    assert_multi_output_commits(&["--native-multi-output", &device, &connectors, "--headless-gles", "--native-gbm",
        "--render-node", &render, "--exit-after", "12"], [names[0], names[1]]);
}

fn assert_multi_output_commits(args: &[&str], names: [&str; 2]) {
    let compositor = Compositor::start(args);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    wait_until(&mut queue, &mut client, "two live KMS outputs", |c| c.output_names.len() == 2 && c.output_modes.len() == 2);
    let mut bars = Vec::new();
    for name in names {
        let id = *client.output_names.iter().find(|(_, value)| value.as_str() == name).expect("named KMS output").0;
        let output = client.outputs.iter().find(|output| output.id().protocol_id() == id).unwrap().clone();
        let surface = Client::global(&client.compositor, "wl_compositor").create_surface(&qh, ());
        let bar = Client::global(&client.layer_shell, "zwlr_layer_shell_v1").get_layer_surface(
            &surface, Some(&output), zwlr_layer_shell_v1::Layer::Top, name.into(), &qh, ());
        bar.set_size(0, 40);
        bar.set_anchor(zwlr_layer_surface_v1::Anchor::Top | zwlr_layer_surface_v1::Anchor::Left | zwlr_layer_surface_v1::Anchor::Right);
        surface.commit();
        wait_until(&mut queue, &mut client, "live output layer configure", |c| c.layer_configure.is_some());
        let (serial,width,height) = client.layer_configure.take().unwrap();
        bar.ack_configure(serial);
        assert_eq!(height, 40);
        bars.push((surface, bar, width as i32, height as i32));
    }
    // Each round requests feedback on both outputs. The next round is
    // submitted only when both real KMS completions have been observed.
    for round in 0..3 {
        for (index, (surface, _, width, height)) in bars.iter().enumerate() {
            let color = if (round + index) % 2 == 0 { 0xff_ff_00_00 } else { 0xff_00_ff_00 };
            let buffer = client.buffer(&qh, *width, *height, color);
            surface.attach(Some(&buffer), 0, 0);
            surface.damage_buffer(0, 0, *width, *height);
            let _callback = surface.frame(&qh, ());
            let _feedback = Client::global(&client.presentation, "wp_presentation").feedback(surface, &qh, ());
            surface.commit();
        }
        wait_until(&mut queue, &mut client, "both CRTC presentation completions", |c|
            c.presentation_sequences.len() == (round+1)*2 && c.frame_callbacks == (round+1)*2);
    }
    let _lock = Client::global(&client.lock_manager, "ext_session_lock_manager_v1").lock(&qh, ());
    wait_until(&mut queue, &mut client, "all live outputs locked", |c| c.locked);
    compositor.wait();
}

#[path = "multi_output/sleep_extras.rs"]
mod sleep_extras;
