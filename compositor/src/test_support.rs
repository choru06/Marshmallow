// SPDX-License-Identifier: GPL-3.0-or-later
//! In-process protocol fixture. Real clients use private Unix socket pairs;
//! tests can drive the compositor's input without adding a production test API.

#![allow(clippy::expect_used, clippy::unwrap_used)]

use std::{
    ffi::OsString,
    fs::{self, File},
    io::{self, Write},
    os::{fd::AsFd, unix::{fs::PermissionsExt, net::UnixStream}},
    path::{Path, PathBuf},
    sync::{atomic::{AtomicU32, Ordering}, Arc},
    time::{Duration, Instant},
};

use smithay::{
    backend::input::ButtonState,
    desktop::Window,
    input::pointer::{ButtonEvent, MotionEvent},
    reexports::{
        calloop::EventLoop,
        wayland_server::{Client as ServerClient, Display, protocol::wl_surface::WlSurface as ServerSurface},
    },
    utils::{Point, Logical, Serial, SERIAL_COUNTER},
};
use wayland_client::{
    backend::WaylandError,
    delegate_noop,
    protocol::{
        wl_buffer::WlBuffer,
        wl_callback::{self, WlCallback},
        wl_compositor::WlCompositor,
        wl_keyboard::{self, WlKeyboard},
        wl_output::WlOutput,
        wl_pointer::{self, WlPointer},
        wl_registry::{self, WlRegistry},
        wl_region::WlRegion,
        wl_seat::{self, WlSeat},
        wl_shm::{self, WlShm},
        wl_shm_pool::WlShmPool,
        wl_subcompositor::WlSubcompositor,
        wl_subsurface::WlSubsurface,
        wl_surface::WlSurface,
        wl_touch::{self, WlTouch},
    },
    Connection, Dispatch, EventQueue, Proxy, QueueHandle, WEnum,
};
use wayland_protocols::wp::tablet::zv2::client::{
    zwp_tablet_manager_v2::ZwpTabletManagerV2,
    zwp_tablet_seat_v2::{self, ZwpTabletSeatV2},
    zwp_tablet_v2::ZwpTabletV2,
    zwp_tablet_tool_v2::{self, ZwpTabletToolV2},
    zwp_tablet_pad_v2::ZwpTabletPadV2,
};
use wayland_protocols::wp::pointer_gestures::zv1::client::{
    zwp_pointer_gestures_v1::ZwpPointerGesturesV1,
    zwp_pointer_gesture_pinch_v1::{self, ZwpPointerGesturePinchV1},
    zwp_pointer_gesture_swipe_v1::{self, ZwpPointerGestureSwipeV1},
    zwp_pointer_gesture_hold_v1::{self, ZwpPointerGestureHoldV1},
};
use wayland_protocols::wp::relative_pointer::zv1::client::{
    zwp_relative_pointer_manager_v1::ZwpRelativePointerManagerV1,
    zwp_relative_pointer_v1::{self, ZwpRelativePointerV1},
};
use wayland_protocols::wp::pointer_warp::v1::client::wp_pointer_warp_v1::WpPointerWarpV1;
use wayland_protocols::wp::pointer_constraints::zv1::client::{
    zwp_confined_pointer_v1::{self, ZwpConfinedPointerV1},
    zwp_locked_pointer_v1::{self, ZwpLockedPointerV1},
    zwp_pointer_constraints_v1::ZwpPointerConstraintsV1,
};
use wayland_protocols::xdg::shell::client::{
    xdg_popup::{self, XdgPopup},
    xdg_positioner::XdgPositioner,
    xdg_surface::{self, XdgSurface},
    xdg_toplevel::{self, XdgToplevel},
    xdg_wm_base::{self, XdgWmBase},
};
use wayland_protocols::xdg::activation::v1::client::{
    xdg_activation_token_v1::{self, XdgActivationTokenV1},
    xdg_activation_v1::XdgActivationV1,
};
use wayland_protocols::xdg::dialog::v1::client::{
    xdg_dialog_v1::XdgDialogV1,
    xdg_wm_dialog_v1::XdgWmDialogV1,
};
use wayland_protocols::xdg::decoration::zv1::client::{
    zxdg_decoration_manager_v1::ZxdgDecorationManagerV1,
    zxdg_toplevel_decoration_v1::{self, ZxdgToplevelDecorationV1},
};
use wayland_protocols::wp::fifo::v1::client::{wp_fifo_manager_v1::WpFifoManagerV1, wp_fifo_v1::WpFifoV1};
use wayland_protocols::wp::presentation_time::client::{
    wp_presentation::WpPresentation,
    wp_presentation_feedback::{self, WpPresentationFeedback},
};
use wayland_protocols::wp::commit_timing::v1::client::{
    wp_commit_timer_v1::WpCommitTimerV1, wp_commit_timing_manager_v1::WpCommitTimingManagerV1,
};
use wayland_protocols::wp::fractional_scale::v1::client::{
    wp_fractional_scale_manager_v1::WpFractionalScaleManagerV1,
    wp_fractional_scale_v1::{self, WpFractionalScaleV1},
};
use wayland_protocols_wlr::layer_shell::v1::client::{
    zwlr_layer_shell_v1::ZwlrLayerShellV1,
    zwlr_layer_surface_v1::{self, ZwlrLayerSurfaceV1},
};
use wayland_protocols::ext::session_lock::v1::client::{
    ext_session_lock_manager_v1::ExtSessionLockManagerV1,
    ext_session_lock_surface_v1::{self, ExtSessionLockSurfaceV1},
    ext_session_lock_v1::{self, ExtSessionLockV1},
};

