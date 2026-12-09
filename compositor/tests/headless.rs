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
        wl_output::WlOutput,
        wl_pointer::{self, WlPointer},
        wl_registry::{self, WlRegistry},
        wl_seat::{self, WlSeat},
        wl_shm::{self, WlShm},
        wl_shm_pool::WlShmPool,
        wl_surface::{self, WlSurface},
    },
    Connection, Dispatch, EventQueue, Proxy, QueueHandle, WEnum,
};
use wayland_protocols::{
    ext::{
        idle_notify::v1::client::{
            ext_idle_notifier_v1::ExtIdleNotifierV1,
            ext_idle_notification_v1::{self, ExtIdleNotificationV1},
        },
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
    wp::idle_inhibit::zv1::client::{
        zwp_idle_inhibit_manager_v1::ZwpIdleInhibitManagerV1,
        zwp_idle_inhibitor_v1::ZwpIdleInhibitorV1,
    },
    wp::presentation_time::client::{
        wp_presentation::WpPresentation,
        wp_presentation_feedback::{self, WpPresentationFeedback},
    },
    wp::keyboard_shortcuts_inhibit::zv1::client::{
        zwp_keyboard_shortcuts_inhibit_manager_v1::ZwpKeyboardShortcutsInhibitManagerV1,
        zwp_keyboard_shortcuts_inhibitor_v1::ZwpKeyboardShortcutsInhibitorV1,
    },
    xdg::shell::client::{
        xdg_popup::{self, XdgPopup},
        xdg_positioner::XdgPositioner,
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

#[path = "headless/layer_lifecycle.rs"]
mod layer_lifecycle;
#[path = "headless/overview_output.rs"]
mod overview_output;
#[path = "headless/overview_security.rs"]
mod overview_security;
#[path = "headless/shift_drag.rs"]
mod shift_drag;

const OUTPUT_SIZE: (i32, i32) = (1280, 800);
const TIMEOUT: Duration = Duration::from_secs(10);

static NEXT_ID: AtomicU32 = AtomicU32::new(0);

#[path = "headless/activation.rs"]
mod activation;

/// A compositor process on a private XDG_RUNTIME_DIR; killed on drop.
struct Compositor {
    child: Child,
    runtime_dir: PathBuf,
    socket: PathBuf,
}

impl Compositor {
    fn start(extra_args: &[&str]) -> Self {
        Self::start_with(extra_args, |_, _| {})
    }

    fn start_with(extra_args: &[&str], setup: impl FnOnce(&Path, &mut Command)) -> Self {
        let id = NEXT_ID.fetch_add(1, Ordering::SeqCst);
        let runtime_dir =
            std::env::temp_dir().join(format!("mm-compositor-test-{}-{id}", std::process::id()));
        let _ = fs::remove_dir_all(&runtime_dir);
        fs::create_dir_all(&runtime_dir).expect("create runtime dir");
        fs::set_permissions(&runtime_dir, fs::Permissions::from_mode(0o700)).expect("chmod runtime dir");
        let size = format!("{}x{}", OUTPUT_SIZE.0, OUTPUT_SIZE.1);
        let binary = std::env::var_os("MARSHMALLOW_TEST_COMPOSITOR")
            .unwrap_or_else(|| env!("CARGO_BIN_EXE_marshmallow-compositor").into());
        let mut command = Command::new(binary);
        command
            .args(["--backend", "headless", "--socket", "wayland-test", "--size", &size])
            .arg("--no-autostart")
            .args(["--exit-after", "60"])
            .args(extra_args)
            .env("XDG_RUNTIME_DIR", &runtime_dir)
            .env("XDG_CONFIG_HOME", &runtime_dir)
            .env_remove("WAYLAND_DISPLAY")
            .env_remove("WAYLAND_SOCKET")
            .env("RUST_LOG", "warn")
            .stdin(Stdio::null());
        setup(&runtime_dir, &mut command);
        let mut compositor = Self {
            child: command.spawn().expect("start compositor"),
            socket: runtime_dir.join("wayland-test"),
            runtime_dir,
        };
        let deadline = Instant::now() + TIMEOUT;
        while !compositor.socket.exists() {
            if let Some(status) = compositor.child.try_wait().expect("check compositor startup") {
                panic!("compositor exited before opening Wayland socket: {status}");
            }
            assert!(Instant::now() < deadline, "compositor socket did not appear");
            thread::sleep(Duration::from_millis(20));
        }
        compositor
    }

    fn connect(&self) -> (Connection, EventQueue<Client>, Client) {
        self.connect_at(&self.socket)
    }

    fn connect_at(&self, socket: &Path) -> (Connection, EventQueue<Client>, Client) {
        let stream = UnixStream::connect(socket).expect("connect to compositor");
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
            if let Some(status) = self.child.try_wait().expect("poll compositor") {
                assert!(status.success(), "compositor exited with {status}");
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
    activation: Option<activation::XdgActivationV1>,
    activation_tokens: Vec<String>,
    keyboard_enter_serial: Option<u32>,
    security_context_manager: Option<overview_security::WpSecurityContextManagerV1>,
    shortcuts_inhibit_manager: Option<ZwpKeyboardShortcutsInhibitManagerV1>,
    wm_base: Option<XdgWmBase>,
    layer_shell: Option<ZwlrLayerShellV1>,
    lock_manager: Option<ExtSessionLockManagerV1>,
    output: Option<WlOutput>,
    output_mode: Option<(i32, i32)>,
    output_refresh: Option<i32>,
    toplevel_list: Option<ExtForeignToplevelListV1>,
    workspace_manager: Option<workspace_manager::ExtWorkspaceManagerV1>,
    workspace_handles: std::collections::BTreeMap<u32, workspace_handle::ExtWorkspaceHandleV1>,
    workspace_ids: std::collections::BTreeMap<u32, String>,
    workspace_active: std::collections::BTreeMap<u32, bool>,
    workspace_committed: Vec<String>,
    workspace_done: usize,
    workspace_state_events: Vec<(u32, bool)>,
    membership_manager: Option<membership::MarshmallowWindowWorkspaceManagerV1>,
    membership_pending: std::collections::BTreeMap<String,u32>,
    membership_rows: std::collections::BTreeMap<String,u32>,
    membership_can_move: bool,

    keyboard_focus: Option<WlSurface>,
    pointer_focus: Option<WlSurface>,
    keyboard_enters: Vec<WlSurface>,
    keyboard_keys: Vec<u32>,
    close_requests: Vec<XdgToplevel>,
    frame_callbacks: Vec<(u32, u32)>,
    output_enters: Vec<WlSurface>,
    /// Last xdg_surface configure serial not yet acknowledged.
    xdg_configure: Option<(XdgSurface, u32)>,
    toplevel_size: Option<(i32, i32)>,
    toplevel_states: Vec<xdg_toplevel::State>,
    layer_configure: Option<(u32, u32, u32)>,
    lock_configure: Option<(u32, u32, u32)>,
    locked: bool,
    idle_notifier: Option<ExtIdleNotifierV1>,
    idle_inhibit: Option<ZwpIdleInhibitManagerV1>,
    idle_events: usize,
    resume_events: usize,
    presentation: Option<WpPresentation>,
    presented_frames: usize,
    popup_done: bool,
    foreign_titles: Vec<String>,
    pending_title: Option<String>,
}

delegate_noop!(Client: ignore ZwpKeyboardShortcutsInhibitManagerV1);
delegate_noop!(Client: ignore ZwpKeyboardShortcutsInhibitorV1);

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

impl Dispatch<WlCallback, u32> for Client {
    fn event(state: &mut Self, _: &WlCallback, event: wl_callback::Event, tag: &u32, _: &Connection, _: &QueueHandle<Self>) {
        if let wl_callback::Event::Done { callback_data } = event {
            state.frame_callbacks.push((*tag, callback_data));
        }
    }
}

impl Dispatch<WlRegistry, ()> for Client {
    fn event(state: &mut Self, registry: &WlRegistry, event: wl_registry::Event, _: &(), _: &Connection, qh: &QueueHandle<Self>) {
        let wl_registry::Event::Global { name, interface, version } = event else {
            return;
        };
        match interface.as_str() {
            "wl_compositor" => state.compositor = Some(registry.bind(name, version.min(6), qh, ())),
            "zwp_keyboard_shortcuts_inhibit_manager_v1" => {
                state.shortcuts_inhibit_manager = Some(registry.bind(name, 1, qh, ()));
            }
            "wl_shm" => state.shm = Some(registry.bind(name, 1, qh, ())),
            "wl_seat" => state.seat = Some(registry.bind(name, version.min(7), qh, ())),
            "xdg_activation_v1" => state.activation = Some(registry.bind(name, 1, qh, ())),
            "xdg_wm_base" => state.wm_base = Some(registry.bind(name, version.min(5), qh, ())),
            "wp_security_context_manager_v1" => state.security_context_manager = Some(registry.bind(name, 1, qh, ())),
            "zwlr_layer_shell_v1" => state.layer_shell = Some(registry.bind(name, version.min(4), qh, ())),
            "wl_output" => state.output = Some(registry.bind(name, version.min(4), qh, ())),
            "ext_idle_notifier_v1" => state.idle_notifier = Some(registry.bind(name, 1, qh, ())),
            "zwp_idle_inhibit_manager_v1" => state.idle_inhibit = Some(registry.bind(name, 1, qh, ())),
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
            wl_keyboard::Event::Enter { surface, serial, .. } => {
                state.keyboard_enters.push(surface.clone());
                state.keyboard_focus = Some(surface);
                state.keyboard_enter_serial = Some(serial);
            }
            wl_keyboard::Event::Leave { .. } => state.keyboard_focus = None,
            wl_keyboard::Event::Key { key, .. } => state.keyboard_keys.push(key),
            _ => {}
        }
    }
}

impl Dispatch<WlPointer, ()> for Client {
    fn event(state: &mut Self, _: &WlPointer, event: wl_pointer::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            wl_pointer::Event::Enter { surface, .. } => state.pointer_focus = Some(surface),
            wl_pointer::Event::Leave { .. } => state.pointer_focus = None,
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

impl Dispatch<XdgPopup, ()> for Client {
    fn event(state: &mut Self, _: &XdgPopup, event: xdg_popup::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_popup::Event::PopupDone = event {
            state.popup_done = true;
        }
    }
}

delegate_noop!(Client: ignore XdgPositioner);

impl Dispatch<XdgSurface, ()> for Client {
    fn event(state: &mut Self, surface: &XdgSurface, event: xdg_surface::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_surface::Event::Configure { serial } = event {
            state.xdg_configure = Some((surface.clone(), serial));
        }
    }
}

impl Dispatch<XdgToplevel, ()> for Client {
    fn event(state: &mut Self, toplevel: &XdgToplevel, event: xdg_toplevel::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if matches!(&event, xdg_toplevel::Event::Close) {
            state.close_requests.push(toplevel.clone());
        }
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
                let active = flags.contains(workspace_handle::State::Active);
                state.workspace_active.insert(key, active);
                state.workspace_state_events.push((key, active));
            }
            _ => {}
        }
    }
}
impl Dispatch<workspace_group::ExtWorkspaceGroupHandleV1, ()> for Client {
    fn event(_: &mut Self, _: &workspace_group::ExtWorkspaceGroupHandleV1, _: workspace_group::Event,
             _: &(), _: &Connection, _: &QueueHandle<Self>) {}
}

impl Dispatch<ExtIdleNotificationV1, ()> for Client {
    fn event(state: &mut Self, _: &ExtIdleNotificationV1, event: ext_idle_notification_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            ext_idle_notification_v1::Event::Idled => state.idle_events += 1,
            ext_idle_notification_v1::Event::Resumed => state.resume_events += 1,
            _ => {}
        }
    }
}

delegate_noop!(Client: ignore ExtIdleNotifierV1);
delegate_noop!(Client: ignore ZwpIdleInhibitManagerV1);
delegate_noop!(Client: ignore ZwpIdleInhibitorV1);
impl Dispatch<WpPresentationFeedback, ()> for Client {
    fn event(state: &mut Self, _: &WpPresentationFeedback, event: wp_presentation_feedback::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let wp_presentation_feedback::Event::Presented { .. } = event {
            state.presented_frames += 1;
        }
    }
}

delegate_noop!(Client: ignore WpPresentation);
delegate_noop!(Client: ignore WlCompositor);
impl Dispatch<WlSurface, ()> for Client {
    fn event(state: &mut Self, surface: &WlSurface, event: wl_surface::Event,
             _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if matches!(event, wl_surface::Event::Enter { .. }) {
            state.output_enters.push(surface.clone());
        }
    }
}
delegate_noop!(Client: ignore WlShm);
delegate_noop!(Client: ignore WlShmPool);
delegate_noop!(Client: ignore WlBuffer);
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
    client.xdg_configure = None;
    window.surface.commit();
    wait_until(queue, client, "initial xdg configure", |c| c.xdg_configure.is_some());
    commit_toplevel_buffer(client, &queue.handle(), window, size, argb);
}

fn commit_toplevel_buffer(client: &mut Client, qh: &QueueHandle<Client>, window: &Toplevel, size: (i32, i32), argb: u32) {
    let (xdg_surface, serial) = client.xdg_configure.take().expect("xdg configure");
    assert_eq!(xdg_surface, window.xdg_surface);
    xdg_surface.ack_configure(serial);
    let buffer = client.buffer(qh, size.0, size.1, argb);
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
fn app_workspace_rules_route_new_windows_without_stealing_focus() {
    let config = std::env::temp_dir().join(format!("mm-app-workspace-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::write(&config, r#"
        [app_workspaces]
        blender = 3
        editor = 2
        [snap_zones]
        main = [0, 0, 7000, 10000]
        [[binding]]
        keys = "Super+Alt+1"
        action = "snap-zone-main"
    "#).expect("write shared workspace and snap rules");
    let compositor = Compositor::start(&["--config", config.to_str().unwrap()]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let _ = fs::remove_file(config);
    let qh = queue.handle();

    let current = create_toplevel(&client, &qh, "current");
    current.toplevel.set_app_id("Blender".into()); // Case differs from the rule.
    map_toplevel(&mut queue, &mut client, &current, (300,200), 0xff_ff_00_00);
    wait_until(&mut queue, &mut client, "initial focus and output enter", |c| {
        c.keyboard_focus.as_ref() == Some(&current.surface)
            && c.membership_rows.len() == 1
            && c.output_enters.contains(&current.surface)
    });
    let current_id = client.membership_rows.keys().next().unwrap().clone();

    let routed = create_toplevel(&client, &qh, "Blender");
    routed.toplevel.set_app_id("blender".into());
    map_toplevel(&mut queue, &mut client, &routed, (300,200), 0xff_00_ff_00);
    wait_until(&mut queue, &mut client, "routed workspace", |c| c.membership_rows.len()==2);
    let routed_id = client.membership_rows.keys().find(|id| *id != &current_id).unwrap().clone();
    assert_eq!(client.membership_rows[&routed_id],3);
    assert_eq!(client.workspace_committed, ["marshmallow:1"]);
    assert_eq!(client.keyboard_focus.as_ref(),Some(&current.surface));
    assert!(!client.membership_can_move);

    let dialog = create_toplevel(&client, &qh, "dialog");
    dialog.toplevel.set_parent(Some(&routed.toplevel));
    dialog.toplevel.set_app_id("editor".into());
    map_toplevel(&mut queue, &mut client, &dialog, (200,100), 0xff_00_00_ff);
    wait_until(&mut queue, &mut client, "dialog membership", |c| c.membership_rows.len()==3);
    let dialog_id = client.membership_rows.keys().find(|id| *id != &current_id && *id != &routed_id).unwrap().clone();
    assert_eq!(client.membership_rows[&dialog_id],3);
    assert_eq!(client.keyboard_focus.as_ref(),Some(&current.surface));

    // The app ID is a placement hint, not a live relocation rule.
    routed.toplevel.set_app_id("editor".into());
    queue.roundtrip(&mut client).expect("app ID change");
    assert_eq!(client.membership_rows[&routed_id], 3);
    assert!(!client.output_enters.contains(&routed.surface), "routed window entered before activation");
    assert!(!client.output_enters.contains(&dialog.surface), "dialog entered before activation");

    let manager = Client::global(&client.workspace_manager,"ext_workspace_manager_v1");
    let key = *client.workspace_ids.iter().find(|(_, id)| id.as_str()=="marshmallow:3").unwrap().0;
    client.workspace_handles.get(&key).unwrap().activate();
    manager.commit();
    wait_until(&mut queue, &mut client, "routed windows enter the active output", |c| {
        c.workspace_committed == ["marshmallow:3"]
            && c.keyboard_focus.as_ref() == Some(&dialog.surface)
            && c.output_enters.contains(&routed.surface)
            && c.output_enters.contains(&dialog.surface)
    });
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
    client.workspace_state_events.clear();
    observer.workspace_state_events.clear();
    let client_done = client.workspace_done;
    let observer_done = observer.workspace_done;
    manager.commit();
    wait_until(&mut queue, &mut client, "workspace two", |c| c.workspace_committed == ["marshmallow:2"] && c.keyboard_focus.is_none());
    wait_until(&mut observer_queue, &mut observer, "observer workspace two", |c| c.workspace_committed == ["marshmallow:2"]);
    for (state, done) in [(&client, client_done), (&observer, observer_done)] {
        let mut changes: Vec<_> = state.workspace_state_events.iter()
            .map(|(id, active)| (state.workspace_ids[id].as_str(), *active)).collect();
        changes.sort_unstable();
        assert_eq!(changes, [("marshmallow:1", false), ("marshmallow:2", true)]);
        assert_eq!(state.workspace_done, done + 1);
    }
    let key = *client.workspace_ids.iter().find(|(_, id)| id.as_str() == "marshmallow:1").unwrap().0;
    client.workspace_handles.get(&key).unwrap().activate();
    manager.commit();
    wait_until(&mut queue, &mut client, "workspace one restored", |c| c.workspace_committed == ["marshmallow:1"]
        && c.keyboard_focus.as_ref() == Some(&window.surface));
}

#[test]
fn workspace_activation_survives_handle_destroy_but_not_manager_stop() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let (_observer_connection, mut observer_queue, mut observer) = compositor.connect();
    wait_until(&mut queue, &mut client, "initial workspaces", |c| c.workspace_ids.len() == 9 && c.workspace_done > 0);
    wait_until(&mut observer_queue, &mut observer, "observer initial workspaces", |c| c.workspace_done > 0);
    let manager = Client::global(&client.workspace_manager, "ext_workspace_manager_v1");
    let key = *client.workspace_ids.iter().find(|(_, id)| id.as_str() == "marshmallow:2").unwrap().0;
    let two = client.workspace_handles.remove(&key).unwrap();
    two.activate();
    two.destroy();
    queue.roundtrip(&mut client).expect("activate and destroy before commit");
    observer_queue.roundtrip(&mut observer).expect("observe before commit");
    assert_eq!(observer.workspace_committed, ["marshmallow:1"]);
    manager.commit();
    wait_until(&mut observer_queue, &mut observer, "committed despite proxy destroy", |c| c.workspace_committed == ["marshmallow:2"]);
    let key = *client.workspace_ids.iter().find(|(_, id)| id.as_str() == "marshmallow:3").unwrap().0;
    client.workspace_handles[&key].activate();
    manager.stop();
    queue.roundtrip(&mut client).expect("stop discards uncommitted activation");
    observer_queue.roundtrip(&mut observer).expect("observe after stop");
    assert_eq!(observer.workspace_committed, ["marshmallow:2"]);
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

    // A background application must not install a popup grab while locked.
    let wm_base = Client::global(&client.wm_base, "xdg_wm_base");
    let positioner = wm_base.create_positioner(&qh, ());
    positioner.set_size(100, 100);
    positioner.set_anchor_rect(0, 0, 10, 10);
    let popup_surface = Client::global(&client.compositor, "wl_compositor").create_surface(&qh, ());
    let popup_xdg = wm_base.get_xdg_surface(&popup_surface, &qh, ());
    let popup = popup_xdg.get_popup(Some(&window.xdg_surface), &positioner, &qh, ());
    popup.grab(&Client::global(&client.seat, "wl_seat"), 0);
    wait_until(&mut queue, &mut client, "locked popup dismissal", |c| c.popup_done);
    assert_eq!(client.keyboard_focus.as_ref(), Some(&lock_surface));
    popup.destroy();
    popup_xdg.destroy();
    popup_surface.destroy();
    positioner.destroy();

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
    let compositor = Compositor::start(&[
        "--screenshot", &path_arg, "--screenshot-after", "4", "--exit-after", "4.1",
    ]);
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

    // The encoder writes directly to the final path in the event loop.
    // A clean exit after the capture timer also waits for encoding to finish.
    compositor.wait();
    let image = read_png(&path);
    assert_eq!(image.pixel(image.width / 2, image.height / 2), [0, 255, 0, 255]);
    assert_ne!(image.pixel(50, 100), [255, 0, 0, 255], "hidden window must not be mapped");
    let _ = fs::remove_dir_all(&dir);
}

/// Drive the real winit input path on a private Xvfb display, not the
/// virtual-keyboard protocol (which intentionally bypasses local bindings).
/// Run explicitly with xvfb-run and xdotool; never inject input into a user's
/// live desktop during the ordinary cargo test suite.
#[test]
#[ignore = "requires private Xvfb, Mesa software GLES and xdotool"]
fn nested_overview_search_and_workspace_move() {
    assert_eq!(std::env::var("MM_NESTED_TEST").as_deref(), Ok("1"));
    let display = std::env::var("DISPLAY").expect("private Xvfb display");
    assert!(display.starts_with(':'), "nested test requires a local private X11 display");
    assert!(std::env::var_os("WAYLAND_DISPLAY").is_none());
    assert!(std::env::var_os("WAYLAND_SOCKET").is_none());
    let compositor = Compositor::start(&["--backend", "winit"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let first = create_toplevel(&client, &qh, "Blender Character");
    map_toplevel(&mut queue, &mut client, &first, (400, 300), 0xff_ff_00_00);
    wait_until(&mut queue, &mut client, "first focus", |c| c.keyboard_focus.as_ref() == Some(&first.surface));
    let second = create_toplevel(&client, &qh, "Krita Painting");
    map_toplevel(&mut queue, &mut client, &second, (400, 300), 0xff_00_ff_00);
    wait_until(&mut queue, &mut client, "second focus", |c| c.keyboard_focus.as_ref() == Some(&second.surface));

    let output = Command::new("xdotool").args(["search", "--onlyvisible", "--name", r"^Marshmallow compositor \(nested\)$"])
        .output().expect("xdotool search");
    assert!(output.status.success(), "nested window not found");
    let ids = String::from_utf8(output.stdout).expect("window id");
    let mut ids = ids.lines();
    let id = ids.next().expect("nested X11 window");
    assert!(ids.next().is_none(), "test must use a private display");
    let xdo = |args: &[&str]| {
        let status = Command::new("xdotool").args(args).status().expect("xdotool");
        assert!(status.success(), "xdotool failed: {args:?}");
    };
    xdo(&["windowfocus", "--sync", id]);
    xdo(&["key", "--clearmodifiers", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "overview removes keyboard focus", |c| c.keyboard_focus.is_none());
    client.keyboard_keys.clear();

    // Hide Krita by filtering the gallery, then wait for its two
    // successive frame callbacks without further input or buffer damage.
    // The second callback must not stall on the now-idle nested output.
    xdo(&["key", "ctrl+f"]);
    xdo(&["type", "--delay", "25", "blender"]);
    thread::sleep(Duration::from_millis(250));
    second.surface.frame(&qh, 1u32);
    second.surface.commit();
    wait_until(&mut queue, &mut client, "occluded first frame callback", |c| c.frame_callbacks.iter().any(|&(tag, _)| tag == 1));
    second.surface.frame(&qh, 2u32);
    second.surface.commit();
    wait_until(&mut queue, &mut client, "occluded idle frame callback", |c| c.frame_callbacks.iter().any(|&(tag, _)| tag == 2));
    let first_frame = client.frame_callbacks.iter().find(|&&(tag, _)| tag == 1).unwrap().1;
    let second_frame = client.frame_callbacks.iter().find(|&&(tag, _)| tag == 2).unwrap().1;
    assert!(second_frame.wrapping_sub(first_frame) >= 1000, "hidden client bypassed throttle");
    assert!(client.keyboard_focus.is_none());

    // Unrelated modified keys cannot activate or move the result.
    // Ctrl+Shift+2 is the only valid number move chord during search.
    xdo(&["key", "alt+shift+3", "ctrl+alt+shift+3", "alt+Return", "ctrl+Return"]);
    queue.roundtrip(&mut client).expect("ignored modified overview chords");
    assert!(client.keyboard_focus.is_none());
    assert!(client.membership_rows.values().all(|&workspace| workspace == 1));
    assert_eq!(client.workspace_committed, ["marshmallow:1"]);

    // Move the search result while browsing across workspaces. Verify the
    // compositor's actual protocol membership, not just its pure model.
    xdo(&["key", "ctrl+shift+2"]);
    wait_until(&mut queue, &mut client, "overview move exits and restores focus", |c|
        c.keyboard_focus.as_ref() == Some(&second.surface));
    wait_until(&mut queue, &mut client, "membership changed", |c|
        c.membership_rows.values().any(|&workspace| workspace == 2));
    assert_eq!(client.membership_rows.values().filter(|&&workspace| workspace == 2).count(), 1);

    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "second overview", |c| c.keyboard_focus.is_none());
    // One XTEST wheel press over the workspace strip browses 1 -> 2.
    // Winit 0.30 also reports a line delta on the XInput2 button release.
    // Send that synthetic release only after committing the modal choice.
    // Use the narrow gap between the first two tabs to verify scroll is
    // continuous even where click/drop targets are deliberately separate.
    // It must not activate workspace 2 before the explicit Return.
    xdo(&["mousemove", "--window", id, "166", "107"]);
    xdo(&["mousedown", "5"]);
    thread::sleep(Duration::from_millis(100));
    queue.roundtrip(&mut client).expect("wheel browses workspaces");
    assert_eq!(client.workspace_committed, ["marshmallow:1"]);
    assert!(client.keyboard_focus.is_none());
    client.keyboard_enters.clear();
    xdo(&["key", "Return"]);
    wait_until(&mut queue, &mut client, "select moved window", |c| c.keyboard_focus.as_ref() == Some(&first.surface));
    xdo(&["mouseup", "5"]);
    assert_eq!(client.keyboard_enters, vec![first.surface.clone()], "intermediate workspace focus leaked");

    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "third overview", |c| c.keyboard_focus.is_none());
    xdo(&["key", "ctrl+f"]);
    xdo(&["type", "--delay", "25", "no-such-window"]);
    xdo(&["key", "Return"]);
    // Roundtrips after a short input-settle period prove the empty query
    // did not activate a window or switch to an empty workspace.
    thread::sleep(Duration::from_millis(150));
    queue.roundtrip(&mut client).expect("empty search roundtrip");
    assert!(client.keyboard_focus.is_none());
    xdo(&["key", "Escape", "Escape"]);
    wait_until(&mut queue, &mut client, "cancel search and overview", |c| c.keyboard_focus.as_ref() == Some(&first.surface));

    // Clear a nonmatching query with the actual on-screen clear button,
    // then find the existing window. A stale search string would prevent
    // Enter from restoring native focus.
    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "clear search overview", |c| c.keyboard_focus.is_none());
    xdo(&["key", "ctrl+f"]);
    xdo(&["type", "--delay", "25", "nonmatching"]);
    xdo(&["mousemove", "--window", id, "1212", "174"]);
    xdo(&["click", "1"]);
    xdo(&["type", "--delay", "25", "blender"]);
    xdo(&["key", "Return"]);
    wait_until(&mut queue, &mut client, "clear query and select window", |c| c.keyboard_focus.as_ref() == Some(&first.surface));
    assert_eq!(client.workspace_committed, ["marshmallow:2"]);

    // Ordinary input resumes after closing; no text typed in the modal
    // reached the client. Modifier events alone may have been forwarded.
    const KEY_A: u32 = 30;
    const KEY_B: u32 = 48;
    assert!(!client.keyboard_keys.contains(&KEY_B), "search text leaked to a client");
    xdo(&["key", "a"]);
    wait_until(&mut queue, &mut client, "normal client key", |c| c.keyboard_keys.contains(&KEY_A));

    // Lose host X11 focus while holding Super, then release it outside
    // the nested window. Refocusing must not reopen Overview or leave a
    // stuck modifier that turns ordinary keys into compositor shortcuts.
    let root_info = Command::new("xwininfo").arg("-root").output().expect("xwininfo");
    assert!(root_info.status.success());
    let root_info = String::from_utf8(root_info.stdout).expect("root window info");
    let root = root_info.lines().find_map(|line| line.trim().strip_prefix("xwininfo: Window id: ")
        .and_then(|rest| rest.split_whitespace().next())).expect("X11 root id");
    xdo(&["keydown", "Super_L"]);
    xdo(&["key", "Tab"]);
    wait_until(&mut queue, &mut client, "overview with held modifier", |c| c.keyboard_focus.is_none());
    xdo(&["windowfocus", "--sync", root]);
    wait_until(&mut queue, &mut client, "host focus loss cancels overview", |c| c.keyboard_focus.as_ref() == Some(&first.surface));
    xdo(&["keyup", "Super_L"]);
    xdo(&["windowfocus", "--sync", id]);
    client.keyboard_keys.clear();
    xdo(&["key", "a"]);
    wait_until(&mut queue, &mut client, "ordinary key after host refocus", |c| c.keyboard_keys.contains(&KEY_A));
    assert_eq!(client.keyboard_focus.as_ref(), Some(&first.surface));
    // A fresh press of the very same modifier must clear its reset marker,
    // even when the old release was delivered to the host, not the nested app.
    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "fresh Super shortcut after reset", |c| c.keyboard_focus.is_none());
    xdo(&["key", "Escape"]);
    wait_until(&mut queue, &mut client, "fresh Super release after reset", |c| c.keyboard_focus.as_ref() == Some(&first.surface));

    // Actual mouse drag on the nested output. With the private 1280x800
    // scale-1 window, the sole card is centered and workspace 1 occupies
    // the first tab/minimap. A move must not switch the active workspace (2).
    assert_eq!(client.workspace_committed, ["marshmallow:2"]);
    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "overview before drag", |c| c.keyboard_focus.is_none());
    xdo(&["mousemove", "--window", id, "640", "450"]);
    xdo(&["mousedown", "1"]);
    // Drop inside the miniature desktop itself, not merely its number.
    xdo(&["mousemove", "--window", id, "96", "107"]);
    // Let the real winit pointer motion be dispatched before release.
    thread::sleep(Duration::from_millis(100));
    xdo(&["mouseup", "1"]);
    wait_until(&mut queue, &mut client, "drag changes membership", |c|
        c.membership_rows.len() == 2 && c.membership_rows.values().all(|&workspace| workspace == 1));
    assert!(client.keyboard_focus.is_none(), "move must not follow the window to workspace 1");
    assert_eq!(client.workspace_committed, ["marshmallow:2"]);
    xdo(&["key", "Super_L+Tab"]);
    xdo(&["mousemove", "--window", id, "96", "107"]);
    xdo(&["click", "1"]);
    thread::sleep(Duration::from_millis(100));
    queue.roundtrip(&mut client).expect("browse workspace minimap");
    assert_eq!(client.workspace_committed, ["marshmallow:2"], "browsing is not switching");
    assert!(client.keyboard_focus.is_none());
    xdo(&["key", "Return"]);
    wait_until(&mut queue, &mut client, "return to workspace 1", |c|
        c.workspace_committed == ["marshmallow:1"] && c.keyboard_focus.as_ref() == Some(&first.surface));

    // Scroll a single-page card grid to change selection, not activate.
    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "wheel selection overview", |c| c.keyboard_focus.is_none());
    xdo(&["mousemove", "--window", id, "340", "450"]);
    xdo(&["mousedown", "5"]);
    thread::sleep(Duration::from_millis(100));
    queue.roundtrip(&mut client).expect("wheel changes selection");
    assert!(client.keyboard_focus.is_none());
    xdo(&["key", "Return"]);
    wait_until(&mut queue, &mut client, "wheel selected second window", |c| c.keyboard_focus.as_ref() == Some(&second.surface));
    xdo(&["mouseup", "5"]);

    // Selecting a different window on the same workspace must emit just
    // one enter, not briefly re-enter the previously focused client.
    for (query, expected) in [("blender", &first.surface), ("krita", &second.surface), ("blender", &first.surface)] {
        xdo(&["key", "Super_L+Tab"]);
        wait_until(&mut queue, &mut client, "transactional activation overview", |c| c.keyboard_focus.is_none());
        client.keyboard_enters.clear();
        xdo(&["key", "ctrl+f"]);
        xdo(&["type", "--delay", "25", query]);
        xdo(&["key", "Return"]);
        wait_until(&mut queue, &mut client, "transactional selected focus", |c| c.keyboard_focus.as_ref() == Some(expected));
        assert_eq!(client.keyboard_enters.as_slice(), std::slice::from_ref(expected));
    }

    // Minimize without leaving the modal, then Escape: the other visible
    // window receives focus, and the active workspace has not changed.
    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "management overview", |c| c.keyboard_focus.is_none());
    // Click the first card's minus button (1280x800, scale 1).
    // The same rect is used by rendering and input, not the card body.
    xdo(&["mousemove", "--window", id, "564", "236"]);
    xdo(&["click", "1"]);
    thread::sleep(Duration::from_millis(100));
    queue.roundtrip(&mut client).expect("minimize in overview");
    assert!(client.keyboard_focus.is_none());
    xdo(&["key", "Escape"]);
    wait_until(&mut queue, &mut client, "minimize focuses other window", |c| c.keyboard_focus.as_ref() == Some(&second.surface));
    assert_eq!(client.workspace_committed, ["marshmallow:1"]);

    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "restore overview", |c| c.keyboard_focus.is_none());
    xdo(&["key", "ctrl+f"]);
    xdo(&["type", "--delay", "25", "blender"]);
    xdo(&["key", "ctrl+m"]);
    thread::sleep(Duration::from_millis(100));
    queue.roundtrip(&mut client).expect("restore in overview");
    assert!(client.keyboard_focus.is_none());
    xdo(&["key", "Escape", "Escape"]);
    wait_until(&mut queue, &mut client, "restored focus", |c| c.keyboard_focus.as_ref() == Some(&first.surface));

    // Rapid re-entry during the 180ms visual exit must not leave a
    // stale transition or delay real focus restoration. Exercise the same
    // key sequence without waiting for the renderer's animation clock.
    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "rapid transition entry", |c| c.keyboard_focus.is_none());
    xdo(&["key", "--delay", "5", "Escape", "Super_L+Tab"]);
    thread::sleep(Duration::from_millis(100));
    queue.roundtrip(&mut client).expect("rapid transition re-entry");
    assert!(client.keyboard_focus.is_none());
    assert_eq!(client.workspace_committed, ["marshmallow:1"]);
    xdo(&["key", "Escape"]);
    wait_until(&mut queue, &mut client, "rapid transition exit", |c| c.keyboard_focus.as_ref() == Some(&first.surface));

    // A single close command, even after a delay, must not send xdg close.
    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "close overview", |c| c.keyboard_focus.is_none());
    xdo(&["mousemove", "--window", id, "604", "236"]);
    xdo(&["click", "1"]);
    thread::sleep(Duration::from_millis(150));
    queue.roundtrip(&mut client).expect("armed close");
    assert!(client.close_requests.is_empty());
    xdo(&["key", "Escape"]);
    queue.roundtrip(&mut client).expect("cancel armed close");
    assert!(client.close_requests.is_empty());
    xdo(&["key", "ctrl+q"]);
    thread::sleep(Duration::from_millis(4300));
    // A stale arm must not close the window on the next command, even
    // after an idle interval with no client commits or pointer activity.
    xdo(&["key", "ctrl+q"]);
    thread::sleep(Duration::from_millis(100));
    queue.roundtrip(&mut client).expect("expired close must rearm");
    assert!(client.close_requests.is_empty());
    assert!(client.keyboard_focus.is_none());
    xdo(&["key", "ctrl+q"]);
    wait_until(&mut queue, &mut client, "confirmed graceful close", |c| !c.close_requests.is_empty());
    assert_eq!(client.close_requests, vec![first.toplevel.clone()]);
    assert_eq!(client.workspace_committed, ["marshmallow:1"]);

    // An actual session-lock request during Overview must cancel the modal.
    // This test client deliberately does not destroy the earlier xdg
    // toplevel on close, so it remains available after unlocking.
    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "overview before lock", |c| c.keyboard_focus.is_none());
    let lock = Client::global(&client.lock_manager, "ext_session_lock_manager_v1").lock(&qh, ());
    wait_until(&mut queue, &mut client, "locked while overview active", |c| c.locked);
    assert!(client.keyboard_focus.is_none());
    let lock_surface = Client::global(&client.compositor, "wl_compositor").create_surface(&qh, ());
    let output = Client::global(&client.output, "wl_output");
    let lock_role = lock.get_lock_surface(&lock_surface, &output, &qh, ());
    wait_until(&mut queue, &mut client, "nested lock configure", |c| c.lock_configure.is_some());
    let (serial, width, height) = client.lock_configure.take().unwrap();
    lock_role.ack_configure(serial);
    let buffer = client.buffer(&qh, width as i32, height as i32, 0xff_00_00_00);
    lock_surface.attach(Some(&buffer), 0, 0);
    lock_surface.damage_buffer(0, 0, width as i32, height as i32);
    lock_surface.commit();
    wait_until(&mut queue, &mut client, "nested lock focus", |c| c.keyboard_focus.as_ref() == Some(&lock_surface));
    xdo(&["key", "Super_L+Tab", "Escape"]);
    thread::sleep(Duration::from_millis(100));
    queue.roundtrip(&mut client).expect("locked overview shortcut");
    assert_eq!(client.keyboard_focus.as_ref(), Some(&lock_surface));
    assert_eq!(client.close_requests.len(), 1);
    lock.unlock_and_destroy();
    wait_until(&mut queue, &mut client, "native focus after locked overview", |c| c.keyboard_focus.as_ref() == Some(&first.surface));
    assert_eq!(client.workspace_committed, ["marshmallow:1"]);
}

