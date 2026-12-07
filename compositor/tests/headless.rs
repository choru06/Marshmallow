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
            .env("RUST_LOG", "warn")
            .stdin(Stdio::null())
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
    frame_callbacks: usize,
    presentation: Option<WpPresentation>,
    presentation_sequences: Vec<u64>,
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
        if let ext_session_lock_v1::Event::Locked = event {
            state.locked = true;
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
        if let wp_presentation_feedback::Event::Presented { seq_hi, seq_lo, .. } = event {
            state.presentation_sequences.push((u64::from(seq_hi) << 32) | u64::from(seq_lo));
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
    toplevel: XdgToplevel,
}

fn create_toplevel(client: &Client, qh: &QueueHandle<Client>, title: &str) -> Toplevel {
    let surface = Client::global(&client.compositor, "wl_compositor").create_surface(qh, ());
    let xdg_surface = Client::global(&client.wm_base, "xdg_wm_base").get_xdg_surface(&surface, qh, ());
    let toplevel = xdg_surface.get_toplevel(qh, ());
    toplevel.set_title(title.to_owned());
    Toplevel {
        surface,
        xdg_surface,
        toplevel,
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
fn membership_reports_windows_but_moves_are_disabled_by_default() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let window = create_toplevel(&client, &qh, "membership window");
    map_toplevel(&mut queue, &mut client, &window, (300,200), 0xff_ff_00_00);
    wait_until(&mut queue, &mut client, "membership", |c| c.membership_rows.len()==1);
    assert!(!client.membership_can_move);
    let id = client.membership_rows.keys().next().unwrap().clone();
    assert_eq!(client.membership_rows[&id],1);
    let manager = Client::global(&client.membership_manager,"membership manager");
    manager.move_window(id.clone(),1,2);
    queue.roundtrip(&mut client).expect("disabled move");
    assert_eq!(client.membership_rows[&id],1);
    window.toplevel.destroy();
    window.xdg_surface.destroy();
    window.surface.destroy();
    wait_until(&mut queue, &mut client, "closed membership", |c| c.membership_rows.is_empty());
}

#[test]
fn membership_opt_in_move_rejects_stale_source_and_preserves_window_identity() {
    let config = std::env::temp_dir().join(format!("mm-workspace-config-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::write(&config, "workspace_window_control = true\n").expect("write opt-in config");
    let compositor = Compositor::start(&["--config", config.to_str().unwrap()]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let _ = fs::remove_file(config);
    let qh = queue.handle();
    let first = create_toplevel(&client, &qh, "same title");
    map_toplevel(&mut queue, &mut client, &first, (300,200), 0xff_ff_00_00);
    wait_until(&mut queue, &mut client, "first membership", |c| c.membership_rows.len()==1);
    let id = client.membership_rows.keys().next().unwrap().clone();
    let second = create_toplevel(&client, &qh, "same title");
    map_toplevel(&mut queue, &mut client, &second, (300,200), 0xff_00_ff_00);
    wait_until(&mut queue, &mut client, "second membership", |c| c.membership_rows.len()==2);
    assert!(client.membership_can_move);
    let second_id = client.membership_rows.keys().find(|key| *key != &id).unwrap().clone();
    let manager = Client::global(&client.membership_manager,"membership manager");
    manager.move_window(id.clone(),1,2);
    wait_until(&mut queue, &mut client, "move", |c| c.membership_rows.get(&id)==Some(&2));
    assert_eq!(client.membership_rows[&second_id],1);
    assert_eq!(client.workspace_committed, ["marshmallow:1"]);
    assert_eq!(client.keyboard_focus.as_ref(),Some(&second.surface));
    manager.move_window(id.clone(),1,3);
    queue.roundtrip(&mut client).expect("stale source");
    assert_eq!(client.membership_rows[&id],2);
    manager.move_window(id.clone(),2,1);
    wait_until(&mut queue,&mut client,"return",|c| c.membership_rows.get(&id)==Some(&1));
    assert_eq!(client.membership_rows[&second_id],1);
}

#[test]
fn workspace_activation_commits_atomically_and_updates_both_clients() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let (_observer_connection, mut observer_queue, mut observer) = compositor.connect();
    wait_until(&mut queue, &mut client, "nine workspaces", |c| c.workspace_ids.len() == 9 && c.workspace_done > 0);
    wait_until(&mut observer_queue, &mut observer, "observer initial workspaces", |c| c.workspace_done > 0);
    assert_eq!(client.workspace_committed, vec!["marshmallow:1".to_string()]);
    let qh = queue.handle();
    let window = create_toplevel(&client, &qh, "workspace one");
    map_toplevel(&mut queue, &mut client, &window, (300, 200), 0xff_ff_00_00);
    wait_until(&mut queue, &mut client, "initial focus", |c| c.keyboard_focus.as_ref() == Some(&window.surface));
    let key = *client.workspace_ids.iter().find(|(_, id)| id.as_str() == "marshmallow:2").unwrap().0;
    let two = client.workspace_handles.get(&key).unwrap().clone();
    let manager = Client::global(&client.workspace_manager, "ext_workspace_manager_v1");
    two.activate();
    queue.roundtrip(&mut client).expect("request before commit");
    assert_eq!(client.workspace_committed, vec!["marshmallow:1".to_string()]);
    assert_eq!(client.keyboard_focus.as_ref(), Some(&window.surface));
    manager.commit();
    wait_until(&mut queue, &mut client, "workspace two", |c| c.workspace_committed == ["marshmallow:2"] && c.keyboard_focus.is_none());
    wait_until(&mut observer_queue, &mut observer, "observer workspace two", |c| c.workspace_committed == ["marshmallow:2"]);
    let key = *client.workspace_ids.iter().find(|(_, id)| id.as_str() == "marshmallow:1").unwrap().0;
    client.workspace_handles.get(&key).unwrap().activate();
    manager.commit();
    wait_until(&mut queue, &mut client, "workspace one restored", |c| c.workspace_committed == ["marshmallow:1"]
        && c.keyboard_focus.as_ref() == Some(&window.surface));
}

#[test]
fn new_toplevel_is_configured_focused_and_listed() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let _list = Client::global(&client.toplevel_list, "ext_foreign_toplevel_list_v1");

    let window = create_toplevel(&client, &qh, "hello marshmallow");
    map_toplevel(&mut queue, &mut client, &window, (300, 200), 0xff_ff_00_00);

    wait_until(&mut queue, &mut client, "keyboard focus on the new window", |c| {
        c.keyboard_focus.as_ref() == Some(&window.surface)
    });
    wait_until(&mut queue, &mut client, "activated state", |c| {
        c.toplevel_states.contains(&xdg_toplevel::State::Activated)
    });
    wait_until(&mut queue, &mut client, "foreign toplevel entry", |c| {
        c.foreign_titles.iter().any(|title| title == "hello marshmallow")
    });
}

#[test]
fn maximized_window_fills_area_left_by_exclusive_zone() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();

    let _bar = create_bar(&mut queue, &mut client, BAR_HEIGHT, 0xff_20_20_80);
    queue.roundtrip(&mut client).expect("roundtrip");

    let window = create_toplevel(&client, &qh, "maximized");
    window.toplevel.set_maximized();
    client.toplevel_size = None;
    window.surface.commit();
    wait_until(&mut queue, &mut client, "maximized configure", |c| {
        c.toplevel_states.contains(&xdg_toplevel::State::Maximized)
    });
    assert_eq!(
        client.toplevel_size,
        Some((OUTPUT_SIZE.0, OUTPUT_SIZE.1 - BAR_HEIGHT as i32))
    );
}

#[test]
fn session_lock_moves_focus_to_lock_surface_and_back() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();

    let window = create_toplevel(&client, &qh, "behind the lock");
    map_toplevel(&mut queue, &mut client, &window, (300, 200), 0xff_00_ff_00);
    wait_until(&mut queue, &mut client, "window focus", |c| {
        c.keyboard_focus.as_ref() == Some(&window.surface)
    });

    let lock = Client::global(&client.lock_manager, "ext_session_lock_manager_v1").lock(&qh, ());
    let lock_surface = Client::global(&client.compositor, "wl_compositor").create_surface(&qh, ());
    wait_until(&mut queue, &mut client, "locked event", |c| c.locked);
    assert!(
        client.keyboard_focus.as_ref() != Some(&window.surface),
        "a locked session must not leave the window focused"
    );

    let output = Client::global(&client.output, "wl_output");
    let lock_role = lock.get_lock_surface(&lock_surface, &output, &qh, ());
    wait_until(&mut queue, &mut client, "lock surface configure", |c| c.lock_configure.is_some());
    let (serial, width, height) = client.lock_configure.take().unwrap_or_default();
    assert_eq!((width, height), (OUTPUT_SIZE.0 as u32, OUTPUT_SIZE.1 as u32));
    lock_role.ack_configure(serial);
    let buffer = client.buffer(&qh, width as i32, height as i32, 0xff_00_00_00);
    lock_surface.attach(Some(&buffer), 0, 0);
    lock_surface.commit();
    wait_until(&mut queue, &mut client, "lock surface focus", |c| {
        c.keyboard_focus.as_ref() == Some(&lock_surface)
    });

    lock.unlock_and_destroy();
    wait_until(&mut queue, &mut client, "focus back on window", |c| {
        c.keyboard_focus.as_ref() == Some(&window.surface)
    });
}

#[test]
fn minimized_window_stays_hidden_after_fullscreen_request() {
    let dir = std::env::temp_dir().join(format!(
        "mm-compositor-hidden-fullscreen-{}",
        std::process::id()
    ));
    fs::create_dir_all(&dir).expect("screenshot dir");
    let path = dir.join("shot.png");
    let _ = fs::remove_file(&path);
    let path_arg = path.to_string_lossy().into_owned();
    let compositor = Compositor::start(&["--screenshot", &path_arg, "--screenshot-after", "4"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();

    let window = create_toplevel(&client, &qh, "visible green");
    map_toplevel(&mut queue, &mut client, &window, (400, 300), 0xff_00_ff_00);
    wait_until(&mut queue, &mut client, "green focus", |c| {
        c.keyboard_focus.as_ref() == Some(&window.surface)
    });
    let hidden = create_toplevel(&client, &qh, "hidden red");
    map_toplevel(&mut queue, &mut client, &hidden, (300, 200), 0xff_ff_00_00);
    wait_until(&mut queue, &mut client, "red focus", |c| {
        c.keyboard_focus.as_ref() == Some(&hidden.surface)
    });
    hidden.toplevel.set_minimized();
    wait_until(&mut queue, &mut client, "green focus after minimize", |c| {
        c.keyboard_focus.as_ref() == Some(&window.surface)
    });

    client.xdg_configure = None;
    hidden.toplevel.set_fullscreen(None);
    wait_until(&mut queue, &mut client, "hidden fullscreen configure", |c| {
        c.toplevel_states.contains(&xdg_toplevel::State::Fullscreen)
            && c.xdg_configure.as_ref().is_some_and(|(surface, _)| surface == &hidden.xdg_surface)
    });
    let (surface, serial) = client.xdg_configure.take().expect("fullscreen configure");
    surface.ack_configure(serial);
    let buffer = client.buffer(&qh, OUTPUT_SIZE.0, OUTPUT_SIZE.1, 0xff_ff_00_00);
    hidden.surface.attach(Some(&buffer), 0, 0);
    hidden.surface.damage_buffer(0, 0, OUTPUT_SIZE.0, OUTPUT_SIZE.1);
    hidden.surface.commit();
    queue.roundtrip(&mut client).expect("roundtrip");
    assert_eq!(client.keyboard_focus.as_ref(), Some(&window.surface));
    assert!(!path.exists(), "screenshot must be captured after hidden commit");

    let deadline = Instant::now() + TIMEOUT;
    while !path.exists() {
        assert!(Instant::now() < deadline, "screenshot was not written");
        queue.roundtrip(&mut client).expect("roundtrip");
        thread::sleep(Duration::from_millis(50));
    }
    thread::sleep(Duration::from_millis(200));
    drop(compositor);
    let image = read_png(&path);
    assert_eq!(image.pixel(image.width / 2, image.height / 2), [0, 255, 0, 255]);
    assert_ne!(image.pixel(50, 100), [255, 0, 0, 255], "hidden window must not be mapped");
    let _ = fs::remove_dir_all(&dir);
}

#[test]
fn screenshot_shows_window_contents() {
    assert_scene_pixels(&[]);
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
fn compositor_exits_after_requested_time() {
    let compositor = Compositor::start(&["--exit-after", "0.5"]);
    compositor.wait();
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
fn virtual_output_lock_is_black_without_its_own_surface() {
    let dir = std::env::temp_dir().join(format!("mm-multi-lock-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::create_dir_all(&dir).expect("screenshot directory");
    let path = dir.join("locked.png");
    let compositor = Compositor::start(&["--headless-output", "800x600@1000", "--screenshot-output", "2",
        "--screenshot", path.to_str().unwrap(), "--screenshot-after", "4"]);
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
    let deadline = Instant::now() + TIMEOUT;
    while !path.exists() {
        assert!(Instant::now() < deadline, "locked screenshot missing");
        thread::sleep(Duration::from_millis(50));
    }
    thread::sleep(Duration::from_millis(200));
    let png = read_png(&path);
    assert_eq!((png.width,png.height), (800,600));
    assert!(png.rgba.chunks_exact(4).all(|pixel| pixel == [0,0,0,255]));
    drop(compositor);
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
