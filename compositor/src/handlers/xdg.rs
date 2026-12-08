// SPDX-License-Identifier: GPL-3.0-or-later
//! xdg-shell and xdg-decoration.
//
// Adapted from Smithay's smallvil `handlers/xdg_shell.rs` and anvil
// `shell/xdg.rs` / `state.rs` (MIT); see PROVENANCE.md.

use smithay::{
    backend::renderer::utils::with_renderer_surface_state,
    delegate_xdg_decoration, delegate_xdg_shell,
    desktop::{
        find_popup_root_surface, get_popup_toplevel_coords, layer_map_for_output, PopupKeyboardGrab, PopupKind,
        PopupManager, PopupPointerGrab, PopupUngrabStrategy, Window, WindowSurfaceType,
    },
    input::{pointer::{ClickGrab, Focus}, touch::TouchDownGrab, Seat},
    reexports::{
        wayland_protocols::xdg::{
            decoration::zv1::server::zxdg_toplevel_decoration_v1::Mode as DecorationMode,
            shell::server::xdg_toplevel,
        },
        wayland_server::{protocol::{wl_output::WlOutput, wl_seat, wl_surface::WlSurface}, Resource},
    },
    utils::{Serial, SERIAL_COUNTER},
    wayland::{
        seat::WaylandFocus,
        shell::{
            wlr_layer::KeyboardInteractivity,
            xdg::{
                decoration::XdgDecorationHandler, PopupSurface, PositionerState, ToplevelSurface,
                XdgShellHandler, XdgShellState,
            },
        },
    },
};
use tracing::warn;