/// A separate real-client scenario for pagination. Each test gets a
/// fresh compositor and runs serially on the private Xvfb display.
#[test]
#[ignore = "requires private Xvfb, Mesa software GLES and xdotool"]
fn nested_overview_multiple_pages() {
    assert_eq!(std::env::var("MM_NESTED_TEST").as_deref(), Ok("1"));
    assert!(std::env::var("DISPLAY").expect("private Xvfb display").starts_with(':'));
    assert!(std::env::var_os("WAYLAND_DISPLAY").is_none());
    assert!(std::env::var_os("WAYLAND_SOCKET").is_none());
    let compositor = Compositor::start(&["--backend", "winit"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let mut windows = Vec::new();
    for n in 0..8u32 {
        let window = create_toplevel(&client, &qh, &format!("Page fixture {n}"));
        map_toplevel(&mut queue, &mut client, &window, (320, 240), 0xff_20_40_80 + n * 0x000a_0804);
        wait_until(&mut queue, &mut client, "fixture focus", |c| c.keyboard_focus.as_ref() == Some(&window.surface));
        windows.push(window);
    }
    wait_until(&mut queue, &mut client, "all eight window memberships", |c| c.membership_rows.len() == 8);
    let output = Command::new("xdotool").args(["search", "--onlyvisible", "--name", r"^Marshmallow compositor \(nested\)$"])
        .output().expect("xdotool search");
    assert!(output.status.success());
    let ids = String::from_utf8(output.stdout).expect("window id");
    let mut ids = ids.lines();
    let id = ids.next().expect("nested window");
    assert!(ids.next().is_none());
    let xdo = |args: &[&str]| {
        assert!(Command::new("xdotool").args(args).status().expect("xdotool").success(), "xdotool failed: {args:?}");
    };
    xdo(&["windowfocus", "--sync", id]);
    // Stacking order initially newest first: [7,6,5,4,3,2,1,0].
    // Click the second page segment; a click on this area used to dismiss.
    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "eight-window overview", |c| c.keyboard_focus.is_none());
    client.keyboard_enters.clear();
    xdo(&["key", "alt+shift+3", "ctrl+shift+3", "ctrl+Return"]);
    queue.roundtrip(&mut client).expect("ignored modified gallery chords");
    assert!(client.keyboard_focus.is_none());
    assert!(client.membership_rows.values().all(|&workspace| workspace == 1));
    xdo(&["mousemove", "--window", id, "1000", "726"]);
    xdo(&["click", "1"]);
    thread::sleep(Duration::from_millis(100));
    queue.roundtrip(&mut client).expect("direct second page");
    assert!(client.keyboard_focus.is_none());
    assert_eq!(client.workspace_committed, ["marshmallow:1"]);
    xdo(&["key", "Return"]);
    wait_until(&mut queue, &mut client, "page two first window", |c| c.keyboard_focus.as_ref() == Some(&windows[1].surface));
    assert_eq!(client.keyboard_enters.as_slice(), std::slice::from_ref(&windows[1].surface));
    // Activation raises window 1: [1,7,6,5,4,3,2,0]. Wheel down moves
    // to page two, and an extra wheel step at the edge must not wrap.
    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "wheel paging overview", |c| c.keyboard_focus.is_none());
    client.keyboard_enters.clear();
    xdo(&["mousemove", "--window", id, "340", "450"]);
    xdo(&["click", "--repeat", "2", "--delay", "100", "5"]);
    thread::sleep(Duration::from_millis(100));
    queue.roundtrip(&mut client).expect("wheel page boundary");
    assert!(client.keyboard_focus.is_none());
    xdo(&["key", "Return"]);
    wait_until(&mut queue, &mut client, "wheel page two focus", |c| c.keyboard_focus.as_ref() == Some(&windows[2].surface));
    assert_eq!(client.keyboard_enters.as_slice(), std::slice::from_ref(&windows[2].surface));
    // New order: [2,1,7,6,5,4,3,0]. Right from the outer edge
    // crosses to the first card on the next page.
    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "direction paging overview", |c| c.keyboard_focus.is_none());
    client.keyboard_enters.clear();
    xdo(&["key", "Right", "Right", "Right", "Return"]);
    wait_until(&mut queue, &mut client, "direction across page", |c| c.keyboard_focus.as_ref() == Some(&windows[3].surface));
    assert_eq!(client.keyboard_enters.as_slice(), std::slice::from_ref(&windows[3].surface));
    assert_eq!(client.workspace_committed, ["marshmallow:1"]);
    assert!(client.membership_rows.values().all(|&workspace| workspace == 1));
    assert!(client.close_requests.is_empty());
}

