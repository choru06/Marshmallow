// SPDX-License-Identifier: GPL-3.0-or-later
//! Compositor state: Smithay protocol states, the window model and the
//! listening socket.
//
// Structure adapted from Smithay's anvil `state.rs` and smallvil `state.rs`
// (MIT); see PROVENANCE.md.

use std::{collections::HashSet, ffi::OsString, sync::Arc};

use smithay::{
    desktop::{layer_map_for_output, PopupManager, Space, Window},
    input::{keyboard::XkbConfig, pointer::CursorImageStatus, Seat, SeatState},
    output::Output,
    reexports::{
        calloop::{generic::Generic, Interest, LoopHandle, LoopSignal, Mode, PostAction},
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
            xdg::{decoration::XdgDecorationState, XdgShellState},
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

pub struct State {
    pub display_handle: DisplayHandle,
    pub loop_handle: LoopHandle<'static, State>,
    pub loop_signal: LoopSignal,
    pub socket_name: OsString,
    pub clock: Clock<Monotonic>,
    pub backend: Backend,
    pub config: Config,

    // Window model
    pub output: Output,
    pub extra_outputs: Vec<crate::backend::headless::VirtualOutput>,
    pub primary_lock_epoch: Option<u64>,
    pub space: Space<Window>,
    pub stack: Stack<Window>,
    pub workspace_subscribers: Vec<crate::handlers::workspace::Subscription>,
    pub membership_subscribers: Vec<crate::handlers::window_workspace::Manager>,
    /// Toplevels that exist but have not committed a buffer yet (or unmapped).
    pub unmapped: Vec<Window>,
    pub popups: PopupManager,
    /// Last decision of the focus policy; focus is only re-applied when it changes.
    pub focus: Option<FocusTarget<WlSurface>>,
    /// `on_demand` layer surface the user interacted with.
    pub requested_layer: Option<WlSurface>,
    /// Usable area at the last layout pass, to detect exclusive-zone changes.
    pub usable_area: Rectangle<i32, Logical>,

    // Session lock
    pub lock: LockState,
    /// Distinguishes lock requests across asynchronous KMS completion.
    pub lock_epoch: u64,
    pub lock_surface: Option<LockSurface>,

    // Input
    pub seat: Seat<State>,
    pub cursor_status: CursorImageStatus,
    pub dnd_icon: Option<WlSurface>,
    /// Key codes whose press was consumed by a compositor binding; their
    /// release must not reach clients either.
    pub suppressed_keys: Vec<smithay::input::keyboard::Keycode>,
    pub idle_inhibitors: HashSet<WlSurface>,

    // Rendering
    /// Scene-wide redraw request, consumed once per dispatch.
    pub needs_redraw: bool,
    /// Primary output work survives until its own frame is consumed.
    pub primary_dirty: bool,
    pub drag_snap: Option<crate::grabs::DragSnap>,
    pub snap_preview_paint: crate::render::PreviewPaint,
    pub native_cursor_paint: crate::render::CursorPaint,

    // Smithay protocol states that handler traits need access to
    pub compositor_state: CompositorState,
    pub xdg_shell_state: XdgShellState,
    pub layer_shell_state: WlrLayerShellState,
    pub shm_state: ShmState,
    pub dmabuf_state: DmabufState,
    /// Only the GLES backend can import dmabufs; headless has no global.
    pub dmabuf_global: Option<DmabufGlobal>,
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
    pub extra_outputs: Vec<crate::backend::headless::VirtualOutput>,
    pub config: Config,
    pub socket: Option<String>,
}

impl State {
    pub fn new(params: InitParams) -> Result<Self, InitError> {
        let InitParams {
            display,
            loop_handle,
            loop_signal,
            backend,
            output,
            extra_outputs,
            config,
            socket,
        } = params;
        let dh = display.handle();
        let clock = Clock::new();

        let socket_source = match &socket {
            Some(name) => ListeningSocketSource::with_name(name),
            None => ListeningSocketSource::new_auto(),
        }
        .map_err(|err| InitError::Socket(err.to_string()))?;
        let socket_name = socket_source.socket_name().to_os_string();
        loop_handle
            .insert_source(socket_source, |stream, _, state| {
                if let Err(err) = state
                    .display_handle
                    .insert_client(stream, Arc::new(ClientState::default()))
                {
                    warn!(%err, "cannot add Wayland client");
                }
            })
            .map_err(|err| InitError::EventLoop(err.to_string()))?;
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
        TextInputManagerState::new::<Self>(&dh);
        InputMethodManagerState::new::<Self, _>(&dh, is_trusted);
        VirtualKeyboardManagerState::new::<Self, _>(&dh, is_trusted);
        IdleInhibitManagerState::new::<Self>(&dh);
        SecurityContextState::new::<Self, _>(&dh, is_trusted);
        AlphaModifierState::new::<Self>(&dh);
        ContentTypeState::new::<Self>(&dh);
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
            options: keyboard.options.clone(),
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
        dh.create_global::<Self, smithay::reexports::wayland_protocols::ext::workspace::v1::server::ext_workspace_manager_v1::ExtWorkspaceManagerV1, _>(1, ());
        let mut space = Space::default();
        space.map_output(&output, (0, 0));
        for extra in &extra_outputs {
            let _global = extra.output.create_global::<Self>(&dh);
            space.map_output(&extra.output, extra.output.current_location());
        }
        let usable_area = layer_map_for_output(&output).non_exclusive_zone();

        info!(socket = ?socket_name, "listening");

        Ok(Self {
            display_handle: dh,
            loop_handle,
            loop_signal,
            socket_name,
            clock,
            backend,
            config,
            output,
            extra_outputs,
            primary_lock_epoch: None,
            space,
            stack: Stack::default(),
            workspace_subscribers: Vec::new(),
            membership_subscribers: Vec::new(),
            unmapped: Vec::new(),
            popups: PopupManager::default(),
            focus: None,
            requested_layer: None,
            usable_area,
            lock: LockState::Unlocked,
            lock_epoch: 0,
            lock_surface: None,
            seat,
            cursor_status: CursorImageStatus::default_named(),
            dnd_icon: None,
            suppressed_keys: Vec::new(),
            idle_inhibitors: HashSet::new(),
            needs_redraw: true,
            primary_dirty: false,
            drag_snap: None,
            snap_preview_paint: crate::render::PreviewPaint::default(),
            native_cursor_paint: crate::render::CursorPaint::default(),
            compositor_state,
            xdg_shell_state,
            layer_shell_state,
            shm_state,
            dmabuf_state: DmabufState::new(),
            dmabuf_global: None,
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
        })
    }

    pub fn outputs(&self) -> impl Iterator<Item = &Output> {
        std::iter::once(&self.output).chain(self.extra_outputs.iter().map(|extra| &extra.output))
    }

    pub fn fanout_redraw(&mut self) {
        if std::mem::take(&mut self.needs_redraw) {
            self.primary_dirty = true;
            for extra in &mut self.extra_outputs { extra.dirty = true; }
        }
    }

    /// Work done after every event-loop dispatch.
    pub fn refresh(&mut self) {
        self.space.refresh();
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
        if lock_surface_removed { self.needs_redraw = true; self.update_focus(); self.refresh_workspace_pointer(); }
        for output in self.outputs() { layer_map_for_output(output).cleanup(); }
        self.fanout_redraw();
        self.foreign_toplevel_state.cleanup_closed_handles();
        self.refresh_workspace_subscribers();
        self.membership_subscribers.retain(|manager| smithay::reexports::wayland_server::Resource::is_alive(manager));
        if let Err(err) = self.display_handle.flush_clients() {
            warn!(%err, "cannot flush clients");
        }
    }
}
