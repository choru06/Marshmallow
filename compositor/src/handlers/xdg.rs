// SPDX-License-Identifier: GPL-3.0-or-later
//! xdg-shell, xdg-decoration and xdg-activation.
//
// Adapted from Smithay's smallvil `handlers/xdg_shell.rs` and anvil
// `shell/xdg.rs` / `state.rs` (MIT); see PROVENANCE.md.

use smithay::{
    backend::renderer::utils::with_renderer_surface_state,
    delegate_xdg_activation, delegate_xdg_decoration, delegate_xdg_shell,
    desktop::{
        find_popup_root_surface, get_popup_toplevel_coords, PopupKeyboardGrab, PopupKind,
        PopupPointerGrab, PopupUngrabStrategy, Window,
    },
    input::{pointer::Focus, Seat},
    reexports::{
        wayland_protocols::xdg::{
            decoration::zv1::server::zxdg_toplevel_decoration_v1::Mode as DecorationMode,
            shell::server::xdg_toplevel,
        },
        wayland_server::protocol::{wl_output::WlOutput, wl_seat, wl_surface::WlSurface},
    },
    utils::Serial,
    wayland::{
        seat::WaylandFocus,
        shell::xdg::{
            decoration::XdgDecorationHandler, PopupSurface, PositionerState, ToplevelSurface,
            XdgShellHandler, XdgShellState,
        },
        xdg_activation::{
            XdgActivationHandler, XdgActivationState, XdgActivationToken, XdgActivationTokenData,
        },
    },
};
use tracing::{debug, warn};

use crate::{
    grabs::{self, ResizeStart},
    state::State,
    wm::geometry::Edges,
};

/// Activation tokens older than this are ignored (focus-stealing prevention).
const ACTIVATION_TOKEN_MAX_AGE_SECS: u64 = 10;

impl XdgShellHandler for State {
    fn xdg_shell_state(&mut self) -> &mut XdgShellState {
        &mut self.xdg_shell_state
    }

    fn new_toplevel(&mut self, surface: ToplevelSurface) {
        // Mapped on the first commit with a buffer (see `handle_xdg_commit`).
        self.unmapped.push(Window::new_wayland_window(surface));
    }

    fn toplevel_destroyed(&mut self, surface: ToplevelSurface) {
        if let Some(window) = self.window_for_surface(surface.wl_surface()) {
            self.remove_window(&window);
        }
    }

    fn new_popup(&mut self, surface: PopupSurface, _positioner: PositionerState) {
        self.unconstrain_popup(&surface);
        if let Err(err) = self.popups.track_popup(PopupKind::Xdg(surface)) {
            warn!(%err, "cannot track popup");
        }
    }

    fn reposition_request(&mut self, surface: PopupSurface, positioner: PositionerState, token: u32) {
        surface.with_pending_state(|state| {
            state.geometry = positioner.get_geometry();
            state.positioner = positioner;
        });
        self.unconstrain_popup(&surface);
        surface.send_repositioned(token);
    }

    fn grab(&mut self, surface: PopupSurface, seat: wl_seat::WlSeat, serial: Serial) {
        let Some(seat) = Seat::<State>::from_resource(&seat) else {
            return;
        };
        let kind = PopupKind::Xdg(surface);
        let Ok(root) = find_popup_root_surface(&kind) else {
            return;
        };
        if self.surface_geometry(&root).is_none() {
            return;
        }
        let Ok(mut grab) = self.popups.grab_popup(root, kind, &seat, serial) else {
            return;
        };
        if let Some(keyboard) = seat.get_keyboard() {
            if keyboard.is_grabbed()
                && !(keyboard.has_grab(serial)
                    || keyboard.has_grab(grab.previous_serial().unwrap_or(serial)))
            {
                grab.ungrab(PopupUngrabStrategy::All);
                return;
            }
            keyboard.set_focus(self, grab.current_grab(), serial);
            keyboard.set_grab(self, PopupKeyboardGrab::new(&grab), serial);
        }
        if let Some(pointer) = seat.get_pointer() {
            if pointer.is_grabbed()
                && !(pointer.has_grab(serial)
                    || pointer.has_grab(grab.previous_serial().unwrap_or_else(|| grab.serial())))
            {
                grab.ungrab(PopupUngrabStrategy::All);
                return;
            }
            pointer.set_grab(self, PopupPointerGrab::new(&grab), serial, Focus::Keep);
        }
    }

