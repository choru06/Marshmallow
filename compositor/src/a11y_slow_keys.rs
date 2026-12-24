// SPDX-License-Identifier: GPL-3.0-or-later
//! Slow keys: a key counts only once it has been held down for a while.
//!
//! A pure state machine like [`crate::a11y_keys`]: plain keycodes and one
//! ticket per press, no compositor types and no clock. The seat-facing half
//! is `input/slow_keys.rs`: it arms a timer for every press that is held back
//! and comes back with the ticket when the timer fires. Off by default
//! (`[accessibility] slow_keys_ms`).
//!
//! - A physical press is held back. If the key is still down when the delay
//!   is over, the press is delivered then, and from there on the key is an
//!   ordinary held key: clients repeat it and its release is delivered when
//!   it comes.
//! - A key that is let go earlier never reaches the seat, neither its press
//!   nor its release. A key brushed in passing types nothing.
//! - Every key counts, modifiers included, so a shortcut needs each of its
//!   keys held for the delay.
//!
//! Slow keys runs first, in front of bounce keys and sticky keys: those two
//! only ever see presses that were accepted here, at the moment they were
//! accepted.

/// Largest accepted `[accessibility] slow_keys_ms`.
pub const MAX_SLOW_MS: u32 = 2000;

/// What to do with a physical key press.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Press {
    /// Deliver it now: slow keys is off, or the seat already has this key.
    Deliver,
    /// Held back. Call [`SlowKeys::accept`] with the ticket after `delay_ms`.
    Wait { ticket: u64, delay_ms: u32 },
    /// A repeat of a press that is already waiting: nothing to do.
    Waiting,
}

/// Slow-key state for one seat.
#[derive(Debug, Default)]
pub struct SlowKeys {
    /// Hold time in milliseconds; 0 turns slow keys off.
    delay_ms: u32,
    next_ticket: u64,
    /// `(key, ticket)` of keys that are down and not yet accepted.
    waiting: Vec<(u32, u64)>,
    /// Keys that were accepted and are still down.
    accepted: Vec<u32>,
    /// Keys that are down whose press was thrown away; their release is
    /// swallowed as well.
    dropped: Vec<u32>,
}

impl SlowKeys {
    pub fn new(delay_ms: u32) -> Self {
        Self { delay_ms, ..Self::default() }
    }

    /// True when every event can go straight on.
    pub fn is_idle(&self) -> bool {
        self.delay_ms == 0 && self.waiting.is_empty() && self.dropped.is_empty()
    }

    /// Applies a new delay. Presses that were waiting are thrown away: the
    /// rule they were waiting under is gone.
    pub fn configure(&mut self, delay_ms: u32) {
        self.reset();
        self.delay_ms = delay_ms;
        if delay_ms == 0 {
            // Nothing is tracked while off, so nothing may be left behind.
            self.accepted.clear();
        }
    }

    /// Throws away every press that is still waiting. Called at boundaries a
    /// half-typed key must not cross: session lock and unlock, a config
    /// reload, a vanished keyboard and loss of the whole seat.
    ///
    /// Keys that are physically down stay consistent: an accepted key still
    /// gets its release delivered, a thrown-away one has its release
    /// swallowed.
    pub fn reset(&mut self) {
        for (key, _) in self.waiting.drain(..) {
            if !self.dropped.contains(&key) {
                self.dropped.push(key);
            }
        }
    }

    pub fn key_pressed(&mut self, key: u32) -> Press {
        if self.delay_ms == 0 {
            // Its release must reach the seat even if a release of the same
            // key was owed to an earlier, thrown-away press.
            self.dropped.retain(|dropped| *dropped != key);
            return Press::Deliver;
        }
        if self.accepted.contains(&key) {
            return Press::Deliver;
        }
        if self.waiting.iter().any(|(waiting, _)| *waiting == key) {
            return Press::Waiting;
        }
        // A new press of a key whose release never arrived.
        self.dropped.retain(|dropped| *dropped != key);
        self.next_ticket = self.next_ticket.wrapping_add(1);
        self.waiting.push((key, self.next_ticket));
        Press::Wait { ticket: self.next_ticket, delay_ms: self.delay_ms }
    }

