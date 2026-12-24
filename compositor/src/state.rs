// SPDX-License-Identifier: GPL-3.0-or-later
//! Compositor state: Smithay protocol states, the window model and the
//! listening socket.
//
// Structure adapted from Smithay's anvil `state.rs` and smallvil `state.rs`
// (MIT); see PROVENANCE.md.

use std::{collections::HashMap, ffi::OsString, sync::Arc};

use smithay::{
    desktop::{layer_map_for_output, PopupGrab, PopupManager, Space, Window},
    input::{keyboard::XkbConfig, pointer::CursorImageStatus, Seat, SeatState},
    output::Output,
    reexports::{
        calloop::{generic::Generic, timer::{Timer, TimeoutAction}, Interest, LoopHandle, LoopSignal, Mode, PostAction},
        wayland_server::{
            backend::{ClientData, ClientId, DisconnectReason},
            protocol::wl_surface::WlSurface,
            Client, Display, DisplayHandle, Resource,
        },
    },
    utils::{Clock, Logical, Monotonic, Rectangle},
    wayland::{
        alpha_modifier::AlphaModifierState,
        compositor::{CompositorClientState, CompositorState},
        content_type::ContentTypeState,
        cursor_shape::CursorShapeManagerState,
        relative_pointer::RelativePointerManagerState,
        pointer_constraints::PointerConstraintsState,
        pointer_gestures::PointerGesturesState,
        tablet_manager::TabletManagerState,
        dmabuf::{DmabufGlobal, DmabufState},
        foreign_toplevel_list::ForeignToplevelListState,
        fractional_scale::FractionalScaleManagerState,
        idle_inhibit::IdleInhibitManagerState,
        idle_notify::IdleNotifierState,
        input_method::InputMethodManagerState,
        keyboard_shortcuts_inhibit::KeyboardShortcutsInhibitState,
        output::OutputManagerState,
        presentation::PresentationState,
        security_context::{SecurityContext, SecurityContextState},
        selection::{
            data_device::DataDeviceState, ext_data_control::DataControlState as ExtDataControlState,
            primary_selection::PrimarySelectionState,
            wlr_data_control::DataControlState as WlrDataControlState,
        },
        session_lock::{LockSurface, SessionLockManagerState, SessionLocker},
        shell::{
            wlr_layer::WlrLayerShellState,
            xdg::{decoration::XdgDecorationState, dialog::XdgDialogState, XdgShellState},
        },
        shm::ShmState,
        single_pixel_buffer::SinglePixelBufferState,
        socket::ListeningSocketSource,
        text_input::TextInputManagerState,
        viewporter::ViewporterState,
        virtual_keyboard::VirtualKeyboardManagerState,
        xdg_activation::XdgActivationState,
        xdg_foreign::XdgForeignState,
        xdg_system_bell::XdgSystemBellState,
        xdg_toplevel_icon::XdgToplevelIconManager,
        xdg_toplevel_tag::XdgToplevelTagManager,
    },
};
use tracing::{info, warn};

use crate::{
    backend::Backend,
    config::Config,
    wm::{focus::FocusTarget, stack::Stack},
};

/// Per-client data stored by wayland-server.
#[derive(Debug, Default)]
pub struct ClientState {
    pub compositor_state: CompositorClientState,
    /// Set for clients that connected through a security-context socket
    /// (Flatpak and similar sandboxes).
    pub security_context: Option<SecurityContext>,
}

impl ClientData for ClientState {
    fn initialized(&self, _client_id: ClientId) {}
    fn disconnected(&self, _client_id: ClientId, _reason: DisconnectReason) {}
}

/// Whether a client may bind privileged globals (layer-shell, session lock,
/// clipboard control, input method, window list). Sandboxed clients may not.
pub fn is_trusted(client: &Client) -> bool {
    client
        .get_data::<ClientState>()
        .map_or(true, |data| data.security_context.is_none())
}

/// ext-session-lock progress.
#[derive(Debug, Default)]
pub enum LockState {
    #[default]
    Unlocked,
    /// The session is being locked; `locked` is sent once a frame without
    /// normal content has been rendered.
    Pending(SessionLocker),
    Locked,
}

impl LockState {
    pub fn is_locked(&self) -> bool {
        !matches!(self, Self::Unlocked)
    }
}

/// State fields observable through IPC `subscribe` events.
#[derive(Clone, PartialEq, Eq)]
struct IpcStateKey {
    workspace: u8,
    focused_app_id: Option<String>,
    focused_title: Option<String>,
    locked: bool,
    window_count: usize,
    output_count: usize,
    input: crate::input_state::InputFacts,
}

pub struct State {
    pub display_handle: DisplayHandle,
    pub loop_handle: LoopHandle<'static, State>,
    pub loop_signal: LoopSignal,
    pub socket_name: OsString,
    pub clock: Clock<Monotonic>,
    pub backend: Backend,
    pub config: Config,
    pub config_path: Option<std::path::PathBuf>,
    pub zone_profile_path: Option<std::path::PathBuf>,
    pub zone_profile_monitor: Option<crate::zone_profile::Monitor>,
    pub config_reload: crate::reload::ReloadTask,
    /// Runtime reduced-motion override; hides the motion fields of `config` while on.
    pub(crate) reduced_motion: crate::wm::reduced_motion::ReducedMotion,

