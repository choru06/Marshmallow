// SPDX-License-Identifier: GPL-3.0-or-later
//! Bounded evidence for xdg activation requests.

use std::{collections::VecDeque, time::{Duration, Instant}};

const INPUT_MAX_AGE: Duration = Duration::from_secs(5);
const TOKEN_MAX_AGE: Duration = Duration::from_secs(10);
const MAX_INPUTS: usize = 64;
const MAX_TOKENS: usize = 64;
const MAX_TOKENS_PER_CLIENT: usize = 8;

/// The input path that actually delivered the activating press.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum InputKind {
    Keyboard,
    Pointer,
    Touch,
}

/// Canonical, live focus surfaces for the individual input devices.
pub struct FocusSources<S> {
    pub keyboard: Option<S>,
    pub pointer: Option<S>,
    pub touch: Option<S>,
}

impl<S> FocusSources<S> {
    fn for_input(&self, kind: InputKind) -> Option<&S> {
        match kind {
            InputKind::Keyboard => self.keyboard.as_ref(),
            InputKind::Pointer => self.pointer.as_ref(),
            InputKind::Touch => self.touch.as_ref(),
        }
    }
}

struct Input<C, S> {
    kind: InputKind,
    serial: u32,
    client: C,
    source: S,
    at: Instant,
    activates: bool,
}

struct Grant<C, T> {
    token: T,
    client: C,
    at: Instant,
}

/// Retains only observed input and grants derived from that evidence.
///
/// Serial numbers are opaque identifiers, including at u32 wraparound. A
/// numerically newer serial never proves that a client received an event.
/// Grants survive source-window closure so launchers may hand them to a newly
/// started process, but expire independently and are consumed on first use.
pub struct ActivationLedger<C, S, T> {
    inputs: VecDeque<Input<C, S>>,
    tokens: VecDeque<Grant<C, T>>,
}

impl<C, S, T> Default for ActivationLedger<C, S, T> {
    fn default() -> Self {
        Self { inputs: VecDeque::new(), tokens: VecDeque::new() }
    }
}

impl<C: Clone + PartialEq, S: PartialEq, T: PartialEq> ActivationLedger<C, S, T> {
    /// Records a delivered press, using the compositor's monotonic clock.
    pub fn observe(&mut self, kind: InputKind, serial: u32, client: C, source: S, now: Instant) {
        self.observe_input(kind, serial, client, source, now, true);
    }

    /// A press delivered through an existing popup grab may authorize a
    /// submenu, but does not grant permission to activate another window.
    pub fn observe_popup(&mut self, kind: InputKind, serial: u32, client: C, source: S, now: Instant) {
        self.observe_input(kind, serial, client, source, now, false);
    }

    fn observe_input(&mut self, kind: InputKind, serial: u32, client: C, source: S, now: Instant, activates: bool) {
        self.expire(now);
        self.inputs.retain(|input| input.serial != serial);
        if self.inputs.len() == MAX_INPUTS {
            let _ = self.inputs.pop_front();
        }
        self.inputs.push_back(Input { kind, serial, client, source, at: now, activates });
    }

    /// Check the exact delivered event and its device's current root surface.
    /// Popup-only input qualifies here, unlike activation token issuance.
    pub fn authorizes_popup(&self, serial: u32, client: &C, source: &S, focus: &FocusSources<S>, now: Instant) -> bool {
        self.authorizes_input(serial, client, Some(source), focus, now)
    }

    /// Authorizes a token only for the issuer's exact recent input event.
    /// Omitting the optional protocol surface infers it from that event.
    pub fn issue(
        &mut self,
        token: T,
        serial: u32,
        client: &C,
        requested_source: Option<&S>,
        focus: &FocusSources<S>,
        now: Instant,
    ) -> bool {
        self.expire(now);
        if self.tokens.len() >= MAX_TOKENS
            || self.tokens.iter().any(|grant| grant.token == token)
            || self.tokens.iter().filter(|grant| &grant.client == client).count() >= MAX_TOKENS_PER_CLIENT
        {
            return false;
        }
        if !self.matches_input(serial, client, requested_source, focus, now, true) {
            return false;
        }
        self.tokens.push_back(Grant { token, client: client.clone(), at: now });
        true
    }

