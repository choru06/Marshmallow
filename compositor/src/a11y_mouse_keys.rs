// SPDX-License-Identifier: GPL-3.0-or-later
//! Mouse keys: the numeric keypad moves the pointer and clicks.
//!
//! This is the decision logic only: which keypad key does what, which button
//! is held for the user, and how far the pointer goes while a direction key
//! stays down. It knows nothing about the seat or the clock;
//! `input/mouse_keys.rs` feeds it keys and the time and carries its
//! [`Effect`]s out.
//!
//! Keys are the kernel's key codes (`KEY_KP7` and friends), so the keypad
//! works the same whatever Num Lock or the layout says:
//!
//! ```text
//!   /  left button     *  middle button    -  right button
//!   7 8 9
//!   4 5 6              the eight around 5 move; 5 clicks
//!   1 2 3              + double-clicks
//!   0  hold (drag)     .  let go
//! ```
//!
//! A tap on a direction key moves by one pixel. Held, the pointer starts to
//! travel after [`HOLD_DELAY_MS`] and picks up speed for a while.

/// `BTN_LEFT`, `BTN_RIGHT` and `BTN_MIDDLE` of the kernel.
pub const BTN_LEFT: u32 = 0x110;
pub const BTN_RIGHT: u32 = 0x111;
pub const BTN_MIDDLE: u32 = 0x112;

const KEY_KPASTERISK: u32 = 55;
const KEY_KP7: u32 = 71;
const KEY_KP8: u32 = 72;
const KEY_KP9: u32 = 73;
const KEY_KPMINUS: u32 = 74;
const KEY_KP4: u32 = 75;
const KEY_KP5: u32 = 76;
const KEY_KP6: u32 = 77;
const KEY_KPPLUS: u32 = 78;
const KEY_KP1: u32 = 79;
const KEY_KP2: u32 = 80;
const KEY_KP3: u32 = 81;
const KEY_KP0: u32 = 82;
const KEY_KPDOT: u32 = 83;
const KEY_KPSLASH: u32 = 98;

/// How long a direction key is held before the pointer starts to travel.
pub const HOLD_DELAY_MS: u64 = 250;
/// The time between two steps while it travels.
pub const TICK_MS: u64 = 16;
/// One tap moves this far, in logical pixels.
const NUDGE: f64 = 1.0;
/// Travel speed in logical pixels per second: where it starts, where it ends
/// and how long it takes to get there.
const START_SPEED: f64 = 40.0;
const TOP_SPEED: f64 = 800.0;
const RAMP_MS: f64 = 1500.0;
/// A step never covers more time than this, however late the timer fires.
const LONGEST_STEP_MS: u64 = 100;

/// One thing to do on the seat, in order.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Effect {
    /// Move the pointer by this much.
    Move { dx: f64, dy: f64 },
    /// Press or release a pointer button.
    Button { button: u32, pressed: bool },
    /// Start the travel timer of this run: first [`MouseKeys::tick`] after
    /// [`HOLD_DELAY_MS`], then one every [`TICK_MS`].
    Arm { run: u64 },
}

/// What the travel timer does next.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Tick {
    /// This run is over; drop the timer.
    Stop,
    /// Keys that pull in opposite directions: no motion, keep the timer.
    Idle,
    /// Move by this much and keep the timer.
    Move { dx: f64, dy: f64 },
}

/// The buttons in the order they are reported, with the names IPC uses.
const BUTTONS: [(u32, &str); 3] = [(BTN_LEFT, "left"), (BTN_MIDDLE, "middle"), (BTN_RIGHT, "right")];

/// What mouse keys are set to and hold, as `status` and the `mouse_keys`
/// event report it: the setting, the button the keypad acts on, and the
/// buttons that stay down until `.` lets go. Nothing about the pointer or
/// about which keys are down.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct MouseKeysSnapshot {
    /// `[accessibility] mouse_keys`.
    enabled: bool,
    /// Index into [`BUTTONS`]. The left button while mouse keys are off.
    selected: usize,
    /// Held until let go; indexed like [`BUTTONS`].
    held: [bool; 3],
}