    // Window model
    pub output: Output,
    pub extra_outputs: Vec<crate::backend::headless::VirtualOutput>,
    /// wl_output globals of secondary outputs, kept so hotplug can retire them.
    pub(crate) output_globals: std::collections::HashMap<String, smithay::reexports::wayland_server::backend::GlobalId>,
    /// Output preferences still to apply, including displays added while locked.
    pub(crate) pending_output_configs: std::collections::HashSet<String>,
    /// Runtime adaptive-sync choices (wlr-output-management) keyed by output name.
    pub adaptive_sync_overrides: std::collections::HashMap<String, crate::output_config::AdaptiveSyncMode>,
    /// Outputs whose VRR toggle failed; never retried.
    pub(crate) vrr_failed: std::collections::HashSet<String>,
    /// Decoded cursor images per output slot (0 = primary), keyed by request.
    pub(crate) hw_cursor_images: std::collections::HashMap<usize, (u64, Option<crate::xcursor::XCursorImage>)>,
    pub primary_lock_epoch: Option<u64>,
    /// Why the primary output is turned off, if it is: by output
    /// management, or by a closed laptop lid.
    pub(crate) primary_off: crate::backend::PrimaryOff,
    /// Last display to leave an empty layout. Its backend can be dropped while
    /// windows wait for the first usable display.
    pub(crate) deferred_evacuation: Option<(smithay::output::WeakOutput, Rectangle<i32, Logical>)>,
    pub space: Space<Window>,
    pub stack: Stack<Window>,
    /// Output name of each screen with its own workspaces, by screen number.
    /// A screen keeps its number while its output is unplugged.
    pub(crate) screen_names: Vec<String>,
    /// Coalesce membership/geometry changes until event-loop refresh.
    pub auto_layout_dirty: bool,
    pub viewport_slide_requested: bool,
    pub(crate) strip_reorder_drag: Option<crate::shell::StripReorderDrag>,
    pub(crate) strip_settle: Option<crate::shell::StripSettle>,
    pub(crate) window_fades: Vec<crate::shell::WindowFade>,
    pub(crate) prepared_close: Option<crate::shell::PreparedClose>,
    pub(crate) closed_animations: Vec<crate::shell::ClosedAnimation>,
    pub(crate) workspace_transition: Option<crate::shell::WorkspaceTransition>,
    pub(crate) modal_dim: crate::shell::ModalDim,
    pub viewport_swipe: Option<crate::wm::gesture::ViewportSwipe>,
    pub desktop_swipe: Option<crate::wm::gesture::DesktopSwipe>,
    pub viewport_slide: Option<crate::wm::animation::ViewportSlide>,
    pub(crate) viewport_slide_clock: crate::wm::animation::AnimationClock,
    /// Output whose scrolling layout the slide, swipe or reorder drag above
    /// moves; `None` is the primary output.
    pub(crate) viewport_motion_output: Option<smithay::output::Output>,
    /// A scrolling layout tile on its way to another output's layout,
    /// honoured by the layout pass that `move_focused_to_output` runs.
    pub(crate) viewport_tile_move: Option<(Window, smithay::output::Output)>,
    pub workspace_subscribers: Vec<crate::handlers::workspace::Subscription>,
    pub(crate) background_effect_global: Option<smithay::reexports::wayland_server::backend::GlobalId>,
    pub(crate) background_effect_managers: Vec<crate::handlers::background_effect::Manager>,
    pub membership_subscribers: Vec<crate::handlers::window_workspace::Manager>,
    pub(crate) membership_publication: Option<crate::handlers::window_workspace::Publication>,
    pub screencopy: crate::handlers::screencopy::ScreencopyState,
    pub image_copy_capture: crate::handlers::image_copy_capture::ImageCopyCaptureState,
    pub wlr_foreign_toplevel: crate::handlers::foreign_toplevel::WlrForeignToplevelState,
    pub output_management: crate::handlers::output_management::OutputManagementState,
    pub output_power: crate::handlers::output_power::OutputPowerState,
    pub gamma_control: crate::handlers::gamma_control::GammaControlState,
    pub text_input_v1: crate::handlers::text_input_v1::TextInputV1State,
    pub vt_switcher: Option<Box<dyn FnMut(i32) -> Result<(), String>>>,
    pub input_reloader: Option<Box<dyn FnMut(&crate::input_config::InputDeviceConfig)>>,
    pub ipc_server: Option<crate::ipc::IpcServer>,
    /// Per-output render and presentation times for the `stats` request.
    pub(crate) frame_stats: crate::frame_stats::FrameStats,
    ipc_poll_scheduled: bool,
    /// Last state published to IPC subscribers, so each transition fires once.
    ipc_last: Option<IpcStateKey>,
    pub xwayland: Option<crate::xwayland::XWaylandSupervisor>,
    /// Toplevels that exist but have not committed a buffer yet (or unmapped).
    pub unmapped: Vec<Window>,
    /// Includes pending layers; only buffer-mapped entries enter LayerMap.
    pub(crate) layer_surfaces: Vec<crate::handlers::layer::LayerEntry>,
    pub popups: PopupManager,
    // Retain the manager handle so lock transitions can also dismiss the popup tree.
    pub popup_grab: Option<PopupGrab<Self>>,
    /// Last decision of the focus policy; focus is only re-applied when it changes.
    pub focus: Option<FocusTarget<WlSurface>>,
    /// Explicit focus within the foreground transient family. A parent can
    /// receive keyboard input while its nonmodal dialogs remain stacked above.
    pub(crate) requested_window_focus: Option<Window>,
    /// `on_demand` layer surface the user interacted with.
    pub requested_layer: Option<WlSurface>,
    /// Usable area at the last layout pass, to detect exclusive-zone changes.
    pub usable_area: Rectangle<i32, Logical>,
    /// Usable areas of the extra outputs at the last layout pass.
    pub(crate) extra_usable_areas: Vec<Rectangle<i32, Logical>>,

    // Session lock
    pub lock: LockState,
    pub lock_epoch: u64,
    pub lock_surface: Option<LockSurface>,
    /// A lock role may be destroyed before its wl_surface.
    pub(crate) lock_roles: std::collections::HashMap<
        smithay::reexports::wayland_server::backend::ObjectId,
        smithay::reexports::wayland_server::Weak<WlSurface>,
    >,
    /// The lock object that holds the session. Only it may unlock or map
    /// lock surfaces; another lock is accepted only once its client is gone.
    pub(crate) lock_owner: Option<
        smithay::reexports::wayland_protocols::ext::session_lock::v1::server::ext_session_lock_v1::ExtSessionLockV1,
    >,
    /// Set while Smithay handles `get_lock_surface` for a lock object that
    /// does not hold the session, so `new_surface` leaves that surface unused.
    pub(crate) ignore_lock_surface: bool,

    // Input
    pub seat: Seat<State>,
    pub cursor_status: CursorImageStatus,
    pub compositor_cursor_override: Option<smithay::input::pointer::CursorIcon>,
    pub(crate) ssd_titlebars: crate::ssd::Titlebars,
    pub(crate) ssd_hover: Option<(Window, crate::ssd::SsdButton)>,
    pub(crate) ssd_hover_cursor: Option<smithay::input::pointer::CursorIcon>,
    pub(crate) ssd_pressed_button: Option<(Window, crate::ssd::SsdButton)>,
    pub(crate) ssd_pending_move: Option<(Window, smithay::utils::Point<f64, Logical>)>,
    /// Consumed SSD presses retain ownership until their physical releases.
    pub(crate) ssd_buttons: Vec<u32>,
    pub(crate) last_titlebar_click: Option<(Window, std::time::Instant)>,
    /// Captured once so an unset config theme follows the session environment.
    pub(crate) inherited_cursor_theme: Option<String>,
    pub(crate) constraint_cursor_paint: crate::render::CursorPaint,
    pub(crate) wallpaper_paint: crate::wallpaper::WallpaperPaint,
    pub(crate) focus_ring_paint: crate::focus_ring::FocusRingPaint,
    pub(crate) super_tap_armed: Option<smithay::input::keyboard::Keycode>,
    pub dnd_icon: Option<WlSurface>,
    /// Wake-up for a held fifo or commit-timing barrier, with its monotonic time.
    pub(crate) barrier_wake: Option<(smithay::reexports::calloop::RegistrationToken, std::time::Duration)>,
    /// Key codes whose press was consumed by a compositor binding; their
    /// release must not reach clients either.
    pub suppressed_keys: Vec<smithay::input::keyboard::Keycode>,
    /// Screen-reader keyboard monitor state, shared with the D-Bus thread.
    pub a11y: Arc<crate::a11y_keyboard::Shared>,
    /// `org.freedesktop.a11y.Manager` service; only on native sessions.
    pub a11y_bus: Option<crate::a11y_dbus::A11yBus>,
    /// Sticky and bounce keys (`input/sticky_keys.rs`).
    pub(crate) a11y_keys: crate::a11y_keys::KeyFilter,
    /// The sticky-keys reading last sent to IPC subscribers.
    pub(crate) a11y_keys_published: crate::a11y_keys::StickySnapshot,
    /// Slow keys, in front of sticky and bounce keys (`input/slow_keys.rs`).
    pub(crate) slow_keys: crate::a11y_slow_keys::SlowKeys,
    /// Mouse keys, between slow keys and sticky keys (`input/mouse_keys.rs`).
    pub(crate) mouse_keys: crate::a11y_mouse_keys::MouseKeys,
    /// The mouse-keys reading IPC subscribers were last sent.
    pub(crate) mouse_keys_published: crate::a11y_mouse_keys::MouseKeysSnapshot,
    pub screen_reader: crate::screen_reader::ScreenReader,
    pub(crate) quit_offer: crate::quit_offer::QuitOffer,
    // Focus loss can discard a release at the host. Keep tombstones for
    // consumed contacts until their next release or a fresh press.
    pub discarded_overview_buttons: Vec<u32>,
    pub discarded_overview_touches: Vec<smithay::backend::input::TouchSlot>,
    pub idle_inhibitors: HashMap<WlSurface, usize>,
    pub(crate) touch_input: crate::touch::TouchInputState,
    pub(crate) client_gesture: Option<crate::client_gestures::ClientGesture>,
    pub(crate) tablet_input: crate::tablet_input::TabletInput,
    pub(crate) physical_touches: crate::physical_touches::PhysicalTouches,
    /// Connected input devices and the output each direct device maps to.
    pub(crate) direct_input: crate::input_mapping::DirectInputDevices,
    /// Tablet mode, touch screens and the last pointing device kind, for IPC.
    pub(crate) input_state: crate::input_state::InputState,
    pub(crate) pointer_constraint_state: crate::pointer_constraints::ConstraintState,
    pub activation_ledger: crate::activation::ActivationLedger<
        ClientId, WlSurface, smithay::wayland::xdg_activation::XdgActivationToken,
    >,

