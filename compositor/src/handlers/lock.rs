// SPDX-License-Identifier: GPL-3.0-or-later
//! ext-session-lock: the Marshmallow lock screen (`LockScreen.qml`).
//!
//! While locked only the lock surface is rendered, receives input and holds
//! keyboard focus. If the locking client dies the session stays locked, as
//! the protocol requires; a new lock client can take over.

use smithay::{
    delegate_session_lock,
    desktop::PopupUngrabStrategy,
    input::pointer::{CursorImageStatus, MotionEvent},
    reexports::wayland_server::{protocol::{wl_output::WlOutput, wl_surface::WlSurface}, Resource},
    utils::SERIAL_COUNTER,
    wayland::session_lock::{
        LockSurface, SessionLockHandler, SessionLockManagerState, SessionLocker,
    },
};
use tracing::info;

use crate::state::{LockState, State};

impl SessionLockHandler for State {
    fn lock_state(&mut self) -> &mut SessionLockManagerState {
        &mut self.session_lock_state
    }

    fn lock(&mut self, confirmation: SessionLocker) {
        info!("session lock requested");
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
        self.needs_redraw = true;
        self.update_focus();
        self.refresh_workspace_pointer();
    }

    fn new_surface(&mut self, surface: LockSurface, wl_output: WlOutput) {
        let Some(output) = smithay::output::Output::from_resource(&wl_output) else { return };
        if output == self.output {
            self.configure_lock_surface(&surface);
            self.lock_surface = Some(surface);
        } else {
            let Some(size) = self.space.output_geometry(&output).map(|geometry| geometry.size) else { return };
            let Some(extra) = self.extra_outputs.iter_mut().find(|extra| extra.output == output) else { return };
            surface.with_pending_state(|state| {
                state.size = Some((size.w.max(1) as u32, size.h.max(1) as u32).into());
            });
            surface.send_configure();
            extra.lock_surface = Some(surface);
            extra.dirty = true;
        }
        self.needs_redraw = true;
        self.update_focus();
        self.refresh_workspace_pointer();
    }
}
delegate_session_lock!(State);

impl State {
    pub(super) fn cancel_session_input(&mut self) {
        self.cancel_switcher();
        self.osd = None;
        self.cancel_ssd_interaction();
        self.set_compositor_cursor_override(None);
        self.super_tap_armed = None;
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

    pub fn configure_lock_surface(&self, surface: &LockSurface) {
        let size = self.output_geometry().size;
        surface.with_pending_state(|state| {
            state.size = Some((size.w.max(1) as u32, size.h.max(1) as u32).into());
        });
        surface.send_configure();
    }

    pub fn lock_wl_surface(&self) -> Option<&WlSurface> {
        self.lock_surface.as_ref().into_iter()
            .chain(self.extra_outputs.iter().filter_map(|extra| extra.lock_surface.as_ref()))
            .map(LockSurface::wl_surface)
            .find(|surface| surface.is_alive())
    }
}

#[cfg(test)]
mod tests;