impl MouseKeysSnapshot {
    /// The three members without surrounding braces, shared by the `status`
    /// reply and the `mouse_keys` event. Every value is a JSON literal or a
    /// fixed word, so nothing needs escaping.
    pub fn json_fields(&self) -> String {
        let held: Vec<String> = BUTTONS.iter().zip(self.held.iter())
            .filter(|(_, on)| **on)
            .map(|((_, name), _)| format!("\"{name}\""))
            .collect();
        format!(
            "\"enabled\":{},\"button\":\"{}\",\"held\":[{}]",
            self.enabled,
            BUTTONS[self.selected].1,
            held.join(","),
        )
    }
}

#[derive(Debug)]
pub struct MouseKeys {
    enabled: bool,
    /// Keypad keys whose press was taken. Their release is taken too, also
    /// after mouse keys were switched off or reset meanwhile.
    down: Vec<u32>,
    /// Direction keys that move the pointer now.
    moving: Vec<u32>,
    /// The button 5, 0 and + act on.
    selected: u32,
    /// Buttons held down for the user, oldest first.
    held: Vec<u32>,
    /// The button key 5 holds until it is let go.
    click: Option<u32>,
    /// Counts travel runs; a timer of an earlier run ends at its next tick.
    run: u64,
    /// When this run's travel began and when it last stepped.
    travel: Option<(u64, u64)>,
}

fn direction(key: u32) -> Option<(i32, i32)> {
    Some(match key {
        KEY_KP7 => (-1, -1),
        KEY_KP8 => (0, -1),
        KEY_KP9 => (1, -1),
        KEY_KP4 => (-1, 0),
        KEY_KP6 => (1, 0),
        KEY_KP1 => (-1, 1),
        KEY_KP2 => (0, 1),
        KEY_KP3 => (1, 1),
        _ => return None,
    })
}

fn is_mouse_key(key: u32) -> bool {
    direction(key).is_some()
        || matches!(key, KEY_KPASTERISK | KEY_KPMINUS | KEY_KP5 | KEY_KPPLUS | KEY_KP0 | KEY_KPDOT | KEY_KPSLASH)
}

impl MouseKeys {
    pub fn new(enabled: bool) -> Self {
        Self {
            enabled,
            down: Vec::new(),
            moving: Vec::new(),
            selected: BTN_LEFT,
            held: Vec::new(),
            click: None,
            run: 0,
            travel: None,
        }
    }

    /// The travel run a direction key last started or ended.
    #[cfg(test)]
    pub fn run(&self) -> u64 {
        self.run
    }

    /// The setting, the chosen button and the buttons that stay down until
    /// they are let go. Reading it changes nothing. A button key 5 holds only
    /// for as long as that key is down is a click, not a hold.
    pub fn snapshot(&self) -> MouseKeysSnapshot {
        if !self.enabled {
            return MouseKeysSnapshot::default();
        }
        let mut snapshot = MouseKeysSnapshot { enabled: true, ..MouseKeysSnapshot::default() };
        for (index, (button, _)) in BUTTONS.iter().enumerate() {
            if *button == self.selected {
                snapshot.selected = index;
            }
            snapshot.held[index] = self.held.contains(button) && self.click != Some(*button);
        }
        snapshot
    }

    /// True while no key event can concern mouse keys.
    pub fn is_idle(&self) -> bool {
        !self.enabled && self.down.is_empty()
    }

    /// Switches mouse keys on or off. Switching off lets go of everything.
    pub fn configure(&mut self, enabled: bool) -> Vec<Effect> {
        if self.enabled == enabled {
            return Vec::new();
        }
        self.enabled = enabled;
        if enabled { Vec::new() } else { self.reset() }
    }