/// Lifecycle changes must update the active gallery without activating a
/// new app or reinterpreting a held button on an old card index.
#[test]
#[ignore = "requires private Xvfb, Mesa software GLES and xdotool"]
fn nested_overview_window_lifecycle() {
    assert_eq!(std::env::var("MM_NESTED_TEST").as_deref(), Ok("1"));
    assert!(std::env::var("DISPLAY").expect("private Xvfb display").starts_with(':'));
    assert!(std::env::var_os("WAYLAND_DISPLAY").is_none());
    assert!(std::env::var_os("WAYLAND_SOCKET").is_none());
    let compositor = Compositor::start(&["--backend", "winit"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let fallback = create_toplevel(&client, &qh, "Fallback");
    map_toplevel(&mut queue, &mut client, &fallback, (320, 240), 0xff_20_40_80);
    wait_until(&mut queue, &mut client, "fallback focus", |c| c.keyboard_focus.as_ref() == Some(&fallback.surface));
    let first = create_toplevel(&client, &qh, "Target original");
    map_toplevel(&mut queue, &mut client, &first, (320, 240), 0xff_80_40_20);
    wait_until(&mut queue, &mut client, "target focus", |c| c.keyboard_focus.as_ref() == Some(&first.surface));
    let output = Command::new("xdotool").args(["search", "--onlyvisible", "--name", r"^Marshmallow compositor \(nested\)$"])
        .output().expect("xdotool search");
    assert!(output.status.success());
    let ids = String::from_utf8(output.stdout).expect("window id");
    let mut ids = ids.lines();
    let id = ids.next().expect("nested window");
    assert!(ids.next().is_none());
    let xdo = |args: &[&str]| {
        assert!(Command::new("xdotool").args(args).status().expect("xdotool").success(), "xdotool failed: {args:?}");
    };
    xdo(&["windowfocus", "--sync", id]);
    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "lifecycle overview", |c| c.keyboard_focus.is_none());
    client.keyboard_enters.clear();
    xdo(&["key", "ctrl+f"]);
    xdo(&["type", "--delay", "25", "target"]);
    // New matching result is inserted above the original. The original
    // must remain selected by identity, and no real enter may be sent.
    let second = create_toplevel(&client, &qh, "Target new");
    map_toplevel(&mut queue, &mut client, &second, (320, 240), 0xff_30_90_50);
    wait_until(&mut queue, &mut client, "new gallery membership", |c| c.membership_rows.len() == 3);
    assert!(client.keyboard_focus.is_none());
    assert!(client.keyboard_enters.is_empty());
    xdo(&["key", "Return"]);
    wait_until(&mut queue, &mut client, "surviving selection", |c| c.keyboard_focus.as_ref() == Some(&first.surface));
    assert_eq!(client.keyboard_enters.as_slice(), std::slice::from_ref(&first.surface));

    // Reenter and filter to the two target cards. Hold a press on the
    // first card while its client is destroyed. The release must not
    // activate the new card that occupies that index.
    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "removal overview", |c| c.keyboard_focus.is_none());
    client.keyboard_enters.clear();
    xdo(&["key", "ctrl+f"]);
    xdo(&["type", "--delay", "25", "target"]);
    xdo(&["mousemove", "--window", id, "340", "450"]);
    xdo(&["mousedown", "1"]);
    // XTEST and Wayland requests arrive on different sockets. Give the
    // nested event loop an opportunity to consume the press before destroy.
    // This is an integration-test scheduling aid, not a protocol barrier.
    thread::sleep(Duration::from_millis(100));
    first.toplevel.destroy();
    first.xdg_surface.destroy();
    first.surface.destroy();
    wait_until(&mut queue, &mut client, "removed gallery membership", |c| c.membership_rows.len() == 2);
    xdo(&["mouseup", "1"]);
    thread::sleep(Duration::from_millis(100));
    queue.roundtrip(&mut client).expect("stale card release");
    assert!(client.keyboard_focus.is_none());
    assert!(client.keyboard_enters.is_empty());
    xdo(&["key", "Return"]);
    wait_until(&mut queue, &mut client, "remaining matching result", |c| c.keyboard_focus.as_ref() == Some(&second.surface));
    assert_eq!(client.keyboard_enters.as_slice(), std::slice::from_ref(&second.surface));
    assert_eq!(client.workspace_committed, ["marshmallow:1"]);
    assert!(client.close_requests.is_empty());

    // A title update can remove a selected result without destroying
    // its surface. Enter on an empty result set must remain inert.
    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "metadata overview", |c| c.keyboard_focus.is_none());
    client.keyboard_enters.clear();
    xdo(&["key", "ctrl+f"]);
    xdo(&["type", "--delay", "25", "target"]);
    second.toplevel.set_title("Renamed document".into());
    queue.roundtrip(&mut client).expect("title no longer matches search");
    xdo(&["key", "Return"]);
    queue.roundtrip(&mut client).expect("empty search confirmation");
    assert!(client.keyboard_focus.is_none());
    assert!(client.keyboard_enters.is_empty());

    // A different app becomes a match through its app ID (not title).
    fallback.toplevel.set_app_id("org.marshmallow.target".into());
    queue.roundtrip(&mut client).expect("new app id matches search");
    xdo(&["key", "Return"]);
    wait_until(&mut queue, &mut client, "new metadata match", |c| c.keyboard_focus.as_ref() == Some(&fallback.surface));
    assert_eq!(client.keyboard_enters.as_slice(), std::slice::from_ref(&fallback.surface));
    assert_eq!(client.workspace_committed, ["marshmallow:1"]);

    // Last mapped window disappearing must close the modal rather than
    // trap the user in a permanently empty snapshot.
    xdo(&["key", "Super_L+Tab"]);
    wait_until(&mut queue, &mut client, "last windows overview", |c| c.keyboard_focus.is_none());
    for window in [&second, &fallback] {
        window.toplevel.destroy();
        window.xdg_surface.destroy();
        window.surface.destroy();
    }
    wait_until(&mut queue, &mut client, "all gallery windows removed", |c| c.membership_rows.is_empty());
    let fresh = create_toplevel(&client, &qh, "Fresh after empty");
    map_toplevel(&mut queue, &mut client, &fresh, (320, 240), 0xff_40_60_a0);
    wait_until(&mut queue, &mut client, "ordinary focus after empty", |c| c.keyboard_focus.as_ref() == Some(&fresh.surface));
}