use crate::{backend::{self, Backend}, config::Config, state::{ClientState, InitParams, State}};

mod membership_protocol {
    use wayland_client;
    pub mod __interfaces {
        wayland_scanner::generate_interfaces!("../protocols/marshmallow-window-workspace-v1.xml");
    }
    use self::__interfaces::*;
    wayland_scanner::generate_client_code!("../protocols/marshmallow-window-workspace-v1.xml");
}
use membership_protocol::marshmallow_window_workspace_manager_v1 as membership;

static NEXT_ID: AtomicU32 = AtomicU32::new(1);

pub(crate) struct TestServer {
    pub state: State,
    pub event_loop: EventLoop<'static, State>,
    directory: PathBuf,
}

impl TestServer {
    pub fn new() -> Self {
        // A killed test can leave a directory behind, and later runs can reuse
        // its process ID. Allocate a fresh path without touching stale fixtures.
        let directory = loop {
            let id = NEXT_ID.fetch_add(1, Ordering::Relaxed);
            let directory = std::env::temp_dir().join(format!("mm-unit-{}-{id}", std::process::id()));
            match fs::create_dir(&directory) {
                Ok(()) => break directory,
                // An aborted fixture can outlive its process; PID namespaces
                // may reuse that PID on the next run. Never remove its files.
                Err(err) if err.kind() == io::ErrorKind::AlreadyExists => continue,
                Err(err) => panic!("private test directory: {err}"),
            }
        };
        fs::set_permissions(&directory, fs::Permissions::from_mode(0o700)).expect("private permissions");
        let event_loop = EventLoop::try_new().expect("event loop");
        let (backend, output) = backend::headless::init((800, 600), 60_000).expect("pixman backend");
        // Clients connect through private socket pairs below, so this fixture
        // does not need a filesystem listener or process-global runtime path.
        let mut state = State::initialize(InitParams {
            display: Display::new().expect("Wayland display"),
            loop_handle: event_loop.handle(),
            loop_signal: event_loop.get_signal(),
            backend: Backend::Headless(backend),
            output,
            config: Config::default(),
            socket: None,
        }, OsString::from("private-socketpair")).expect("compositor state");
        // Pixel tests opt into real themes explicitly, independent of the host.
        state.inherited_cursor_theme = None;
        Self { state, event_loop, directory }
    }

    pub fn connect(&mut self) -> TestClient {
        let (server_socket, client_socket) = UnixStream::pair().expect("socket pair");
        client_socket.set_nonblocking(true).expect("nonblocking client socket");
        let server_client = self.state.display_handle
            .insert_client(server_socket, Arc::new(ClientState::default())).expect("server client");
        let connection = Connection::from_socket(client_socket).expect("client connection");
        let queue = connection.new_event_queue();
        connection.display().get_registry(&queue.handle(), ());
        let mut client = TestClient { connection, queue, data: TestClientState::default(), server_client };
        self.roundtrip(&mut client);
        self.roundtrip(&mut client);
        // Seat capabilities arrive after the registry binds. Process the
        // resulting get_keyboard/get_pointer requests before tests snapshot
        // the initial keymap, repeat information, or deliver input.
        self.roundtrip(&mut client);
        client
    }

    pub fn pump(&mut self) {
        self.event_loop.dispatch(Duration::from_millis(1), &mut self.state).expect("server dispatch");
        self.state.refresh();
    }

    /// A bounded roundtrip that pumps both endpoints on the same thread.
    pub fn roundtrip(&mut self, client: &mut TestClient) {
        let target = client.data.syncs + 1;
        client.connection.display().sync(&client.queue.handle(), ());
        let deadline = Instant::now() + Duration::from_secs(5);
        while client.data.syncs < target {
            client.connection.flush().expect("client flush");
            self.pump();
            if let Some(read) = client.connection.prepare_read() {
                match read.read() {
                    Ok(_) => {}
                    Err(WaylandError::Io(err)) if err.kind() == io::ErrorKind::WouldBlock => {}
                    Err(err) => panic!("client read: {err}"),
                }
            }
            client.queue.dispatch_pending(&mut client.data).expect("client dispatch");
            assert!(Instant::now() < deadline, "protocol fixture roundtrip timed out");
        }
    }

    pub fn surface(&self, client: &TestClient, surface: &WlSurface) -> ServerSurface {
        client.server_client.object_from_protocol_id(&self.state.display_handle, surface.id().protocol_id())
            .expect("server surface")
    }

    pub fn buffer(&self, client: &TestClient, width: i32, height: i32) -> WlBuffer {
        self.buffer_color(client, width, height, 0xffff_ffff)
    }

