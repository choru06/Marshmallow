// SPDX-License-Identifier: GPL-3.0-or-later
//! Sticky keys and bounce keys: which physical key events the seat gets.
//!
//! A pure state machine: plain keycodes, event times in milliseconds and
//! small enums, no compositor types. [`KeyFilter`] is told about every
//! *physical* key transition and answers whether the seat should see it and
//! which keys the compositor must release on the user's behalf afterwards.
//! The seat-facing half is `input/sticky_keys.rs`. Both features are off by
//! default (`[accessibility] sticky_keys` and `bounce_keys_ms`).
//!
//! # Bounce keys
//! A press of a key within `bounce_ms` after the previous *physical* release
//! of that same key is dropped together with its matching release. An ignored
//! strike restarts the window, so a chattering key stays quiet until it has
//! rested for the whole interval. Applies to modifiers too. Runs before
//! sticky keys: a bounced strike never latches, locks or uses up a modifier.
//!
//! # Sticky keys
//! The seat keeps seeing a modifier as held because its release is withheld,
//! so XKB state, clients and compositor keybindings need no special case.
//! - Tapping a modifier alone latches it: its release is withheld until the
//!   next ordinary key or pointer button.
//! - Tapping the same modifier again (either the left or the right key) locks
//!   it; a third tap releases it.
//! - A modifier held while an ordinary key or pointer button is pressed is a
//!   plain chord and does not latch. Holding two modifiers together and
//!   letting go latches both.
//! - Lock keys and layout-switch keys pass through untouched.
//!
//! A latch ends right after the *press* of the ordinary key has been
//! delivered, not after that key's release. This is what an XKB latch does,
//! and it keeps the modifier to exactly one key event: shortcuts in clients
//! and compositor keybindings act on the press and already saw the modifier,
//! a key held long enough to repeat does not repeat the whole chord (Ctrl+W
//! closing every tab), and a second key pressed before the first is let go is
//! typed plain. A pointer button is different: clients often decide what a
//! click means when the button comes back up, so a latch survives until the
//! button's release has been delivered.

/// Largest accepted `[accessibility] bounce_keys_ms`.
pub const MAX_BOUNCE_MS: u32 = 2000;

/// `[accessibility] sticky_keys` and `bounce_keys_ms`.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Settings {
    pub sticky: bool,
    /// Debounce interval in milliseconds; 0 turns bounce keys off.
    pub bounce_ms: u32,
}

/// The modifiers that can stick. Left and right keys count as the same one.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Modifier {
    Shift,
    Ctrl,
    Alt,
    Super,
    AltGr,
    Meta,
    Hyper,
}

const MODIFIERS: usize = 7;

/// The modifiers as IPC names them, in the order of [`Modifier`].
const MODIFIER_NAMES: [&str; MODIFIERS] = ["shift", "ctrl", "alt", "super", "altgr", "meta", "hyper"];

/// What a key is to sticky keys, from its unshifted keysym.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum KeyClass {
    Modifier(Modifier),
    /// Lock and layout keys: they neither stick nor use up a latch.
    Passive,
    Other,
}

fn classify_keysym(raw: u32) -> KeyClass {
    match raw {
        0xffe1 | 0xffe2 => KeyClass::Modifier(Modifier::Shift),
        0xffe3 | 0xffe4 => KeyClass::Modifier(Modifier::Ctrl),
        0xffe7 | 0xffe8 => KeyClass::Modifier(Modifier::Meta),
        0xffe9 | 0xffea => KeyClass::Modifier(Modifier::Alt),
        0xffeb | 0xffec => KeyClass::Modifier(Modifier::Super),
        0xffed | 0xffee => KeyClass::Modifier(Modifier::Hyper),
        // ISO_Level3_Shift.
        0xfe03 => KeyClass::Modifier(Modifier::AltGr),
        // Caps_Lock, Shift_Lock, Num_Lock, Scroll_Lock, Mode_switch and the
        // other ISO level and group keys (ISO_Lock..=ISO_Level5_Lock).
        0xffe5 | 0xffe6 | 0xff7f | 0xff14 | 0xff7e | 0xfe01..=0xfe13 => KeyClass::Passive,
        _ => KeyClass::Other,
    }
}

/// Classifies a key from its level-one keysyms in the active layout.
pub fn classify(keysyms: impl IntoIterator<Item = u32>) -> KeyClass {
    keysyms.into_iter().map(classify_keysym).find(|class| *class != KeyClass::Other).unwrap_or(KeyClass::Other)
}

/// The decision for one physical key event.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Outcome {
    /// Deliver the event itself to the seat.
    pub forward: bool,
    /// Keys to release on the seat once the event has been delivered.
    pub release_after: Vec<u32>,
}

impl Outcome {
    fn pass(forward: bool) -> Self {
        Self { forward, release_after: Vec::new() }
    }

    fn forward() -> Self {
        Self::pass(true)
    }

    fn swallow() -> Self {
        Self::pass(false)
    }
}

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
enum Stage {
    #[default]
    Idle,
    /// Held for the next ordinary key or pointer button.
    Latched,
    /// Held until tapped again.
    Locked,
}

/// One modifier. While `stage` is not idle the seat still sees `key` pressed:
/// its press was delivered and its release is being withheld.
#[derive(Debug, Clone, Copy, Default)]
struct Slot {
    stage: Stage,
    key: u32,
}

/// What a physical modifier press was when it went down.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Role {
    /// Delivered: a first tap or an ordinary hold.
    First,
    /// Swallowed while latched: the tap that locks.
    Second,
    /// Swallowed while locked: the tap that releases.
    Third,
}