    /// Checks an exact recently delivered press without minting an activation
    /// token. Popup requests may arrive after the corresponding release, and
    /// presses delivered through an existing popup grab also qualify.
    pub fn authorizes_input(
        &self,
        serial: u32,
        client: &C,
        requested_source: Option<&S>,
        focus: &FocusSources<S>,
        now: Instant,
    ) -> bool {
        self.matches_input(serial, client, requested_source, focus, now, false)
    }

    fn matches_input(
        &self,
        serial: u32,
        client: &C,
        requested_source: Option<&S>,
        focus: &FocusSources<S>,
        now: Instant,
        require_activation: bool,
    ) -> bool {
        self.inputs.iter().any(|input| {
            input.serial == serial
                && &input.client == client
                && (input.activates || !require_activation)
                && fresh(now, input.at, INPUT_MAX_AGE)
                && focus.for_input(input.kind) == Some(&input.source)
                && requested_source.map_or(true, |source| source == &input.source)
        })
    }

    /// Consumes a grant even if its eventual activation target is unsuitable.
    pub fn consume(&mut self, token: &T, now: Instant) -> bool {
        self.expire(now);
        let Some(index) = self.tokens.iter().position(|grant| &grant.token == token) else {
            return false;
        };
        let _ = self.tokens.remove(index);
        true
    }

    /// Whether a token is still in the bounded, approved pool after expiry.
    pub fn contains(&self, token: &T) -> bool {
        self.tokens.iter().any(|grant| &grant.token == token)
    }

    /// Expires abandoned tokens and old input without allocating.
    pub fn expire(&mut self, now: Instant) {
        self.inputs.retain(|input| fresh(now, input.at, INPUT_MAX_AGE));
        self.tokens.retain(|grant| fresh(now, grant.at, TOKEN_MAX_AGE));
    }

    /// Revokes both pending grants and their input evidence at a trust boundary.
    pub fn clear(&mut self) {
        self.inputs.clear();
        self.tokens.clear();
    }
}