    /// A native-endian ARGB8888 solid buffer for pixel-order regressions.
    pub fn buffer_color(&self, client: &TestClient, width: i32, height: i32, argb: u32) -> WlBuffer {
        let path = self.directory.join(format!("buffer-{}", NEXT_ID.fetch_add(1, Ordering::Relaxed)));
        let mut file = File::options().create_new(true).read(true).write(true).open(&path).expect("shm file");
        fs::remove_file(path).expect("unlink shm backing");
        let size = width * height * 4;
        file.write_all(&argb.to_ne_bytes().repeat(size as usize / 4)).expect("shm contents");
        let qh = client.queue.handle();
        let pool = client.data.shm.as_ref().expect("wl_shm").create_pool(file.as_fd(), size, &qh, ());
        let buffer = pool.create_buffer(0, width, height, width * 4, wl_shm::Format::Argb8888, &qh, ());
        pool.destroy();
        buffer
    }

    pub fn window(&mut self, client: &mut TestClient, width: i32, height: i32) -> TestWindow {
        self.window_with_parent(client, width, height, None)
    }

    /// Map a real server-decorated toplevel with its decoration mode committed.
    pub fn ssd_window(&mut self, client: &mut TestClient, width: i32, height: i32) -> TestWindow {
        self.decorated_window(client, width, height, zxdg_toplevel_decoration_v1::Mode::ServerSide)
    }

    /// Negotiate decorations before the initial commit, then acknowledge and map.
    /// The compositor's decoration preference is restored after creating this window.
    pub fn decorated_window(
        &mut self, client: &mut TestClient, width: i32, height: i32,
        mode: zxdg_toplevel_decoration_v1::Mode,
    ) -> TestWindow {
        use crate::focus_ring::DecorationPreference;
        use smithay::reexports::wayland_protocols::xdg::decoration::zv1::server::
            zxdg_toplevel_decoration_v1::Mode as ServerMode;

        let (preference, expected_mode) = match mode {
            zxdg_toplevel_decoration_v1::Mode::ServerSide => (DecorationPreference::Server, ServerMode::ServerSide),
            zxdg_toplevel_decoration_v1::Mode::ClientSide => (DecorationPreference::Client, ServerMode::ClientSide),
            _ => panic!("unsupported test decoration mode"),
        };
        // The request alone decides under a plain preference; matching the
        // preference keeps this helper valid when a test forced the other mode.
        let previous_preference = self.state.config.appearance.decoration_mode;
        self.state.config.appearance.decoration_mode = preference;
        let qh = client.queue.handle();
        let surface = client.data.compositor.as_ref().expect("wl_compositor").create_surface(&qh, ());
        let xdg = client.data.wm_base.as_ref().expect("xdg_wm_base").get_xdg_surface(&surface, &qh, ());
        let toplevel = xdg.get_toplevel(&qh, ());
        let decoration = client.data.decoration_manager.as_ref().expect("xdg decoration manager")
            .get_toplevel_decoration(&toplevel, &qh, ());
        decoration.set_mode(mode);
        surface.commit();
        self.roundtrip(client);
        assert_eq!(client.data.decoration_configures.iter().rev()
            .find(|(object, _)| object == &decoration).map(|(_, mode)| *mode), Some(WEnum::Value(mode)));
        xdg.ack_configure(client.latest_configure(&xdg));
        let buffer = self.buffer(client, width, height);
        xdg.set_window_geometry(0, 0, width, height);
        surface.attach(Some(&buffer), 0, 0);
        surface.damage_buffer(0, 0, width, height);
        surface.commit();
        self.roundtrip(client);
        self.state.config.appearance.decoration_mode = previous_preference;
        let server_surface = self.surface(client, &surface);
        let window = self.state.window_for_surface(&server_surface).expect("mapped decorated window");
        assert_eq!(window.toplevel().expect("xdg toplevel").current_state().decoration_mode, Some(expected_mode));
        TestWindow { surface, xdg, toplevel, server_surface, window, buffer }
    }

    pub fn window_with_parent(
        &mut self, client: &mut TestClient, width: i32, height: i32, parent: Option<&XdgToplevel>,
    ) -> TestWindow {
        let qh = client.queue.handle();
        let surface = client.data.compositor.as_ref().expect("wl_compositor").create_surface(&qh, ());
        let xdg = client.data.wm_base.as_ref().expect("xdg_wm_base").get_xdg_surface(&surface, &qh, ());
        let toplevel = xdg.get_toplevel(&qh, ());
        if let Some(parent) = parent {
            toplevel.set_parent(Some(parent));
        }
        surface.commit();
        self.roundtrip(client);
        xdg.ack_configure(client.latest_configure(&xdg));
        let buffer = self.buffer(client, width, height);
        xdg.set_window_geometry(0, 0, width, height);
        surface.attach(Some(&buffer), 0, 0);
        surface.damage_buffer(0, 0, width, height);
        surface.commit();
        self.roundtrip(client);
        let server_surface = self.surface(client, &surface);
        let window = self.state.window_for_surface(&server_surface).expect("mapped window");
        TestWindow { surface, xdg, toplevel, server_surface, window, buffer }
    }