    // Rendering
    pub needs_redraw: bool,
    pub primary_dirty: bool,
    pub screenshot_job: Option<std::thread::JoinHandle<()>>,
    pub recording: Option<crate::recording::Recording>,
    pub recording_capture: crate::backend::RecordingCapture,
    pub recording_control: Option<crate::recording_control::Control>,
    pub drag_snap: Option<crate::grabs::DragSnap>,
    pub snap_preview_paint: crate::render::PreviewPaint,
    /// Live Alt+Tab window switcher HUD, `Some` while the chord is held.
    pub switcher: Option<crate::switcher::WindowSwitcher>,
    pub switcher_paint: crate::switcher::SwitcherPaint,
    /// Output under the pointer when the switcher opened. The HUD stays
    /// there while it is open; see [`State::switcher_host`].
    pub(crate) switcher_output: Option<Output>,
    /// Transient frosted OSD capsule (workspace, layout, reload, pin, floating).
    pub osd: Option<crate::osd::Osd>,
    /// Output under the pointer when the visible OSD appeared. It stays
    /// there until it fades out; see [`State::osd_host`].
    pub(crate) osd_output: Option<Output>,
    pub osd_paint: crate::osd::OsdPaint,
    pub hot_corner: crate::hot_corner::HotCorner,
    /// Physical pointer buttons currently held, for the hot corner.
    pub(crate) buttons_down: Vec<u32>,
    /// Accessibility magnification, `1.0..=4.0`; runtime-only, bypassed while locked.
    pub zoom_factor: f64,
    /// Where the magnified view looks while the keyboard leads (`zoom.rs`).
    pub(crate) zoom_follow: crate::zoom_follow::Follow,
    /// A surface that took the keyboard focus and has yet to be looked at.
    pub(crate) zoom_follow_pending: Option<WlSurface>,
    pub overview: Option<crate::overview::Overview<Window>>,
    /// The output the Overview opened on (the one under the pointer). Only
    /// it draws the Overview and its exit transition; it stays set after a
    /// close so the exit transition keeps its output.
    pub(crate) overview_output: Option<Output>,
    /// Invalidates physical navigation ownership on another input or modal lifecycle.
    pub(crate) overview_input_epoch: u64,
    pub overview_exit: Option<crate::render::OverviewExit>,
    /// True only during a synchronous Overview stack edit or activation.
    pub overview_editing: bool,
    pub overview_paint: crate::render::OverviewPaint,
    pub overview_scroll: crate::overview::OverviewScroll,
    pub overview_buttons: Vec<u32>,
    pub overview_pointer_press: Option<(u32, crate::overview::Press)>,
    pub overview_touches: Vec<smithay::backend::input::TouchSlot>,
    pub overview_touch_press: Option<(smithay::backend::input::TouchSlot, crate::overview::Press)>,
    pub snap_assist: Option<crate::shell::snap_assist::SnapAssist>,
    pub(crate) snap_groups: crate::wm::snap_groups::Groups<Window>,
    pub group_session_path: Option<std::path::PathBuf>,
    pub last_group_control: Option<std::time::Instant>,
    pub auto_restore: Option<crate::group_auto_restore::Job>,
    pub group_launch_throttle: crate::group_session::LaunchThrottle,
    pub assist_candidate_paint: crate::render::PreviewPaint,
    pub assist_thumbnail_paint: crate::render::ThumbnailPaint,
    pub assist_pointer: crate::wm::snap_assist::Pick<u32, Window>,
    pub assist_touch: crate::wm::snap_assist::Pick<smithay::backend::input::TouchSlot, Window>,
    pub strip_ghost_paint: crate::render::PreviewPaint,
    pub strip_marker_paint: crate::render::PreviewPaint,

    // Smithay protocol states that handler traits need access to
    pub compositor_state: CompositorState,
    pub xdg_shell_state: XdgShellState,
    pub layer_shell_state: WlrLayerShellState,
    pub shm_state: ShmState,
    pub dmabuf_state: DmabufState,
    /// Only the GLES backend can import dmabufs; headless has no global.
    pub dmabuf_global: Option<DmabufGlobal>,
    /// Feedback with a scanout tranche for the primary output's fullscreen
    /// window; only a native KMS output whose plane shares formats with the
    /// renderer has one.
    pub(crate) scanout_feedback: Option<crate::backend::ScanoutFeedback>,
    /// Explicit sync; only when a GLES renderer's render node supports
    /// timeline syncobjs (`handlers/drm_syncobj.rs`).
    pub drm_syncobj_state: Option<smithay::wayland::drm_syncobj::DrmSyncobjState>,
    pub seat_state: SeatState<State>,
    pub data_device_state: DataDeviceState,
    pub primary_selection_state: PrimarySelectionState,
    pub wlr_data_control_state: WlrDataControlState,
    pub ext_data_control_state: ExtDataControlState,
    pub xdg_activation_state: XdgActivationState,
    pub xdg_foreign_state: XdgForeignState,
    pub keyboard_shortcuts_inhibit_state: KeyboardShortcutsInhibitState,
    pub session_lock_state: SessionLockManagerState,
    pub foreign_toplevel_state: ForeignToplevelListState,
    pub idle_notifier_state: IdleNotifierState<State>,
}

#[derive(Debug)]
pub enum InitError {
    Socket(String),
    Keyboard(String),
    EventLoop(String),
}

impl std::fmt::Display for InitError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Socket(err) => write!(f, "cannot create the Wayland socket: {err}"),
            Self::Keyboard(err) => write!(f, "cannot load the keyboard layout: {err}"),
            Self::EventLoop(err) => write!(f, "cannot register an event source: {err}"),
        }
    }
}

impl std::error::Error for InitError {}