fn fresh(now: Instant, at: Instant, max_age: Duration) -> bool {
    now.checked_duration_since(at).is_some_and(|age| age < max_age)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{Duration, Instant};

    type Ledger = ActivationLedger<u8, u16, u32>;

    fn keyboard_focus(surface: u16) -> FocusSources<u16> {
        FocusSources { keyboard: Some(surface), pointer: None, touch: None }
    }

    #[test]
    fn popup_only_input_cannot_mint_an_activation_token() {
        let now = Instant::now();
        let mut ledger = Ledger::default();
        ledger.observe_popup(InputKind::Keyboard, 42, 1, 10, now);
        assert!(ledger.authorizes_popup(42, &1, &10, &keyboard_focus(10), now));
        assert!(!ledger.issue(1, 42, &1, None, &keyboard_focus(10), now));
    }

    #[test]
    fn popup_authority_requires_the_issuing_client_and_exact_root() {
        let now = Instant::now();
        let mut ledger = Ledger::default();
        ledger.observe(InputKind::Keyboard, 42, 1, 10, now);
        assert!(!ledger.authorizes_popup(42, &2, &10, &keyboard_focus(10), now));
        assert!(!ledger.authorizes_popup(42, &1, &11, &keyboard_focus(11), now));
        assert!(!ledger.authorizes_popup(43, &1, &10, &keyboard_focus(10), now));
        assert!(ledger.authorizes_popup(42, &1, &10, &keyboard_focus(10), now));
    }

    #[test]
    fn popup_authority_tracks_device_focus_and_expires() {
        let now = Instant::now();
        let mut ledger = Ledger::default();
        ledger.observe_popup(InputKind::Pointer, u32::MAX, 1, 10, now);
        let focus = FocusSources { keyboard: Some(20), pointer: Some(10), touch: None };
        assert!(ledger.authorizes_popup(u32::MAX, &1, &10, &focus, now));
        assert!(!ledger.authorizes_popup(u32::MAX, &1, &10, &keyboard_focus(10), now));
        assert!(!ledger.authorizes_popup(u32::MAX, &1, &10, &focus, now + INPUT_MAX_AGE));
    }

    #[test]
    fn exact_delivered_serial_is_required_even_across_wraparound() {
        let now = Instant::now();
        let mut ledger = Ledger::default();
        ledger.observe(InputKind::Keyboard, u32::MAX, 1, 10, now);
        ledger.observe(InputKind::Keyboard, 0, 1, 10, now);
        assert!(!ledger.issue(1, 1, &1, None, &keyboard_focus(10), now));
        assert!(!ledger.issue(2, u32::MAX - 1, &1, None, &keyboard_focus(10), now));
        assert!(ledger.issue(3, u32::MAX, &1, None, &keyboard_focus(10), now));
        assert!(ledger.issue(4, 0, &1, None, &keyboard_focus(10), now));
    }

    #[test]
    fn another_client_cannot_borrow_a_known_input_serial() {
        let now = Instant::now();
        let mut ledger = Ledger::default();
        ledger.observe(InputKind::Keyboard, 42, 1, 10, now);
        assert!(!ledger.issue(1, 42, &2, None, &keyboard_focus(10), now));
        assert!(ledger.issue(2, 42, &1, None, &keyboard_focus(10), now));
    }

    #[test]
    fn optional_surface_is_inferred_but_an_unrelated_surface_is_rejected() {
        let now = Instant::now();
        let mut ledger = Ledger::default();
        ledger.observe(InputKind::Keyboard, 42, 1, 10, now);
        assert!(!ledger.issue(1, 42, &1, Some(&11), &keyboard_focus(10), now));
        assert!(ledger.issue(2, 42, &1, None, &keyboard_focus(10), now));
        assert!(ledger.issue(3, 42, &1, Some(&10), &keyboard_focus(10), now));
    }

    #[test]
    fn keyboard_serial_loses_authority_when_keyboard_focus_changes() {
        let now = Instant::now();
        let mut ledger = Ledger::default();
        ledger.observe(InputKind::Keyboard, 42, 1, 10, now);
        let focus = FocusSources { keyboard: Some(11), pointer: Some(10), touch: None };
        assert!(!ledger.issue(1, 42, &1, None, &focus, now));
    }

    #[test]
    fn real_pointer_click_can_authorize_a_non_keyboard_panel() {
        let now = Instant::now();
        let mut ledger = Ledger::default();
        ledger.observe(InputKind::Pointer, 42, 1, 10, now);
        let focus = FocusSources { keyboard: Some(20), pointer: Some(10), touch: None };
        assert!(ledger.issue(1, 42, &1, None, &focus, now));
        let departed = FocusSources { keyboard: Some(20), pointer: Some(30), touch: None };
        assert!(!ledger.issue(2, 42, &1, None, &departed, now));
    }

    #[test]
    fn touch_authority_uses_the_touch_focus() {
        let now = Instant::now();
        let mut ledger = Ledger::default();
        ledger.observe(InputKind::Touch, 42, 1, 10, now);
        let focus = FocusSources { keyboard: None, pointer: None, touch: Some(10) };
        assert!(ledger.issue(1, 42, &1, None, &focus, now));
        assert!(!ledger.issue(2, 42, &1, None, &keyboard_focus(10), now));
    }

    #[test]
    fn old_or_future_input_timestamps_cannot_mint_tokens() {
        let now = Instant::now();
        let mut ledger = Ledger::default();
        ledger.observe(InputKind::Keyboard, 42, 1, 10, now);
        assert!(ledger.issue(1, 42, &1, None, &keyboard_focus(10), now + Duration::from_millis(4999)));
        assert!(!ledger.issue(2, 42, &1, None, &keyboard_focus(10), now + Duration::from_secs(5)));
        ledger.observe(InputKind::Keyboard, 43, 1, 10, now + Duration::from_secs(20));
        assert!(!ledger.issue(3, 43, &1, None, &keyboard_focus(10), now));
    }

    #[test]
    fn activation_token_is_consumed_once_and_expires() {
        let now = Instant::now();
        let mut ledger = Ledger::default();
        ledger.observe(InputKind::Keyboard, 42, 1, 10, now);
        assert!(ledger.issue(1, 42, &1, None, &keyboard_focus(10), now));
        assert!(ledger.issue(2, 42, &1, None, &keyboard_focus(10), now));
        assert!(ledger.consume(&1, now + Duration::from_millis(9999)));
        assert!(!ledger.consume(&1, now + Duration::from_millis(9999)));
        assert!(!ledger.consume(&2, now + Duration::from_secs(10)));
    }

    #[test]
    fn lock_or_host_focus_boundary_invalidates_inputs_and_tokens() {
        let now = Instant::now();
        let mut ledger = Ledger::default();
        ledger.observe(InputKind::Keyboard, 42, 1, 10, now);
        assert!(ledger.issue(1, 42, &1, None, &keyboard_focus(10), now));
        ledger.clear();
        assert!(!ledger.consume(&1, now));
        assert!(!ledger.issue(2, 42, &1, None, &keyboard_focus(10), now));
        ledger.observe(InputKind::Keyboard, 43, 1, 10, now);
        assert!(ledger.issue(3, 43, &1, None, &keyboard_focus(10), now));
    }

    #[test]
    fn recent_input_storage_evicts_oldest_without_losing_latest() {
        let now = Instant::now();
        let mut ledger = Ledger::default();
        for serial in 1..=65 {
            ledger.observe(InputKind::Keyboard, serial, 1, 10, now);
        }
        assert!(!ledger.issue(1, 1, &1, None, &keyboard_focus(10), now));
        assert!(ledger.issue(2, 65, &1, None, &keyboard_focus(10), now));
    }

    #[test]
    fn token_quota_is_per_client_and_consumption_releases_capacity() {
        let now = Instant::now();
        let mut ledger = Ledger::default();
        ledger.observe(InputKind::Keyboard, 42, 1, 10, now);
        ledger.observe(InputKind::Keyboard, 43, 2, 20, now);
        for token in 1..=8 {
            assert!(ledger.issue(token, 42, &1, None, &keyboard_focus(10), now));
        }
        assert!(!ledger.issue(9, 42, &1, None, &keyboard_focus(10), now));
        assert!(ledger.issue(10, 43, &2, None, &keyboard_focus(20), now));
        assert!(ledger.consume(&1, now));
        assert!(ledger.issue(11, 42, &1, None, &keyboard_focus(10), now));
    }

    #[test]
    fn global_token_quota_recovers_after_expiry() {
        let now = Instant::now();
        let mut ledger = Ledger::default();
        for client in 1..=8 {
            ledger.observe(InputKind::Keyboard, client as u32, client, client as u16, now);
            for n in 0..8 {
                assert!(ledger.issue(client as u32 * 100 + n, client as u32, &client, None,
                    &keyboard_focus(client as u16), now));
            }
        }
        ledger.observe(InputKind::Keyboard, 9, 9, 9, now);
        assert!(!ledger.issue(999, 9, &9, None, &keyboard_focus(9), now));
        let later = now + Duration::from_secs(10);
        ledger.observe(InputKind::Keyboard, 10, 9, 9, later);
        assert!(ledger.issue(1000, 10, &9, None, &keyboard_focus(9), later));
        assert!(!ledger.contains(&100));
    }
}