    /// The timer of one held-back press fired. True when that very press is
    /// still waiting: deliver it now.
    pub fn accept(&mut self, key: u32, ticket: u64) -> bool {
        let Some(index) = self.waiting.iter().position(|waiting| *waiting == (key, ticket)) else {
            return false;
        };
        self.waiting.swap_remove(index);
        self.accepted.push(key);
        true
    }

    /// True when the release belongs to a press the seat saw: deliver it.
    pub fn key_released(&mut self, key: u32) -> bool {
        if let Some(index) = self.waiting.iter().position(|(waiting, _)| *waiting == key) {
            self.waiting.swap_remove(index);
            return false;
        }
        if let Some(index) = self.dropped.iter().position(|dropped| *dropped == key) {
            self.dropped.swap_remove(index);
            return false;
        }
        self.accepted.retain(|accepted| *accepted != key);
        true
    }

    /// The presses that are waiting, oldest first.
    #[cfg(test)]
    pub fn waiting(&self) -> Vec<(u32, u64)> {
        let mut waiting = self.waiting.clone();
        waiting.sort_by_key(|(_, ticket)| *ticket);
        waiting
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const A: u32 = 38;
    const B: u32 = 56;
    const SHIFT: u32 = 50;

    fn ticket(press: Press) -> u64 {
        match press {
            Press::Wait { ticket, .. } => ticket,
            other => panic!("expected a held-back press, got {other:?}"),
        }
    }

    #[test]
    fn everything_passes_through_while_off() {
        let mut keys = SlowKeys::default();
        assert!(keys.is_idle());
        assert_eq!(keys.key_pressed(A), Press::Deliver);
        assert_eq!(keys.key_pressed(A), Press::Deliver, "a repeat");
        assert!(keys.key_released(A));
        assert!(keys.is_idle());
        assert!(keys.waiting().is_empty());
        assert!(SlowKeys::new(0).is_idle());
        assert!(!SlowKeys::new(1).is_idle());
    }

    #[test]
    fn a_key_held_for_the_delay_is_delivered_then() {
        let mut keys = SlowKeys::new(300);
        let press = keys.key_pressed(A);
        assert_eq!(press, Press::Wait { ticket: ticket(press), delay_ms: 300 });
        assert!(keys.accept(A, ticket(press)));
        assert!(keys.waiting().is_empty());
        // The key is an ordinary held key now.
        assert_eq!(keys.key_pressed(A), Press::Deliver, "a repeat of an accepted key");
        assert!(keys.key_released(A));
        // The next strike waits again.
        assert!(matches!(keys.key_pressed(A), Press::Wait { .. }));
    }

    #[test]
    fn a_key_let_go_early_never_reaches_the_seat() {
        let mut keys = SlowKeys::new(300);
        let first = ticket(keys.key_pressed(A));
        assert!(!keys.key_released(A), "the release of a press nobody saw");
        assert!(!keys.accept(A, first), "its timer fires into nothing");
        assert!(keys.waiting().is_empty());
        // Nothing is left behind: a later full hold works.
        let second = ticket(keys.key_pressed(A));
        assert!(keys.accept(A, second));
        assert!(keys.key_released(A));
    }

    #[test]
    fn an_old_timer_does_not_accept_a_newer_press_of_the_same_key() {
        let mut keys = SlowKeys::new(300);
        let first = ticket(keys.key_pressed(A));
        assert!(!keys.key_released(A));
        let second = ticket(keys.key_pressed(A));
        assert_ne!(first, second);
        assert!(!keys.accept(A, first), "the first press was let go");
        assert_eq!(keys.waiting(), vec![(A, second)]);
        assert!(keys.accept(A, second));
        assert!(!keys.accept(A, second), "a ticket is good once");
    }

    #[test]
    fn keys_wait_independently() {
        let mut keys = SlowKeys::new(300);
        let shift = ticket(keys.key_pressed(SHIFT));
        let a = ticket(keys.key_pressed(A));
        let b = ticket(keys.key_pressed(B));
        assert_eq!(keys.waiting(), vec![(SHIFT, shift), (A, a), (B, b)]);
        assert!(!keys.key_released(A));
        assert!(keys.accept(SHIFT, shift));
        assert!(!keys.accept(A, a));
        assert!(keys.accept(B, b));
        assert!(keys.key_released(B));
        assert!(keys.key_released(SHIFT));
        assert!(!keys.accept(B, a), "a ticket belongs to one key");
    }

    #[test]
    fn a_repeated_press_of_a_waiting_key_does_not_start_over() {
        let mut keys = SlowKeys::new(300);
        let first = ticket(keys.key_pressed(A));
        assert_eq!(keys.key_pressed(A), Press::Waiting);
        assert_eq!(keys.waiting(), vec![(A, first)]);
        assert!(keys.accept(A, first));
    }

    #[test]
    fn a_reset_throws_waiting_presses_away_and_swallows_their_releases() {
        let mut keys = SlowKeys::new(300);
        let held = ticket(keys.key_pressed(SHIFT));
        assert!(keys.accept(SHIFT, held));
        let waiting = ticket(keys.key_pressed(A));
        keys.reset();
        assert!(keys.waiting().is_empty());
        assert!(!keys.accept(A, waiting), "thrown away");
        assert!(!keys.is_idle(), "a release is still owed");
        assert!(!keys.key_released(A), "the seat never saw the press");
        assert!(keys.key_released(SHIFT), "an accepted key keeps its release");
        // The key is as new afterwards.
        let again = ticket(keys.key_pressed(A));
        assert!(keys.accept(A, again));
        assert!(keys.key_released(A));
    }

    #[test]
    fn a_key_pressed_again_after_a_lost_release_waits_like_any_other() {
        let mut keys = SlowKeys::new(300);
        keys.key_pressed(A);
        keys.reset();
        // The release never arrives; the key is struck again.
        let again = ticket(keys.key_pressed(A));
        assert!(keys.accept(A, again));
        assert!(keys.key_released(A), "this release belongs to the accepted press");
        assert!(keys.key_released(A), "nothing is owed any more");
    }

    #[test]
    fn turning_it_off_throws_waiting_presses_away_and_then_stays_out_of_the_way() {
        let mut keys = SlowKeys::new(300);
        let held = ticket(keys.key_pressed(SHIFT));
        assert!(keys.accept(SHIFT, held));
        let waiting = ticket(keys.key_pressed(A));
        keys.configure(0);
        assert!(!keys.accept(A, waiting));
        assert!(!keys.is_idle(), "the swallowed release is still owed");
        assert_eq!(keys.key_pressed(B), Press::Deliver);
        assert!(keys.key_released(B));
        assert!(keys.key_released(SHIFT));
        assert!(!keys.key_released(A));
        assert!(keys.is_idle());
        // A key held through "off" does not skip the delay once it is on again.
        keys.configure(200);
        let press = keys.key_pressed(SHIFT);
        assert_eq!(press, Press::Wait { ticket: ticket(press), delay_ms: 200 });
    }

    #[test]
    fn a_key_struck_again_while_off_gets_its_release_delivered() {
        let mut keys = SlowKeys::new(300);
        keys.key_pressed(A);
        keys.configure(0);
        // The release of the thrown-away press was lost; the key is struck anew.
        assert_eq!(keys.key_pressed(A), Press::Deliver);
        assert!(keys.key_released(A));
        assert!(keys.is_idle());
    }

    #[test]
    fn a_new_delay_applies_to_the_next_press() {
        let mut keys = SlowKeys::new(300);
        let old = ticket(keys.key_pressed(A));
        keys.configure(500);
        assert!(!keys.accept(A, old), "it waited under the old delay");
        assert!(!keys.key_released(A));
        let press = keys.key_pressed(A);
        assert_eq!(press, Press::Wait { ticket: ticket(press), delay_ms: 500 });
    }
}