pub struct InitParams {
    pub display: Display<State>,
    pub loop_handle: LoopHandle<'static, State>,
    pub loop_signal: LoopSignal,
    pub backend: Backend,
    pub output: Output,
    pub config: Config,
    pub socket: Option<String>,
}

#[cfg(test)]
#[test]
fn ipc_snapshots_only_track_the_lifetime_of_subscribers() {
    use std::{io::{Read, Write}, os::unix::net::UnixStream};
    let mut server = crate::test_support::TestServer::new();
    let state = &mut server.state;
    let path = std::env::temp_dir().join(format!("mm-ipc-snapshot-{}.sock", std::process::id()));
    state.ipc_server = Some(crate::ipc::IpcServer::bind(path.clone()).unwrap());
    state.sync_ipc_events();
    assert!(state.ipc_last.is_none());
    let mut subscriber = UnixStream::connect(&path).unwrap();
    subscriber.write_all(b"subscribe\n").unwrap();
    state.poll_ipc();
    assert!(state.ipc_last.is_some());
    let mut buf = [0; 128];
    subscriber.set_nonblocking(true).unwrap();
    let n = subscriber.read(&mut buf).unwrap();
    assert_eq!(&buf[..n], b"{\"ok\":true,\"subscribed\":true}\n");
    drop(subscriber);
    state.emit_ipc_event(crate::ipc::IpcEvent::ConfigReloaded);
    state.sync_ipc_events();
    assert!(state.ipc_last.is_none());
}

impl State {
    pub fn new(params: InitParams) -> Result<Self, InitError> {
        let socket_source = match &params.socket {
            Some(name) => ListeningSocketSource::with_name(name),
            None => ListeningSocketSource::new_auto(),
        }
        .map_err(|err| InitError::Socket(err.to_string()))?;
        let socket_name = socket_source.socket_name().to_os_string();
        params.loop_handle
            .insert_source(socket_source, |stream, _, state| {
                if let Err(err) = state
                    .display_handle
                    .insert_client(stream, Arc::new(ClientState::default()))
                {
                    warn!(%err, "cannot add Wayland client");
                }
            })
            .map_err(|err| InitError::EventLoop(err.to_string()))?;
        let state = Self::initialize(params, socket_name)?;
        info!(socket = ?state.socket_name, "listening");
        Ok(state)
    }