    /// Stops the pointer and releases every button held for the user. Keys
    /// that are still down do nothing more until they are pressed again.
    pub fn reset(&mut self) -> Vec<Effect> {
        self.stop_travel();
        self.click = None;
        self.held.drain(..).map(|button| Effect::Button { button, pressed: false }).collect()
    }

    /// A key went down. `None`: not a mouse key, pass it on.
    pub fn key_pressed(&mut self, key: u32) -> Option<Vec<Effect>> {
        if !self.enabled || !is_mouse_key(key) {
            return None;
        }
        if self.down.contains(&key) {
            // A repeated press without a release in between changes nothing.
            return Some(Vec::new());
        }
        self.down.push(key);
        let mut effects = Vec::new();
        if let Some((dx, dy)) = direction(key) {
            effects.push(Effect::Move { dx: f64::from(dx) * NUDGE, dy: f64::from(dy) * NUDGE });
            let travelling = !self.moving.is_empty();
            self.moving.push(key);
            if !travelling {
                self.run += 1;
                self.travel = None;
                effects.push(Effect::Arm { run: self.run });
            }
            return Some(effects);
        }
        match key {
            KEY_KPSLASH => self.selected = BTN_LEFT,
            KEY_KPASTERISK => self.selected = BTN_MIDDLE,
            KEY_KPMINUS => self.selected = BTN_RIGHT,
            KEY_KP5 => {
                self.hold(self.selected, &mut effects);
                self.click = Some(self.selected);
            }
            KEY_KP0 => {
                self.hold(self.selected, &mut effects);
                // From here on the button stays down when 5 is let go.
                if self.click == Some(self.selected) {
                    self.click = None;
                }
            }
            KEY_KPDOT => {
                self.click = None;
                effects.extend(self.held.drain(..).map(|button| Effect::Button { button, pressed: false }));
            }
            KEY_KPPLUS => {
                let button = self.selected;
                self.let_go(button, &mut effects);
                for pressed in [true, false, true, false] {
                    effects.push(Effect::Button { button, pressed });
                }
            }
            _ => {}
        }
        Some(effects)
    }

    /// A key came up. `None`: its press was not taken, pass it on.
    pub fn key_released(&mut self, key: u32) -> Option<Vec<Effect>> {
        let at = self.down.iter().position(|held| *held == key)?;
        self.down.remove(at);
        let mut effects = Vec::new();
        if let Some(at) = self.moving.iter().position(|held| *held == key) {
            self.moving.remove(at);
            if self.moving.is_empty() {
                self.stop_travel();
            }
        }
        if key == KEY_KP5 {
            if let Some(button) = self.click.take() {
                self.let_go(button, &mut effects);
            }
        }
        Some(effects)
    }

    /// The travel timer of `run` fired at `now_ms` (any steady clock).
    pub fn tick(&mut self, run: u64, now_ms: u64) -> Tick {
        if run != self.run || self.moving.is_empty() {
            return Tick::Stop;
        }
        let (began, step_ms) = match self.travel {
            None => (now_ms, TICK_MS),
            Some((began, last)) => (began, now_ms.saturating_sub(last).min(LONGEST_STEP_MS)),
        };
        self.travel = Some((began, now_ms));
        let (mut x, mut y) = (0, 0);
        for key in &self.moving {
            if let Some((dx, dy)) = direction(*key) {
                x += dx;
                y += dy;
            }
        }
        let (x, y) = (x.clamp(-1, 1), y.clamp(-1, 1));
        if x == 0 && y == 0 {
            return Tick::Idle;
        }
        let ramp = (now_ms.saturating_sub(began) as f64 / RAMP_MS).min(1.0);
        let speed = START_SPEED + (TOP_SPEED - START_SPEED) * ramp;
        let distance = speed * step_ms as f64 / 1000.0;
        Tick::Move { dx: f64::from(x) * distance, dy: f64::from(y) * distance }
    }

