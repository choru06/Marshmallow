// SPDX-License-Identifier: GPL-3.0-or-later
//! Slow keys on the seat.
//!
//! [`crate::a11y_slow_keys`] decides; this file owns `on_key`, the entry
//! point of every physical key event, arms the timer of a press that is held
//! back and hands accepted keys on to mouse keys (`mouse_keys.rs`) and to
//! sticky and bounce keys (`sticky_keys.rs`).
//!
//! Order of the keyboard filters: slow keys runs first. A key that is let go
//! before the delay is over is seen by nothing behind it: not by mouse keys,
//! bounce keys or sticky keys, XKB state, the screen-reader key monitor, compositor
//! keybindings, the session lock or clients. An accepted press is delivered
//! with the time it was accepted at, so every later filter and client sees a
//! key that went down at that moment.
//!
//! Virtual-keyboard keys do not pass through `on_key` and are not delayed:
//! the on-screen keyboard keeps typing at once.

use std::time::Duration;

use smithay::{
    backend::input::KeyState,
    input::keyboard::Keycode,
    reexports::calloop::timer::{TimeoutAction, Timer},
};
use tracing::warn;

use crate::{a11y_slow_keys::Press, state::State};

impl State {
    /// Entry point for every physical key event.
    pub(crate) fn on_key(&mut self, keycode: Keycode, key_state: KeyState, time: u32) {
        if self.slow_keys.is_idle() {
            self.on_accepted_key(keycode, key_state, time);
            return;
        }
        if key_state == KeyState::Released {
            if self.slow_keys.key_released(keycode.raw()) {
                self.on_accepted_key(keycode, key_state, time);
            }
            return;
        }
        match self.slow_keys.key_pressed(keycode.raw()) {
            Press::Deliver => self.on_accepted_key(keycode, key_state, time),
            Press::Waiting => {}
            Press::Wait { ticket, delay_ms } => self.arm_slow_key(keycode, ticket, delay_ms),
        }
    }

    /// The hold time of one press is over. Delivers the press if that very
    /// press is still waiting; a key that was let go meanwhile, or a press
    /// that was thrown away, leaves nothing to do.
    pub(crate) fn slow_key_due(&mut self, keycode: Keycode, ticket: u64) {
        if !self.slow_keys.accept(keycode.raw(), ticket) {
            return;
        }
        let time = Duration::from(self.clock.now()).as_millis() as u32;
        self.on_accepted_key(keycode, KeyState::Pressed, time);
    }

    /// Applies `[accessibility] slow_keys_ms`. Presses that are waiting are
    /// thrown away together with their releases.
    pub(crate) fn configure_slow_keys(&mut self, delay_ms: u32) {
        self.slow_keys.configure(delay_ms);
    }

    fn arm_slow_key(&mut self, keycode: Keycode, ticket: u64, delay_ms: u32) {
        let timer = Timer::from_duration(Duration::from_millis(u64::from(delay_ms)));
        let armed = self.loop_handle.insert_source(timer, move |_, _, state| {
            state.slow_key_due(keycode, ticket);
            TimeoutAction::Drop
        });
        if let Err(err) = armed {
            // Without a timer this press could never be accepted, and with it
            // the keyboard would be dead. A key that types too early is the
            // smaller harm.
            warn!(%err, "cannot time a slow key; delivering it at once");
            self.slow_key_due(keycode, ticket);
        }
    }
}

#[cfg(test)]
#[path = "slow_keys_tests.rs"]
mod tests;
