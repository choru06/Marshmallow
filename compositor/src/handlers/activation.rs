// SPDX-License-Identifier: GPL-3.0-or-later
//! Activation authority comes from input the compositor actually delivered.

use std::time::Instant;

use smithay::{
    backend::renderer::utils::with_renderer_surface_state,
    delegate_xdg_activation,
    desktop::{layer_map_for_output, WindowSurfaceType},
    input::Seat,
    reexports::wayland_server::{protocol::wl_surface::WlSurface, Resource},
    utils::Serial,
    wayland::{
        seat::WaylandFocus,
        xdg_activation::{XdgActivationHandler, XdgActivationState, XdgActivationToken, XdgActivationTokenData},
    },
};
use tracing::debug;

use crate::{activation::{FocusSources, InputKind}, state::State};

impl State {
    /// Canonical mapped window or layer containing an input surface. Popups
    /// and subsurfaces share the authority of their own root, not other windows
    /// of the same client.
    fn activation_source(&self, surface: &WlSurface) -> Option<WlSurface> {
        if !surface.is_alive() {
            return None;
        }
        for window in self.stack.visible_bottom_to_top() {
            if self.space.element_location(window).is_none() {
                continue;
            }
            let mut contains = false;
            window.with_surfaces(|candidate, _| contains |= candidate == surface);
            if contains {
                return window.wl_surface().map(|root| root.into_owned());
            }
        }
        // Input hit testing and layer focus already follow the surface's
        // output. Authority must use the same complete output topology.
        self.outputs().find_map(|output| {
            let map = layer_map_for_output(output);
            let layer = map.layer_for_surface(surface, WindowSurfaceType::ALL)?;
            with_renderer_surface_state(layer.wl_surface(), |state| state.buffer().is_some())
                .unwrap_or(false)
                .then(|| layer.wl_surface().clone())
        })
    }

    /// Called only after the normal input path delivered a press. Compositor
    /// shortcuts, enter events, and requests from clients are not input proof.
    pub(crate) fn record_activation_input(&mut self, kind: InputKind, serial: Serial, surface: &WlSurface) {
        if self.lock.is_locked() {
            return;
        }
        let Some(source) = self.activation_source(surface) else { return; };
        let Some(client) = surface.client() else { return; };
        if source.client().map_or(true, |owner| owner.id() != client.id()) {
            return;
        }
        self.activation_ledger.observe(kind, serial.into(), client.id(), source, Instant::now());
    }

    fn activation_focus_sources(&self) -> FocusSources<WlSurface> {
        let keyboard = self.seat.get_keyboard().and_then(|keyboard| keyboard.current_focus())
            .and_then(|surface| self.activation_source(&surface));
        let pointer = self.seat.get_pointer().and_then(|pointer| pointer.current_focus())
            .and_then(|surface| self.activation_source(&surface));
        let touch = self.seat.get_touch().and_then(|touch| touch.grab_start_data())
            .and_then(|grab| grab.focus)
            .and_then(|(surface, _)| self.activation_source(&surface))
            // A toolkit can request activation when the finger is released.
            // A normal tap leaves keyboard focus on that same window or panel.
            .or_else(|| keyboard.clone());
        FocusSources { keyboard, pointer, touch }
    }

    pub(crate) fn record_popup_input(&mut self, kind: InputKind, serial: Serial, surface: &WlSurface) {
        if self.lock.is_locked() { return; }
        let Some(source) = self.activation_source(surface) else { return; };
        let Some(client) = surface.client() else { return; };
        if source.client().map_or(true, |owner| owner.id() != client.id()) { return; }
        self.activation_ledger.observe_popup(kind, serial.into(), client.id(), source, Instant::now());
    }

    /// An exact recent press on this root (including one delivered through an
    /// existing popup grab) authorizes a popup grab; it never mints a token.
    pub(crate) fn popup_input_authorized(&self, serial: Serial, root: &WlSurface) -> bool {
        let Some(client) = root.client() else { return false; };
        self.activation_ledger.authorizes_popup(
            serial.into(), &client.id(), root, &self.activation_focus_sources(), Instant::now(),
        )
    }

    /// Revoke pre-lock or pre-host-focus-loss authority immediately. Clearing
    /// both stores also prevents tokens from reappearing after an unlock.
    pub(crate) fn invalidate_activation_tokens(&mut self) {
        self.activation_ledger.clear();
        self.xdg_activation_state.retain_tokens(|_, _| false);
    }

    /// Bound Smithay's token storage to the approved ledger and remove expired
    /// grants even if a client never uses or destroys its token object.
    pub(crate) fn refresh_activation_tokens(&mut self) {
        if self.lock.is_locked() {
            self.invalidate_activation_tokens();
            return;
        }
        self.activation_ledger.expire(Instant::now());
        let ledger = &self.activation_ledger;
        self.xdg_activation_state.retain_tokens(|token, _| ledger.contains(token));
    }
}

impl XdgActivationHandler for State {
    fn activation_state(&mut self) -> &mut XdgActivationState {
        &mut self.xdg_activation_state
    }

    fn token_created(&mut self, token: XdgActivationToken, data: XdgActivationTokenData) -> bool {
        self.refresh_activation_tokens();
        if self.lock.is_locked() {
            return false;
        }
        let Some((serial, seat)) = data.serial.as_ref() else { return false; };
        let Some(issuer) = data.client_id.as_ref() else { return false; };
        if Seat::<State>::from_resource(seat).as_ref() != Some(&self.seat) {
            return false;
        }
        let source = if let Some(surface) = data.surface.as_ref() {
            if surface.client().map_or(true, |client| &client.id() != issuer) {
                return false;
            }
            let Some(source) = self.activation_source(surface) else { return false; };
            Some(source)
        } else {
            None
        };
        let focus = self.activation_focus_sources();
        self.activation_ledger.issue(token, (*serial).into(), issuer, source.as_ref(), &focus, Instant::now())
    }

    fn request_activation(&mut self, token: XdgActivationToken, _data: XdgActivationTokenData, surface: WlSurface) {
        // Smithay 0.7 deliberately keeps tokens until the compositor removes
        // them. Remove before checking the target so every attempt is one-use.
        let known = self.xdg_activation_state.remove_token(&token);
        let authorized = self.activation_ledger.consume(&token, Instant::now());
        if !known || !authorized || self.lock.is_locked() || !surface.is_alive() {
            debug!("activation request has no current input authority");
            return;
        }
        if let Some(window) = self.window_for_surface(&surface) {
            self.activate_window(&window);
        }
    }
}

delegate_xdg_activation!(State);