    fn stop_travel(&mut self) {
        self.moving.clear();
        self.travel = None;
        // Whatever timer is still armed belongs to an earlier run now.
        self.run += 1;
    }

    fn hold(&mut self, button: u32, effects: &mut Vec<Effect>) {
        if !self.held.contains(&button) {
            self.held.push(button);
            effects.push(Effect::Button { button, pressed: true });
        }
    }

    fn let_go(&mut self, button: u32, effects: &mut Vec<Effect>) {
        if let Some(at) = self.held.iter().position(|held| *held == button) {
            self.held.remove(at);
            effects.push(Effect::Button { button, pressed: false });
            if self.click == Some(button) {
                self.click = None;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const A: u32 = 30; // KEY_A

    fn press(button: u32) -> Effect {
        Effect::Button { button, pressed: true }
    }
    fn release(button: u32) -> Effect {
        Effect::Button { button, pressed: false }
    }
    fn on() -> MouseKeys {
        MouseKeys::new(true)
    }
    /// The run a direction press armed.
    fn armed(effects: &[Effect]) -> u64 {
        effects.iter().find_map(|effect| match effect {
            Effect::Arm { run } => Some(*run),
            _ => None,
        }).expect("a travel timer")
    }
    fn moved(tick: Tick) -> (f64, f64) {
        match tick {
            Tick::Move { dx, dy } => (dx, dy),
            other => panic!("expected a move, got {other:?}"),
        }
    }

    #[test]
    fn off_takes_nothing() {
        let mut keys = MouseKeys::new(false);
        assert!(keys.is_idle());
        assert_eq!(keys.key_pressed(KEY_KP4), None);
        assert_eq!(keys.key_released(KEY_KP4), None);
        assert_eq!(keys.key_pressed(KEY_KP5), None);
        assert!(keys.is_idle());
    }

    #[test]
    fn only_the_keypad_keys_with_a_job_are_taken() {
        let mut keys = on();
        assert!(!keys.is_idle());
        assert_eq!(keys.key_pressed(A), None);
        assert_eq!(keys.key_released(A), None);
        // Keypad Enter and the digit row are ordinary keys.
        for key in [96, 2, 11, 28, 69] {
            assert_eq!(keys.key_pressed(key), None, "{key}");
        }
        for key in [55, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 98] {
            assert!(keys.key_pressed(key).is_some(), "{key}");
            assert!(keys.key_released(key).is_some(), "{key}");
        }
    }

    #[test]
    fn a_tap_on_a_direction_key_moves_one_pixel_that_way() {
        let cases = [
            (KEY_KP7, (-1.0, -1.0)), (KEY_KP8, (0.0, -1.0)), (KEY_KP9, (1.0, -1.0)),
            (KEY_KP4, (-1.0, 0.0)), (KEY_KP6, (1.0, 0.0)),
            (KEY_KP1, (-1.0, 1.0)), (KEY_KP2, (0.0, 1.0)), (KEY_KP3, (1.0, 1.0)),
        ];
        for (key, (dx, dy)) in cases {
            let mut keys = on();
            let effects = keys.key_pressed(key).unwrap();
            assert_eq!(effects[0], Effect::Move { dx, dy }, "{key}");
            let run = armed(&effects);
            assert_eq!(keys.key_released(key), Some(vec![]));
            // Let go before the delay was over: the timer finds nothing to do.
            assert_eq!(keys.tick(run, 250), Tick::Stop);
        }
    }

    #[test]
    fn a_held_direction_key_travels_and_picks_up_speed() {
        let mut keys = on();
        let run = armed(&keys.key_pressed(KEY_KP6).unwrap());
        let first = moved(keys.tick(run, 1_000));
        assert!((first.0 - START_SPEED * TICK_MS as f64 / 1000.0).abs() < 1e-9, "{first:?}");
        assert_eq!(first.1, 0.0);
        let mut last = first.0;
        let mut now = 1_000;
        for _ in 0..40 {
            now += TICK_MS;
            let step = moved(keys.tick(run, now)).0;
            assert!(step > last, "{step} after {last}");
            last = step;
        }
        // Past the ramp the speed stays at the top.
        let top = TOP_SPEED * TICK_MS as f64 / 1000.0;
        assert!((moved(keys.tick(run, 1_000 + 3_000)).0 - TOP_SPEED * 0.1).abs() < 1e-9);
        assert!((moved(keys.tick(run, 1_000 + 3_000 + TICK_MS)).0 - top).abs() < 1e-9);
        assert!((moved(keys.tick(run, 1_000 + 9_000 + TICK_MS)).0 - TOP_SPEED * 0.1).abs() < 1e-9);
    }

    #[test]
    fn a_late_timer_never_makes_the_pointer_jump() {
        let mut keys = on();
        let run = armed(&keys.key_pressed(KEY_KP2).unwrap());
        keys.tick(run, 0);
        // The event loop was busy for five seconds.
        let (dx, dy) = moved(keys.tick(run, 5_000));
        assert_eq!(dx, 0.0);
        assert!(dy <= TOP_SPEED * LONGEST_STEP_MS as f64 / 1000.0, "{dy}");
        // A clock that goes backwards moves nothing.
        assert_eq!(moved(keys.tick(run, 4_000)), (0.0, 0.0));
    }

    #[test]
    fn two_direction_keys_add_up_and_opposite_ones_cancel() {
        let mut keys = on();
        let run = armed(&keys.key_pressed(KEY_KP4).unwrap());
        // A second direction joins the same run: no second timer.
        let second = keys.key_pressed(KEY_KP8).unwrap();
        assert_eq!(second, vec![Effect::Move { dx: 0.0, dy: -1.0 }]);
        let (dx, dy) = moved(keys.tick(run, 0));
        assert!(dx < 0.0 && dy < 0.0 && dx == dy, "{dx} {dy}");

        assert_eq!(keys.key_released(KEY_KP8), Some(vec![]));
        keys.key_pressed(KEY_KP6).unwrap();
        assert_eq!(keys.tick(run, 16), Tick::Idle);
        // 7 and 4 both pull left; together they are no faster than one.
        keys.key_released(KEY_KP6).unwrap();
        keys.key_pressed(KEY_KP7).unwrap();
        let (dx, dy) = moved(keys.tick(run, 32));
        assert_eq!(dx, dy);
        assert!(dx < 0.0);
        // The run ends with the last direction key.
        keys.key_released(KEY_KP4).unwrap();
        assert!(matches!(keys.tick(run, 48), Tick::Move { .. }));
        keys.key_released(KEY_KP7).unwrap();
        assert_eq!(keys.tick(run, 64), Tick::Stop);
    }

    #[test]
    fn a_timer_of_an_earlier_run_ends_itself() {
        let mut keys = on();
        let first = armed(&keys.key_pressed(KEY_KP6).unwrap());
        assert_eq!(keys.run(), first);
        // Up to speed, then let go and pressed again.
        keys.tick(first, 0);
        let fast = moved(keys.tick(first, 2_000)).0;
        keys.key_released(KEY_KP6).unwrap();
        let second = armed(&keys.key_pressed(KEY_KP6).unwrap());
        assert_ne!(first, second);
        assert_eq!(keys.tick(first, 2_300), Tick::Stop);
        // The new run starts slowly again.
        let slow = moved(keys.tick(second, 2_300)).0;
        assert!((slow - START_SPEED * TICK_MS as f64 / 1000.0).abs() < 1e-9, "{slow}");
        assert!(slow < fast);
    }

    #[test]
    fn five_holds_the_button_for_as_long_as_it_is_down() {
        let mut keys = on();
        assert_eq!(keys.key_pressed(KEY_KP5), Some(vec![press(BTN_LEFT)]));
        // A repeated press changes nothing.
        assert_eq!(keys.key_pressed(KEY_KP5), Some(vec![]));
        assert_eq!(keys.key_released(KEY_KP5), Some(vec![release(BTN_LEFT)]));
        assert_eq!(keys.key_released(KEY_KP5), None);
    }

    #[test]
    fn slash_star_and_minus_choose_the_button() {
        let mut keys = on();
        for (key, button) in [(KEY_KPMINUS, BTN_RIGHT), (KEY_KPASTERISK, BTN_MIDDLE), (KEY_KPSLASH, BTN_LEFT)] {
            assert_eq!(keys.key_pressed(key), Some(vec![]));
            assert_eq!(keys.key_released(key), Some(vec![]));
            assert_eq!(keys.key_pressed(KEY_KP5), Some(vec![press(button)]));
            assert_eq!(keys.key_released(KEY_KP5), Some(vec![release(button)]));
        }
    }

    #[test]
    fn zero_holds_until_dot_lets_go() {
        let mut keys = on();
        assert_eq!(keys.key_pressed(KEY_KP0), Some(vec![press(BTN_LEFT)]));
        assert_eq!(keys.key_released(KEY_KP0), Some(vec![]));
        // Holding twice presses once.
        assert_eq!(keys.key_pressed(KEY_KP0), Some(vec![]));
        keys.key_released(KEY_KP0).unwrap();
        // The drag goes on while the pointer is moved.
        let effects = keys.key_pressed(KEY_KP6).unwrap();
        assert!(!effects.iter().any(|effect| matches!(effect, Effect::Button { .. })));
        keys.key_released(KEY_KP6).unwrap();
        assert_eq!(keys.key_pressed(KEY_KPDOT), Some(vec![release(BTN_LEFT)]));
        assert_eq!(keys.key_released(KEY_KPDOT), Some(vec![]));
        // Nothing is held any more.
        assert_eq!(keys.key_pressed(KEY_KPDOT), Some(vec![]));
    }

    #[test]
    fn a_click_with_five_ends_a_hold() {
        let mut keys = on();
        keys.key_pressed(KEY_KP0).unwrap();
        keys.key_released(KEY_KP0).unwrap();
        assert_eq!(keys.key_pressed(KEY_KP5), Some(vec![]));
        assert_eq!(keys.key_released(KEY_KP5), Some(vec![release(BTN_LEFT)]));
    }

    #[test]
    fn zero_while_five_is_down_keeps_the_button_after_five() {
        let mut keys = on();
        assert_eq!(keys.key_pressed(KEY_KP5), Some(vec![press(BTN_LEFT)]));
        assert_eq!(keys.key_pressed(KEY_KP0), Some(vec![]));
        assert_eq!(keys.key_released(KEY_KP5), Some(vec![]));
        assert_eq!(keys.key_pressed(KEY_KPDOT), Some(vec![release(BTN_LEFT)]));
    }

    #[test]
    fn dot_lets_go_of_every_held_button() {
        let mut keys = on();
        keys.key_pressed(KEY_KP0).unwrap();
        keys.key_pressed(KEY_KPMINUS).unwrap();
        keys.key_released(KEY_KP0).unwrap();
        assert_eq!(keys.key_pressed(KEY_KP0), Some(vec![press(BTN_RIGHT)]));
        assert_eq!(keys.key_pressed(KEY_KPDOT), Some(vec![release(BTN_LEFT), release(BTN_RIGHT)]));
    }

    #[test]
    fn plus_double_clicks_and_ends_a_hold_first() {
        let mut keys = on();
        let double = vec![press(BTN_LEFT), release(BTN_LEFT), press(BTN_LEFT), release(BTN_LEFT)];
        assert_eq!(keys.key_pressed(KEY_KPPLUS), Some(double.clone()));
        assert_eq!(keys.key_released(KEY_KPPLUS), Some(vec![]));

        keys.key_pressed(KEY_KP0).unwrap();
        let mut after_hold = vec![release(BTN_LEFT)];
        after_hold.extend(double);
        assert_eq!(keys.key_pressed(KEY_KPPLUS), Some(after_hold));
        // The hold is over: nothing left for dot.
        assert_eq!(keys.key_pressed(KEY_KPDOT), Some(vec![]));
    }

    #[test]
    fn every_press_is_balanced_by_one_release() {
        // Whatever order the button keys come in, the buttons end up released.
        let script = [
            (KEY_KP5, true), (KEY_KP0, true), (KEY_KPMINUS, true), (KEY_KP5, false), (KEY_KP0, false),
            (KEY_KP5, true), (KEY_KPPLUS, true), (KEY_KPASTERISK, true), (KEY_KP0, true), (KEY_KP5, false),
            (KEY_KPPLUS, false), (KEY_KPDOT, true), (KEY_KP5, true), (KEY_KP5, false),
        ];
        let mut keys = on();
        let mut depth = std::collections::HashMap::<u32, i32>::new();
        for (key, down) in script {
            let effects = if down { keys.key_pressed(key) } else { keys.key_released(key) }.unwrap();
            for effect in effects {
                if let Effect::Button { button, pressed } = effect {
                    let count = depth.entry(button).or_default();
                    *count += if pressed { 1 } else { -1 };
                    assert!((0..=1).contains(count), "button {button:#x} at depth {count}");
                }
            }
        }
        assert!(depth.values().all(|count| *count == 0), "{depth:?}");
    }

    #[test]
    fn reset_stops_the_pointer_and_lets_go_but_still_takes_the_releases() {
        let mut keys = on();
        let run = armed(&keys.key_pressed(KEY_KP6).unwrap());
        keys.key_pressed(KEY_KP5).unwrap();
        assert_eq!(keys.reset(), vec![release(BTN_LEFT)]);
        assert_eq!(keys.tick(run, 300), Tick::Stop);
        // The keys are still down; their releases reach nobody and do nothing.
        assert_eq!(keys.key_released(KEY_KP5), Some(vec![]));
        assert_eq!(keys.key_released(KEY_KP6), Some(vec![]));
        assert_eq!(keys.reset(), vec![]);
    }

    #[test]
    fn a_direction_key_pressed_after_a_reset_travels_again() {
        let mut keys = on();
        let stale = armed(&keys.key_pressed(KEY_KP6).unwrap());
        keys.reset();
        // 6 is still down; 4 starts a run of its own and goes left alone.
        let run = armed(&keys.key_pressed(KEY_KP4).unwrap());
        assert_eq!(keys.tick(stale, 300), Tick::Stop);
        let (dx, dy) = moved(keys.tick(run, 300));
        assert!(dx < 0.0 && dy == 0.0, "{dx} {dy}");
    }

    #[test]
    fn switching_off_lets_go_and_then_takes_only_what_is_still_down() {
        let mut keys = on();
        keys.key_pressed(KEY_KP0).unwrap();
        let run = armed(&keys.key_pressed(KEY_KP8).unwrap());
        assert_eq!(keys.configure(true), vec![]);
        assert_eq!(keys.configure(false), vec![release(BTN_LEFT)]);
        assert_eq!(keys.tick(run, 300), Tick::Stop);
        assert!(!keys.is_idle());
        // New presses are ordinary keys again.
        assert_eq!(keys.key_pressed(KEY_KP4), None);
        assert_eq!(keys.key_released(KEY_KP4), None);
        assert_eq!(keys.key_released(KEY_KP8), Some(vec![]));
        assert_eq!(keys.key_released(KEY_KP0), Some(vec![]));
        assert!(keys.is_idle());
        assert_eq!(keys.configure(false), vec![]);
    }

    fn reading(keys: &MouseKeys) -> String {
        keys.snapshot().json_fields()
    }

    #[test]
    fn the_reading_names_the_setting_the_button_and_what_stays_down() {
        assert_eq!(reading(&MouseKeys::new(false)), r#""enabled":false,"button":"left","held":[]"#);
        assert_eq!(MouseKeys::new(false).snapshot(), MouseKeysSnapshot::default());
        let mut keys = on();
        assert_eq!(reading(&keys), r#""enabled":true,"button":"left","held":[]"#);
        // Choosing a button is part of the reading; moving the pointer is not.
        keys.key_pressed(KEY_KPMINUS).unwrap();
        keys.key_released(KEY_KPMINUS).unwrap();
        assert_eq!(reading(&keys), r#""enabled":true,"button":"right","held":[]"#);
        let before = keys.snapshot();
        keys.key_pressed(KEY_KP6).unwrap();
        assert_eq!(keys.snapshot(), before);
        keys.key_released(KEY_KP6).unwrap();
        assert_eq!(keys.snapshot(), before);
        // 0 holds the chosen button. Buttons are always named in the same order.
        keys.key_pressed(KEY_KP0).unwrap();
        keys.key_released(KEY_KP0).unwrap();
        assert_eq!(reading(&keys), r#""enabled":true,"button":"right","held":["right"]"#);
        keys.key_pressed(KEY_KPSLASH).unwrap();
        keys.key_pressed(KEY_KP0).unwrap();
        assert_eq!(reading(&keys), r#""enabled":true,"button":"left","held":["left","right"]"#);
        keys.key_pressed(KEY_KPASTERISK).unwrap();
        assert_eq!(reading(&keys), r#""enabled":true,"button":"middle","held":["left","right"]"#);
        // `.` lets go of everything; the chosen button stays chosen.
        keys.key_pressed(KEY_KPDOT).unwrap();
        assert_eq!(reading(&keys), r#""enabled":true,"button":"middle","held":[]"#);
    }

    #[test]
    fn a_click_is_not_reported_as_a_hold() {
        let mut keys = on();
        keys.key_pressed(KEY_KP5).unwrap();
        assert_eq!(reading(&keys), r#""enabled":true,"button":"left","held":[]"#);
        // 0 while 5 is down turns the click into a hold.
        keys.key_pressed(KEY_KP0).unwrap();
        assert_eq!(reading(&keys), r#""enabled":true,"button":"left","held":["left"]"#);
        keys.key_released(KEY_KP5).unwrap();
        keys.key_released(KEY_KP0).unwrap();
        assert_eq!(reading(&keys), r#""enabled":true,"button":"left","held":["left"]"#);
        // 5 on a held button is the click that ends the hold.
        keys.key_pressed(KEY_KP5).unwrap();
        assert_eq!(reading(&keys), r#""enabled":true,"button":"left","held":[]"#);
        keys.key_released(KEY_KP5).unwrap();
        assert_eq!(reading(&keys), r#""enabled":true,"button":"left","held":[]"#);
    }

    #[test]
    fn a_reset_and_switching_off_leave_nothing_held_in_the_reading() {
        let mut keys = on();
        keys.key_pressed(KEY_KPMINUS).unwrap();
        keys.key_pressed(KEY_KP0).unwrap();
        keys.reset();
        assert_eq!(reading(&keys), r#""enabled":true,"button":"right","held":[]"#);
        keys.key_released(KEY_KP0).unwrap();
        keys.key_pressed(KEY_KP0).unwrap();
        keys.configure(false);
        assert_eq!(keys.snapshot(), MouseKeysSnapshot::default());
        // Switched on again, the button that was chosen is still the one.
        keys.configure(true);
        assert_eq!(reading(&keys), r#""enabled":true,"button":"right","held":[]"#);
    }

    #[test]
    fn a_key_that_went_down_before_switching_on_stays_an_ordinary_key() {
        let mut keys = MouseKeys::new(false);
        assert_eq!(keys.key_pressed(KEY_KP6), None);
        assert_eq!(keys.configure(true), vec![]);
        assert_eq!(keys.key_released(KEY_KP6), None);
    }
}