    /// Initialize the compositor and dispatch real Wayland clients independently
    /// of how their connections are accepted. The standalone constructor adds
    /// its listening socket; embedded callers can insert connected streams.
    pub(crate) fn initialize(params: InitParams, socket_name: OsString) -> Result<Self, InitError> {
        let InitParams {
            display,
            loop_handle,
            loop_signal,
            backend,
            output,
            config,
            socket: _,
        } = params;
        let dh = display.handle();
        let clock = Clock::new();
        let started = std::time::Duration::from(clock.now());

        loop_handle
            .insert_source(
                Generic::new(display, Interest::READ, Mode::Level),
                |_, display, state| {
                    // SAFETY: the display is owned by this event source and is
                    // never dropped while the source is registered.
                    #[allow(unsafe_code)]
                    let result = unsafe { display.get_mut().dispatch_clients(state) };
                    if let Err(err) = result {
                        warn!(%err, "error while dispatching clients");
                    }
                    Ok(PostAction::Continue)
                },
            )
            .map_err(|err| InitError::EventLoop(err.to_string()))?;

        let compositor_state = CompositorState::new::<Self>(&dh);
        let xdg_shell_state = XdgShellState::new::<Self>(&dh);
        XdgDecorationState::new::<Self>(&dh);
        XdgDialogState::new::<Self>(&dh);
        let layer_shell_state = WlrLayerShellState::new_with_filter::<Self, _>(&dh, is_trusted);
        let shm_state = ShmState::new::<Self>(&dh, Vec::new());
        OutputManagerState::new_with_xdg_output::<Self>(&dh);
        let data_device_state = DataDeviceState::new::<Self>(&dh);
        let primary_selection_state = PrimarySelectionState::new::<Self>(&dh);
        let wlr_data_control_state =
            WlrDataControlState::new::<Self, _>(&dh, Some(&primary_selection_state), is_trusted);
        let ext_data_control_state =
            ExtDataControlState::new::<Self, _>(&dh, Some(&primary_selection_state), is_trusted);
        let xdg_activation_state = XdgActivationState::new::<Self>(&dh);
        let xdg_foreign_state = XdgForeignState::new::<Self>(&dh);
        let keyboard_shortcuts_inhibit_state = KeyboardShortcutsInhibitState::new::<Self>(&dh);
        let session_lock_state = SessionLockManagerState::new::<Self, _>(&dh, is_trusted);
        let foreign_toplevel_state =
            ForeignToplevelListState::new_with_filter::<Self>(&dh, is_trusted);
        let idle_notifier_state = IdleNotifierState::new(&dh, loop_handle.clone());
        PresentationState::new::<Self>(&dh, clock.id() as u32);
        FractionalScaleManagerState::new::<Self>(&dh);
        ViewporterState::new::<Self>(&dh);
        SinglePixelBufferState::new::<Self>(&dh);
        CursorShapeManagerState::new::<Self>(&dh);
        RelativePointerManagerState::new::<Self>(&dh);
        PointerConstraintsState::new::<Self>(&dh);
        PointerGesturesState::new::<Self>(&dh);
        TabletManagerState::new::<Self>(&dh);
        TextInputManagerState::new::<Self>(&dh);
        InputMethodManagerState::new::<Self, _>(&dh, is_trusted);
        crate::handlers::text_input_v1::register(&dh);
        VirtualKeyboardManagerState::new::<Self, _>(&dh, is_trusted);
        IdleInhibitManagerState::new::<Self>(&dh);
        SecurityContextState::new::<Self, _>(&dh, is_trusted);
        AlphaModifierState::new::<Self>(&dh);
        ContentTypeState::new::<Self>(&dh);
        // Managed: Smithay holds back the commits; frame_barriers releases them.
        smithay::wayland::fifo::FifoManagerState::new::<Self>(&dh);
        smithay::wayland::commit_timing::CommitTimingManagerState::new::<Self>(&dh);
        XdgSystemBellState::new::<Self>(&dh);
        XdgToplevelIconManager::new::<Self>(&dh);
        XdgToplevelTagManager::new::<Self>(&dh);

        let mut seat_state = SeatState::new();
        let mut seat = seat_state.new_wl_seat(&dh, backend.seat_name());
        let keyboard = &config.keyboard;
        let xkb = XkbConfig {
            rules: &keyboard.rules,
            model: &keyboard.model,
            layout: &keyboard.layout,
            variant: &keyboard.variant,
            options: keyboard.xkb_options(),
        };
        seat.add_keyboard(
            xkb,
            keyboard.repeat_delay.unwrap_or(200),
            keyboard.repeat_rate.unwrap_or(25),
        )
        .map_err(|err| InitError::Keyboard(err.to_string()))?;
        seat.add_pointer();
        seat.add_touch();

        let _global = output.create_global::<Self>(&dh);
        dh.create_global::<Self, crate::handlers::window_workspace::Manager, _>(1, ());
        let background_effect_global = config.appearance.blur_enabled.then(||
            dh.create_global::<Self, crate::handlers::background_effect::Manager, _>(1, ()));
        dh.create_global::<Self, smithay::reexports::wayland_protocols::ext::workspace::v1::server::ext_workspace_manager_v1::ExtWorkspaceManagerV1, _>(1, ());
        crate::handlers::screencopy::register(&dh);
        crate::handlers::image_copy_capture::register(&dh);
        crate::handlers::foreign_toplevel::register(&dh);
        crate::handlers::output_management::register(&dh);
        // Do not advertise DPMS until a backend can commit an actual
        // power transition and wake without retaining stale scanout content.
        if backend.supports_output_power() {
            crate::handlers::output_power::register(&dh);
        }
        crate::handlers::gamma_control::register(&dh);
        let mut gamma_control = crate::handlers::gamma_control::GammaControlState::default();
        if let Backend::Headless(ref headless) = backend {
            if let Some(len) = headless.gamma_length() {
                gamma_control.set_output_gamma_size(&output.name(), len);
            }
        }
        let mut space = Space::default();
        space.map_output(&output, (0, 0));
        let usable_area = layer_map_for_output(&output).non_exclusive_zone();

        let config_reload = crate::reload::ReloadTask::with_wakeup(loop_signal.clone());
        let stack = Stack::with_auto_layout(config.auto_layout_workspaces, config.viewport_workspaces, config.strip_workspaces, config.viewport_columns);
        // The primary output starts as screen 0, the stack's layout screen.
        let screen_names = vec![output.name()];
        info!(socket = ?socket_name, "listening");

        let a11y = crate::a11y_keyboard::Shared::new(config.accessibility.keyboard_monitor.clone());
        // One app icon cache for the Overview and the Alt+Tab switcher.
        let app_icons = std::rc::Rc::new(crate::app_icons::AppIcons::default());
        let a11y_keys = crate::a11y_keys::KeyFilter::new(config.accessibility.keys);
        let a11y_keys_published = a11y_keys.snapshot();
        let slow_keys = crate::a11y_slow_keys::SlowKeys::new(config.accessibility.slow_keys_ms);
        let mouse_keys = crate::a11y_mouse_keys::MouseKeys::new(config.accessibility.mouse_keys);
        let mouse_keys_published = mouse_keys.snapshot();
        let mut state = Self {
            a11y,
            a11y_bus: None,
            a11y_keys,
            a11y_keys_published,
            slow_keys,
            mouse_keys,
            mouse_keys_published,
            screen_reader: crate::screen_reader::ScreenReader::default(),
            quit_offer: crate::quit_offer::QuitOffer::default(),
            display_handle: dh,
            loop_handle,
            loop_signal,
            socket_name,
            clock,
            backend,
            config,
            config_path: None,
            zone_profile_path: None,
            zone_profile_monitor: None,
            config_reload,
            reduced_motion: Default::default(),
            output,
            extra_outputs: Vec::new(),
            output_globals: Default::default(),
            pending_output_configs: Default::default(),
            adaptive_sync_overrides: Default::default(),
            vrr_failed: Default::default(),
            hw_cursor_images: Default::default(),
            primary_lock_epoch: None,
            primary_off: Default::default(),
            deferred_evacuation: None,
            space,
            stack,
            screen_names,
            auto_layout_dirty: false,
            viewport_slide_requested: false,
            strip_reorder_drag: None,
            strip_settle: None,
            window_fades: Vec::new(),
            prepared_close: None,
            closed_animations: Vec::new(),
            workspace_transition: None,
            modal_dim: crate::shell::ModalDim::new(),
            viewport_swipe: None,
            desktop_swipe: None,
            viewport_slide: None,
            viewport_slide_clock: crate::wm::animation::AnimationClock::new(std::time::Instant::now()),
            viewport_motion_output: None,
            viewport_tile_move: None,
            workspace_subscribers: Vec::new(),
            background_effect_global,
            background_effect_managers: Vec::new(),
            membership_subscribers: Vec::new(),
            membership_publication: None,
            screencopy: crate::handlers::screencopy::ScreencopyState::default(),
            image_copy_capture: crate::handlers::image_copy_capture::ImageCopyCaptureState::default(),
            wlr_foreign_toplevel: crate::handlers::foreign_toplevel::WlrForeignToplevelState::default(),
            output_management: crate::handlers::output_management::OutputManagementState::default(),
            output_power: crate::handlers::output_power::OutputPowerState::default(),
            gamma_control,
            text_input_v1: Default::default(),
            vt_switcher: None,
            input_reloader: None,
            ipc_server: None,
            frame_stats: crate::frame_stats::FrameStats::new(started),
            ipc_poll_scheduled: false,
            ipc_last: None,
            xwayland: None,
            unmapped: Vec::new(),
            layer_surfaces: Vec::new(),
            popups: PopupManager::default(),
            popup_grab: None,
            focus: None,
            requested_window_focus: None,
            requested_layer: None,
            usable_area,
            extra_usable_areas: Vec::new(),
            lock: LockState::Unlocked,
            lock_epoch: 0,
            lock_surface: None,
            lock_roles: Default::default(),
            lock_owner: None,
            ignore_lock_surface: false,
            seat,
            cursor_status: CursorImageStatus::default_named(),
            compositor_cursor_override: None,
            ssd_titlebars: Default::default(),
            ssd_hover: None,
            ssd_hover_cursor: None,
            ssd_pressed_button: None,
            ssd_pending_move: None,
            ssd_buttons: Vec::new(),
            last_titlebar_click: None,
            inherited_cursor_theme: std::env::var("XCURSOR_THEME").ok().filter(|theme| !theme.is_empty()),
            constraint_cursor_paint: Default::default(),
            focus_ring_paint: Default::default(),
            wallpaper_paint: Default::default(),
            super_tap_armed: None,
            dnd_icon: None,
            barrier_wake: None,
            suppressed_keys: Vec::new(),
            discarded_overview_buttons: Vec::new(),
            discarded_overview_touches: Vec::new(),
            idle_inhibitors: HashMap::new(),
            touch_input: crate::touch::TouchInputState::default(),
            client_gesture: None,
            tablet_input: Default::default(),
            physical_touches: Default::default(),
            direct_input: Default::default(),
            input_state: Default::default(),
            pointer_constraint_state: Default::default(),
            activation_ledger: crate::activation::ActivationLedger::default(),
            needs_redraw: true,
            primary_dirty: false,
            screenshot_job: None,
            recording: None,
            recording_capture: Default::default(),
            recording_control: None,
            drag_snap: None,
            snap_preview_paint: crate::render::PreviewPaint::default(),
            switcher: None,
            switcher_paint: crate::switcher::SwitcherPaint::with_icons(app_icons.clone()),
            switcher_output: None,
            osd: None,
            osd_output: None,
            osd_paint: crate::osd::OsdPaint::default(),
            hot_corner: crate::hot_corner::HotCorner::default(),
            buttons_down: Vec::new(),
            zoom_factor: 1.0,
            zoom_follow: crate::zoom_follow::Follow::default(),
            zoom_follow_pending: None,
            overview: None,
            overview_output: None,
            overview_input_epoch: 0,
            overview_exit: None,
            overview_editing: false,
            overview_paint: crate::render::OverviewPaint::with_icons(app_icons),
            overview_scroll: crate::overview::OverviewScroll::default(),
            overview_buttons: Vec::new(),
            overview_pointer_press: None,
            overview_touches: Vec::new(),
            overview_touch_press: None,
            snap_assist: None,
            snap_groups: Default::default(),
            group_session_path: None,
            last_group_control: None,
            auto_restore: None,
            group_launch_throttle: Default::default(),
            assist_candidate_paint: crate::render::PreviewPaint::candidate(),
            assist_thumbnail_paint: crate::render::ThumbnailPaint::default(),
            assist_pointer: Default::default(),
            assist_touch: Default::default(),
            strip_ghost_paint: crate::render::PreviewPaint::default(),
            strip_marker_paint: crate::render::PreviewPaint::default(),
            compositor_state,
            xdg_shell_state,
            layer_shell_state,
            shm_state,
            dmabuf_state: DmabufState::new(),
            dmabuf_global: None,
            scanout_feedback: None,
            drm_syncobj_state: None,
            seat_state,
            data_device_state,
            primary_selection_state,
            wlr_data_control_state,
            ext_data_control_state,
            xdg_activation_state,
            xdg_foreign_state,
            keyboard_shortcuts_inhibit_state,
            session_lock_state,
            foreign_toplevel_state,
            idle_notifier_state,
        };
        state.update_pointer_cursor();
        Ok(state)
    }