/// A modifier key that is physically down.
#[derive(Debug, Clone, Copy)]
struct DownKey {
    key: u32,
    modifier: Modifier,
    role: Role,
    /// An ordinary key or pointer button went down meanwhile.
    used: bool,
}

/// Sticky-key and bounce-key state for one seat.
#[derive(Debug, Default)]
pub struct KeyFilter {
    settings: Settings,
    /// Keys whose physical press the seat never saw; their release is
    /// swallowed as well.
    swallowed: Vec<u32>,
    /// `(key, time)` of physical releases younger than the bounce interval.
    released: Vec<(u32, u32)>,
    slots: [Slot; MODIFIERS],
    down: Vec<DownKey>,
}

/// What sticky keys hold right now, for IPC and an on-screen indicator.
///
/// It names modifiers only. Which ordinary key was pressed, a keycode or an
/// event time is never part of it.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct StickySnapshot {
    /// `[accessibility] sticky_keys`.
    enabled: bool,
    /// Held for the next ordinary key or click; indexed like [`Modifier`].
    latched: [bool; MODIFIERS],
    /// Held until tapped again.
    locked: [bool; MODIFIERS],
}

impl StickySnapshot {
    /// The same setting with no modifier named.
    pub fn without_modifiers(self) -> Self {
        Self { enabled: self.enabled, ..Self::default() }
    }

    /// The three members without surrounding braces, shared by the `status`
    /// reply and the `sticky_keys` event. Every value is a JSON literal or a
    /// fixed word, so nothing needs escaping.
    pub fn json_fields(&self) -> String {
        format!(
            "\"enabled\":{},\"latched\":{},\"locked\":{}",
            self.enabled,
            names_json(&self.latched),
            names_json(&self.locked),
        )
    }
}

/// A JSON array of the marked modifiers' names, in the fixed order.
fn names_json(marked: &[bool; MODIFIERS]) -> String {
    let names: Vec<String> = MODIFIER_NAMES.iter().zip(marked.iter())
        .filter(|(_, on)| **on)
        .map(|(name, _)| format!("\"{name}\""))
        .collect();
    format!("[{}]", names.join(","))
}

impl KeyFilter {
    pub fn new(settings: Settings) -> Self {
        Self { settings, ..Self::default() }
    }

    /// True when every event can go straight to the seat.
    pub fn is_idle(&self) -> bool {
        !self.settings.sticky && self.settings.bounce_ms == 0 && self.swallowed.is_empty()
    }

    /// Which modifiers are latched and which are locked. Reading it changes
    /// nothing. A modifier that is merely held down is neither.
    pub fn snapshot(&self) -> StickySnapshot {
        let mut snapshot = StickySnapshot { enabled: self.settings.sticky, ..StickySnapshot::default() };
        for (index, slot) in self.slots.iter().enumerate() {
            snapshot.latched[index] = slot.stage == Stage::Latched;
            snapshot.locked[index] = slot.stage == Stage::Locked;
        }
        snapshot
    }

    /// Applies new settings. Returns the keys to release on the seat.
    pub fn configure(&mut self, settings: Settings) -> Vec<u32> {
        let release = self.reset();
        self.settings = settings;
        release
    }

    /// Drops every latch and lock. Returns the keys to release on the seat.
    ///
    /// Keys that are physically down stay consistent: a delivered press still
    /// gets its release delivered, a swallowed press still has its release
    /// swallowed.
    pub fn reset(&mut self) -> Vec<u32> {
        let mut release = Vec::new();
        for slot in &mut self.slots {
            if slot.stage != Stage::Idle {
                slot.stage = Stage::Idle;
                release.push(slot.key);
            }
        }
        for down in self.down.drain(..) {
            if down.role != Role::First {
                self.swallowed.push(down.key);
            }
        }
        release
    }

    pub fn key_pressed(&mut self, key: u32, time: u32, class: KeyClass) -> Outcome {
        self.forget_old_releases(time);
        // A repeat of a press the seat never saw.
        if self.swallowed.contains(&key) {
            return Outcome::swallow();
        }
        if self.released.iter().any(|(released, _)| *released == key) {
            self.swallowed.push(key);
            return Outcome::swallow();
        }
        // A repeat (or a lost release) of a tracked modifier changes nothing.
        if let Some(down) = self.down.iter().find(|down| down.key == key) {
            return Outcome::pass(down.role == Role::First);
        }
        if !self.settings.sticky {
            return Outcome::forward();
        }
        match class {
            KeyClass::Modifier(modifier) => {
                let role = match self.slots[modifier as usize].stage {
                    Stage::Idle => Role::First,
                    Stage::Latched => Role::Second,
                    Stage::Locked => Role::Third,
                };
                self.down.push(DownKey { key, modifier, role, used: false });
                Outcome::pass(role == Role::First)
            }
            KeyClass::Passive => Outcome::forward(),
            KeyClass::Other => {
                self.mark_used();
                Outcome { forward: true, release_after: self.take_latched() }
            }
        }
    }

    pub fn key_released(&mut self, key: u32, time: u32) -> Outcome {
        self.forget_old_releases(time);
        if self.settings.bounce_ms > 0 {
            self.released.retain(|(released, _)| *released != key);
            self.released.push((key, time));
        }
        if let Some(index) = self.swallowed.iter().position(|swallowed| *swallowed == key) {
            self.swallowed.swap_remove(index);
            return Outcome::swallow();
        }
        if let Some(index) = self.down.iter().position(|down| down.key == key) {
            let down = self.down.swap_remove(index);
            return self.modifier_released(down);
        }
        // Session recovery sweeps every key the seat still holds, including
        // one held here for the user. Let go of it instead of releasing twice.
        if let Some(slot) = self.slots.iter_mut().find(|slot| slot.stage != Stage::Idle && slot.key == key) {
            slot.stage = Stage::Idle;
        }
        Outcome::forward()
    }