    pub fn pointer_motion(&mut self, location: Point<f64, Logical>) {
        let pointer = self.state.seat.get_pointer().expect("pointer");
        pointer.motion(&mut self.state, None, &MotionEvent {
            location, serial: SERIAL_COUNTER.next_serial(), time: 1,
        });
        pointer.frame(&mut self.state);
    }

    pub fn screenshot_pixels(&mut self) -> Vec<u8> {
        let path = self.directory.join("capture.png");
        if path.exists() {
            fs::remove_file(&path).expect("discard previous capture");
        }
        self.state.take_screenshot(&path);
        decode_capture(&path)
    }

    /// RGBA pixels of a screenshot of secondary output `index`
    /// (`extra_outputs` order), taken the way the screenshot command does.
    pub fn virtual_screenshot_pixels(&mut self, index: usize) -> Vec<u8> {
        let path = self.directory.join(format!("capture-{index}.png"));
        if path.exists() {
            fs::remove_file(&path).expect("discard previous capture");
        }
        self.state.capture_virtual(index, &path);
        decode_capture(&path)
    }

    pub fn pointer_press(&mut self, surface: &ServerSurface, button: u32) -> Serial {
        let pointer = self.state.seat.get_pointer().expect("pointer");
        pointer.motion(&mut self.state, Some((surface.clone(), (0.0, 0.0).into())), &MotionEvent {
            location: (100.0, 100.0).into(), serial: SERIAL_COUNTER.next_serial(), time: 1,
        });
        let serial = SERIAL_COUNTER.next_serial();
        pointer.button(&mut self.state, &ButtonEvent { button, state: ButtonState::Pressed, serial, time: 1 });
        pointer.frame(&mut self.state);
        serial
    }

    pub fn pointer_release(&mut self, button: u32) {
        let pointer = self.state.seat.get_pointer().expect("pointer");
        pointer.button(&mut self.state, &ButtonEvent {
            button, state: ButtonState::Released, serial: SERIAL_COUNTER.next_serial(), time: 2,
        });
        pointer.frame(&mut self.state);
    }
}

fn decode_capture(path: &Path) -> Vec<u8> {
    let mut reader = png::Decoder::new(File::open(path).expect("capture PNG"))
        .read_info().expect("capture header");
    let mut pixels = vec![0; reader.output_buffer_size()];
    let frame = reader.next_frame(&mut pixels).expect("capture pixels");
    assert_eq!(frame.color_type, png::ColorType::Rgba);
    pixels.truncate(frame.buffer_size());
    pixels
}

impl Drop for TestServer {
    fn drop(&mut self) {
        // All paths belong to this fixture; clients use unnamed socket pairs.
        let _ = fs::remove_dir_all(&self.directory);
    }
}

pub(crate) struct TestWindow {
    pub surface: WlSurface,
    pub xdg: XdgSurface,
    pub toplevel: XdgToplevel,
    pub server_surface: ServerSurface,
    pub window: Window,
    pub buffer: WlBuffer,
}

pub(crate) struct TestClient {
    pub connection: Connection,
    pub queue: EventQueue<TestClientState>,
    pub data: TestClientState,
    pub server_client: ServerClient,
}

impl TestClient {
    pub fn watch_workspace_membership(&self) -> membership::MarshmallowWindowWorkspaceManagerV1 {
        let (registry, name) = self.data.membership_global.as_ref().expect("membership global");
        registry.bind(*name, 1, &self.queue.handle(), ())
    }

    pub fn latest_configure(&self, surface: &XdgSurface) -> u32 {
        self.data.configures.iter().rev().find(|(candidate, _)| candidate == surface)
            .map(|(_, serial)| *serial).expect("xdg configure")
    }

    pub fn latest_toplevel_size(&self, toplevel: &XdgToplevel) -> Option<(i32, i32)> {
        self.data.toplevel_sizes.iter().rev().find(|(window, _)| window == toplevel)
            .map(|(_, size)| *size)
    }

    pub(crate) fn watch_scale(&self, surface: &WlSurface) -> WpFractionalScaleV1 {
        self.data.scale_manager.as_ref().unwrap()
            .get_fractional_scale(surface, &self.queue.handle(), surface.clone())
    }

    pub(crate) fn last_scale(&self, surface: &WlSurface) -> Option<u32> {
        self.data.scale_events.iter().rev().find(|(root, _)| root == surface).map(|(_, value)| *value)
    }
}