use crate::{
    grabs::{self, ResizeStart},
    state::State,
    wm::{focus::FocusTarget, geometry::Edges},
};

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
        if self.lock.is_locked() {
            self.reject_popup_grab(&surface);
            return;
        }
        let Some(seat) = Seat::<State>::from_resource(&seat) else {
            self.reject_popup_grab(&surface);
            return;
        };
        let kind = PopupKind::Xdg(surface.clone());
        let Ok(root) = find_popup_root_surface(&kind) else {
            self.reject_popup_grab(&surface);
            return;
        };
        if seat != self.seat || self.surface_geometry(&root).is_none() {
            self.reject_popup_grab(&surface);
            return;
        }
        let blocked_by_layer = match &self.focus {
            Some(FocusTarget::Layer(focused)) if focused != &root => {
                layer_map_for_output(&self.output)
                    .layer_for_surface(focused, WindowSurfaceType::TOPLEVEL)
                    .is_some_and(|layer| layer.cached_state().keyboard_interactivity == KeyboardInteractivity::Exclusive)
            }
            _ => false,
        };
        if blocked_by_layer {
            self.reject_popup_grab(&surface);
            return;
        }

        let nested = self.popup_grab.as_ref().filter(|grab| !grab.has_ended())
            .filter(|grab| grab.current_grab() == surface.get_parent_surface());
        let inherited_trigger = nested.is_some_and(|grab| grab.serial() == serial);
        let is_nested = nested.is_some();
        let pointer = seat.get_pointer();
        let keyboard = seat.get_keyboard();
        let live_pointer = pointer.as_ref().and_then(|pointer| pointer.with_grab(|grab_serial, grab| {
            grab_serial == serial && grab.is::<ClickGrab<Self>>()
                && grab.start_data().focus.as_ref().is_some_and(|(focus, _)| self.surface_belongs_to_root(focus, &root))
        })).unwrap_or(false);
        let live_touch = seat.get_touch().and_then(|touch| touch.with_grab(|grab_serial, grab| {
            grab_serial == serial && grab.is::<TouchDownGrab<Self>>()
                && grab.start_data().focus.as_ref().is_some_and(|(focus, _)| self.surface_belongs_to_root(focus, &root))
        })).unwrap_or(false);
        let keyboard_available = keyboard.as_ref().and_then(|keyboard| keyboard.with_grab(|_, grab| {
            is_nested && grab.is::<PopupKeyboardGrab<Self>>()
        })).unwrap_or(true);
        let pointer_available = pointer.as_ref().and_then(|pointer| pointer.with_grab(|_, grab| {
            live_pointer || (is_nested && grab.is::<PopupPointerGrab<Self>>())
        })).unwrap_or(true);

        // Validate before PopupManager mutates the shared nested grab stack.
        // Being mapped (or merely knowing a serial) is not input authority.
        if !keyboard_available || !pointer_available
            || !(inherited_trigger || live_pointer || live_touch || self.popup_has_recorded_input(&root, serial))
        {
            self.reject_popup_grab(&surface);
            return;
        }
        let Ok(grab) = self.popups.grab_popup(root, kind, &seat, serial) else {
            return;
        };

        // Replacing PopupPointerGrab invokes its unset hook, which can revoke
        // a matching keyboard grab. Retire the old keyboard grab first and
        // install the new one last, including when nested menus reuse a serial.
        if let Some(keyboard) = &keyboard {
            if keyboard.is_grabbed() { keyboard.unset_grab(self); }
        }
        if let Some(pointer) = pointer {
            pointer.set_grab(self, PopupPointerGrab::new(&grab), serial, Focus::Keep);
        }
        if let Some(keyboard) = keyboard {
            keyboard.set_focus(self, grab.current_grab(), serial);
            keyboard.set_grab(self, PopupKeyboardGrab::new(&grab), serial);
        }
        self.popup_grab = Some(grab);
    }

    fn move_request(&mut self, surface: ToplevelSurface, seat: wl_seat::WlSeat, serial: Serial) {
        let Some(seat) = Seat::<State>::from_resource(&seat) else {
            return;
        };
        let Some(window) = self.window_for_surface(surface.wl_surface()) else {
            return;
        };
        if seat != self.seat || self.lock.is_locked()
            || !self.stack.is_visible(&window)
            || self.focused_window().as_ref() != Some(&window)
        {
            return;
        }
        if let Some(start) = grabs::client_grab_start(&seat, surface.wl_surface(), serial) {
            self.start_move(&seat, window, start, serial);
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
        if seat != self.seat || self.lock.is_locked()
            || !self.stack.is_visible(&window)
            || self.focused_window().as_ref() != Some(&window)
        {
            return;
        }
        let Some(edges) = edges_from_xdg(edges) else {
            return;
        };
        if let Some(start) = grabs::client_grab_start(&seat, surface.wl_surface(), serial) {
            self.start_resize(&seat, ResizeStart { window, edges, start }, serial);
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
    fn reject_popup_grab(&self, surface: &PopupSurface) {
        let kind = PopupKind::Xdg(surface.clone());
        if let Ok(root) = find_popup_root_surface(&kind) {
            // Sending popup_done alone leaves a tracked popup in the scene.
            // Remove only the rejected subtree, preserving its parent's grab.
            if root.is_alive() && PopupManager::popups_for_surface(&root)
                .any(|(popup, _)| popup.wl_surface() == surface.wl_surface())
                && PopupManager::dismiss_popup(&root, &kind).is_ok()
            {
                return;
            }
        }
        // A missing root or an as-yet-untracked popup still needs the refusal.
        surface.send_popup_done();
    }

    /// A hidden parent must not keep an invisible popup in charge of input.
    /// Release the keyboard before draining pointer buttons so Smithay's
    /// pointer unset hook cannot restore focus to the disappearing parent.
    pub(crate) fn dismiss_root_popups(&mut self, root: &WlSurface) {
        let owns_popup = self.popup_grab.as_ref().is_some_and(|grab| {
            grab.keyboard_grab_start_data().focus.as_ref() == Some(root)
        });
        if owns_popup {
            if let Some(mut grab) = self.popup_grab.take() {
                grab.ungrab(PopupUngrabStrategy::All);
            }
            if let Some(keyboard) = self.seat.get_keyboard() {
                let owns_grab = keyboard.with_grab(|_, grab| {
                    grab.is::<PopupKeyboardGrab<Self>>() && grab.start_data().focus.as_ref() == Some(root)
                }).unwrap_or(false);
                if owns_grab { keyboard.unset_grab(self); }
                // After dismissing, popup-tree lookup no longer recognizes a
                // descendant. Ownership of the removed grab is sufficient.
                if owns_grab || keyboard.current_focus().as_ref() == Some(root) {
                    keyboard.set_focus(self, None, SERIAL_COUNTER.next_serial());
                    self.focus = None;
                }
            }
            if let Some(pointer) = self.seat.get_pointer() {
                let start = pointer.with_grab(|_, grab| {
                    (grab.is::<PopupPointerGrab<Self>>()
                        && grab.start_data().focus.as_ref().is_some_and(|(focus, _)| focus == root))
                        .then(|| grab.start_data().clone())
                }).flatten();
                if let Some(start) = start {
                    let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
                    self.drain_pointer_grab(start, SERIAL_COUNTER.next_serial(), time);
                }
            }
        }
        let popups: Vec<_> = PopupManager::popups_for_surface(root).collect();
        for (popup, _) in popups {
            let _ = PopupManager::dismiss_popup(root, &popup);
        }
    }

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
            } else {
                self.reconcile_committed_snap_limits(&window);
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

#[cfg(test)]
#[path = "xdg/popup_tests.rs"]
mod popup_tests;