    fn move_request(&mut self, surface: ToplevelSurface, seat: wl_seat::WlSeat, serial: Serial) {
        let Some(seat) = Seat::<State>::from_resource(&seat) else {
            return;
        };
        let Some(window) = self.window_for_surface(surface.wl_surface()) else {
            return;
        };
        if let Some(start) = grabs::client_grab_start(&seat, surface.wl_surface(), serial) {
            self.start_move(&seat, window, start, serial);
        } else {
            self.start_touch_window(&seat, window, serial, None);
        }
    }

    fn resize_request(
        &mut self,
        surface: ToplevelSurface,
        seat: wl_seat::WlSeat,
        serial: Serial,
        edges: xdg_toplevel::ResizeEdge,
    ) {
        let Some(seat) = Seat::<State>::from_resource(&seat) else {
            return;
        };
        let Some(window) = self.window_for_surface(surface.wl_surface()) else {
            return;
        };
        let Some(edges) = edges_from_xdg(edges) else {
            return;
        };
        if let Some(start) = grabs::client_grab_start(&seat, surface.wl_surface(), serial) {
            self.start_resize(&seat, ResizeStart { window, edges, start }, serial);
        } else {
            self.start_touch_window(&seat, window, serial, Some(edges));
        }
    }

    fn maximize_request(&mut self, surface: ToplevelSurface) {
        match self.window_for_surface(surface.wl_surface()) {
            Some(window) if self.stack.contains(&window) => self.set_maximized(&window, true),
            _ => {
                let size = self.usable_area().size;
                surface.with_pending_state(|state| {
                    state.states.set(xdg_toplevel::State::Maximized);
                    state.size = Some(size);
                });
                if surface.is_initial_configure_sent() {
                    surface.send_pending_configure();
                }
            }
        }
    }

    fn unmaximize_request(&mut self, surface: ToplevelSurface) {
        match self.window_for_surface(surface.wl_surface()) {
            Some(window) if self.stack.contains(&window) => self.set_maximized(&window, false),
            _ => {
                surface.with_pending_state(|state| {
                    state.states.unset(xdg_toplevel::State::Maximized);
                    state.size = None;
                });
                if surface.is_initial_configure_sent() {
                    surface.send_pending_configure();
                }
            }
        }
    }

    fn fullscreen_request(&mut self, surface: ToplevelSurface, _output: Option<WlOutput>) {
        // Stage 0 has exactly one output, so the requested output is irrelevant.
        match self.window_for_surface(surface.wl_surface()) {
            Some(window) if self.stack.contains(&window) => self.set_fullscreen(&window, true),
            _ => {
                let size = self.output_geometry().size;
                surface.with_pending_state(|state| {
                    state.states.set(xdg_toplevel::State::Fullscreen);
                    state.size = Some(size);
                });
                if surface.is_initial_configure_sent() {
                    surface.send_pending_configure();
                }
            }
        }
    }

    fn unfullscreen_request(&mut self, surface: ToplevelSurface) {
        match self.window_for_surface(surface.wl_surface()) {
            Some(window) if self.stack.contains(&window) => self.set_fullscreen(&window, false),
            _ => {
                surface.with_pending_state(|state| {
                    state.states.unset(xdg_toplevel::State::Fullscreen);
                    state.size = None;
                });
                if surface.is_initial_configure_sent() {
                    surface.send_pending_configure();
                }
            }
        }
    }

    fn minimize_request(&mut self, surface: ToplevelSurface) {
        if let Some(window) = self.window_for_surface(surface.wl_surface()) {
            self.minimize(&window);
        }
    }

    fn title_changed(&mut self, surface: ToplevelSurface) {
        if let Some(window) = self.window_for_surface(surface.wl_surface()) {
            self.refresh_toplevel_info(&window);
        }
    }

    fn app_id_changed(&mut self, surface: ToplevelSurface) {
        if let Some(window) = self.window_for_surface(surface.wl_surface()) {
            self.refresh_toplevel_info(&window);
        }
    }
}
delegate_xdg_shell!(State);