    pub(crate) fn poll_zone_profile(&mut self) {
        if self.config_reload.is_pending() {
            return;
        }
        // Keep preview and drop rules stable for a grabbed interaction.
        let safe = self.zone_profile_monitor.is_some() && self.configuration_grabs_idle();
        if let Some(monitor) = &mut self.zone_profile_monitor {
            if monitor.poll(&mut self.config, safe) {
                self.validate_snap_assist();
            }
        }
    }

    pub fn xwayland_display(&self) -> Option<&str> {
        self.xwayland.as_ref().and_then(|supervisor| supervisor.display_name())
    }

    pub fn poll_xwayland(&mut self) {
        if let Some(supervisor) = &mut self.xwayland {
            let _ = supervisor.poll(std::time::Instant::now());
        }
    }

    pub fn outputs(&self) -> impl Iterator<Item = &Output> {
        std::iter::once(&self.output).chain(self.extra_outputs.iter().map(|extra| &extra.output))
    }

    /// Hotplug must not reset live settings on displays that were already present.
    pub fn add_extra_outputs(&mut self, outputs: Vec<crate::backend::headless::VirtualOutput>) {
        for extra in &outputs {
            let global = extra.output.create_global::<Self>(&self.display_handle);
            self.output_globals.insert(extra.output.name(), global);
            self.pending_output_configs.insert(extra.output.name());
            self.space.map_output(&extra.output, extra.output.current_location());
        }
        self.extra_outputs.extend(outputs);
        crate::output_config::apply_deferred_output_configs(self);
        self.revalidate_direct_input();
        crate::handlers::screencopy::prune_outputs(self);
        self.needs_redraw = true;
    }

    /// An output went away: drop its protocol state, unmap it and bring
    /// stranded windows back onto the remaining outputs.
    pub(crate) fn handle_output_removed(&mut self, output: &Output) {
        let name = output.name();
        self.pending_output_configs.remove(&name);
        self.frame_stats.remove(&name);
        self.output_power.output_removed(&name);
        self.gamma_control.output_removed(&name);
        self.take_output_out_of_layout(output);
        if self.space.outputs().next().is_some() {
            // Maximized, fullscreen and snapped windows that moved over
            // take the size of the output they are on now.
            self.output_layout_changed();
        }
        crate::handlers::output_management::sync_outputs(self);
        crate::handlers::screencopy::prune_outputs(self);
        self.needs_redraw = true;
    }

    pub fn fanout_redraw(&mut self) {
        if std::mem::take(&mut self.needs_redraw) {
            self.primary_dirty = true;
            for extra in &mut self.extra_outputs {
                extra.dirty = true;
            }
        }
    }

    /// Work done after every event-loop dispatch.
    pub fn refresh(&mut self) {
        self.space.refresh();
        self.validate_overview();
        self.validate_snap_assist();
        self.popups.cleanup();
        let mut lock_surface_removed = false;
        if self.lock_surface.as_ref().is_some_and(|surface| !surface.wl_surface().is_alive()) {
            self.lock_surface = None;
            lock_surface_removed = true;
        }
        for extra in &mut self.extra_outputs {
            if extra.lock_surface.as_ref().is_some_and(|surface| !surface.wl_surface().is_alive()) {
                extra.lock_surface = None;
                extra.dirty = true;
                lock_surface_removed = true;
            }
        }
        if lock_surface_removed {
            self.cancel_lost_lock_input();
            self.needs_redraw = true;
            self.update_focus();
            self.refresh_workspace_pointer();
        }
        for output in self.outputs() {
            layer_map_for_output(output).cleanup();
        }
        self.refresh_layer_surfaces();
        if self.refresh_popup_grab() {
            self.update_focus();
            self.refresh_workspace_pointer();
        }
        self.refresh_popup_constraints();
        self.refresh_interactive_grabs();
        self.refresh_pointer_constraints();
        self.refresh_ssd_hover();
        if self.client_gesture.is_some() {
            let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
            self.validate_client_gesture(time);
        }
        self.validate_tablet_input();
        self.refresh_activation_tokens();
        if self.config_reload.is_pending() {
            self.poll_config_reload();
        } else {
            self.poll_zone_profile();
        }
        self.refresh_wlr_foreign_toplevels();
        self.foreign_toplevel_state.cleanup_closed_handles();
        crate::handlers::image_copy_capture::prune_closed(self);
        self.refresh_idle_inhibition();
        self.reconcile_window_screens();
        self.refresh_auto_layout();
        self.advance_strip_reorder();
        self.advance_strip_settle();
        self.advance_viewport_slide();
        self.advance_window_fades();
        self.advance_closed_animations();
        self.advance_workspace_transition();
        self.advance_modal_dim();
        self.advance_osd();
        // Keep frames flowing until every time-based motion has settled.
        if self.has_active_animations() { self.needs_redraw = true; }
        self.refresh_workspace_subscribers();
        self.prune_membership_subscribers();
        self.apply_pending_gamma();
        self.refresh_adaptive_sync();
        crate::handlers::output_management::poll_outputs(self);
        // After everything above that can move the keyboard focus or a window.
        self.zoom_settle_focus();
        self.sync_ipc_events();
        if let Err(err) = self.display_handle.flush_clients() {
            warn!(%err, "cannot flush clients");
        }
    }

    pub fn request_vt_switch(&mut self, vt: u8) {
        self.cancel_switcher();
        if !(1..=12).contains(&vt) {
            warn!(vt, "ignoring out-of-range VT switch request");
            return;
        }
        match self.vt_switcher.as_mut() {
            Some(switcher) => match switcher(i32::from(vt)) {
                Ok(()) => info!(vt, "VT switch requested"),
                Err(err) => warn!(vt, %err, "VT switch failed"),
            },
            None => tracing::debug!(vt, "VT switch ignored on non-native backend"),
        }
    }

    pub(crate) fn reapply_input_config(&mut self) {
        if let Some(mut reloader) = self.input_reloader.take() {
            reloader(&self.config.input);
            self.input_reloader = Some(reloader);
        }
    }

    fn gamma_backend(&self, output: &Output) -> Option<&crate::backend::headless::HeadlessBackend> {
        if !self.space.outputs().any(|mapped| mapped == output) {
            return None;
        }
        if output == &self.output {
            return match &self.backend {
                Backend::Headless(backend) => Some(backend),
                _ => None,
            };
        }
        self.extra_outputs
            .iter()
            .find(|extra| &extra.output == output)
            .map(|extra| &extra.backend)
    }

