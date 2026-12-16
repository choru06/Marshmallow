// SPDX-License-Identifier: GPL-3.0-or-later
//! ext-session-lock: the Marshmallow lock screen (`LockScreen.qml`).
//!
//! While locked only the lock surface is rendered, receives input and holds
//! keyboard focus. One lock object holds the session at a time: a second
//! lock gets `finished`, and only the holder may map lock surfaces or unlock,
//! after `locked` was sent. If the holding client dies the session stays
//! locked, as the protocol requires, and a new lock client can take over.

use smithay::{
    backend::renderer::utils::with_renderer_surface_state,
    desktop::PopupUngrabStrategy,
    input::pointer::{CursorImageStatus, MotionEvent},
    reexports::{
        wayland_protocols::ext::session_lock::v1::server::{
            ext_session_lock_manager_v1::ExtSessionLockManagerV1,
            ext_session_lock_surface_v1::{self, ExtSessionLockSurfaceV1},
            ext_session_lock_v1::{self, ExtSessionLockV1},
        },
        wayland_server::{
            backend::ClientId,
            delegate_dispatch, delegate_global_dispatch,
            protocol::{wl_output::WlOutput, wl_surface::WlSurface},
            Client, DataInit, Dispatch, DisplayHandle, Resource,
        },
    },
    utils::SERIAL_COUNTER,
    wayland::session_lock::{
        ExtLockSurfaceUserData, LockSurface, SessionLockHandler, SessionLockManagerGlobalData,
        SessionLockManagerState, SessionLockState, SessionLocker,
    },
};
use tracing::{info, warn};

use crate::state::{LockState, State};

impl SessionLockHandler for State {
    fn lock_state(&mut self) -> &mut SessionLockManagerState {
        &mut self.session_lock_state
    }

    fn lock(&mut self, confirmation: SessionLocker) {
        if self.lock.is_locked()
            && self.lock_owner.as_ref().is_some_and(|owner| owner.is_alive())
        {
            // Smithay does not refuse a second lock. Replacing a live holder
            // would let any client lock and immediately unlock the session;
            // dropping the locker sends `finished` instead.
            warn!("session lock refused: another lock client holds the session");
            drop(confirmation);
            return;
        }
        info!("session lock requested");
        self.lock_owner = Some(confirmation.ext_session_lock().clone());
        self.invalidate_activation_tokens();
        // `locked` is sent by `render_frame` once a locked frame is shown.
        self.clear_drag_snap();
        self.clear_snap_assist();
        self.auto_restore = None;
        self.lock_epoch = self.lock_epoch.wrapping_add(1);
        self.clear_window_fades();
        self.lock = LockState::Pending(confirmation);
        self.clear_recording_capture();
        crate::handlers::screencopy::invalidate(self);
        if let Some(recording) = self.recording.as_mut() {
            recording.abort();
        }
        if let Some(control) = self.recording_control.as_mut() {
            control.revoke();
        }
        self.lock_surface = None;
        self.primary_lock_epoch = None;
        for extra in &mut self.extra_outputs {
            extra.lock_surface = None;
            extra.lock_epoch = None;
            extra.dirty = true;
        }
        self.close_overview();
        self.cancel_session_input();
        self.needs_redraw = true;
        self.update_focus();
        self.refresh_workspace_pointer();
    }

    fn unlock(&mut self) {
        info!("session unlocked");
        self.lock_owner = None;
        self.invalidate_activation_tokens();
        self.lock_epoch = self.lock_epoch.wrapping_add(1);
        self.lock = LockState::Unlocked;
        self.lock_surface = None;
        self.primary_lock_epoch = None;
        for extra in &mut self.extra_outputs {
            extra.lock_surface = None;
            extra.lock_epoch = None;
            extra.dirty = true;
        }
        self.cancel_session_input();
        crate::output_config::apply_deferred_output_configs(self);
        self.needs_redraw = true;
        self.update_focus();
        self.refresh_workspace_pointer();
    }