#[derive(Default)]
pub(crate) struct TestClientState {
    pub compositor: Option<WlCompositor>,
    pub subcompositor: Option<WlSubcompositor>,
    pub shm: Option<WlShm>,
    pub wm_base: Option<XdgWmBase>,
    pub decoration_manager: Option<ZxdgDecorationManagerV1>,
    pub dialog_manager: Option<XdgWmDialogV1>,
    pub decoration_configures: Vec<(ZxdgToplevelDecorationV1, WEnum<zxdg_toplevel_decoration_v1::Mode>)>,
    pub seat: Option<WlSeat>,
    pub pointer: Option<WlPointer>,
    pub pointer_gestures: Option<ZwpPointerGesturesV1>,
    pub tablet_manager: Option<ZwpTabletManagerV2>,
    pub tablet_tools: Vec<ZwpTabletToolV2>,
    pub tablet_events: Vec<zwp_tablet_tool_v2::Event>,
    pub pinch_events: Vec<zwp_pointer_gesture_pinch_v1::Event>,
    pub swipe_events: Vec<zwp_pointer_gesture_swipe_v1::Event>,
    pub hold_events: Vec<zwp_pointer_gesture_hold_v1::Event>,
    pub relative_pointer: Option<ZwpRelativePointerManagerV1>,
    pub relative_motion: Vec<(f64, f64, f64, f64)>,
    pub pointer_constraints: Option<ZwpPointerConstraintsV1>,
    pub locked_events: Vec<(ZwpLockedPointerV1, bool)>,
    pub pointer_warp: Option<WpPointerWarpV1>,
    pub confined_events: Vec<(ZwpConfinedPointerV1, bool)>,
    pub keyboard: Option<WlKeyboard>,
    pub touch: Option<WlTouch>,
    pub touch_events: Vec<wl_touch::Event>,
    pub layer_shell: Option<ZwlrLayerShellV1>,
    pub fifo_manager: Option<WpFifoManagerV1>,
    pub presentation: Option<WpPresentation>,
    /// Client tag and terminal result: Some(sequence) for presented, None for discarded.
    pub presentation_events: Vec<(u32, Option<u64>)>,
    pub presentation_outputs: Vec<(u32, WlOutput)>,
    pub presentation_flags: Vec<(u32, WEnum<wp_presentation_feedback::Kind>)>,
    pub commit_timing: Option<WpCommitTimingManagerV1>,
    scale_manager: Option<WpFractionalScaleManagerV1>,
    scale_events: Vec<(WlSurface, u32)>,
    pub layer_configures: Vec<(ZwlrLayerSurfaceV1, u32, u32, u32)>,
    pub output: Option<WlOutput>,
    pub outputs: Vec<WlOutput>,
    pub registry_interfaces: Vec<String>,
    pub lock_manager: Option<ExtSessionLockManagerV1>,
    pub locked: bool,
    pub lock_finished: bool,
    pub lock_configures: Vec<(ExtSessionLockSurfaceV1, u32, u32, u32)>,
    pub keyboard_repeat: Option<(i32, i32)>,
    pub keymap_events: usize,
    pub activation: Option<XdgActivationV1>,
    pub activation_tokens: Vec<String>,
    pub keyboard_keys: Vec<(u32, u32, WEnum<wl_keyboard::KeyState>)>,
    pub pointer_buttons: Vec<(u32, u32, WEnum<wl_pointer::ButtonState>)>,
    pub pointer_events: Vec<wl_pointer::Event>,
    pub keyboard_focus: Option<WlSurface>,
    pub keyboard_enter_serial: Option<u32>,
    membership_global: Option<(WlRegistry, u32)>,
    membership_pending: Vec<(String, u32)>,
    pub membership_snapshots: Vec<Vec<(String, u32)>>,
    pub membership_flags: Vec<(u32, u32)>,
    pub configures: Vec<(XdgSurface, u32)>,
    pub close_requests: Vec<XdgToplevel>,
    pub toplevel_capabilities: Vec<(XdgToplevel, Vec<u32>)>,
    pub dismissed_popups: Vec<XdgPopup>,
    pub popup_configures: Vec<(XdgPopup, (i32, i32, i32, i32))>,
    pub popup_repositions: Vec<(XdgPopup, u32)>,
    toplevel_sizes: Vec<(XdgToplevel, (i32, i32))>,
    syncs: usize,
    pub overlay_frames: Vec<u32>,
}

