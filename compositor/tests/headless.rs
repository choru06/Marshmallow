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
        wl_compositor::WlCompositor,
        wl_keyboard::{self, WlKeyboard},
        wl_output::WlOutput,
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
        let child = Command::new(env!("CARGO_BIN_EXE_marshmallow-compositor"))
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
            if let Ok(Some(_)) = self.child.try_wait() {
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
            "wl_output" => state.output = Some(registry.bind(name, version.min(4), qh, ())),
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

delegate_noop!(Client: ignore WlCompositor);
delegate_noop!(Client: ignore WlSurface);
delegate_noop!(Client: ignore WlShm);
delegate_noop!(Client: ignore WlShmPool);
delegate_noop!(Client: ignore WlBuffer);
delegate_noop!(Client: ignore WlOutput);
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
fn continuous_strip_reveals_wide_focused_tile_and_preserves_partially_visible_neighbor() {
    let dir = std::env::temp_dir().join(format!("mm-strip-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::create_dir_all(&dir).expect("strip dir");
    let config = dir.join("config.toml");
    let path = dir.join("strip.png");
    fs::write(&config, "strip_workspaces = [1]\nviewport_columns = 2\nviewport_animation_ms = 0\n").expect("strip config");
    let compositor = Compositor::start(&["--config", config.to_str().unwrap(),
        "--screenshot", path.to_str().unwrap(), "--screenshot-after", "5"]);

    fn commit_tile(queue: &mut EventQueue<Client>, client: &mut Client, window: &Toplevel, size: (i32, i32), color: u32) {
        let (surface, serial) = client.xdg_configure.take().expect("strip configure");
        assert_eq!(surface, window.xdg_surface);
        surface.ack_configure(serial);
        let buffer = client.buffer(&queue.handle(), size.0, size.1, color);
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.damage_buffer(0, 0, size.0, size.1);
        window.surface.commit();
        queue.roundtrip(client).expect("strip buffer commit");
    }

    let (_a, mut aq, mut ac) = compositor.connect();
    let first = create_toplevel(&ac, &aq.handle(), "strip red");
    map_toplevel(&mut aq, &mut ac, &first, (300, 200), 0xff_ff_00_00);
    let half = (OUTPUT_SIZE.0 / 2, OUTPUT_SIZE.1);
    wait_until(&mut aq, &mut ac, "strip first independent width", |c| {
        c.toplevel_size == Some(half) && c.toplevel_states.contains(&xdg_toplevel::State::TiledLeft)
    });
    commit_tile(&mut aq, &mut ac, &first, half, 0xff_ff_00_00);
    let (_b, mut bq, mut bc) = compositor.connect();
    let second = create_toplevel(&bc, &bq.handle(), "strip wide green");
    let wide = (OUTPUT_SIZE.0 * 3 / 4, OUTPUT_SIZE.1);
    second.toplevel.set_min_size(wide.0, 0);
    map_toplevel(&mut bq, &mut bc, &second, (300, 200), 0xff_00_ff_00);
    wait_until(&mut bq, &mut bc, "strip focused wide tile", |c| {
        c.toplevel_size == Some(wide) && c.keyboard_focus.as_ref() == Some(&second.surface)
    });
    commit_tile(&mut bq, &mut bc, &second, wide, 0xff_00_ff_00);
    aq.roundtrip(&mut ac).expect("first remains half width");
    assert_eq!(ac.toplevel_size, Some(half));
    assert!(!path.exists(), "capture must follow both commits");
    let deadline = Instant::now() + TIMEOUT;
    while !path.exists() {
        assert!(Instant::now() < deadline, "strip screenshot missing");
        bq.roundtrip(&mut bc).expect("strip roundtrip");
        thread::sleep(Duration::from_millis(50));
    }
    thread::sleep(Duration::from_millis(200));
    let image = read_png(&path);
    let divider = (OUTPUT_SIZE.0 / 4) as u32;
    assert_eq!(image.pixel(10, 100), [255, 0, 0, 255]);
    assert_eq!(image.pixel(divider - 1, 100), [255, 0, 0, 255]);
    assert_eq!(image.pixel(divider, 100), [0, 255, 0, 255]);
    assert_eq!(image.pixel(image.width - 10, 100), [0, 255, 0, 255]);
    drop(compositor);
    let _ = fs::remove_dir_all(dir);
}

#[test]
fn viewport_clips_oversized_current_page_buffer_to_its_assigned_cell() {
    let dir = std::env::temp_dir().join(format!("mm-viewport-clip-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::create_dir_all(&dir).expect("clip dir");
    let config = dir.join("config.toml");
    let path = dir.join("clip.png");
    fs::write(&config, "viewport_workspaces = [1]\n").expect("viewport config");
    let compositor = Compositor::start(&["--config", config.to_str().unwrap(),
        "--screenshot", path.to_str().unwrap(), "--screenshot-after", "5"]);

    fn commit_size(queue: &mut EventQueue<Client>, client: &mut Client, window: &Toplevel, size: (i32, i32), color: u32) {
        let (surface, serial) = client.xdg_configure.take().expect("viewport configure");
        assert_eq!(surface, window.xdg_surface);
        surface.ack_configure(serial);
        let buffer = client.buffer(&queue.handle(), size.0, size.1, color);
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.damage_buffer(0, 0, size.0, size.1);
        window.surface.commit();
        queue.roundtrip(client).expect("clip buffer commit");
    }

    let (_a, mut aq, mut ac) = compositor.connect();
    let _bar = create_bar(&mut aq, &mut ac, BAR_HEIGHT, 0xff_00_00_ff);
    aq.roundtrip(&mut ac).expect("bar roundtrip");
    let first = create_toplevel(&ac, &aq.handle(), "oversized red");
    map_toplevel(&mut aq, &mut ac, &first, (300, 200), 0xff_ff_00_00);
    let height = OUTPUT_SIZE.1 - BAR_HEIGHT as i32;
    let fill = (OUTPUT_SIZE.0, height);
    let half = (OUTPUT_SIZE.0 / 2, height);
    wait_until(&mut aq, &mut ac, "first fill", |c| {
        c.toplevel_size == Some(fill) && c.toplevel_states.contains(&xdg_toplevel::State::TiledLeft)
    });
    commit_size(&mut aq, &mut ac, &first, fill, 0xff_ff_00_00);
    let (_b, mut bq, mut bc) = compositor.connect();
    let second = create_toplevel(&bc, &bq.handle(), "small green");
    map_toplevel(&mut bq, &mut bc, &second, (300, 200), 0xff_00_ff_00);
    wait_until(&mut bq, &mut bc, "second half", |c| c.toplevel_size == Some(half));
    wait_until(&mut aq, &mut ac, "first half", |c| c.toplevel_size == Some(half));
    // Red deliberately ignores the configured half width. Green submits a
    // small buffer, exposing the part of its cell that must remain clear.
    commit_size(&mut aq, &mut ac, &first, fill, 0xff_ff_00_00);
    commit_size(&mut bq, &mut bc, &second, (300, 200), 0xff_00_ff_00);
    assert!(!path.exists(), "capture must follow both commits");
    let deadline = Instant::now() + TIMEOUT;
    while !path.exists() {
        assert!(Instant::now() < deadline, "clip screenshot missing");
        bq.roundtrip(&mut bc).expect("clip roundtrip");
        thread::sleep(Duration::from_millis(50));
    }
    thread::sleep(Duration::from_millis(200));
    let image = read_png(&path);
    assert_eq!(image.pixel(10, 10), [0, 0, 255, 255], "layer bar unaffected");
    assert_eq!(image.pixel(half.0 as u32 - 1, BAR_HEIGHT + 20), [255, 0, 0, 255]);
    assert_eq!(image.pixel(half.0 as u32, BAR_HEIGHT + 20), [0, 255, 0, 255]);
    assert_ne!(image.pixel(half.0 as u32, BAR_HEIGHT + 250), [255, 0, 0, 255], "red leaked across tile boundary");
    assert_ne!(image.pixel(image.width - 10, image.height - 10), [255, 0, 0, 255], "red leaked into neighboring tile");
    drop(compositor);
    let _ = fs::remove_dir_all(dir);
}

#[test]
fn viewport_three_columns_reflow_without_reconfiguring_unchanged_parked_tiles() {
    let config = std::env::temp_dir().join(format!("mm-density-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::write(&config, "viewport_workspaces = [1]\nviewport_columns = 3\n").expect("write density config");
    let compositor = Compositor::start(&["--config", config.to_str().unwrap()]);
    let _ = fs::remove_file(config);

    fn commit_tile(queue: &mut EventQueue<Client>, client: &mut Client, window: &Toplevel, size: (i32, i32)) {
        let (surface, serial) = client.xdg_configure.take().expect("density configure");
        assert_eq!(surface, window.xdg_surface);
        surface.ack_configure(serial);
        let buffer = client.buffer(&queue.handle(), size.0, size.1, 0xff_00_ff_00);
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.damage_buffer(0, 0, size.0, size.1);
        window.surface.commit();
        queue.roundtrip(client).expect("density commit");
    }

    let mut windows = Vec::new();
    for count in 1..=3 {
        let (connection, mut queue, mut client) = compositor.connect();
        let window = create_toplevel(&client, &queue.handle(), &format!("density-{count}"));
        map_toplevel(&mut queue, &mut client, &window, (300, 200), 0xff_00_ff_00);
        let expected_width = OUTPUT_SIZE.0 - OUTPUT_SIZE.0 * (count - 1) / count;
        wait_until(&mut queue, &mut client, "new tile density", |c| {
            c.toplevel_size == Some((expected_width, OUTPUT_SIZE.1))
                && c.toplevel_states.contains(&xdg_toplevel::State::TiledLeft)
                && c.keyboard_focus.as_ref() == Some(&window.surface)
        });
        windows.push((connection, queue, client, window));
        for (index, (_, queue, client, window)) in windows.iter_mut().enumerate() {
            let index = index as i32;
            let width = OUTPUT_SIZE.0 * (index + 1) / count - OUTPUT_SIZE.0 * index / count;
            let size = (width, OUTPUT_SIZE.1);
            wait_until(queue, client, "all tile widths", |c| c.toplevel_size == Some(size));
            // The latest width is different from the previous layout's.
            commit_tile(queue, client, window, size);
        }
    }
    // Drain pending activation events, then observe the two non-focused
    // tiles. Page relocation alone must not request a new size configure.
    for (_, queue, client, _) in &mut windows {
        queue.roundtrip(client).expect("drain density configure");
        client.xdg_configure = None;
    }
    let (_fourth_connection, mut fourth_queue, mut fourth_client) = compositor.connect();
    let fourth = create_toplevel(&fourth_client, &fourth_queue.handle(), "density-fourth");
    map_toplevel(&mut fourth_queue, &mut fourth_client, &fourth, (300, 200), 0xff_ff_00_00);
    wait_until(&mut fourth_queue, &mut fourth_client, "single final page", |c| {
        c.toplevel_size == Some(OUTPUT_SIZE)
            && c.toplevel_states.contains(&xdg_toplevel::State::TiledLeft)
            && c.keyboard_focus.as_ref() == Some(&fourth.surface)
    });
    commit_tile(&mut fourth_queue, &mut fourth_client, &fourth, OUTPUT_SIZE);
    for (_, queue, client, _) in windows.iter_mut().take(2) {
        queue.roundtrip(client).expect("parked tile roundtrip");
        assert!(client.xdg_configure.is_none(), "unchanged parked tile must not be reconfigured");
    }
    fourth.toplevel.set_minimized();
    fourth_queue.roundtrip(&mut fourth_client).expect("minimize fourth");
    let (_, queue, client, third) = &mut windows[2];
    wait_until(queue, client, "return to three-column page", |c| {
        c.keyboard_focus.as_ref() == Some(&third.surface)
    });
}

#[test]
fn viewport_parks_other_page_and_does_not_draw_oversized_buffers() {
    let dir = std::env::temp_dir().join(format!("mm-viewport-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::create_dir_all(&dir).expect("viewport test dir");
    let config = dir.join("config.toml");
    let path = dir.join("viewport.png");
    fs::write(&config, "viewport_workspaces = [1]\n").expect("viewport config");
    let compositor = Compositor::start(&["--config", config.to_str().unwrap(),
        "--screenshot", path.to_str().unwrap(), "--screenshot-after", "5"]);

    fn commit_size(queue: &mut EventQueue<Client>, client: &mut Client, window: &Toplevel, size: (i32, i32), color: u32) {
        let (surface, serial) = client.xdg_configure.take().expect("viewport configure");
        assert_eq!(surface, window.xdg_surface);
        surface.ack_configure(serial);
        let buffer = client.buffer(&queue.handle(), size.0, size.1, color);
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.damage_buffer(0, 0, size.0, size.1);
        window.surface.commit();
        queue.roundtrip(client).expect("viewport buffer commit");
    }

    let (_a, mut aq, mut ac) = compositor.connect();
    let first = create_toplevel(&ac, &aq.handle(), "viewport red");
    map_toplevel(&mut aq, &mut ac, &first, (300, 200), 0xff_ff_00_00);
    wait_until(&mut aq, &mut ac, "first viewport fill", |c| {
        c.toplevel_size == Some(OUTPUT_SIZE) && c.toplevel_states.contains(&xdg_toplevel::State::TiledLeft)
    });
    commit_size(&mut aq, &mut ac, &first, OUTPUT_SIZE, 0xff_ff_00_00);

    let (_b, mut bq, mut bc) = compositor.connect();
    let second = create_toplevel(&bc, &bq.handle(), "viewport green");
    map_toplevel(&mut bq, &mut bc, &second, (300, 200), 0xff_00_ff_00);
    let half = (OUTPUT_SIZE.0 / 2, OUTPUT_SIZE.1);
    wait_until(&mut bq, &mut bc, "second viewport half", |c| c.toplevel_size == Some(half));
    wait_until(&mut aq, &mut ac, "first viewport half", |c| c.toplevel_size == Some(half));
    commit_size(&mut aq, &mut ac, &first, half, 0xff_ff_00_00);
    // Deliberately keep a wider client buffer than its configured cell.
    // If rendered while parked at x=-width/2, it would leak into page two.
    commit_size(&mut bq, &mut bc, &second, OUTPUT_SIZE, 0xff_00_ff_00);

    let (_c, mut cq, mut cc) = compositor.connect();
    let third = create_toplevel(&cc, &cq.handle(), "viewport blue");
    map_toplevel(&mut cq, &mut cc, &third, (300, 200), 0xff_00_00_ff);
    wait_until(&mut cq, &mut cc, "third page fill", |c| {
        c.toplevel_size == Some(OUTPUT_SIZE) && c.toplevel_states.contains(&xdg_toplevel::State::TiledLeft)
            && c.keyboard_focus.as_ref() == Some(&third.surface)
    });
    // A small buffer leaves room for the oversized parked buffer to leak.
    commit_size(&mut cq, &mut cc, &third, (300, 200), 0xff_00_00_ff);
    assert!(!path.exists(), "capture must follow the page change");
    let deadline = Instant::now() + TIMEOUT;
    while !path.exists() {
        assert!(Instant::now() < deadline, "viewport screenshot missing");
        cq.roundtrip(&mut cc).expect("viewport roundtrip");
        thread::sleep(Duration::from_millis(50));
    }
    thread::sleep(Duration::from_millis(200));
    let image = read_png(&path);
    assert_eq!(image.pixel(20, 20), [0, 0, 255, 255], "current page is blue");
    assert_ne!(image.pixel(450, 400), [0, 255, 0, 255], "parked oversized green window leaked");
    assert_ne!(image.pixel(450, 400), [255, 0, 0, 255], "parked red window leaked");

    third.toplevel.set_minimized();
    cq.roundtrip(&mut cc).expect("minimize third page");
    wait_until(&mut bq, &mut bc, "focus returns to previous page", |c| {
        c.keyboard_focus.as_ref() == Some(&second.surface)
    });
    drop(compositor);
    let _ = fs::remove_dir_all(dir);
}

#[test]
fn dynamic_tiling_reflows_when_committed_client_size_hints_change() {
    fn acknowledge(queue: &mut EventQueue<Client>, client: &mut Client, window: &Toplevel, size: (i32, i32)) {
        let (surface, serial) = client.xdg_configure.take().expect("tile configure");
        assert_eq!(surface, window.xdg_surface);
        surface.ack_configure(serial);
        let buffer = client.buffer(&queue.handle(), size.0, size.1, 0xff_00_ff_00);
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.damage_buffer(0, 0, size.0, size.1);
        window.surface.commit();
        queue.roundtrip(client).expect("tile commit");
    }

    let config = std::env::temp_dir().join(format!("mm-hint-layout-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::write(&config, "auto_layout_workspaces = [1]\n").expect("write hint config");
    let compositor = Compositor::start(&["--config", config.to_str().unwrap()]);
    let _ = fs::remove_file(config);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let first = create_toplevel(&client, &qh, "hint first");
    map_toplevel(&mut queue, &mut client, &first, (300, 200), 0xff_00_ff_00);
    wait_until(&mut queue, &mut client, "initial fill", |c| {
        c.toplevel_size == Some(OUTPUT_SIZE) && c.toplevel_states.contains(&xdg_toplevel::State::TiledLeft)
    });
    acknowledge(&mut queue, &mut client, &first, OUTPUT_SIZE);

    let (_second_connection, mut second_queue, mut second_client) = compositor.connect();
    let second_qh = second_queue.handle();
    let second = create_toplevel(&second_client, &second_qh, "hint second");
    map_toplevel(&mut second_queue, &mut second_client, &second, (300, 200), 0xff_ff_00_00);
    let columns = (OUTPUT_SIZE.0 / 2, OUTPUT_SIZE.1);
    let rows = (OUTPUT_SIZE.0, OUTPUT_SIZE.1 / 2);
    wait_until(&mut second_queue, &mut second_client, "second column", |c| c.toplevel_size == Some(columns));
    wait_until(&mut queue, &mut client, "first column", |c| c.toplevel_size == Some(columns));

    acknowledge(&mut queue, &mut client, &first, columns);
    acknowledge(&mut second_queue, &mut second_client, &second, columns);

    // Hints are double-buffered. Sending the request alone must not reflow.
    first.toplevel.set_min_size(OUTPUT_SIZE.0 * 3 / 4, 0);
    queue.roundtrip(&mut client).expect("uncommitted hint");
    second_queue.roundtrip(&mut second_client).expect("peer roundtrip");
    assert_eq!(client.toplevel_size, Some(columns));
    assert_eq!(second_client.toplevel_size, Some(columns));

    first.surface.commit();
    wait_until(&mut queue, &mut client, "first row after hint", |c| c.toplevel_size == Some(rows));
    wait_until(&mut second_queue, &mut second_client, "second row after hint", |c| c.toplevel_size == Some(rows));
    acknowledge(&mut queue, &mut client, &first, rows);
    acknowledge(&mut second_queue, &mut second_client, &second, rows);

    // A normal buffer/damage commit with unchanged hints must not configure
    // either client again or cause another layout transaction.
    client.xdg_configure = None;
    second_client.xdg_configure = None;
    first.surface.damage_buffer(0, 0, 1, 1);
    first.surface.commit();
    queue.roundtrip(&mut client).expect("unchanged hint");
    second_queue.roundtrip(&mut second_client).expect("unchanged peer");
    assert!(client.xdg_configure.is_none());
    assert!(second_client.xdg_configure.is_none());

    first.toplevel.set_min_size(0, 0);
    first.surface.commit();
    wait_until(&mut queue, &mut client, "first column restored", |c| c.toplevel_size == Some(columns));
    wait_until(&mut second_queue, &mut second_client, "second column restored", |c| c.toplevel_size == Some(columns));
}

#[test]
fn dynamic_grid_reflows_five_real_clients_back_to_four_quadrants() {
    let config = std::env::temp_dir().join(format!("mm-grid-layout-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::write(&config, "auto_layout_workspaces = [1]\n").expect("write grid config");
    let compositor = Compositor::start(&["--config", config.to_str().unwrap()]);
    let _ = fs::remove_file(config);

    // Keep connections separate so configure sizes cannot be confused with
    // another window's. Observe each new mapping before creating the next.
    let mut windows = Vec::new();
    for i in 0..5 {
        let (connection, mut queue, mut client) = compositor.connect();
        let qh = queue.handle();
        let window = create_toplevel(&client, &qh, &format!("grid-{i}"));
        map_toplevel(&mut queue, &mut client, &window, (300, 200), 0xff_00_ff_00);
        wait_until(&mut queue, &mut client, "new grid member configured", |c| {
            c.toplevel_states.contains(&xdg_toplevel::State::TiledLeft)
                && c.xdg_configure.as_ref().is_some_and(|(surface, _)| surface == &window.xdg_surface)
        });
        windows.push((connection, queue, client, window));
    }

    for (index, (_, queue, client, window)) in windows.iter_mut().enumerate() {
        let width = if index < 3 {
            let column = index as i32;
            OUTPUT_SIZE.0 * (column + 1) / 3 - OUTPUT_SIZE.0 * column / 3
        } else {
            OUTPUT_SIZE.0 / 2
        };
        let expected = (width, OUTPUT_SIZE.1 / 2);
        wait_until(queue, client, "five-window grid cell", |c| c.toplevel_size == Some(expected));
        assert!(client.toplevel_states.contains(&xdg_toplevel::State::TiledLeft));
        assert!(!client.toplevel_states.contains(&xdg_toplevel::State::Maximized));
        assert!(!client.toplevel_states.contains(&xdg_toplevel::State::Fullscreen));

        let (surface, serial) = client.xdg_configure.take().expect("grid configure");
        assert_eq!(surface, window.xdg_surface);
        surface.ack_configure(serial);
        let qh = queue.handle();
        let buffer = client.buffer(&qh, expected.0, expected.1, 0xff_00_ff_00);
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.damage_buffer(0, 0, expected.0, expected.1);
        window.surface.commit();
        queue.roundtrip(client).expect("grid buffer commit");
    }

    let (_connection, mut queue, mut client, last) = windows.pop().expect("fifth window");
    last.toplevel.destroy();
    last.xdg_surface.destroy();
    last.surface.destroy();
    queue.roundtrip(&mut client).expect("close fifth window");
    for (_, queue, client, _) in &mut windows {
        wait_until(queue, client, "four-window quadrant after close", |c| {
            c.toplevel_size == Some((OUTPUT_SIZE.0 / 2, OUTPUT_SIZE.1 / 2))
        });
    }
}

#[test]
fn dynamic_layout_reflows_on_map_and_minimize_with_real_wayland_clients() {
    let config = std::env::temp_dir().join(format!("mm-auto-layout-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::write(&config, "auto_layout_workspaces = [1]\n").expect("write auto-layout config");
    let compositor = Compositor::start(&["--config", config.to_str().unwrap()]);
    let _ = fs::remove_file(config);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let _bar = create_bar(&mut queue, &mut client, BAR_HEIGHT, 0xff_20_20_80);
    queue.roundtrip(&mut client).expect("bar roundtrip");
    let first = create_toplevel(&client, &qh, "dynamic first");
    map_toplevel(&mut queue, &mut client, &first, (300, 200), 0xff_00_ff_00);
    let height = OUTPUT_SIZE.1 - BAR_HEIGHT as i32;
    let fill = (OUTPUT_SIZE.0, height);
    let half = (OUTPUT_SIZE.0 / 2, height);
    wait_until(&mut queue, &mut client, "single window fills usable area", |c| {
        c.toplevel_size == Some(fill) && c.toplevel_states.contains(&xdg_toplevel::State::TiledLeft)
    });
    assert!(!client.toplevel_states.contains(&xdg_toplevel::State::Fullscreen));
    assert!(!client.toplevel_states.contains(&xdg_toplevel::State::Maximized));
    let (surface, serial) = client.xdg_configure.take().expect("first tile configure");
    surface.ack_configure(serial);
    let buffer = client.buffer(&qh, fill.0, fill.1, 0xff_00_ff_00);
    first.surface.attach(Some(&buffer), 0, 0);
    first.surface.damage_buffer(0, 0, fill.0, fill.1);
    first.surface.commit();
    queue.roundtrip(&mut client).expect("first tile commit");

    // Separate connections ensure configure events are associated with the
    // correct toplevel even when two windows are configured in one dispatch.
    let (_second_connection, mut second_queue, mut second_client) = compositor.connect();
    let second_qh = second_queue.handle();
    let second = create_toplevel(&second_client, &second_qh, "dynamic second");
    map_toplevel(&mut second_queue, &mut second_client, &second, (300, 200), 0xff_ff_00_00);
    wait_until(&mut second_queue, &mut second_client, "second window gets half", |c| c.toplevel_size == Some(half));
    wait_until(&mut queue, &mut client, "first window gets half", |c| c.toplevel_size == Some(half));
    second.toplevel.set_minimized();
    second_queue.roundtrip(&mut second_client).expect("minimize second");
    wait_until(&mut queue, &mut client, "remaining window fills again", |c| c.toplevel_size == Some(fill));
    assert_eq!(client.keyboard_focus.as_ref(), Some(&first.surface));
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
fn close_snapshot_null_commit_retracts_membership_and_remap_does_not_leave_stale_content() {
    let dir = std::env::temp_dir().join(format!("mm-close-snapshot-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::create_dir_all(&dir).expect("snapshot dir");
    let config = dir.join("config.toml");
    let path = dir.join("snapshot.png");
    fs::write(&config, "window_animation_ms = 500\n").expect("snapshot config");
    let compositor = Compositor::start(&["--config", config.to_str().unwrap(),
        "--screenshot", path.to_str().unwrap(), "--screenshot-after", "4"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let window = create_toplevel(&client, &qh, "snapshot red");
    map_toplevel(&mut queue, &mut client, &window, (400, 300), 0xff_ff_00_00);
    wait_until(&mut queue, &mut client, "initial snapshot window", |c| {
        c.membership_rows.len() == 1 && c.keyboard_focus.as_ref() == Some(&window.surface)
    });
    window.surface.attach(None, 0, 0);
    window.surface.commit();
    wait_until(&mut queue, &mut client, "null commit unmaps immediately", |c| {
        c.membership_rows.is_empty() && c.keyboard_focus.is_none()
    });
    // Remap the same toplevel while an outgoing snapshot may still exist.
    map_toplevel(&mut queue, &mut client, &window, (400, 300), 0xff_00_ff_00);
    wait_until(&mut queue, &mut client, "remapped green", |c| {
        c.membership_rows.len() == 1 && c.keyboard_focus.as_ref() == Some(&window.surface)
    });
    assert!(!path.exists(), "capture must follow remap");
    let deadline = Instant::now() + TIMEOUT;
    while !path.exists() {
        assert!(Instant::now() < deadline, "snapshot screenshot missing");
        queue.roundtrip(&mut client).expect("snapshot roundtrip");
        thread::sleep(Duration::from_millis(50));
    }
    thread::sleep(Duration::from_millis(200));
    let image = read_png(&path);
    assert_eq!(image.pixel(image.width / 2, image.height / 2), [0, 255, 0, 255]);
    for y in (0..image.height).step_by(17) {
        for x in (0..image.width).step_by(17) {
            let pixel = image.pixel(x, y);
            assert!(!(pixel[0] > 150 && pixel[1] < 40 && pixel[2] < 40));
        }
    }
    drop(compositor);
    let _ = fs::remove_dir_all(dir);
}

#[test]
fn lifecycle_fade_drops_minimized_and_destroyed_windows_after_transition() {
    let dir = std::env::temp_dir().join(format!("mm-lifecycle-fade-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::create_dir_all(&dir).expect("fade dir");
    let config = dir.join("config.toml");
    let path = dir.join("fade.png");
    fs::write(&config, "window_animation_ms = 500\n").expect("fade config");
    let compositor = Compositor::start(&["--config", config.to_str().unwrap(),
        "--screenshot", path.to_str().unwrap(), "--screenshot-after", "4"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let green = create_toplevel(&client, &qh, "fade stable green");
    map_toplevel(&mut queue, &mut client, &green, (400, 300), 0xff_00_ff_00);
    let red = create_toplevel(&client, &qh, "fade minimized red");
    map_toplevel(&mut queue, &mut client, &red, (400, 300), 0xff_ff_00_00);
    wait_until(&mut queue, &mut client, "red focus", |c| c.keyboard_focus.as_ref() == Some(&red.surface));
    red.toplevel.set_minimized();
    wait_until(&mut queue, &mut client, "immediate focus restoration", |c| c.keyboard_focus.as_ref() == Some(&green.surface));
    let blue = create_toplevel(&client, &qh, "fade destroyed blue");
    map_toplevel(&mut queue, &mut client, &blue, (400, 300), 0xff_00_00_ff);
    wait_until(&mut queue, &mut client, "blue focus", |c| c.keyboard_focus.as_ref() == Some(&blue.surface));
    blue.toplevel.destroy();
    blue.xdg_surface.destroy();
    blue.surface.destroy();
    wait_until(&mut queue, &mut client, "focus after destroy", |c| c.keyboard_focus.as_ref() == Some(&green.surface));
    assert!(!path.exists(), "capture must follow minimize and destroy");
    let deadline = Instant::now() + TIMEOUT;
    while !path.exists() {
        assert!(Instant::now() < deadline, "fade screenshot missing");
        queue.roundtrip(&mut client).expect("fade roundtrip");
        thread::sleep(Duration::from_millis(50));
    }
    thread::sleep(Duration::from_millis(200));
    let image = read_png(&path);
    assert_eq!(image.pixel(image.width / 2, image.height / 2), [0, 255, 0, 255]);
    // No stale red or blue content may remain after the fade duration.
    for y in (0..image.height).step_by(17) {
        for x in (0..image.width).step_by(17) {
            let pixel = image.pixel(x, y);
            assert!(!(pixel[0] > 200 && pixel[1] < 30 && pixel[2] < 30));
            assert!(!(pixel[2] > 200 && pixel[0] < 30 && pixel[1] < 30));
        }
    }
    drop(compositor);
    let _ = fs::remove_dir_all(dir);
}

#[test]
fn screenshot_shows_window_contents() {
    let dir = std::env::temp_dir().join(format!("mm-compositor-shot-{}", std::process::id()));
    fs::create_dir_all(&dir).expect("screenshot dir");
    let path = dir.join("shot.png");
    let _ = fs::remove_file(&path);
    let path_arg = path.to_string_lossy().into_owned();
    let compositor = Compositor::start(&["--screenshot", &path_arg, "--screenshot-after", "1.5"]);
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
