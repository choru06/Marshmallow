// SPDX-License-Identifier: GPL-3.0-or-later
//! xdg-shell and xdg-decoration.
//
// Adapted from Smithay's smallvil `handlers/xdg_shell.rs` and anvil
// `shell/xdg.rs` / `state.rs` (MIT); see PROVENANCE.md.

use smithay::{
    backend::renderer::utils::with_renderer_surface_state,
    delegate_xdg_decoration, delegate_xdg_shell,
    desktop::{
        find_popup_root_surface, PopupKeyboardGrab, PopupKind, PopupManager, PopupPointerGrab, Window,
    },
    input::{pointer::Focus, Seat},
    output::Output,
    reexports::{
        wayland_protocols::xdg::{
            decoration::zv1::server::zxdg_toplevel_decoration_v1::Mode as DecorationMode,
            shell::server::xdg_toplevel,
        },
        wayland_server::protocol::{wl_output::WlOutput, wl_seat, wl_surface::WlSurface},
    },
    utils::Serial,
    wayland::{
        compositor::with_states,
        seat::WaylandFocus,
        shell::xdg::{
            decoration::XdgDecorationHandler, PopupSurface, PositionerState, ToplevelSurface,
            XdgShellHandler, XdgShellState,
        },
    },
};
use std::sync::Mutex;

use tracing::warn;

use crate::{
    grabs::{self, ResizeStart},
    state::State,
    shell::{ssd_client_rect, window_is_fullscreen, window_is_maximized},
    wm::geometry::Edges,
};

impl XdgShellHandler for State {
    fn xdg_shell_state(&mut self) -> &mut XdgShellState {
        &mut self.xdg_shell_state
    }

    fn new_toplevel(&mut self, surface: ToplevelSurface) {
        let window = Window::new_wayland_window(surface.clone());
        // Choose the output now so the bounds, an early maximize or
        // fullscreen request and the final placement all use the same one.
        self.remember_new_window_output(&window);
        // Advertised with the initial configure so clients never open oversized.
        let bounds = self.toplevel_bounds(&window);
        surface.with_pending_state(|state| {
            state.bounds = Some(bounds);
            // Smithay's default also includes WindowMenu, which we do not implement.
            state.capabilities.replace([
                xdg_toplevel::WmCapabilities::Maximize,
                xdg_toplevel::WmCapabilities::Fullscreen,
                xdg_toplevel::WmCapabilities::Minimize,
            ]);
        });
        // Mapped on the first commit with a buffer (see `handle_xdg_commit`).
        self.unmapped.push(window);
    }

    fn toplevel_destroyed(&mut self, surface: ToplevelSurface) {
        if let Some(window) = self.window_for_surface(surface.wl_surface()) {
            self.remove_window(&window);
        }
    }

    fn parent_changed(&mut self, surface: ToplevelSurface) {
        if let Some(window) = self.window_for_surface(surface.wl_surface()) {
            // A dialog set up before its first configure opens next to its
            // parent rather than where the pointer happens to be.
            if !surface.is_initial_configure_sent() && self.unmapped.contains(&window) {
                self.remember_new_window_output(&window);
                let bounds = self.toplevel_bounds(&window);
                surface.with_pending_state(|state| state.bounds = Some(bounds));
            }
            self.toplevel_parent_changed(&window);
        }
    }