impl Dispatch<WlRegistry, ()> for TestClientState {
    fn event(state: &mut Self, registry: &WlRegistry, event: wl_registry::Event, _: &(), _: &Connection, qh: &QueueHandle<Self>) {
        if let wl_registry::Event::Global { name, interface, version } = event {
            state.registry_interfaces.push(interface.clone());
            match interface.as_str() {
                "wl_compositor" => state.compositor = Some(registry.bind(name, version.min(6), qh, ())),
                "wl_subcompositor" => state.subcompositor = Some(registry.bind(name, 1, qh, ())),
                "wl_shm" => state.shm = Some(registry.bind(name, 1, qh, ())),
                "wl_seat" => state.seat = Some(registry.bind(name, version.min(7), qh, ())),
                "zwp_tablet_manager_v2" => state.tablet_manager = Some(registry.bind(name, version.min(1), qh, ())),
                "zwp_pointer_gestures_v1" => state.pointer_gestures = Some(registry.bind(name, version.min(3), qh, ())),
                "zwp_relative_pointer_manager_v1" => state.relative_pointer = Some(registry.bind(name, 1, qh, ())),
                "zwp_pointer_constraints_v1" => state.pointer_constraints = Some(registry.bind(name, 1, qh, ())),
                "wp_pointer_warp_v1" => state.pointer_warp = Some(registry.bind(name, 1, qh, ())),
                "xdg_wm_base" => state.wm_base = Some(registry.bind(name, version.min(5), qh, ())),
                "zxdg_decoration_manager_v1" => state.decoration_manager = Some(registry.bind(name, 1, qh, ())),
                "xdg_wm_dialog_v1" => state.dialog_manager = Some(registry.bind(name, 1, qh, ())),
                "xdg_activation_v1" => state.activation = Some(registry.bind(name, 1, qh, ())),
                "zwlr_layer_shell_v1" => state.layer_shell = Some(registry.bind(name, version.min(4), qh, ())),
                "wp_fractional_scale_manager_v1" => state.scale_manager = Some(registry.bind(name, 1, qh, ())),
                "wp_fifo_manager_v1" => state.fifo_manager = Some(registry.bind(name, 1, qh, ())),
                "wp_presentation" => state.presentation = Some(registry.bind(name, 1, qh, ())),
                "wp_commit_timing_manager_v1" => state.commit_timing = Some(registry.bind(name, 1, qh, ())),
                "wl_output" => {
                    let output: WlOutput = registry.bind(name, version.min(4), qh, ());
                    state.output = Some(output.clone());
                    state.outputs.push(output);
                }
                "ext_session_lock_manager_v1" => state.lock_manager = Some(registry.bind(name, 1, qh, ())),
                "marshmallow_window_workspace_manager_v1" => {
                    state.membership_global = Some((registry.clone(), name));
                }
                _ => {}
            }
        }
    }
}

impl Dispatch<membership::MarshmallowWindowWorkspaceManagerV1, ()> for TestClientState {
    fn event(
        state: &mut Self,
        _: &membership::MarshmallowWindowWorkspaceManagerV1,
        event: membership::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match event {
            membership::Event::Begin { available, can_move } => {
                state.membership_pending.clear();
                state.membership_flags.push((available, can_move));
            }
            membership::Event::Member { identifier, workspace } => {
                state.membership_pending.push((identifier, workspace));
            }
            membership::Event::Done => {
                state.membership_pending.sort_unstable();
                state.membership_snapshots.push(std::mem::take(&mut state.membership_pending));
            }
        }
    }
}

delegate_noop!(TestClientState: ignore WpPresentation);
delegate_noop!(TestClientState: ignore WpPointerWarpV1);

impl Dispatch<WpPresentationFeedback, u32> for TestClientState {
    fn event(
        state: &mut Self, _: &WpPresentationFeedback, event: wp_presentation_feedback::Event,
        tag: &u32, _: &Connection, _: &QueueHandle<Self>,
    ) {
        use wp_presentation_feedback::Event;
        match event {
            Event::SyncOutput { output } => state.presentation_outputs.push((*tag, output)),
            Event::Presented { seq_hi, seq_lo, flags, .. } => {
                let sequence = (u64::from(seq_hi) << 32) | u64::from(seq_lo);
                state.presentation_events.push((*tag, Some(sequence)));
                state.presentation_flags.push((*tag, flags));
            }
            Event::Discarded => state.presentation_events.push((*tag, None)),
            _ => {}
        }
    }
}

impl Dispatch<WlSeat, ()> for TestClientState {
    fn event(state: &mut Self, seat: &WlSeat, event: wl_seat::Event, _: &(), _: &Connection, qh: &QueueHandle<Self>) {
        if let wl_seat::Event::Capabilities { capabilities: WEnum::Value(caps) } = event {
            if caps.contains(wl_seat::Capability::Pointer) && state.pointer.is_none() {
                state.pointer = Some(seat.get_pointer(qh, ()));
            }
            if caps.contains(wl_seat::Capability::Keyboard) && state.keyboard.is_none() {
                state.keyboard = Some(seat.get_keyboard(qh, ()));
            }
            if caps.contains(wl_seat::Capability::Touch) && state.touch.is_none() {
                state.touch = Some(seat.get_touch(qh, ()));
            }
        }
    }
}