    fn new_surface(&mut self, surface: LockSurface, wl_output: WlOutput) {
        // Smithay 0.7 exposes the wl_surface here, but keeps its role
        // resource private. Each get_lock_surface creates one new role.
        // Track even refused roles so they can never retire a different one.
        if let Some(client) = surface.wl_surface().client() {
            let mut roles = Vec::new();
            let _ = self.display_handle.backend_handle().with_all_objects_for(client.id(), |id| {
                if id.interface().name == ExtSessionLockSurfaceV1::interface().name
                    && !self.lock_roles.contains_key(&id)
                {
                    roles.push(id);
                }
            });
            if let [role] = roles.as_slice() {
                self.lock_roles.insert(role.clone(), surface.wl_surface().downgrade());
            }
        }
        if self.ignore_lock_surface {
            // Configure the surface so a client that raced the `finished`
            // event stays valid, but never show or focus it.
            let output = smithay::output::Output::from_resource(&wl_output);
            let size = output
                .and_then(|output| self.space.output_geometry(&output))
                .map_or_else(|| self.output_geometry().size, |geometry| geometry.size);
            surface.with_pending_state(|state| {
                state.size = Some((size.w.max(1) as u32, size.h.max(1) as u32).into());
            });
            surface.send_configure();
            return;
        }
        let Some(output) = smithay::output::Output::from_resource(&wl_output) else { return };
        Self::configure_lock_output(&surface, &output);
        if output == self.output {
            self.lock_surface = Some(surface);
        } else {
            let Some(extra) = self.extra_outputs.iter_mut().find(|extra| extra.output == output) else { return };
            extra.lock_surface = Some(surface);
            extra.dirty = true;
        }
        self.needs_redraw = true;
        self.update_focus();
        self.refresh_workspace_pointer();
    }
}

// `delegate_session_lock!` without its `ext_session_lock_v1` dispatch, which
// is wrapped below.
delegate_global_dispatch!(State: [ExtSessionLockManagerV1: SessionLockManagerGlobalData] => SessionLockManagerState);
delegate_dispatch!(State: [ExtSessionLockManagerV1: ()] => SessionLockManagerState);
impl Dispatch<ExtSessionLockSurfaceV1, ExtLockSurfaceUserData> for State {
    fn request(
        state: &mut Self, client: &Client, role: &ExtSessionLockSurfaceV1,
        request: ext_session_lock_surface_v1::Request, data: &ExtLockSurfaceUserData,
        dh: &DisplayHandle, data_init: &mut DataInit<'_, Self>,
    ) {
        <SessionLockManagerState as Dispatch<ExtSessionLockSurfaceV1, ExtLockSurfaceUserData, State>>::request(
            state, client, role, request, data, dh, data_init,
        );
    }

    fn destroyed(state: &mut Self, _: ClientId, role: &ExtSessionLockSurfaceV1, _: &ExtLockSurfaceUserData) {
        if let Some(root) = state.lock_roles.remove(&role.id()).and_then(|weak| weak.upgrade().ok()) {
            state.retire_lock_surface(&root);
        }
    }
}

/// Smithay 0.7 runs `unlock` for `unlock_and_destroy` from any lock object,
/// even after posting `invalid_unlock`, and maps lock surfaces from any lock
/// object. Both are gated on the lock object that holds the session.
impl Dispatch<ExtSessionLockV1, SessionLockState> for State {
    fn request(
        state: &mut Self,
        client: &Client,
        lock: &ExtSessionLockV1,
        request: ext_session_lock_v1::Request,
        data: &SessionLockState,
        dh: &DisplayHandle,
        data_init: &mut DataInit<'_, Self>,
    ) {
        let holder = state.lock_owner.as_ref() == Some(lock);
        match &request {
            ext_session_lock_v1::Request::UnlockAndDestroy
                if !(holder && matches!(state.lock, LockState::Locked)) =>
            {
                warn!("refused unlock from a lock object that does not hold a confirmed lock");
                lock.post_error(
                    ext_session_lock_v1::Error::InvalidUnlock,
                    "This lock object does not hold a confirmed session lock.",
                );
                return;
            }
            ext_session_lock_v1::Request::GetLockSurface { .. } if !holder => {
                state.ignore_lock_surface = true;
                <SessionLockManagerState as Dispatch<ExtSessionLockV1, SessionLockState, State>>::request(
                    state, client, lock, request, data, dh, data_init,
                );
                state.ignore_lock_surface = false;
                return;
            }
            _ => {}
        }
        <SessionLockManagerState as Dispatch<ExtSessionLockV1, SessionLockState, State>>::request(
            state, client, lock, request, data, dh, data_init,
        );
    }