fn edges_from_xdg(edges: xdg_toplevel::ResizeEdge) -> Option<Edges> {
    use xdg_toplevel::ResizeEdge as E;
    let (top, bottom, left, right) = match edges {
        E::Top => (true, false, false, false),
        E::Bottom => (false, true, false, false),
        E::Left => (false, false, true, false),
        E::Right => (false, false, false, true),
        E::TopLeft => (true, false, true, false),
        E::TopRight => (true, false, false, true),
        E::BottomLeft => (false, true, true, false),
        E::BottomRight => (false, true, false, true),
        _ => return None,
    };
    Some(Edges {
        top,
        bottom,
        left,
        right,
    })
}

impl State {
    /// Initial configure, mapping and unmapping of toplevels; popup configure.
    pub fn handle_xdg_commit(&mut self, surface: &WlSurface) {
        let unmapped = self
            .unmapped
            .iter()
            .find(|window| window.wl_surface().as_deref() == Some(surface))
            .cloned();
        if let Some(window) = unmapped {
            let Some(toplevel) = window.toplevel() else {
                return;
            };
            if !toplevel.is_initial_configure_sent() {
                toplevel.send_configure();
            } else if has_buffer(surface) {
                self.map_window(window);
            }
            return;
        }

        let mapped = self
            .stack
            .all()
            .find(|window| window.wl_surface().as_deref() == Some(surface))
            .cloned();
        if let Some(window) = mapped {
            if !has_buffer(surface) {
                self.unmap_window(&window);
            }
            return;
        }

        if let Some(PopupKind::Xdg(popup)) = self.popups.find_popup(surface) {
            if !popup.is_initial_configure_sent() {
                if let Err(err) = popup.send_configure() {
                    warn!(%err, "initial popup configure failed");
                }
            }
        }
    }

    fn unconstrain_popup(&self, popup: &PopupSurface) {
        let kind = PopupKind::Xdg(popup.clone());
        let Ok(root) = find_popup_root_surface(&kind) else {
            return;
        };
        let Some(parent_geometry) = self.surface_geometry(&root) else {
            return;
        };
        // The positioner works relative to the parent; keep popups on the output.
        let mut target = self.output_geometry();
        target.loc -= get_popup_toplevel_coords(&kind);
        target.loc -= parent_geometry.loc;
        popup.with_pending_state(|state| {
            state.geometry = state.positioner.get_unconstrained_geometry(target);
        });
    }
}

fn has_buffer(surface: &WlSurface) -> bool {
    with_renderer_surface_state(surface, |state| state.buffer().is_some()).unwrap_or(false)
}

impl XdgDecorationHandler for State {
    // The shell will draw decorations itself in stage 5; until then every
    // client decorates itself.
    fn new_decoration(&mut self, toplevel: ToplevelSurface) {
        toplevel.with_pending_state(|state| state.decoration_mode = Some(DecorationMode::ClientSide));
    }

    fn request_mode(&mut self, toplevel: ToplevelSurface, _mode: DecorationMode) {
        self.new_decoration(toplevel.clone());
        if toplevel.is_initial_configure_sent() {
            toplevel.send_pending_configure();
        }
    }

    fn unset_mode(&mut self, toplevel: ToplevelSurface) {
        self.request_mode(toplevel, DecorationMode::ClientSide);
    }
}
delegate_xdg_decoration!(State);

impl XdgActivationHandler for State {
    fn activation_state(&mut self) -> &mut XdgActivationState {
        &mut self.xdg_activation_state
    }

    fn token_created(&mut self, _token: XdgActivationToken, data: XdgActivationTokenData) -> bool {
        // Only tokens tied to a recent input event of the focused client are valid.
        let Some((serial, seat)) = data.serial else {
            return false;
        };
        let Some(keyboard) = self.seat.get_keyboard() else {
            return false;
        };
        Seat::from_resource(&seat).as_ref() == Some(&self.seat)
            && keyboard
                .last_enter()
                .is_some_and(|last_enter| serial.is_no_older_than(&last_enter))
    }

    fn request_activation(&mut self, _token: XdgActivationToken, data: XdgActivationTokenData, surface: WlSurface) {
        if data.timestamp.elapsed().as_secs() >= ACTIVATION_TOKEN_MAX_AGE_SECS {
            debug!("ignoring stale activation token");
            return;
        }
        if let Some(window) = self.window_for_surface(&surface) {
            self.activate_window(&window);
        }
    }
}
delegate_xdg_activation!(State);