    fn new_popup(&mut self, surface: PopupSurface, _positioner: PositionerState) {
        self.initialize_popup_lifecycle(&surface);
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
            self.deny_popup_grab(&surface);
            return;
        };
        self.refresh_popup_grab();
        if !self.popup_grab_allowed(&surface, &seat, serial) {
            self.deny_popup_grab(&surface);
            return;
        }
        let kind = PopupKind::Xdg(surface.clone());
        let Ok(root) = find_popup_root_surface(&kind) else {
            self.deny_popup_grab(&surface);
            return;
        };
        // Validation above ran before PopupManager mutates the shared nested
        // grab stack. Being mapped (or merely knowing a serial) is not authority.
        let Ok(grab) = self.popups.grab_popup(root, kind, &seat, serial) else {
            return;
        };
        let keyboard = seat.get_keyboard();
        // Replacing PopupPointerGrab invokes its unset hook, which can revoke
        // a matching keyboard grab. Retire the old keyboard grab first and
        // install the new one last, including when nested menus reuse a serial.
        if let Some(keyboard) = &keyboard {
            if keyboard.is_grabbed() { keyboard.unset_grab(self); }
        }
        if let Some(pointer) = seat.get_pointer() {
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
        } else if let Some(start) = grabs::client_touch_grab_start(self, &seat, surface.wl_surface(), serial) {
            self.start_touch_move(&seat, window, start, serial);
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
        } else if let Some(start) = grabs::client_touch_grab_start(self, &seat, surface.wl_surface(), serial) {
            self.start_touch_resize(&seat, window, edges, start, serial);
        }
    }

    fn maximize_request(&mut self, surface: ToplevelSurface) {
        match self.window_for_surface(surface.wl_surface()) {
            Some(window) if self.stack.contains(&window) => self.set_maximized(&window, true),
            _ => {
                let size = self.window_for_surface(surface.wl_surface())
                    .map(|window| ssd_client_rect(&window, self.window_usable_area(&window), window_is_fullscreen(&window)).size)
                    .unwrap_or_else(|| self.usable_area().size);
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

    fn fullscreen_request(&mut self, surface: ToplevelSurface, output: Option<WlOutput>) {
        // A client may name the output; an unknown or unmapped one is ignored.
        let output = output.as_ref().and_then(Output::from_resource)
            .filter(|output| self.space.output_geometry(output).is_some());
        match self.window_for_surface(surface.wl_surface()) {
            Some(window) if self.stack.contains(&window) => self.set_fullscreen_on(&window, true, output.as_ref()),
            _ => {
                let window = self.window_for_surface(surface.wl_surface());
                if let (Some(window), Some(output)) = (&window, &output) {
                    self.remember_window_output(window, output);
                }
                let size = window
                    .map_or_else(|| self.output_geometry().size, |window| self.window_output_geometry(&window).size);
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
        self.renegotiate_decoration(&surface);
    }

    fn app_id_changed(&mut self, surface: ToplevelSurface) {
        if let Some(window) = self.window_for_surface(surface.wl_surface()) {
            self.refresh_toplevel_info(&window);
        }
        self.renegotiate_decoration(&surface);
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
    /// A hidden, removed or unfocused parent must not keep an invisible popup
    /// in charge of input. Release the grab (keyboard before draining pointer
    /// buttons, so Smithay's pointer unset hook cannot restore focus to the
    /// disappearing parent), then remove the root's remaining popup tree.
    pub(crate) fn dismiss_root_popups(&mut self, root: &WlSurface) {
        let owns_popup = self.popup_grab.as_ref().is_some_and(|grab| {
            grab.keyboard_grab_start_data().focus.as_ref() == Some(root)
        });
        if owns_popup {
            self.dismiss_popup_grab();
        }
        let popups: Vec<_> = PopupManager::popups_for_surface(root).collect();
        if !popups.is_empty() {
            self.needs_redraw = true;
        }
        for (popup, _) in popups {
            let _ = PopupManager::dismiss_popup(root, &popup);
        }
    }

    /// Maximum toplevel size sent as `xdg_toplevel.configure_bounds`: the
    /// usable area of the output the window is on or opens on.
    fn toplevel_bounds(&self, window: &Window) -> smithay::utils::Size<i32, smithay::utils::Logical> {
        let size = self.window_usable_area(window).size;
        (size.w.max(1), size.h.max(1)).into()
    }

    fn window_toplevel_bounds(&self, window: &Window) -> smithay::utils::Size<i32, smithay::utils::Logical> {
        ssd_client_rect(window, smithay::utils::Rectangle::new((0, 0).into(), self.toplevel_bounds(window)), false).size
    }

    /// Re-advertise `configure_bounds` after the usable output area changed.
    pub(crate) fn refresh_toplevel_bounds(&mut self) {
        let windows: Vec<Window> = self
            .stack
            .all()
            .chain(self.unmapped.iter())
            .cloned()
            .collect();
        for window in windows {
            let Some(toplevel) = window.toplevel() else { continue; };
            let bounds = self.window_toplevel_bounds(&window);
            let changed = toplevel.with_pending_state(|state| {
                let changed = state.bounds != Some(bounds);
                state.bounds = Some(bounds);
                changed
            });
            if changed && toplevel.is_initial_configure_sent() {
                toplevel.send_pending_configure();
            }
        }
    }

    /// Decoration mode becomes current with an acknowledged surface commit.
    /// Initial maximized clients may only negotiate SSD after their first
    /// configure, so refresh their client size before mapping the first buffer.
    pub(crate) fn refresh_unmapped_ssd_geometry(&self, window: &Window) {
        let changed_mode = crate::shell::record_committed_ssd_mode(window);
        // An always-CSD window keeps its original configure transaction.
        // A formerly SSD window must release its previously reserved chrome.
        if !crate::ssd::window_has_ssd(window, false) && !changed_mode { return; }
        let Some(toplevel) = window.toplevel() else { return; };
        let fullscreen = window_is_fullscreen(window);
        let bounds = self.window_toplevel_bounds(window);
        let size = if fullscreen { Some(self.window_output_geometry(window).size) }
            else if window_is_maximized(window) { Some(ssd_client_rect(window, self.window_usable_area(window), false).size) }
            else { None };
        let changed = toplevel.with_pending_state(|state| {
            let changed = state.bounds != Some(bounds) || size.is_some_and(|size| state.size != Some(size));
            state.bounds = Some(bounds);
            if size.is_some() { state.size = size; }
            changed
        });
        if changed && toplevel.is_initial_configure_sent() { toplevel.send_pending_configure(); }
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
                let effect = crate::shell::capture_initial_window_rule(
                    &window, &self.config.window_rules,
                );
                if effect.floating.is_some() || effect.fullscreen.is_some()
                    || effect.maximized.is_some() || effect.size.is_some()
                {
                    use crate::window_rules::InitialMode;
                    let fullscreen_size = self.window_output_geometry(&window).size;
                    let maximized_size = ssd_client_rect(&window, self.window_usable_area(&window), false).size;
                    toplevel.with_pending_state(|state| {
                        let client_maximized = state.states.contains(xdg_toplevel::State::Maximized);
                        let client_fullscreen = state.states.contains(xdg_toplevel::State::Fullscreen);
                        let mode = effect.initial_mode(client_maximized, client_fullscreen);
                        state.states.unset(xdg_toplevel::State::Fullscreen);
                        state.states.unset(xdg_toplevel::State::Maximized);
                        match mode {
                            InitialMode::Fullscreen => {
                                state.states.set(xdg_toplevel::State::Fullscreen);
                                state.size = Some(fullscreen_size);
                            }
                            InitialMode::Maximized => {
                                state.states.set(xdg_toplevel::State::Maximized);
                                state.size = Some(maximized_size);
                            }
                            InitialMode::Normal => {
                                if let Some((w, h)) = effect.size {
                                    state.size = Some((w, h).into());
                                } else if client_maximized || client_fullscreen {
                                    // The size belonged to a superseded mode.
                                    state.size = None;
                                }
                            }
                        }
                    });
                }
                toplevel.send_configure();
            } else {
                self.refresh_unmapped_ssd_geometry(&window);
                if has_buffer(surface) { self.map_window(window); }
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
                self.reconcile_committed_decoration(&window);
                self.reconcile_committed_snap_limits(&window);
                self.auto_layout_hints_changed(&window);
            }
            return;
        }

        if let Some(PopupKind::Xdg(popup)) = self.popups.find_popup(surface) {
            // A layer popup can still be in PopupManager's parentless queue
            // when a grab is denied. Its later commit must not revive it.
            if self.popup_grab_was_denied(&popup) { return; }
            if self.dismiss_unmapped_popup(&popup) { return; }
            if !popup.is_initial_configure_sent() {
                // Layer-shell parents are assigned after get_popup, so their
                // first usable constraint rectangle exists only at commit.
                self.unconstrain_popup(&popup);
                super::set_tree_scale(surface, self.fractional_scale_for_surface(surface));
                if let Err(err) = popup.send_configure() {
                    warn!(%err, "initial popup configure failed");
                }
            }
        }
    }

}

fn has_buffer(surface: &WlSurface) -> bool {
    with_renderer_surface_state(surface, |state| state.buffer().is_some()).unwrap_or(false)
}

/// The mode a client last asked for with `zxdg_toplevel_decoration_v1.set_mode`.
/// `None` until it asks, and again after `unset_mode` or a fresh decoration object.
#[derive(Default)]
struct RequestedDecoration(Mutex<Option<DecorationMode>>);

fn set_requested_decoration(toplevel: &ToplevelSurface, mode: Option<DecorationMode>) {
    with_states(toplevel.wl_surface(), |states| {
        states.data_map.insert_if_missing_threadsafe(RequestedDecoration::default);
        if let Some(requested) = states.data_map.get::<RequestedDecoration>() {
            *requested.0.lock().unwrap_or_else(|poisoned| poisoned.into_inner()) = mode;
        }
    });
}

fn requested_decoration(toplevel: &ToplevelSurface) -> Option<DecorationMode> {
    with_states(toplevel.wl_surface(), |states| {
        states.data_map.get::<RequestedDecoration>()
            .and_then(|requested| *requested.0.lock().unwrap_or_else(|poisoned| poisoned.into_inner()))
    })
}

impl XdgDecorationHandler for State {
    // The client's request wins unless `[appearance] decoration_mode` forces a
    // mode or a `[[window_rule]]` matches; with no request the configured
    // preference (client-side by default) answers.
    fn new_decoration(&mut self, toplevel: ToplevelSurface) {
        set_requested_decoration(&toplevel, None);
        let mode = self.decoration_mode_for_toplevel(&toplevel);
        toplevel.with_pending_state(|state| state.decoration_mode = Some(mode));
    }

    fn request_mode(&mut self, toplevel: ToplevelSurface, mode: DecorationMode) {
        set_requested_decoration(&toplevel, Some(mode));
        self.answer_decoration(&toplevel);
    }

    fn unset_mode(&mut self, toplevel: ToplevelSurface) {
        set_requested_decoration(&toplevel, None);
        self.answer_decoration(&toplevel);
    }
}
delegate_xdg_decoration!(State);

impl State {
    /// Recompute the mode after `set_mode`/`unset_mode` and send it once the
    /// initial configure is out (before that, the initial configure carries it).
    fn answer_decoration(&mut self, toplevel: &ToplevelSurface) {
        let mode = self.decoration_mode_for_toplevel(toplevel);
        toplevel.with_pending_state(|state| state.decoration_mode = Some(mode));
        if toplevel.is_initial_configure_sent() {
            toplevel.send_pending_configure();
        }
    }

    fn preference_mode(server_side: bool) -> DecorationMode {
        if server_side { DecorationMode::ServerSide } else { DecorationMode::ClientSide }
    }

    /// A matching `[[window_rule]] decoration_mode` is enforced; otherwise the
    /// client's request wins unless `[appearance] decoration_mode` is forced.
    pub(crate) fn decoration_mode_for_toplevel(&self, toplevel: &ToplevelSurface) -> DecorationMode {
        let (title, app_id) = crate::shell::surface_title_and_app_id(toplevel.wl_surface());
        let effect = crate::window_rules::evaluate_rules(
            &self.config.window_rules,
            (!app_id.is_empty()).then_some(app_id.as_str()),
            (!title.is_empty()).then_some(title.as_str()),
        );
        let requested = requested_decoration(toplevel).map(|mode| mode == DecorationMode::ServerSide);
        Self::preference_mode(crate::focus_ring::DecorationPreference::resolve_server_side(
            effect.decoration_mode,
            self.config.appearance.decoration_mode,
            requested,
        ))
    }

    /// Re-evaluate one toplevel that already negotiated xdg-decoration (its
    /// app_id or title may have arrived after `new_decoration`).
    fn renegotiate_decoration(&mut self, toplevel: &ToplevelSurface) {
        let mode = self.decoration_mode_for_toplevel(toplevel);
        let changed = toplevel.with_pending_state(|state| {
            if state.decoration_mode.is_none() || state.decoration_mode == Some(mode) {
                return false;
            }
            state.decoration_mode = Some(mode);
            true
        });
        if changed && toplevel.is_initial_configure_sent() {
            toplevel.send_pending_configure();
        }
    }

    /// Re-negotiate decorations for live toplevels that own a decoration object.
    pub(crate) fn refresh_decoration_modes(&mut self) {
        let toplevels: Vec<ToplevelSurface> = self
            .stack
            .all()
            .chain(self.unmapped.iter())
            .filter_map(|window| window.toplevel().cloned())
            .collect();
        for toplevel in toplevels {
            self.renegotiate_decoration(&toplevel);
        }
    }
}

#[cfg(test)]
#[path = "xdg_tests.rs"]
mod tests;

#[cfg(test)]
#[path = "xdg/popup_tests.rs"]
mod popup_tests;
