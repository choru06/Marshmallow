// SPDX-License-Identifier: GPL-3.0-or-later
//! Mouse keys on the seat.
//!
//! [`crate::a11y_mouse_keys`] decides; this file hands it the keys slow keys
//! accepted, moves the pointer, presses the buttons and runs the travel
//! timer.
//!
//! Order of the keyboard filters: slow keys, then mouse keys, then bounce and
//! sticky keys (`sticky_keys.rs`). A keypad key that mouse keys take is seen
//! by nothing behind them: not by bounce keys or sticky keys, XKB state, the
//! screen-reader key monitor, compositor keybindings or clients. With slow
//! keys on, a keypad key has to be held for that long first, like any key.
//!
//! What mouse keys do enters the seat the way a mouse does: motion as
//! relative pointer motion, buttons through `on_pointer_button`. A click
//! therefore uses up a modifier that sticky keys latched, pointer locks and
//! confinement apply, and the session lock treats it as a mouse.
//!
//! Virtual-keyboard keys do not pass through `on_key` and never move the
//! pointer.
//!
//! IPC: after every key mouse keys take, and when they are configured or
//! reset, the reading of [`crate::a11y_mouse_keys::MouseKeysSnapshot`] is
//! compared with the one last sent, and a `mouse_keys` event goes to
//! `subscribe` clients when it differs. `status` carries the same reading:
//! the setting, the button the keypad acts on and the buttons that stay down
//! until they are let go. The pointer's travel and clicks are not part of it.

use std::time::Duration;

use smithay::{
    backend::input::{ButtonState, KeyState},
    input::{keyboard::Keycode, pointer::RelativeMotionEvent},
    reexports::calloop::timer::{TimeoutAction, Timer},
};
use tracing::warn;

use crate::{
    a11y_mouse_keys::{Effect, Tick, HOLD_DELAY_MS, TICK_MS},
    ipc::IpcEvent,
    state::State,
};

impl State {
    /// A physical key slow keys let through. `true`: mouse keys took it and
    /// nothing else may see it.
    pub(crate) fn on_mouse_key(&mut self, keycode: Keycode, key_state: KeyState, time: u32) -> bool {
        if self.mouse_keys.is_idle() {
            return false;
        }
        // Smithay reports xkb keycodes: the kernel's key code plus 8.
        let Some(key) = keycode.raw().checked_sub(8) else {
            return false;
        };
        let effects = if key_state == KeyState::Pressed {
            self.mouse_keys.key_pressed(key)
        } else {
            self.mouse_keys.key_released(key)
        };
        let Some(effects) = effects else {
            return false;
        };
        // Super held around a keypad key was not a lone Super tap.
        self.super_tap_armed = None;
        self.run_mouse_keys(effects, time);
        self.publish_mouse_keys();
        true
    }

    /// Applies `[accessibility] mouse_keys`. Switching off stops the pointer
    /// and lets go of every button held for the user.
    pub(crate) fn configure_mouse_keys(&mut self, enabled: bool) {
        let effects = self.mouse_keys.configure(enabled);
        self.run_mouse_keys_now(effects);
        self.publish_mouse_keys();
    }

    /// Stops the pointer and lets go of every button mouse keys hold. Called
    /// with `reset_a11y_keys`, at the boundaries a held button must not cross.
    pub(crate) fn reset_mouse_keys(&mut self) {
        let effects = self.mouse_keys.reset();
        self.run_mouse_keys_now(effects);
        self.publish_mouse_keys();
    }

    /// One step of the travel timer of `run`. `false`: that run is over.
    pub(crate) fn mouse_keys_step(&mut self, run: u64, now: Duration) -> bool {
        match self.mouse_keys.tick(run, now.as_millis() as u64) {
            Tick::Stop => false,
            Tick::Idle => true,
            Tick::Move { dx, dy } => {
                self.move_pointer_by_keys(dx, dy, now);
                true
            }
        }
    }

    /// Sends a `mouse_keys` event when the reading differs from the one
    /// subscribers were last sent. Runs after every transition here and once
    /// per event-loop turn (`sync_ipc_events`).
    pub(crate) fn publish_mouse_keys(&mut self) {
        let snapshot = self.mouse_keys.snapshot();
        if snapshot == self.mouse_keys_published {
            return;
        }
        // `poll_ipc` lends the server out while it answers a request. A
        // change made then stays unpublished until the next call.
        let Some(ipc) = &self.ipc_server else {
            return;
        };
        ipc.broadcast(&IpcEvent::MouseKeys(snapshot));
        self.mouse_keys_published = snapshot;
    }

    fn run_mouse_keys_now(&mut self, effects: Vec<Effect>) {
        if effects.is_empty() {
            return;
        }
        let time = Duration::from(self.clock.now()).as_millis() as u32;
        self.run_mouse_keys(effects, time);
    }

    fn run_mouse_keys(&mut self, effects: Vec<Effect>, time: u32) {
        for effect in effects {
            match effect {
                Effect::Move { dx, dy } => {
                    let now = Duration::from(self.clock.now());
                    self.move_pointer_by_keys(dx, dy, now);
                }
                Effect::Button { button, pressed } => {
                    let state = if pressed { ButtonState::Pressed } else { ButtonState::Released };
                    self.on_pointer_button(button, state, time);
                }
                Effect::Arm { run } => self.arm_mouse_keys(run),
            }
        }
    }

    fn move_pointer_by_keys(&mut self, dx: f64, dy: f64, now: Duration) {
        let delta = (dx, dy).into();
        // There is no device behind this motion: what was asked for is also
        // the unaccelerated amount.
        let event = RelativeMotionEvent { delta, delta_unaccel: delta, utime: now.as_micros() as u64 };
        self.on_relative_pointer_motion(event, now.as_millis() as u32);
    }

    fn arm_mouse_keys(&mut self, run: u64) {
        let timer = Timer::from_duration(Duration::from_millis(HOLD_DELAY_MS));
        let armed = self.loop_handle.insert_source(timer, move |_, _, state| {
            let now = Duration::from(state.clock.now());
            if state.mouse_keys_step(run, now) {
                TimeoutAction::ToDuration(Duration::from_millis(TICK_MS))
            } else {
                TimeoutAction::Drop
            }
        });
        if let Err(err) = armed {
            // Taps still move the pointer one pixel at a time.
            warn!(%err, "cannot time mouse keys; a held key will not travel");
        }
    }
}

#[cfg(test)]
#[path = "mouse_keys_tests.rs"]
mod tests;