    pub(crate) fn gamma_output_size(&self, output: &Output) -> Option<usize> {
        let name = output.name();
        if self.outputs().filter(|known| known.name() == name).count() != 1 {
            return None;
        }
        self.gamma_backend(output)?
            .gamma_length()
            .filter(|&size| crate::handlers::gamma_control::supported_size(size))
    }

    #[cfg(feature = "native-session")]
    /// Resume after a VT switch/suspend: re-read ramp sizes, then reprogram every active ramp.
    pub(crate) fn reapply_gamma_after_resume(&mut self) {
        let sizes: Vec<(String, Option<usize>)> = self
            .outputs()
            .map(|output| (output.name(), self.gamma_output_size(output)))
            .collect();
        for (name, size) in sizes {
            self.gamma_control.set_output_gamma_size(&name, size.unwrap_or(0));
        }
        self.gamma_control.reapply_all();
        self.needs_redraw = true;
    }

    pub(crate) fn apply_pending_gamma(&mut self) {
        // KMS is unreachable while the session is paused; keep the queue for resume.
        if matches!(&self.backend, Backend::Headless(backend) if backend.is_suspended()) {
            return;
        }
        let updates = self.gamma_control.take_dirty_outputs();
        if updates.is_empty() {
            return;
        }
        for (name, ramp) in updates {
            let result = (|| {
                let mut matches = self.outputs().filter(|output| output.name() == name);
                let output = matches.next().ok_or("gamma output disappeared")?;
                if matches.next().is_some() {
                    return Err("ambiguous gamma output".to_owned());
                }
                let len = self
                    .gamma_output_size(output)
                    .ok_or("gamma unsupported by output")?;
                let backend = self
                    .gamma_backend(output)
                    .ok_or("gamma backend unavailable")?;
                let identity;
                let table = match ramp.as_ref() {
                    Some(r) if r.red.len() == len && r.green.len() == len && r.blue.len() == len => {
                        r
                    }
                    Some(_) => return Err("hardware gamma size changed".to_owned()),
                    None => {
                        identity = crate::handlers::gamma_control::GammaRamp::identity(len);
                        &identity
                    }
                };
                backend.set_gamma(&table.red, &table.green, &table.blue)
            })();
            if let Err(err) = result {
                warn!(output = %name, %err, "failed to apply DRM gamma ramp");
                if ramp.is_some() {
                    self.gamma_control.fail_output(&name);
                }
            }
        }
    }

    pub(crate) fn set_hardware_dpms(
        &mut self,
        output_name: &str,
        mode: crate::handlers::output_power::PowerMode,
    ) -> Result<(), String> {
        let mut matches = self.outputs().filter(|output| output.name() == output_name);
        let output = matches.next().ok_or_else(|| "DPMS output disappeared".to_owned())?;
        if matches.next().is_some() {
            return Err("ambiguous DPMS output".to_owned());
        }
        let backend = self
            .gamma_backend(output)
            .ok_or_else(|| "DPMS backend unavailable".to_owned())?;
        backend.set_dpms(mode == crate::handlers::output_power::PowerMode::On)
    }

    pub(crate) fn wake_outputs_on_input(&mut self) {
        if !self.output_power.has_any_off() {
            return;
        }
        let mut power = std::mem::take(&mut self.output_power);
        let woken = power.wake_all_with(|name, mode| self.set_hardware_dpms(name, mode));
        self.output_power = power;
        if !woken.is_empty() {
            self.needs_redraw = true;
        }
    }

    pub fn start_ipc(&mut self) {
        let Some(socket_str) = self.socket_name.to_str() else {
            return;
        };
        let path = match crate::ipc::default_socket_path(Some(socket_str)) {
            Ok(path) => path,
            Err(err) => {
                tracing::debug!(%err, "skipping compositor IPC socket");
                return;
            }
        };
        let server = match crate::ipc::IpcServer::bind(path) {
            Ok(server) => server,
            Err(err) => {
                warn!(%err, "cannot bind compositor IPC socket");
                return;
            }
        };
        match server.listener().try_clone() {
            Ok(cloned) => {
                if let Err(err) = self.loop_handle.insert_source(
                    Generic::new(cloned, Interest::READ, Mode::Level),
                    |_, _, state| {
                        state.poll_ipc();
                        Ok(PostAction::Continue)
                    },
                ) {
                    warn!(%err, "cannot register compositor IPC event source");
                    return;
                }
            }
            Err(err) => {
                warn!(%err, "cannot clone compositor IPC listener");
                return;
            }
        }
        info!(path = %server.path().display(), "compositor IPC listening");
        self.ipc_server = Some(server);
    }

    pub(crate) fn emit_ipc_event(&self, event: crate::ipc::IpcEvent) {
        if let Some(ref ipc) = self.ipc_server {
            ipc.broadcast(&event);
        }
    }

    /// Diff the IPC-visible state against the last published one and broadcast
    /// each change exactly once.
    fn sync_ipc_events(&mut self) {
        use crate::ipc::IpcEvent;
        // Sticky keys publish at each transition (`input/sticky_keys.rs`). This
        // catches one made while `poll_ipc` had the server, as a reload does.
        self.publish_sticky_keys();
        // The same for mouse keys (`input/mouse_keys.rs`).
        self.publish_mouse_keys();
        // A normal request reads live state directly. Only event subscribers
        // need a baseline and a fresh copy of the focused window's metadata.
        if !self.ipc_server.as_ref().is_some_and(|ipc| ipc.subscriber_count() != 0) {
            self.ipc_last = None;
            return;
        }
        let (focused_title, focused_app_id) = self
            .focused_window()
            .map(|window| {
                let (title, app_id) = crate::shell::title_and_app_id(&window);
                ((!title.is_empty()).then_some(title), (!app_id.is_empty()).then_some(app_id))
            })
            .unwrap_or((None, None));
        let current = IpcStateKey {
            workspace: self.stack.active_workspace(),
            focused_app_id,
            focused_title,
            locked: self.lock.is_locked(),
            window_count: self.stack.all().count(),
            output_count: self.outputs().count(),
            input: self.input_facts(),
        };
        let Some(previous) = &self.ipc_last else {
            self.ipc_last = Some(current);
            return;
        };
        if previous.workspace != current.workspace {
            self.emit_ipc_event(IpcEvent::Workspace { workspace: current.workspace });
        }
        if previous.focused_app_id != current.focused_app_id
            || previous.focused_title != current.focused_title
        {
            self.emit_ipc_event(IpcEvent::Focus {
                app_id: current.focused_app_id.clone(),
                title: current.focused_title.clone(),
            });
        }
        if previous.locked != current.locked {
            self.emit_ipc_event(IpcEvent::Lock { locked: current.locked });
        }
        if previous.window_count != current.window_count {
            self.emit_ipc_event(IpcEvent::WindowsChanged { count: current.window_count });
        }
        if previous.output_count != current.output_count {
            self.emit_ipc_event(IpcEvent::OutputsChanged { count: current.output_count });
        }
        if previous.input != current.input {
            self.emit_ipc_event(IpcEvent::Input(current.input));
        }
        self.ipc_last = Some(current);
    }