delegate_noop!(TestClientState: ignore ZwpTabletManagerV2);
delegate_noop!(TestClientState: ignore ZwpTabletV2);
delegate_noop!(TestClientState: ignore ZwpTabletPadV2);
impl Dispatch<ZwpTabletSeatV2, ()> for TestClientState {
    fn event(state: &mut Self, _: &ZwpTabletSeatV2, event: zwp_tablet_seat_v2::Event,
        _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let zwp_tablet_seat_v2::Event::ToolAdded { id } = event { state.tablet_tools.push(id); }
    }
    wayland_client::event_created_child!(TestClientState, ZwpTabletSeatV2, [
        zwp_tablet_seat_v2::EVT_TABLET_ADDED_OPCODE => (ZwpTabletV2, ()),
        zwp_tablet_seat_v2::EVT_TOOL_ADDED_OPCODE => (ZwpTabletToolV2, ()),
        zwp_tablet_seat_v2::EVT_PAD_ADDED_OPCODE => (ZwpTabletPadV2, ())
    ]);
}
impl Dispatch<ZwpTabletToolV2, ()> for TestClientState {
    fn event(state: &mut Self, _: &ZwpTabletToolV2, event: zwp_tablet_tool_v2::Event,
        _: &(), _: &Connection, _: &QueueHandle<Self>) { state.tablet_events.push(event); }
}
delegate_noop!(TestClientState: ignore ZwpPointerGesturesV1);
impl Dispatch<ZwpPointerGesturePinchV1, ()> for TestClientState {
    fn event(state: &mut Self, _: &ZwpPointerGesturePinchV1, event: zwp_pointer_gesture_pinch_v1::Event,
        _: &(), _: &Connection, _: &QueueHandle<Self>) { state.pinch_events.push(event); }
}
impl Dispatch<ZwpPointerGestureSwipeV1, ()> for TestClientState {
    fn event(state: &mut Self, _: &ZwpPointerGestureSwipeV1, event: zwp_pointer_gesture_swipe_v1::Event,
        _: &(), _: &Connection, _: &QueueHandle<Self>) { state.swipe_events.push(event); }
}
impl Dispatch<ZwpPointerGestureHoldV1, ()> for TestClientState {
    fn event(state: &mut Self, _: &ZwpPointerGestureHoldV1, event: zwp_pointer_gesture_hold_v1::Event,
        _: &(), _: &Connection, _: &QueueHandle<Self>) { state.hold_events.push(event); }
}
delegate_noop!(TestClientState: ignore ZwpRelativePointerManagerV1);
delegate_noop!(TestClientState: ignore ZwpPointerConstraintsV1);
delegate_noop!(TestClientState: ignore WlRegion);

impl Dispatch<ZwpLockedPointerV1, ()> for TestClientState {
    fn event(state: &mut Self, object: &ZwpLockedPointerV1, event: zwp_locked_pointer_v1::Event,
             _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            zwp_locked_pointer_v1::Event::Locked => state.locked_events.push((object.clone(), true)),
            zwp_locked_pointer_v1::Event::Unlocked => state.locked_events.push((object.clone(), false)),
            _ => {}
        }
    }
}

impl Dispatch<ZwpConfinedPointerV1, ()> for TestClientState {
    fn event(state: &mut Self, object: &ZwpConfinedPointerV1, event: zwp_confined_pointer_v1::Event,
             _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            zwp_confined_pointer_v1::Event::Confined => state.confined_events.push((object.clone(), true)),
            zwp_confined_pointer_v1::Event::Unconfined => state.confined_events.push((object.clone(), false)),
            _ => {}
        }
    }
}

impl Dispatch<ZwpRelativePointerV1, ()> for TestClientState {
    fn event(state: &mut Self, _: &ZwpRelativePointerV1, event: zwp_relative_pointer_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let zwp_relative_pointer_v1::Event::RelativeMotion { dx, dy, dx_unaccel, dy_unaccel, .. } = event {
            state.relative_motion.push((dx, dy, dx_unaccel, dy_unaccel));
        }
    }
}

impl Dispatch<WlPointer, ()> for TestClientState {
    fn event(state: &mut Self, _: &WlPointer, event: wl_pointer::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let wl_pointer::Event::Button { serial, button, state: button_state, .. } = &event {
            state.pointer_buttons.push((*serial, *button, *button_state));
        }
        state.pointer_events.push(event);
    }
}

impl Dispatch<WlTouch, ()> for TestClientState {
    fn event(state: &mut Self, _: &WlTouch, event: wl_touch::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        state.touch_events.push(event);
    }
}

impl Dispatch<ZwlrLayerSurfaceV1, ()> for TestClientState {
    fn event(state: &mut Self, layer: &ZwlrLayerSurfaceV1, event: zwlr_layer_surface_v1::Event,
             _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let zwlr_layer_surface_v1::Event::Configure { serial, width, height } = event {
            state.layer_configures.push((layer.clone(), serial, width, height));
        }
    }
}

impl Dispatch<ExtSessionLockV1, ()> for TestClientState {
    fn event(state: &mut Self, _: &ExtSessionLockV1, event: ext_session_lock_v1::Event,
             _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            ext_session_lock_v1::Event::Locked => state.locked = true,
            ext_session_lock_v1::Event::Finished => state.lock_finished = true,
            _ => {}
        }
    }
}

impl Dispatch<ExtSessionLockSurfaceV1, ()> for TestClientState {
    fn event(state: &mut Self, surface: &ExtSessionLockSurfaceV1, event: ext_session_lock_surface_v1::Event,
             _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let ext_session_lock_surface_v1::Event::Configure { serial, width, height } = event {
            state.lock_configures.push((surface.clone(), serial, width, height));
        }
    }
}

impl Dispatch<WlKeyboard, ()> for TestClientState {
    fn event(state: &mut Self, _: &WlKeyboard, event: wl_keyboard::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            wl_keyboard::Event::RepeatInfo { rate, delay } => state.keyboard_repeat = Some((rate, delay)),
            wl_keyboard::Event::Keymap { .. } => state.keymap_events += 1,
            wl_keyboard::Event::Enter { serial, surface, .. } => {
                state.keyboard_focus = Some(surface);
                state.keyboard_enter_serial = Some(serial);
            }
            wl_keyboard::Event::Leave { .. } => state.keyboard_focus = None,
            wl_keyboard::Event::Key { serial, key, state: key_state, .. } => {
                state.keyboard_keys.push((serial, key, key_state));
            }
            _ => {}
        }
    }
}

