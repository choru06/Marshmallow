// SPDX-License-Identifier: GPL-3.0-or-later
//! ext-session-lock: the Marshmallow lock screen (`LockScreen.qml`).
//!
//! While locked only the lock surface is rendered, receives input and holds
//! keyboard focus. If the locking client dies the session stays locked, as
//! the protocol requires; a new lock client can take over.

use smithay::{
    delegate_session_lock,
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
        self.clear_recording_capture();
        // Revoke immediately, even if the session unlocks before the next
        // recording timer tick. No previous lease may be resumed.
        if let Some(recording) = self.recording.as_mut() {
            recording.abort();
        }
        if let Some(control) = self.recording_control.as_mut() {
            control.revoke();
        }
        self.lock_surface = None;
        self.needs_redraw = true;
        self.update_focus();
    }

    fn unlock(&mut self) {
        info!("session unlocked");
        self.lock = LockState::Unlocked;
        self.lock_surface = None;
        self.needs_redraw = true;
        self.update_focus();
    }

    fn new_surface(&mut self, surface: LockSurface, _output: WlOutput) {
        // One output in stage 0, so every lock surface covers it.
        self.configure_lock_surface(&surface);
        self.lock_surface = Some(surface);
        self.update_focus();
    }
}
delegate_session_lock!(State);

impl State {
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