    fn destroyed(state: &mut Self, client: ClientId, lock: &ExtSessionLockV1, data: &SessionLockState) {
        <SessionLockManagerState as Dispatch<ExtSessionLockV1, SessionLockState, State>>::destroyed(
            state, client, lock, data,
        );
    }
}

impl State {
    pub(super) fn cancel_session_input(&mut self) {
        self.cancel_quit();
        self.cancel_switcher();
        self.osd = None;
        self.cancel_ssd_interaction();
        self.set_compositor_cursor_override(None);
        self.super_tap_armed = None;
        // Latched and locked sticky modifiers never cross a lock or unlock.
        // Released while the old focus is still there to be told.
        self.reset_a11y_keys();
        let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
        self.cancel_client_gesture(time);
        self.cancel_all_tablets(time);
        self.abort_viewport_swipe();
        let serial = SERIAL_COUNTER.next_serial();
        if let Some(mut grab) = self.popup_grab.take() {
            grab.ungrab(PopupUngrabStrategy::All);
        }
        // A popup pointer grab's unset hook can restore its parent keyboard
        // focus. Release the keyboard grab first so the hook cannot do that.
        if let Some(keyboard) = self.seat.get_keyboard() {
            if keyboard.is_grabbed() {
                keyboard.unset_grab(self);
            }
            // The actual keyboard focus may differ from the cached WM focus.
            keyboard.set_focus(self, None, serial);
        }
        if let Some(start) = self.seat.get_pointer().and_then(|pointer| pointer.grab_start_data()) {
            let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
            self.drain_pointer_grab(start, serial, time);
        }
        // End the actual desktop pointer focus before releasing capture.
        // Smithay deactivates its constraint on leave; doing it in this order
        // avoids a second unlocked event during the session-lock transition.
        if let Some(pointer) = self.seat.get_pointer() {
            let location = pointer.current_location();
            let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
            pointer.motion(self, None, &MotionEvent { location, serial, time });
            pointer.frame(self);
        }
        self.release_pointer_constraint();
        self.cancel_touch_stream();
        self.dnd_icon = None;
        self.cursor_status = CursorImageStatus::default_named();
        self.update_pointer_cursor();
    }

    pub(crate) fn configure_lock_output(surface: &LockSurface, output: &smithay::output::Output) {
        let size = crate::shell::last_output_rect(output).size;
        super::set_tree_scale(surface.wl_surface(), output.current_scale().fractional_scale());
        surface.with_pending_state(|state| {
            state.size = Some((size.w.max(1) as u32, size.h.max(1) as u32).into());
        });
        surface.send_configure();
    }

    pub(super) fn lock_surfaces_by_output(&self) -> impl Iterator<Item = (&smithay::output::Output, &WlSurface)> {
        std::iter::once((&self.output, &self.lock_surface))
            .chain(self.extra_outputs.iter().map(|extra| (&extra.output, &extra.lock_surface)))
            .filter_map(|(output, lock)| Some((output, lock.as_ref()?.wl_surface())))
    }

    /// Only a mapped, lit monitor with an attached lock buffer can own input.
    pub(crate) fn visible_lock_surfaces(&self) -> impl Iterator<Item = (&smithay::output::Output, &WlSurface)> {
        self.lock_surfaces_by_output()
            .filter(|(output, _)| self.space.output_geometry(output).is_some()
                && !self.output_backend(output).is_some_and(|backend| backend.parked()))
            .filter(|(_, surface)| surface.is_alive()
                && with_renderer_surface_state(surface, |state| state.buffer().is_some()).unwrap_or(false))
    }

    pub fn lock_wl_surface(&self) -> Option<&WlSurface> {
        self.visible_lock_surfaces().next().map(|(_, surface)| surface)
    }
}

#[cfg(test)]
mod tests;