    /// A pointer button uses up latched modifiers like an ordinary key, but
    /// only once it is released (see the module documentation).
    pub fn pointer_button(&mut self, pressed: bool) -> Vec<u32> {
        if pressed {
            self.mark_used();
            Vec::new()
        } else {
            self.take_latched()
        }
    }

    fn modifier_released(&mut self, down: DownKey) -> Outcome {
        let slot = &mut self.slots[down.modifier as usize];
        match (down.role, slot.stage) {
            (Role::First, Stage::Idle) if !down.used => {
                *slot = Slot { stage: Stage::Latched, key: down.key };
                Outcome::swallow()
            }
            // A plain chord, or the other key of the pair already sticks.
            (Role::First, _) => Outcome::forward(),
            (Role::Second, Stage::Latched) if !down.used => {
                slot.stage = Stage::Locked;
                Outcome::swallow()
            }
            // The third tap, or a second tap that was held as a chord.
            (Role::Second, Stage::Latched) | (Role::Third, Stage::Locked) => {
                slot.stage = Stage::Idle;
                if slot.key == down.key {
                    Outcome::forward()
                } else {
                    Outcome { forward: false, release_after: vec![slot.key] }
                }
            }
            // The hold this tap belonged to is already gone.
            (Role::Second | Role::Third, _) => Outcome::swallow(),
        }
    }

    fn mark_used(&mut self) {
        for down in &mut self.down {
            down.used = true;
        }
    }

    /// Ends every latch. A second tap that is still physically down keeps its
    /// modifier; releasing that key ends the latch instead.
    fn take_latched(&mut self) -> Vec<u32> {
        let mut release = Vec::new();
        for (index, slot) in self.slots.iter_mut().enumerate() {
            let second_tap_down = self.down.iter()
                .any(|down| down.modifier as usize == index && down.role == Role::Second);
            if slot.stage == Stage::Latched && !second_tap_down {
                slot.stage = Stage::Idle;
                release.push(slot.key);
            }
        }
        release
    }

