// SPDX-License-Identifier: GPL-3.0-or-later
//! Sticky keys and bounce keys on the seat.
//!
//! [`crate::a11y_keys`] decides; this file feeds it every physical key and
//! pointer-button event and carries its decisions out on the seat.
//!
//! Order of the keyboard filters: slow keys (`slow_keys.rs`) runs first and
//! owns `on_key`; mouse keys (`mouse_keys.rs`) take their keypad keys next;
//! this one comes last, before the key enters the seat. It works on the
//! physical keys those two let through, so everything behind it
//! sees one consistent logical keyboard: XKB state, the screen-reader key monitor
//! (`a11y_keyboard`), compositor keybindings including VT switching and
//! quit, the session lock, input-method grabs and clients. A screen reader is
//! therefore told about a latched modifier as a held key and about its
//! release when the compositor lets go, and never hears a bounced key.
//!
//! Releases the compositor makes for the user go through the same
//! `dispatch_key` path as real ones, so every one of those sees them too.
//! Virtual-keyboard keys do not pass through `on_key` and are not filtered.
//!
//! IPC: after every transition the reading of [`a11y_keys::StickySnapshot`]
//! is compared with the one last sent, and a `sticky_keys` event goes to
//! `subscribe` clients when it differs. `status` carries the same reading.
//! It names the latched and locked modifiers and nothing about other keys.

use smithay::{
    backend::input::{ButtonState, KeyState},
    input::keyboard::Keycode,
};

use crate::{
    a11y_keys::{self, KeyClass, Settings, StickySnapshot},
    ipc::IpcEvent,
    state::State,
};

impl State {
    /// Every physical key event slow keys let through (`on_key`).
    pub(crate) fn on_accepted_key(&mut self, keycode: Keycode, key_state: KeyState, time: u32) {
        // Mouse keys come first: a keypad key that moves the pointer is not a
        // key to bounce, and it must not use up a latched modifier.
        if self.on_mouse_key(keycode, key_state, time) {
            return;
        }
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
        self.publish_sticky_keys();
    }

    /// Entry point for every pointer-button event. A click uses up latched
    /// modifiers once the button's release has been delivered, and a modifier
    /// held for a click is a chord, not a tap.
    pub(crate) fn on_pointer_button(&mut self, button: u32, button_state: ButtonState, time: u32) {
        self.dispatch_pointer_button(button, button_state, time);
        let keys = self.a11y_keys.pointer_button(button_state == ButtonState::Pressed);
        self.release_a11y_keys(keys, time);
        self.publish_sticky_keys();
    }

    /// Releases every modifier the compositor holds down for the user. Called
    /// at boundaries a latch or lock must not cross: session lock and unlock,
    /// a config reload, a vanished keyboard and loss of the whole seat.
    pub(crate) fn reset_a11y_keys(&mut self) {
        // A button mouse keys hold is let go while the modifiers that go with
        // it are still down, and the pointer stops.
        self.reset_mouse_keys();
        // A press slow keys is still holding back does not cross it either.
        self.slow_keys.reset();
        let keys = self.a11y_keys.reset();
        self.release_a11y_keys_now(keys);
        self.publish_sticky_keys();
    }

    /// Applies `[accessibility] sticky_keys` and `bounce_keys_ms`.
    pub(crate) fn configure_a11y_keys(&mut self, settings: Settings) {
        let keys = self.a11y_keys.configure(settings);
        self.release_a11y_keys_now(keys);
        self.publish_sticky_keys();
    }

    /// What sticky keys hold, as IPC reports it. While the session is locked
    /// only the setting is reported: which modifiers go with a password stays
    /// behind the lock, as `text_input_active` does.
    pub(crate) fn sticky_keys_snapshot(&self) -> StickySnapshot {
        let snapshot = self.a11y_keys.snapshot();
        if self.lock.is_locked() {
            snapshot.without_modifiers()
        } else {
            snapshot
        }
    }

    /// Sends a `sticky_keys` event when the reading differs from the one
    /// subscribers were last sent. Runs after every transition here and once
    /// per event-loop turn (`sync_ipc_events`).
    pub(crate) fn publish_sticky_keys(&mut self) {
        let snapshot = self.sticky_keys_snapshot();
        if snapshot == self.a11y_keys_published {
            return;
        }
        // `poll_ipc` lends the server out while it answers a request. A
        // change made then stays unpublished until the next call.
        let Some(ipc) = &self.ipc_server else {
            return;
        };
        ipc.broadcast(&IpcEvent::StickyKeys(snapshot));
        self.a11y_keys_published = snapshot;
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
