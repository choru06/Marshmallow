// SPDX-License-Identifier: GPL-3.0-or-later
//! ext-session-lock: the Marshmallow lock screen (`LockScreen.qml`).
//!
//! While locked only the lock surface is rendered, receives input and holds
//! keyboard focus. If the locking client dies the session stays locked, as
//! the protocol requires; a new lock client can take over.

use smithay::{
    delegate_session_lock,
    utils::SERIAL_COUNTER,
    reexports::wayland_server::protocol::{wl_output::WlOutput, wl_surface::WlSurface},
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
        // `locked` is sent by `render_frame` once a locked frame is shown.
        self.clear_drag_snap();
        self.lock = LockState::Pending(confirmation);
        self.lock_surface = None;
        self.cancel_session_input();
        self.needs_redraw = true;
        self.update_focus();
        self.refresh_workspace_pointer();
    }

    fn unlock(&mut self) {
        info!("session unlocked");
        self.cancel_session_input();
        self.lock = LockState::Unlocked;
        self.lock_surface = None;
        self.needs_redraw = true;
        self.update_focus();
        self.refresh_workspace_pointer();
    }

    fn new_surface(&mut self, surface: LockSurface, _output: WlOutput) {
        // One output in stage 0, so every lock surface covers it.
        self.configure_lock_surface(&surface);
        self.lock_surface = Some(surface);
        self.update_focus();
        self.refresh_workspace_pointer();
    }
}
delegate_session_lock!(State);

impl State {
    /// Revoke input routes crossing the session-lock boundary. A popup, drag
    /// or touch sequence can otherwise keep delivering input to its old client.
    fn cancel_session_input(&mut self) {
        let serial = SERIAL_COUNTER.next_serial();
        let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
        if let Some(pointer) = self.seat.get_pointer() {
            if pointer.is_grabbed() {
                pointer.unset_grab(self, serial, time);
            }
        }
        if let Some(keyboard) = self.seat.get_keyboard() {
            if keyboard.is_grabbed() {
                keyboard.unset_grab(self);
            }
            // The cached WM focus need not match an xdg popup's actual focus.
            keyboard.set_focus(self, None, serial);
        }
        if let Some(touch) = self.seat.get_touch() {
            touch.cancel(self);
            if touch.is_grabbed() {
                touch.unset_grab(self);
                touch.cancel(self);
            }
        }
        self.dnd_icon = None;
    }

    pub fn configure_lock_surface(&self, surface: &LockSurface) {
        let size = self.output_geometry().size;
        surface.with_pending_state(|state| {
            state.size = Some((size.w.max(1) as u32, size.h.max(1) as u32).into());
        });
        surface.send_configure();
    }

    pub fn lock_wl_surface(&self) -> Option<&WlSurface> {
        self.lock_surface.as_ref().map(LockSurface::wl_surface)
    }
}