    // Wrapping arithmetic: event times are a 32-bit millisecond counter. A
    // time that runs backwards reads as far outside the interval.
    fn forget_old_releases(&mut self, now: u32) {
        let interval = self.settings.bounce_ms;
        self.released.retain(|(_, at)| now.wrapping_sub(*at) < interval);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // xkb keycodes of a US keyboard.
    const SHIFT_L: u32 = 50;
    const SHIFT_R: u32 = 62;
    const CTRL_L: u32 = 37;
    const ALT_L: u32 = 64;
    const SUPER_L: u32 = 133;
    const CAPS: u32 = 66;
    const A: u32 = 38;
    const B: u32 = 56;
    const DELETE: u32 = 119;

    fn class_of(key: u32) -> KeyClass {
        match key {
            SHIFT_L | SHIFT_R => KeyClass::Modifier(Modifier::Shift),
            CTRL_L => KeyClass::Modifier(Modifier::Ctrl),
            ALT_L => KeyClass::Modifier(Modifier::Alt),
            SUPER_L => KeyClass::Modifier(Modifier::Super),
            CAPS => KeyClass::Passive,
            _ => KeyClass::Other,
        }
    }

    const STICKY: Settings = Settings { sticky: true, bounce_ms: 0 };

    fn bounce(ms: u32) -> Settings {
        Settings { sticky: false, bounce_ms: ms }
    }

    /// The filter plus the seat it feeds. Panics when the seat would see an
    /// unbalanced event: a press of a key it holds or a release of one it
    /// does not.
    struct Rig {
        filter: KeyFilter,
        seat: Vec<u32>,
        log: Vec<(u32, bool)>,
        time: u32,
    }

    impl Rig {
        fn new(settings: Settings) -> Self {
            Self { filter: KeyFilter::new(settings), seat: Vec::new(), log: Vec::new(), time: 1000 }
        }

        fn emit(&mut self, key: u32, pressed: bool) {
            if pressed {
                assert!(!self.seat.contains(&key), "key {key} pressed twice on the seat: {:?}", self.log);
                self.seat.push(key);
            } else {
                let index = self.seat.iter().position(|held| *held == key);
                let index = index.unwrap_or_else(|| panic!("key {key} released but not held: {:?}", self.log));
                self.seat.remove(index);
            }
            self.log.push((key, pressed));
        }

        fn release_all(&mut self, keys: Vec<u32>) {
            for key in keys {
                self.emit(key, false);
            }
        }

        fn apply(&mut self, key: u32, pressed: bool, outcome: Outcome) {
            if outcome.forward {
                self.emit(key, pressed);
            }
            self.release_all(outcome.release_after);
        }

        fn press_at(&mut self, key: u32, time: u32) {
            let outcome = self.filter.key_pressed(key, time, class_of(key));
            self.apply(key, true, outcome);
        }

        fn release_at(&mut self, key: u32, time: u32) {
            let outcome = self.filter.key_released(key, time);
            self.apply(key, false, outcome);
        }

        fn press(&mut self, key: u32) {
            self.time += 500;
            self.press_at(key, self.time);
        }

        fn release(&mut self, key: u32) {
            self.time += 500;
            self.release_at(key, self.time);
        }

        fn tap(&mut self, key: u32) {
            self.press(key);
            self.release(key);
        }

        fn button(&mut self, pressed: bool) {
            let keys = self.filter.pointer_button(pressed);
            self.release_all(keys);
        }

        fn click(&mut self) {
            self.button(true);
            self.button(false);
        }

        fn reset(&mut self) {
            let keys = self.filter.reset();
            self.release_all(keys);
        }

        fn configure(&mut self, settings: Settings) {
            let keys = self.filter.configure(settings);
            self.release_all(keys);
        }

        /// The seat's event log since the last call.
        fn take(&mut self) -> Vec<(u32, bool)> {
            std::mem::take(&mut self.log)
        }
    }

    const DOWN: bool = true;
    const UP: bool = false;

    #[test]
    fn everything_passes_through_when_both_features_are_off() {
        let mut rig = Rig::new(Settings::default());
        assert!(rig.filter.is_idle());
        rig.tap(SHIFT_L);
        rig.press(CTRL_L);
        rig.tap(A);
        rig.release(CTRL_L);
        rig.click();
        assert_eq!(rig.take(), [
            (SHIFT_L, DOWN), (SHIFT_L, UP), (CTRL_L, DOWN), (A, DOWN), (A, UP), (CTRL_L, UP),
        ]);
        assert!(rig.filter.is_idle());
        assert!(!KeyFilter::new(STICKY).is_idle());
        assert!(!KeyFilter::new(bounce(1)).is_idle());
    }

    #[test]
    fn a_tapped_modifier_stays_down_for_exactly_the_next_key_press() {
        let mut rig = Rig::new(STICKY);
        rig.tap(SHIFT_L);
        assert_eq!(rig.take(), [(SHIFT_L, DOWN)], "the release is withheld");
        rig.press(A);
        assert_eq!(rig.take(), [(A, DOWN), (SHIFT_L, UP)], "released right after the press was delivered");
        rig.release(A);
        rig.tap(B);
        assert_eq!(rig.take(), [(A, UP), (B, DOWN), (B, UP)]);
        assert!(rig.seat.is_empty());
    }

    #[test]
    fn a_second_key_rolled_over_the_first_is_typed_plain() {
        let mut rig = Rig::new(STICKY);
        rig.tap(SHIFT_L);
        rig.press(A);
        rig.press(B);
        rig.release(A);
        rig.release(B);
        assert_eq!(rig.take(), [(SHIFT_L, DOWN), (A, DOWN), (SHIFT_L, UP), (B, DOWN), (A, UP), (B, UP)]);
    }

    #[test]
    fn a_second_tap_locks_and_a_third_tap_releases() {
        let mut rig = Rig::new(STICKY);
        rig.tap(CTRL_L);
        rig.tap(CTRL_L);
        assert_eq!(rig.take(), [(CTRL_L, DOWN)], "the locking tap is swallowed");
        rig.tap(A);
        rig.tap(B);
        assert_eq!(rig.take(), [(A, DOWN), (A, UP), (B, DOWN), (B, UP)], "a lock outlives ordinary keys");
        assert_eq!(rig.seat, [CTRL_L]);
        rig.press(CTRL_L);
        assert!(rig.take().is_empty(), "the modifier stays down until the third tap is let go");
        rig.release(CTRL_L);
        assert_eq!(rig.take(), [(CTRL_L, UP)]);
        // Back to the beginning: the next tap latches again.
        rig.tap(CTRL_L);
        rig.tap(A);
        assert_eq!(rig.take(), [(CTRL_L, DOWN), (A, DOWN), (CTRL_L, UP), (A, UP)]);
    }

    #[test]
    fn several_modifiers_latch_together_and_are_released_together() {
        let mut rig = Rig::new(STICKY);
        rig.tap(CTRL_L);
        rig.tap(ALT_L);
        assert_eq!(rig.seat, [CTRL_L, ALT_L]);
        rig.tap(DELETE);
        assert_eq!(rig.take(), [
            (CTRL_L, DOWN), (ALT_L, DOWN), (DELETE, DOWN), (CTRL_L, UP), (ALT_L, UP), (DELETE, UP),
        ]);
    }

    #[test]
    fn a_latch_and_a_lock_combine() {
        let mut rig = Rig::new(STICKY);
        rig.tap(SUPER_L);
        rig.tap(SUPER_L);
        rig.tap(SHIFT_L);
        rig.tap(A);
        assert_eq!(rig.seat, [SUPER_L], "only the latch ended");
        rig.tap(A);
        rig.tap(SUPER_L);
        assert!(rig.seat.is_empty());
    }

    #[test]
    fn a_modifier_held_as_a_chord_behaves_normally() {
        let mut rig = Rig::new(STICKY);
        rig.press(SHIFT_L);
        rig.tap(A);
        rig.tap(B);
        rig.release(SHIFT_L);
        assert_eq!(rig.take(), [(SHIFT_L, DOWN), (A, DOWN), (A, UP), (B, DOWN), (B, UP), (SHIFT_L, UP)]);
        // A chord uses up an earlier latch but not the modifier that is held.
        rig.tap(CTRL_L);
        rig.press(SHIFT_L);
        rig.press(A);
        assert_eq!(rig.seat, [SHIFT_L, A]);
        rig.release(A);
        rig.release(SHIFT_L);
        assert!(rig.seat.is_empty());
    }

    #[test]
    fn modifiers_held_together_without_another_key_latch_together() {
        let mut rig = Rig::new(STICKY);
        rig.press(CTRL_L);
        rig.press(ALT_L);
        rig.release(CTRL_L);
        rig.release(ALT_L);
        assert_eq!(rig.take(), [(CTRL_L, DOWN), (ALT_L, DOWN)]);
        rig.tap(DELETE);
        assert!(rig.seat.is_empty());
    }

    #[test]
    fn left_and_right_keys_are_the_same_modifier() {
        let mut rig = Rig::new(STICKY);
        rig.tap(SHIFT_L);
        rig.tap(SHIFT_R);
        assert_eq!(rig.take(), [(SHIFT_L, DOWN)], "the right key locks what the left key latched");
        rig.tap(A);
        assert_eq!(rig.seat, [SHIFT_L]);
        rig.take();
        rig.tap(SHIFT_R);
        assert_eq!(rig.take(), [(SHIFT_L, UP)], "the seat is told about the key it saw go down");
        // Both keys down together, let go one after the other: one latch.
        rig.press(SHIFT_L);
        rig.press(SHIFT_R);
        rig.release(SHIFT_L);
        rig.release(SHIFT_R);
        assert_eq!(rig.take(), [(SHIFT_L, DOWN), (SHIFT_R, DOWN), (SHIFT_R, UP)]);
        rig.tap(A);
        assert!(rig.seat.is_empty());
    }

    #[test]
    fn a_second_tap_held_as_a_chord_ends_the_latch_on_release() {
        let mut rig = Rig::new(STICKY);
        rig.tap(SHIFT_L);
        rig.press(SHIFT_L);
        rig.tap(A);
        rig.tap(B);
        assert_eq!(rig.seat, [SHIFT_L], "still held: the key is physically down");
        rig.release(SHIFT_L);
        assert_eq!(rig.take(), [(SHIFT_L, DOWN), (A, DOWN), (A, UP), (B, DOWN), (B, UP), (SHIFT_L, UP)]);
        // The same with the other key of the pair.
        rig.tap(SHIFT_L);
        rig.press(SHIFT_R);
        rig.tap(A);
        rig.release(SHIFT_R);
        assert_eq!(rig.take(), [(SHIFT_L, DOWN), (A, DOWN), (A, UP), (SHIFT_L, UP)]);
    }

    #[test]
    fn lock_keys_neither_stick_nor_use_up_a_latch() {
        let mut rig = Rig::new(STICKY);
        rig.tap(CAPS);
        assert_eq!(rig.take(), [(CAPS, DOWN), (CAPS, UP)]);
        rig.tap(SHIFT_L);
        rig.tap(CAPS);
        assert_eq!(rig.seat, [SHIFT_L], "Caps Lock left the latch alone");
        // Held Shift plus Caps Lock is not a chord either.
        rig.tap(A);
        rig.press(SHIFT_L);
        rig.tap(CAPS);
        rig.release(SHIFT_L);
        assert_eq!(rig.seat, [SHIFT_L]);
    }

    #[test]
    fn a_pointer_button_uses_a_latch_once_it_is_released() {
        let mut rig = Rig::new(STICKY);
        rig.tap(CTRL_L);
        rig.button(true);
        assert_eq!(rig.seat, [CTRL_L], "still down while the button is");
        rig.button(false);
        assert!(rig.seat.is_empty());
        // A lock is not affected.
        rig.tap(CTRL_L);
        rig.tap(CTRL_L);
        rig.click();
        assert_eq!(rig.seat, [CTRL_L]);
    }

    #[test]
    fn a_modifier_held_for_a_click_does_not_latch() {
        let mut rig = Rig::new(STICKY);
        rig.press(CTRL_L);
        rig.click();
        rig.click();
        rig.release(CTRL_L);
        assert_eq!(rig.take(), [(CTRL_L, DOWN), (CTRL_L, UP)]);
    }

    #[test]
    fn reset_releases_latches_and_locks() {
        let mut rig = Rig::new(STICKY);
        rig.tap(SHIFT_L);
        rig.tap(CTRL_L);
        rig.tap(CTRL_L);
        assert_eq!(rig.seat, [SHIFT_L, CTRL_L]);
        rig.reset();
        assert!(rig.seat.is_empty());
        rig.reset();
        // Sticky keys keep working afterwards.
        rig.tap(SHIFT_L);
        assert_eq!(rig.seat, [SHIFT_L]);
    }

    #[test]
    fn reset_keeps_physically_held_keys_balanced() {
        // A plain hold: its release is still delivered.
        let mut rig = Rig::new(STICKY);
        rig.press(SHIFT_L);
        rig.reset();
        assert_eq!(rig.seat, [SHIFT_L]);
        rig.release(SHIFT_L);
        assert!(rig.seat.is_empty(), "a reset is not a tap");

        // The locking tap is down: the hold ends now, its release stays swallowed.
        rig.tap(SHIFT_L);
        rig.press(SHIFT_L);
        rig.take();
        rig.reset();
        assert_eq!(rig.take(), [(SHIFT_L, UP)]);
        rig.release(SHIFT_L);
        assert!(rig.take().is_empty());

        // The same for the releasing tap on the other key of the pair.
        rig.tap(SHIFT_L);
        rig.tap(SHIFT_L);
        rig.press(SHIFT_R);
        rig.reset();
        rig.release(SHIFT_R);
        assert_eq!(rig.take(), [(SHIFT_L, DOWN), (SHIFT_L, UP)]);
    }

    #[test]
    fn turning_sticky_keys_off_releases_everything_and_stops_latching() {
        let mut rig = Rig::new(STICKY);
        rig.tap(ALT_L);
        rig.tap(SUPER_L);
        rig.tap(SUPER_L);
        rig.press(SUPER_L);
        rig.configure(Settings::default());
        assert!(rig.seat.is_empty());
        assert!(!rig.filter.is_idle(), "one swallowed press is still down");
        rig.release(SUPER_L);
        assert!(rig.filter.is_idle());
        rig.take();
        rig.tap(SHIFT_L);
        assert_eq!(rig.take(), [(SHIFT_L, DOWN), (SHIFT_L, UP)]);
    }

    #[test]
    fn keys_already_held_when_sticky_keys_are_enabled_are_released_normally() {
        let mut rig = Rig::new(Settings::default());
        rig.press(SHIFT_L);
        rig.press(A);
        rig.configure(STICKY);
        rig.release(A);
        rig.release(SHIFT_L);
        assert_eq!(rig.take(), [(SHIFT_L, DOWN), (A, DOWN), (A, UP), (SHIFT_L, UP)]);
        rig.tap(SHIFT_L);
        assert_eq!(rig.seat, [SHIFT_L]);
    }

    #[test]
    fn a_release_swept_by_session_recovery_ends_the_hold_without_a_second_release() {
        let mut rig = Rig::new(STICKY);
        rig.tap(SHIFT_L);
        rig.tap(CTRL_L);
        rig.tap(CTRL_L);
        // Recovery releases every key the seat holds, then resets.
        rig.release(SHIFT_L);
        rig.release(CTRL_L);
        assert!(rig.seat.is_empty());
        rig.reset();
        assert!(rig.take().ends_with(&[(SHIFT_L, UP), (CTRL_L, UP)]));
        // A key that is physically down when its keyboard disappears is
        // released by recovery too; the reset that follows undoes the latch.
        rig.press(ALT_L);
        rig.release(ALT_L);
        rig.reset();
        assert_eq!(rig.take(), [(ALT_L, DOWN), (ALT_L, UP)]);
    }

    #[test]
    fn repeated_presses_change_nothing() {
        let mut filter = KeyFilter::new(STICKY);
        assert!(filter.key_pressed(SHIFT_L, 1, class_of(SHIFT_L)).forward);
        assert!(filter.key_pressed(SHIFT_L, 2, class_of(SHIFT_L)).forward, "a repeat of a delivered press");
        assert_eq!(filter.key_released(SHIFT_L, 3), Outcome::swallow(), "still one tap");
        assert_eq!(filter.key_pressed(SHIFT_L, 4, class_of(SHIFT_L)), Outcome::swallow());
        assert_eq!(filter.key_pressed(SHIFT_L, 5, class_of(SHIFT_L)), Outcome::swallow(), "a repeat of the locking tap");
        assert_eq!(filter.key_released(SHIFT_L, 6), Outcome::swallow());
        // Locked: a held ordinary key that repeats does not disturb it.
        for time in 7..10 {
            assert_eq!(filter.key_pressed(A, time, class_of(A)), Outcome::forward());
        }
        assert_eq!(filter.key_pressed(SHIFT_L, 10, class_of(SHIFT_L)), Outcome::swallow());
        assert_eq!(filter.key_released(SHIFT_L, 11), Outcome::forward());
    }

    #[test]
    fn a_quick_second_strike_is_dropped_with_its_release() {
        let mut rig = Rig::new(bounce(200));
        rig.press_at(A, 1000);
        rig.release_at(A, 1050);
        rig.press_at(A, 1100);
        rig.press_at(A, 1120);
        rig.release_at(A, 1150);
        assert_eq!(rig.take(), [(A, DOWN), (A, UP)], "the bounce and its repeat never reach the seat");
        // 200 ms after the last physical release the key works again.
        rig.press_at(A, 1349);
        rig.release_at(A, 1360);
        assert!(rig.take().is_empty(), "the ignored strike restarted the interval");
        rig.press_at(A, 1560);
        rig.release_at(A, 1600);
        assert_eq!(rig.take(), [(A, DOWN), (A, UP)]);
    }

    #[test]
    fn bounce_keys_are_per_key_and_cover_modifiers() {
        let mut rig = Rig::new(bounce(300));
        rig.press_at(A, 1000);
        rig.release_at(A, 1010);
        rig.press_at(B, 1020);
        rig.release_at(B, 1030);
        rig.press_at(A, 1100);
        rig.release_at(A, 1110);
        assert_eq!(rig.take(), [(A, DOWN), (A, UP), (B, DOWN), (B, UP)]);
        rig.press_at(SHIFT_L, 2000);
        rig.release_at(SHIFT_L, 2010);
        rig.press_at(SHIFT_L, 2100);
        rig.release_at(SHIFT_L, 2110);
        assert_eq!(rig.take(), [(SHIFT_L, DOWN), (SHIFT_L, UP)]);
    }

    #[test]
    fn a_held_key_that_repeats_is_not_a_bounce() {
        let mut rig = Rig::new(bounce(2000));
        let mut filter = KeyFilter::new(bounce(2000));
        for time in [5000, 5030, 5060] {
            assert_eq!(filter.key_pressed(A, time, class_of(A)), Outcome::forward());
        }
        assert_eq!(filter.key_released(A, 5090), Outcome::forward());
        // A different key is never affected by this one.
        rig.press_at(A, 5000);
        rig.release_at(A, 5090);
        rig.press_at(B, 5100);
        assert_eq!(rig.seat, [B]);
    }

    #[test]
    fn bounce_times_wrap_around_and_tolerate_a_clock_that_runs_backwards() {
        let mut rig = Rig::new(bounce(100));
        rig.press_at(A, u32::MAX - 60);
        rig.release_at(A, u32::MAX - 50);
        rig.press_at(A, 20);
        rig.release_at(A, 30);
        assert_eq!(rig.take(), [(A, DOWN), (A, UP)], "71 ms later, across the wrap");
        rig.press_at(A, 130);
        rig.release_at(A, 140);
        assert_eq!(rig.take(), [(A, DOWN), (A, UP)]);
        // An earlier timestamp is not "within the interval".
        rig.press_at(A, 90);
        rig.release_at(A, 95);
        assert_eq!(rig.take(), [(A, DOWN), (A, UP)]);
    }

    #[test]
    fn bounce_filtering_runs_before_sticky_keys() {
        let mut rig = Rig::new(Settings { sticky: true, bounce_ms: 300 });
        rig.press_at(SHIFT_L, 1000);
        rig.release_at(SHIFT_L, 1050);
        // A bounce of the modifier is not the locking tap.
        rig.press_at(SHIFT_L, 1100);
        rig.release_at(SHIFT_L, 1150);
        rig.press_at(A, 1200);
        rig.release_at(A, 1250);
        assert_eq!(rig.take(), [(SHIFT_L, DOWN), (A, DOWN), (SHIFT_L, UP), (A, UP)]);
        // A bounce of an ordinary key does not use up a latch.
        rig.press_at(A, 1900);
        rig.release_at(A, 1950);
        rig.press_at(CTRL_L, 2000);
        rig.release_at(CTRL_L, 2050);
        rig.press_at(A, 2100);
        rig.release_at(A, 2150);
        assert_eq!(rig.seat, [CTRL_L]);
        // A deliberate second tap after the interval still locks.
        rig.press_at(CTRL_L, 2400);
        rig.release_at(CTRL_L, 2450);
        rig.press_at(B, 2500);
        rig.release_at(B, 2550);
        assert_eq!(rig.seat, [CTRL_L]);
    }

    #[test]
    fn turning_bounce_keys_off_still_swallows_the_release_of_an_ignored_press() {
        let mut rig = Rig::new(bounce(500));
        rig.press_at(A, 1000);
        rig.release_at(A, 1010);
        rig.press_at(A, 1020);
        rig.configure(Settings::default());
        assert!(!rig.filter.is_idle());
        rig.release_at(A, 1030);
        assert!(rig.filter.is_idle());
        rig.press_at(A, 1040);
        rig.release_at(A, 1050);
        assert_eq!(rig.take(), [(A, DOWN), (A, UP), (A, DOWN), (A, UP)]);
    }

    #[test]
    fn keysyms_are_classified_by_their_role() {
        for (keysym, modifier) in [
            (0xffe1, Modifier::Shift), (0xffe2, Modifier::Shift), (0xffe3, Modifier::Ctrl), (0xffe4, Modifier::Ctrl),
            (0xffe9, Modifier::Alt), (0xffea, Modifier::Alt), (0xffeb, Modifier::Super), (0xffec, Modifier::Super),
            (0xfe03, Modifier::AltGr), (0xffe7, Modifier::Meta), (0xffee, Modifier::Hyper),
        ] {
            assert_eq!(classify([keysym]), KeyClass::Modifier(modifier), "{keysym:#x}");
        }
        // Caps_Lock, Num_Lock, Scroll_Lock, ISO_Next_Group, ISO_Level5_Shift.
        for keysym in [0xffe5, 0xff7f, 0xff14, 0xfe08, 0xfe11] {
            assert_eq!(classify([keysym]), KeyClass::Passive, "{keysym:#x}");
        }
        // a, Return, Hangul, ISO_Left_Tab, XF86_Switch_VT_1, no keysym at all.
        for keysym in [0x61, 0xff0d, 0xff31, 0xfe20, 0x1008_fe01] {
            assert_eq!(classify([keysym]), KeyClass::Other, "{keysym:#x}");
        }
        assert_eq!(classify([]), KeyClass::Other);
        assert_eq!(classify([0x61, 0xffe1]), KeyClass::Modifier(Modifier::Shift));
    }

    /// The snapshot as the JSON members IPC sends.
    fn reported(rig: &Rig) -> String {
        rig.filter.snapshot().json_fields()
    }

    #[test]
    fn the_snapshot_names_latched_and_locked_modifiers_in_a_fixed_order() {
        let mut rig = Rig::new(STICKY);
        assert_eq!(reported(&rig), r#""enabled":true,"latched":[],"locked":[]"#);
        // Held down is neither latched nor locked.
        rig.press(SHIFT_L);
        assert_eq!(reported(&rig), r#""enabled":true,"latched":[],"locked":[]"#);
        rig.release(SHIFT_L);
        assert_eq!(reported(&rig), r#""enabled":true,"latched":["shift"],"locked":[]"#);
        rig.tap(SUPER_L);
        rig.tap(CTRL_L);
        rig.press(CTRL_L);
        assert_eq!(
            reported(&rig),
            r#""enabled":true,"latched":["shift","ctrl","super"],"locked":[]"#,
            "it locks once the second tap is let go"
        );
        rig.release(CTRL_L);
        assert_eq!(reported(&rig), r#""enabled":true,"latched":["shift","super"],"locked":["ctrl"]"#);
        // An ordinary key uses up the latches and leaves the lock.
        rig.press(A);
        assert_eq!(reported(&rig), r#""enabled":true,"latched":[],"locked":["ctrl"]"#);
        rig.release(A);
        rig.tap(CTRL_L);
        assert_eq!(reported(&rig), r#""enabled":true,"latched":[],"locked":[]"#);
        assert!(rig.seat.is_empty());
    }

    #[test]
    fn the_snapshot_has_a_name_for_every_modifier() {
        let all = [
            Modifier::Hyper, Modifier::Meta, Modifier::AltGr, Modifier::Super,
            Modifier::Alt, Modifier::Ctrl, Modifier::Shift,
        ];
        let mut filter = KeyFilter::new(STICKY);
        for (key, modifier) in (100_u32..).zip(all) {
            filter.key_pressed(key, 0, KeyClass::Modifier(modifier));
            filter.key_released(key, 0);
        }
        assert_eq!(
            filter.snapshot().json_fields(),
            r#""enabled":true,"latched":["shift","ctrl","alt","super","altgr","meta","hyper"],"locked":[]"#
        );
        for (key, modifier) in (100_u32..).zip(all) {
            filter.key_pressed(key, 0, KeyClass::Modifier(modifier));
            filter.key_released(key, 0);
        }
        assert_eq!(
            filter.snapshot().json_fields(),
            r#""enabled":true,"latched":[],"locked":["shift","ctrl","alt","super","altgr","meta","hyper"]"#
        );
    }

    #[test]
    fn the_snapshot_follows_clicks_resets_and_the_setting() {
        let mut rig = Rig::new(STICKY);
        rig.tap(SHIFT_L);
        rig.tap(ALT_L);
        rig.tap(ALT_L);
        let held = rig.filter.snapshot();
        assert_eq!(held.json_fields(), r#""enabled":true,"latched":["shift"],"locked":["alt"]"#);
        assert_eq!(held.without_modifiers().json_fields(), r#""enabled":true,"latched":[],"locked":[]"#);
        assert_eq!(held.without_modifiers(), KeyFilter::new(STICKY).snapshot());
        // A click uses up the latch; a reset ends the lock as well.
        rig.click();
        assert_eq!(reported(&rig), r#""enabled":true,"latched":[],"locked":["alt"]"#);
        rig.reset();
        assert_eq!(rig.filter.snapshot(), KeyFilter::new(STICKY).snapshot());
        // Off never names a modifier, whatever was held when it was turned off.
        rig.tap(SHIFT_L);
        rig.configure(bounce(40));
        assert_eq!(reported(&rig), r#""enabled":false,"latched":[],"locked":[]"#);
        assert_eq!(rig.filter.snapshot(), StickySnapshot::default());
        rig.tap(SHIFT_L);
        assert_eq!(rig.filter.snapshot(), StickySnapshot::default(), "nothing latches while it is off");
        rig.configure(STICKY);
        assert_eq!(reported(&rig), r#""enabled":true,"latched":[],"locked":[]"#);
        assert!(rig.seat.is_empty());
    }

    #[test]
    fn ordinary_keys_and_chords_never_show_in_the_snapshot() {
        let mut rig = Rig::new(STICKY);
        let quiet = rig.filter.snapshot();
        for key in [A, B, DELETE, CAPS] {
            rig.press(key);
            assert_eq!(rig.filter.snapshot(), quiet, "key {key} down");
            rig.release(key);
            assert_eq!(rig.filter.snapshot(), quiet, "key {key} up");
        }
        rig.press(CTRL_L);
        rig.tap(A);
        rig.release(CTRL_L);
        assert_eq!(rig.filter.snapshot(), quiet, "a chord is not a latch");
        // The members are exactly these three.
        let json = quiet.json_fields();
        let keys: Vec<&str> = json.split(',').map(|member| member.split(':').next().unwrap_or("")).collect();
        assert_eq!(keys, ["\"enabled\"", "\"latched\"", "\"locked\""]);
    }

    /// Whatever the user and the compositor do, the seat never sees an
    /// unbalanced key, and nothing stays down once every physical key is up
    /// and the filter has been reset. `Rig::emit` checks every event.
    #[test]
    fn random_input_never_unbalances_the_seat() {
        const KEYS: [u32; 8] = [SHIFT_L, SHIFT_R, CTRL_L, ALT_L, SUPER_L, CAPS, A, B];
        let mut seed = 0x2545_f491_4f6c_dd1d_u64;
        let mut next = move |bound: u32| {
            seed ^= seed << 13;
            seed ^= seed >> 7;
            seed ^= seed << 17;
            (seed % u64::from(bound)) as u32
        };
        for _ in 0..400 {
            let mut rig = Rig::new(Settings { sticky: next(4) != 0, bounce_ms: [0, 0, 40][next(3) as usize] });
            let mut held: Vec<u32> = Vec::new();
            let mut button = false;
            for _ in 0..120 {
                rig.time = rig.time.wrapping_add(next(60));
                match next(40) {
                    0 => rig.reset(),
                    1 => rig.configure(Settings { sticky: next(2) == 0, bounce_ms: [0, 40][next(2) as usize] }),
                    2..=7 => {
                        button = !button;
                        rig.button(button);
                    }
                    _ => {
                        let key = KEYS[next(KEYS.len() as u32) as usize];
                        match held.iter().position(|down| *down == key) {
                            Some(index) => {
                                held.remove(index);
                                rig.release_at(key, rig.time);
                            }
                            None => {
                                held.push(key);
                                rig.press_at(key, rig.time);
                            }
                        }
                    }
                }
            }
            for key in held {
                rig.release_at(key, rig.time);
            }
            rig.button(false);
            rig.reset();
            assert!(rig.seat.is_empty(), "left down: {:?} after {:?}", rig.seat, rig.log);
            rig.configure(Settings::default());
            assert!(rig.filter.is_idle());
        }
    }
}
