// SPDX-License-Identifier: GPL-3.0-or-later
//! Sticky keys and bounce keys on the seat.
//!
//! [`crate::a11y_keys`] decides; this file feeds it every physical key and
//! pointer-button event and carries its decisions out on the seat.
//!
//! Order of the keyboard filters: this one runs first, before the key enters
//! the seat. It works on physical keys, so everything behind it sees one
//! consistent logical keyboard: XKB state, the screen-reader key monitor
//! (`a11y_keyboard`), compositor keybindings including VT switching and
//! quit, the session lock, input-method grabs and clients. A screen reader is
//! therefore told about a latched modifier as a held key and about its
//! release when the compositor lets go, and never hears a bounced key.
//!
//! Releases the compositor makes for the user go through the same
//! `dispatch_key` path as real ones, so every one of those sees them too.
//! Virtual-keyboard keys do not pass through `on_key` and are not filtered.

use smithay::{
    backend::input::{ButtonState, KeyState},
    input::keyboard::Keycode,
};

use crate::{
    a11y_keys::{self, KeyClass, Settings},
    state::State,
};

impl State {
    /// Entry point for every physical key event.
    pub(crate) fn on_key(&mut self, keycode: Keycode, key_state: KeyState, time: u32) {
        if self.a11y_keys.is_idle() {
            self.dispatch_key(keycode, key_state, time);
            return;
        }
        let outcome = if key_state == KeyState::Pressed {
            let class = self.a11y_key_class(keycode);
            self.a11y_keys.key_pressed(keycode.raw(), time, class)
        } else {
            self.a11y_keys.key_released(keycode.raw(), time)
        };
        if outcome.forward {
            self.dispatch_key(keycode, key_state, time);
        } else {
            // A swallowed strike or a withheld release is never a lone Super
            // tap; with sticky keys on, tapping Super latches it instead.
            self.super_tap_armed = None;
        }
        self.release_a11y_keys(outcome.release_after, time);
    }

    /// Entry point for every pointer-button event. A click uses up latched
    /// modifiers once the button's release has been delivered, and a modifier
    /// held for a click is a chord, not a tap.
    pub(crate) fn on_pointer_button(&mut self, button: u32, button_state: ButtonState, time: u32) {
        self.dispatch_pointer_button(button, button_state, time);
        let keys = self.a11y_keys.pointer_button(button_state == ButtonState::Pressed);
        self.release_a11y_keys(keys, time);
    }

    /// Releases every modifier the compositor holds down for the user. Called
    /// at boundaries a latch or lock must not cross: session lock and unlock,
    /// a config reload, a vanished keyboard and loss of the whole seat.
    pub(crate) fn reset_a11y_keys(&mut self) {
        let keys = self.a11y_keys.reset();
        self.release_a11y_keys_now(keys);
    }

    /// Applies `[accessibility] sticky_keys` and `bounce_keys_ms`.
    pub(crate) fn configure_a11y_keys(&mut self, settings: Settings) {
        let keys = self.a11y_keys.configure(settings);
        self.release_a11y_keys_now(keys);
    }

    fn release_a11y_keys_now(&mut self, keys: Vec<u32>) {
        if keys.is_empty() {
            return;
        }
        let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
        self.release_a11y_keys(keys, time);
    }

    fn release_a11y_keys(&mut self, keys: Vec<u32>, time: u32) {
        for key in keys {
            self.dispatch_key(Keycode::new(key), KeyState::Released, time);
        }
    }

    /// Sticky keys go by what a key is without any modifier applied, in the
    /// active layout: Shift+Alt may be Meta, but the key is still Alt.
    fn a11y_key_class(&mut self, keycode: Keycode) -> KeyClass {
        let Some(keyboard) = self.seat.get_keyboard() else {
            return KeyClass::Other;
        };
        keyboard.with_xkb_state(self, |context| {
            let xkb = context.xkb().lock().ok()?;
            let keysyms = xkb.raw_syms_for_key_in_layout(keycode, xkb.active_layout());
            Some(a11y_keys::classify(keysyms.iter().map(|keysym| keysym.raw())))
        }).unwrap_or(KeyClass::Other)
    }
}

#[cfg(test)]
#[path = "sticky_keys_tests.rs"]
mod tests;