#[test]
fn screenshot_shows_window_contents() {
    let dir = std::env::temp_dir().join(format!("mm-compositor-shot-{}", std::process::id()));
    fs::create_dir_all(&dir).expect("screenshot dir");
    let path = dir.join("shot.png");
    let _ = fs::remove_file(&path);
    let path_arg = path.to_string_lossy().into_owned();
    let compositor = Compositor::start(&[
        "--screenshot", &path_arg, "--screenshot-after", "1.5", "--exit-after", "1.6",
    ]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();

    let _bar = create_bar(&mut queue, &mut client, BAR_HEIGHT, 0xff_00_00_ff);
    let window = create_toplevel(&client, &qh, "red");
    map_toplevel(&mut queue, &mut client, &window, (400, 300), 0xff_ff_00_00);
    queue.roundtrip(&mut client).expect("roundtrip");

    // The encoder writes directly to the final path in the event loop.
    // A clean exit after the capture timer also waits for encoding to finish.
    compositor.wait();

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
fn headless_output_advertises_requested_refresh() {
    let compositor = Compositor::start(&["--refresh-mhz", "59940"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    wait_until(&mut queue, &mut client, "output mode", |c| c.output_refresh == Some(59_940));
}

#[test]
fn disconnected_lock_client_keeps_session_black_and_unfocused() {
    let dir = std::env::temp_dir().join(format!("mm-compositor-lock-crash-{}", std::process::id()));
    fs::create_dir_all(&dir).expect("screenshot dir");
    let path = dir.join("shot.png");
    let _ = fs::remove_file(&path);
    let path_arg = path.to_string_lossy().into_owned();
    let compositor = Compositor::start(&["--screenshot", &path_arg, "--screenshot-after", "4"]);
    let (_app_connection, mut app_queue, mut app) = compositor.connect();
    let app_qh = app_queue.handle();
    let window = create_toplevel(&app, &app_qh, "private app");
    map_toplevel(&mut app_queue, &mut app, &window, (400, 300), 0xff_00_ff_00);
    wait_until(&mut app_queue, &mut app, "initial focus", |c| c.keyboard_focus.as_ref() == Some(&window.surface));

    {
        let (_connection, mut queue, mut client) = compositor.connect();
        let qh = queue.handle();
        let lock = Client::global(&client.lock_manager, "ext_session_lock_manager_v1").lock(&qh, ());
        wait_until(&mut queue, &mut client, "locked", |c| c.locked);
        let surface = Client::global(&client.compositor, "wl_compositor").create_surface(&qh, ());
        let role = lock.get_lock_surface(&surface, &Client::global(&client.output, "wl_output"), &qh, ());
        wait_until(&mut queue, &mut client, "lock configure", |c| c.lock_configure.is_some());
        let (serial, width, height) = client.lock_configure.take().expect("configure");
        role.ack_configure(serial);
        let buffer = client.buffer(&qh, width as i32, height as i32, 0xff_ff_00_00);
        surface.attach(Some(&buffer), 0, 0);
        surface.damage_buffer(0, 0, width as i32, height as i32);
        surface.commit();
        wait_until(&mut queue, &mut client, "lock focus", |c| c.keyboard_focus.as_ref() == Some(&surface));
        // Drop the entire connection without unlock_and_destroy.
    }
    wait_until(&mut app_queue, &mut app, "private app loses focus", |c| c.keyboard_focus.is_none());
    assert!(!path.exists(), "capture must occur after locker disconnect");
    let deadline = Instant::now() + TIMEOUT;
    while !path.exists() {
        assert!(Instant::now() < deadline, "screenshot was not written");
        app_queue.roundtrip(&mut app).expect("compositor remains responsive");
        assert!(app.keyboard_focus.is_none());
        thread::sleep(Duration::from_millis(50));
    }
    thread::sleep(Duration::from_millis(200));
    drop(compositor);
    let image = read_png(&path);
    assert_eq!(image.pixel(image.width / 2, image.height / 2), [0, 0, 0, 255]);
    assert_eq!(image.pixel(10, 10), [0, 0, 0, 255]);
    let _ = fs::remove_dir_all(&dir);
}

#[test]
fn idle_inhibition_tracks_visible_surface_and_multiple_requests() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let notifier = Client::global(&client.idle_notifier, "ext_idle_notifier_v1");
    let manager = Client::global(&client.idle_inhibit, "zwp_idle_inhibit_manager_v1");
    let seat = Client::global(&client.seat, "wl_seat");
    let _notification = notifier.get_idle_notification(200, &seat, &qh, ());
    wait_until(&mut queue, &mut client, "initial idle", |c| c.idle_events == 1);

    let window = create_toplevel(&client, &qh, "idle inhibitor");
    map_toplevel(&mut queue, &mut client, &window, (300, 200), 0xff_00_ff_00);
    let first = manager.create_inhibitor(&window.surface, &qh, ());
    let second = manager.create_inhibitor(&window.surface, &qh, ());
    wait_until(&mut queue, &mut client, "visible inhibitor resumes", |c| c.resume_events == 1);
    first.destroy();
    queue.roundtrip(&mut client).expect("destroy first inhibitor");
    thread::sleep(Duration::from_millis(350));
    queue.roundtrip(&mut client).expect("remaining inhibitor");
    assert_eq!(client.idle_events, 1, "second inhibitor must remain active");

    window.toplevel.set_minimized();
    wait_until(&mut queue, &mut client, "minimized window no longer inhibits", |c| c.idle_events == 2);
    second.destroy();
}

#[test]
fn lock_surface_receives_presentation_feedback() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let lock = Client::global(&client.lock_manager, "ext_session_lock_manager_v1").lock(&qh, ());
    let lock_surface = Client::global(&client.compositor, "wl_compositor").create_surface(&qh, ());
    wait_until(&mut queue, &mut client, "locked event", |c| c.locked);
    let output = Client::global(&client.output, "wl_output");
    let role = lock.get_lock_surface(&lock_surface, &output, &qh, ());
    wait_until(&mut queue, &mut client, "lock configure", |c| c.lock_configure.is_some());
    let (serial, width, height) = client.lock_configure.take().expect("configure");
    role.ack_configure(serial);
    let buffer = client.buffer(&qh, width as i32, height as i32, 0xff_00_00_00);
    let presentation = Client::global(&client.presentation, "wp_presentation");
    let _feedback = presentation.feedback(&lock_surface, &qh, ());
    lock_surface.attach(Some(&buffer), 0, 0);
    lock_surface.damage_buffer(0, 0, width as i32, height as i32);
    lock_surface.commit();
    wait_until(&mut queue, &mut client, "lock presentation feedback", |c| c.presented_frames == 1);
    lock.unlock_and_destroy();
}