impl Dispatch<WlCallback, u32> for TestClientState {
    fn event(state: &mut Self, _: &WlCallback, event: wl_callback::Event, tag: &u32, _: &Connection, _: &QueueHandle<Self>) {
        if let wl_callback::Event::Done { .. } = event {
            state.overlay_frames.push(*tag);
        }
    }
}

impl Dispatch<WlCallback, ()> for TestClientState {
    fn event(state: &mut Self, _: &WlCallback, _: wl_callback::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        state.syncs += 1;
    }
}

impl Dispatch<XdgWmBase, ()> for TestClientState {
    fn event(_: &mut Self, base: &XdgWmBase, event: xdg_wm_base::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_wm_base::Event::Ping { serial } = event { base.pong(serial); }
    }
}

impl Dispatch<XdgSurface, ()> for TestClientState {
    fn event(state: &mut Self, surface: &XdgSurface, event: xdg_surface::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_surface::Event::Configure { serial } = event { state.configures.push((surface.clone(), serial)); }
    }
}

delegate_noop!(TestClientState: ignore ZxdgDecorationManagerV1);

impl Dispatch<ZxdgToplevelDecorationV1, ()> for TestClientState {
    fn event(state: &mut Self, decoration: &ZxdgToplevelDecorationV1,
             event: zxdg_toplevel_decoration_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let zxdg_toplevel_decoration_v1::Event::Configure { mode } = event {
            state.decoration_configures.push((decoration.clone(), mode));
        }
    }
}

delegate_noop!(TestClientState: ignore WlCompositor);
delegate_noop!(TestClientState: ignore WlSubcompositor);
delegate_noop!(TestClientState: ignore WlSubsurface);
delegate_noop!(TestClientState: ignore WlShm);
delegate_noop!(TestClientState: ignore WlShmPool);
delegate_noop!(TestClientState: ignore WlBuffer);
delegate_noop!(TestClientState: ignore WlSurface);
impl Dispatch<XdgToplevel, ()> for TestClientState {
    fn event(state: &mut Self, toplevel: &XdgToplevel, event: xdg_toplevel::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            xdg_toplevel::Event::Configure { width, height, .. } => {
                state.toplevel_sizes.push((toplevel.clone(), (width, height)));
            }
            xdg_toplevel::Event::Close => state.close_requests.push(toplevel.clone()),
            xdg_toplevel::Event::WmCapabilities { capabilities } => {
                state.toplevel_capabilities.push((toplevel.clone(), capabilities
                    .chunks_exact(4)
                    .map(|bytes| u32::from_ne_bytes(bytes.try_into().unwrap()))
                    .collect()));
            }
            _ => {}
        }
    }
}
delegate_noop!(TestClientState: ignore XdgActivationV1);
delegate_noop!(TestClientState: ignore XdgWmDialogV1);
delegate_noop!(TestClientState: ignore XdgDialogV1);
delegate_noop!(TestClientState: ignore ZwlrLayerShellV1);
delegate_noop!(TestClientState: ignore WlOutput);
delegate_noop!(TestClientState: ignore WpFractionalScaleManagerV1);
delegate_noop!(TestClientState: ignore WpFifoManagerV1);
delegate_noop!(TestClientState: ignore WpFifoV1);
delegate_noop!(TestClientState: ignore WpCommitTimingManagerV1);
delegate_noop!(TestClientState: ignore WpCommitTimerV1);
impl Dispatch<WpFractionalScaleV1, WlSurface> for TestClientState {
    fn event(state: &mut Self, _: &WpFractionalScaleV1, event: wp_fractional_scale_v1::Event,
             surface: &WlSurface, _: &Connection, _: &QueueHandle<Self>) {
        if let wp_fractional_scale_v1::Event::PreferredScale { scale } = event {
            state.scale_events.push((surface.clone(), scale));
        }
    }
}

delegate_noop!(TestClientState: ignore ExtSessionLockManagerV1);

impl Dispatch<XdgActivationTokenV1, ()> for TestClientState {
    fn event(state: &mut Self, _: &XdgActivationTokenV1, event: xdg_activation_token_v1::Event,
             _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_activation_token_v1::Event::Done { token } = event {
            state.activation_tokens.push(token);
        }
    }
}

delegate_noop!(TestClientState: ignore XdgPositioner);

impl Dispatch<XdgPopup, ()> for TestClientState {
    fn event(state: &mut Self, popup: &XdgPopup, event: xdg_popup::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match event {
            xdg_popup::Event::PopupDone => state.dismissed_popups.push(popup.clone()),
            xdg_popup::Event::Configure { x, y, width, height } => {
                state.popup_configures.push((popup.clone(), (x, y, width, height)));
            }
            xdg_popup::Event::Repositioned { token } => state.popup_repositions.push((popup.clone(), token)),
            _ => {}
        }
    }
}