    pub(crate) fn poll_ipc(&mut self) {
        let Some(server) = self.ipc_server.take() else {
            return;
        };
        let _ = server.accept_pending(16, |request| self.handle_ipc_request(request));
        let pending = server.has_pending();
        self.ipc_server = Some(server);
        // Publish what the handled requests changed (and baseline a first subscriber).
        self.sync_ipc_events();
        if pending && !self.ipc_poll_scheduled {
            match self.loop_handle.insert_source(
                Timer::from_duration(crate::ipc::POLL_INTERVAL),
                |_, _, state| {
                    state.poll_ipc();
                    if state.ipc_server.as_ref().is_some_and(|server| server.has_pending()) {
                        TimeoutAction::ToDuration(crate::ipc::POLL_INTERVAL)
                    } else {
                        state.ipc_poll_scheduled = false;
                        TimeoutAction::Drop
                    }
                },
            ) {
                Ok(_) => self.ipc_poll_scheduled = true,
                Err(err) => {
                    warn!(%err, "cannot schedule compositor IPC progress");
                    if let Some(server) = &self.ipc_server {
                        server.clear_pending();
                    }
                }
            }
        }
    }

    pub(crate) fn handle_ipc_request(&mut self, request: crate::ipc::IpcRequest) -> String {
        use crate::ipc::{
            json_error, json_ok_message, outputs_to_json, windows_to_json, workspaces_to_json,
            IpcRequest, OutputSnapshot, StatusSnapshot, WindowSnapshot, WorkspaceSnapshot,
        };
        match request {
            IpcRequest::Status => {
                let focused = self.focused_window();
                let (focused_title, focused_app_id) = focused
                    .as_ref()
                    .map(|window| {
                        let (title, app_id) = crate::shell::title_and_app_id(window);
                        (
                            (!title.is_empty()).then_some(title),
                            (!app_id.is_empty()).then_some(app_id),
                        )
                    })
                    .unwrap_or((None, None));
                let snap = StatusSnapshot {
                    version: env!("CARGO_PKG_VERSION").to_owned(),
                    socket: self.socket_name.to_string_lossy().into_owned(),
                    backend: self.backend.seat_name().to_owned(),
                    locked: self.lock.is_locked(),
                    workspace: self.stack.active_workspace(),
                    focused_app_id,
                    focused_title,
                    window_count: self.stack.all().count(),
                    output_count: self.outputs().count(),
                    keyboard_layout: self.active_keyboard_layout_name(),
                    sticky_keys: self.sticky_keys_snapshot(),
                    mouse_keys: self.mouse_keys.snapshot(),
                    input: self.input_facts(),
                };
                snap.to_json()
            }
            IpcRequest::Outputs => {
                let outputs: Vec<OutputSnapshot> = self
                    .outputs()
                    .enumerate()
                    .map(|(index, output)| {
                        let loc = output.current_location();
                        let mode = output.current_mode();
                        let props = output.physical_properties();
                        OutputSnapshot {
                            name: output.name(),
                            make: props.make,
                            model: props.model,
                            x: loc.x,
                            y: loc.y,
                            width: mode.map_or(0, |m| m.size.w),
                            height: mode.map_or(0, |m| m.size.h),
                            refresh_mhz: mode.map_or(0, |m| m.refresh),
                            scale: output.current_scale().fractional_scale(),
                            transform: format!("{:?}", output.current_transform()),
                            primary: index == 0,
                            gamma_size: self.gamma_output_size(output).unwrap_or(0),
                            gamma_active: self.gamma_control.is_active(&output.name()),
                            vrr_capable: self.output_vrr(output).0,
                            vrr_enabled: self.output_vrr(output).1,
                            direct_scanout: self.output_backend(output).is_some_and(|backend| backend.direct_scanout),
                        }
                    })
                    .collect();
                outputs_to_json(&outputs)
            }
            IpcRequest::Windows => {
                let focused = self.focused_window();
                let windows: Vec<WindowSnapshot> = self
                    .stack
                    .all()
                    .enumerate()
                    .map(|(idx, window)| {
                        let (title, app_id) = crate::shell::title_and_app_id(window);
                        let workspace = self
                            .stack
                            .workspace_of(window)
                            .unwrap_or(self.stack.active_workspace());
                        let geom = self
                            .space
                            .element_geometry(window)
                            .or_else(|| self.overview_geometry(window))
                            .unwrap_or_default();
                        WindowSnapshot {
                            id: (idx + 1) as u64,
                            app_id,
                            title,
                            workspace,
                            floating: self.is_window_floating(window),
                            focused: focused.as_ref() == Some(window),
                            minimized: self.stack.is_minimized(window),
                            maximized: crate::shell::window_is_maximized(window),
                            fullscreen: crate::shell::window_is_fullscreen(window),
                            pinned: crate::shell::is_window_pinned(window),
                            scratchpad: crate::shell::is_window_scratchpad(window),
                            x: geom.loc.x,
                            y: geom.loc.y,
                            width: geom.size.w,
                            height: geom.size.h,
                        }
                    })
                    .collect();
                windows_to_json(&windows)
            }
            IpcRequest::Workspaces => {
                let active_ws = self.stack.active_workspace();
                let workspaces: Vec<WorkspaceSnapshot> = (1..=crate::wm::stack::WORKSPACE_COUNT)
                    .map(|number| {
                        let ws_windows: Vec<&Window> = self
                            .stack
                            .all()
                            .filter(|w| self.stack.workspace_of(w) == Some(number))
                            .collect();
                        let focused_app_id = if number == active_ws {
                            self.focused_window().and_then(|w| {
                                let (_, app_id) = crate::shell::title_and_app_id(&w);
                                (!app_id.is_empty()).then_some(app_id)
                            })
                        } else {
                            ws_windows.last().and_then(|w| {
                                let (_, app_id) = crate::shell::title_and_app_id(w);
                                (!app_id.is_empty()).then_some(app_id)
                            })
                        };
                        WorkspaceSnapshot {
                            number,
                            active: number == active_ws,
                            window_count: ws_windows.len(),
                            focused_app_id,
                        }
                    })
                    .collect();
                workspaces_to_json(&workspaces)
            }
            IpcRequest::Binds => crate::binds::BindsSnapshot::of(&self.config).to_json(),
            IpcRequest::Stats => {
                let outputs: Vec<(String, i32)> = self
                    .outputs()
                    .map(|output| (output.name(), output.current_mode().map_or(0, |mode| mode.refresh)))
                    .collect();
                self.frame_stats.to_json(&outputs, std::time::Duration::from(self.clock.now()))
            }
            IpcRequest::StatsReset => {
                self.frame_stats.reset(std::time::Duration::from(self.clock.now()));
                json_ok_message("frame statistics reset")
            }
            // Normally intercepted by the IPC server; only reached if called directly.
            IpcRequest::Subscribe => json_ok_message("subscribe requires a streaming connection"),
            IpcRequest::Reload => {
                self.request_config_reload();
                json_ok_message("reload requested")
            }
            IpcRequest::Action(name) => {
                if self.lock.is_locked() {
                    return json_error("compositor is locked");
                }
                match crate::config::parse_action_name(&name, &self.config.snap_zones) {
                    Ok(action) => {
                        self.run_action(action);
                        json_ok_message(&name)
                    }
                    Err(err) => json_error(&err),
                }
            }
        }
    }
}
