// SPDX-License-Identifier: GPL-3.0-or-later
//! Linux gamepad semantic navigation, independent of fd, seat or wall clock.
//! Only SYN_REPORT commits a frame; held actions never activate repeatedly.
use crate::overview::Direction;
use std::collections::HashSet;

const EV_SYN: u16 = 0;
const EV_KEY: u16 = 1;
const EV_ABS: u16 = 3;
const SYN_REPORT: u16 = 0;
const SYN_DROPPED: u16 = 3;
const BTN_SOUTH: u16 = 0x130;
const BTN_EAST: u16 = 0x131;
const BTN_TL: u16 = 0x136;
const BTN_TR: u16 = 0x137;
const BTN_MODE: u16 = 0x13c;
const DPAD_UP: u16 = 0x220;
const DPAD_DOWN: u16 = 0x221;
const DPAD_LEFT: u16 = 0x222;
const DPAD_RIGHT: u16 = 0x223;
const ABS_X: u16 = 0;
const ABS_Y: u16 = 1;
const HAT_X: u16 = 0x10;
const HAT_Y: u16 = 0x11;
const FIRST_REPEAT: u64 = 350;
const REPEAT: u64 = 100;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Command { Guide, Confirm, Cancel, Page(bool), Move(Direction) }

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Event { pub kind: u16, pub code: u16, pub value: i32 }

// Linux input_event has two native-long timestamp fields followed by
// type/code/value. Ignore kernel time: monotonic local scheduling is enough.
pub(crate) const EVENT_SIZE: usize = 2 * std::mem::size_of::<usize>() + 8;

pub(crate) fn decode(bytes: &[u8]) -> Option<Event> {
    if bytes.len() != EVENT_SIZE { return None; }
    let data = &bytes[EVENT_SIZE - 8..];
    Some(Event {
        kind: u16::from_ne_bytes(data[0..2].try_into().ok()?),
        code: u16::from_ne_bytes(data[2..4].try_into().ok()?),
        value: i32::from_ne_bytes(data[4..8].try_into().ok()?),
    })
}

pub(crate) fn is_lost(event: Event) -> bool { event.kind == EV_SYN && event.code == SYN_DROPPED }

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum ResultFrame { Pending, Action(Command), Lost, Idle }

#[derive(Default)]
pub(crate) struct Navigation {
    keys: HashSet<u16>,
    hat: (i32, i32),
    stick: (f64, f64),
    stick_range: Option<(i32, i32)>,
    analog: Option<Direction>,
    current: Option<Direction>,
    repeat_at: Option<u64>,
    pending: Option<Command>,
    active: bool,
    // On mode change, wait for neutral if a direction was already held.
    needs_neutral: bool,
    lost: bool,
    frame_open: bool,
    frame_discarded: bool,
}

fn normalize(value: i32, min: i32, max: i32) -> f64 {
    let low = f64::from(min);
    let high = f64::from(max);
    let middle = (low + high) / 2.0;
    if high - low < 8.0 { return 0.0; }
    ((f64::from(value) - middle) / ((high - low) / 2.0)).clamp(-1.0, 1.0)
}

fn analog_direction(x: f64, y: f64, previous: Option<Direction>) -> Option<Direction> {
    let candidate = if x.abs() >= y.abs() {
        if x < 0.0 { Direction::Left } else { Direction::Right }
    } else if y < 0.0 { Direction::Up } else { Direction::Down };
    let strength = |dir| match dir {
        Direction::Left => -x, Direction::Right => x,
        Direction::Up => -y, Direction::Down => y,
    };
    // Hysteresis in both magnitude and diagonal transitions.
    if let Some(old) = previous {
        if strength(old) >= 0.35 && (candidate == old || strength(candidate) < strength(old) + 0.15) {
            return Some(old);
        }
    }
    (strength(candidate) >= 0.60).then_some(candidate)
}

fn priority(command: Command) -> u8 {
    match command {
        Command::Guide => 5, Command::Cancel => 4, Command::Confirm => 3,
        Command::Page(_) => 2, Command::Move(_) => 1,
    }
}

impl Navigation {
    pub(crate) fn new(stick_range: Option<(i32, i32)>) -> Self {
        Self { stick_range, ..Self::default() }
    }

    fn direction(&self) -> Option<Direction> {
        let left = self.keys.contains(&DPAD_LEFT) || self.hat.0 < 0;
        let right = self.keys.contains(&DPAD_RIGHT) || self.hat.0 > 0;
        let up = self.keys.contains(&DPAD_UP) || self.hat.1 < 0;
        let down = self.keys.contains(&DPAD_DOWN) || self.hat.1 > 0;
        if left || right || up || down {
            let horizontal = match (left, right) { (true, false) => Some(Direction::Left), (false, true) => Some(Direction::Right), _ => None };
            let vertical = match (up, down) { (true, false) => Some(Direction::Up), (false, true) => Some(Direction::Down), _ => None };
            // Opposing D-pad inputs cancel; dual representations are ORed.
            return self.current.filter(|old| Some(*old) == horizontal || Some(*old) == vertical)
                .or(horizontal).or(vertical);
        }
        self.analog
    }

    // A cancelled vector is not a physical neutral edge. Inspect every
    // direction source, including axes in an unfinished SYN frame, rather
    // than the resolved direction or the last committed analog candidate.
    fn direction_is_neutral(&self) -> bool {
        ![DPAD_LEFT, DPAD_RIGHT, DPAD_UP, DPAD_DOWN].iter().any(|key| self.keys.contains(key))
            && self.hat == (0, 0)
            && self.stick.0.abs() < 0.35 && self.stick.1.abs() < 0.35
    }

    pub(crate) fn set_active(&mut self, active: bool) {
        if self.active == active { return; }
        self.active = active;
        self.discard_frame();
    }

    pub(crate) fn discard_frame(&mut self) {
        // A partial SYN frame cannot acquire authority again after a mode,
        // gate or backlog boundary. Track its remaining physical state only.
        self.frame_discarded |= self.frame_open;
        self.pending = None;
        self.current = None;
        self.repeat_at = None;
        self.needs_neutral = !self.direction_is_neutral();
    }

    fn queue(&mut self, command: Command) {
        if self.pending.map_or(true, |old| priority(command) > priority(old)) {
            self.pending = Some(command);
        }
    }

    pub(crate) fn event(&mut self, event: Event, now: u64) -> ResultFrame {
        if self.lost { return ResultFrame::Lost; }
        self.frame_open = true;
        match (event.kind, event.code) {
            (EV_SYN, SYN_DROPPED) => {
                // Without EVIOCGKEY/EVIOCGABS resynchronization, a neutral
                // state cannot be proven. Retire this fd, never guess.
                self.lost = true;
                self.set_active(false);
                return ResultFrame::Lost;
            }
            (EV_SYN, SYN_REPORT) => {
                self.frame_open = false;
                return self.report(now);
            }
            (EV_KEY, code @ (BTN_MODE | BTN_SOUTH | BTN_EAST | BTN_TL | BTN_TR
                | DPAD_UP | DPAD_DOWN | DPAD_LEFT | DPAD_RIGHT)) => {
                match event.value {
                    0 => { self.keys.remove(&code); }
                    1 if self.keys.insert(code) => {
                        let command = match code {
                            BTN_MODE => Some(Command::Guide),
                            BTN_SOUTH if self.active => Some(Command::Confirm),
                            BTN_EAST if self.active => Some(Command::Cancel),
                            BTN_TL if self.active => Some(Command::Page(false)),
                            BTN_TR if self.active => Some(Command::Page(true)),
                            _ => None,
                        };
                        if let Some(command) = command { self.queue(command); }
                    }
                    _ => {} // duplicate press, key repeat and invalid values
                }
            }
            (EV_ABS, HAT_X) if (-1..=1).contains(&event.value) => self.hat.0 = event.value,
            (EV_ABS, HAT_Y) if (-1..=1).contains(&event.value) => self.hat.1 = event.value,
            (EV_ABS, code @ (ABS_X | ABS_Y)) => {
                if let Some((min, max)) = self.stick_range {
                    let value = normalize(event.value, min, max);
                    if code == ABS_X { self.stick.0 = value; } else { self.stick.1 = value; }
                }
            }
            _ => {}
        }
        ResultFrame::Pending
    }

    fn report(&mut self, now: u64) -> ResultFrame {
        self.analog = analog_direction(self.stick.0, self.stick.1, self.analog);
        if std::mem::take(&mut self.frame_discarded) {
            self.discard_frame();
            return ResultFrame::Idle;
        }
        let direction = self.direction();
        if self.needs_neutral && self.direction_is_neutral() { self.needs_neutral = false; }
        if let Some(action) = self.pending.take() {
            // A command and direction in one hardware frame must not both
            // change selection. Require a new neutral edge before moving.
            self.current = None;
            self.repeat_at = None;
            self.needs_neutral = !self.direction_is_neutral();
            return ResultFrame::Action(action);
        }
        if !self.active || self.needs_neutral { return ResultFrame::Idle; }
        if direction == self.current { return ResultFrame::Idle; }
        self.current = direction;
        self.repeat_at = direction.map(|_| now.saturating_add(FIRST_REPEAT));
        direction.map_or(ResultFrame::Idle, |dir| ResultFrame::Action(Command::Move(dir)))
    }

    pub(crate) fn tick(&mut self, now: u64) -> Option<Command> {
        if self.lost || self.frame_open || !self.active || self.needs_neutral { return None; }
        let (Some(dir), Some(at)) = (self.current, self.repeat_at) else { return None; };
        if now < at { return None; }
        // Never replay a burst after rendering, sleep or a blocked event loop.
        self.repeat_at = Some(now.saturating_add(REPEAT));
        Some(Command::Move(dir))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn key(code: u16, value: i32) -> Event { Event { kind: EV_KEY, code, value } }
    fn abs(code: u16, value: i32) -> Event { Event { kind: EV_ABS, code, value } }
    fn report(nav: &mut Navigation, now: u64) -> ResultFrame {
        nav.event(Event { kind: EV_SYN, code: SYN_REPORT, value: 0 }, now)
    }
    #[test]
    fn wire_decoder_is_native_endian_and_checks_exact_record_size() {
        let mut bytes = vec![0; EVENT_SIZE];
        bytes[EVENT_SIZE-8..EVENT_SIZE-6].copy_from_slice(&EV_ABS.to_ne_bytes());
        bytes[EVENT_SIZE-6..EVENT_SIZE-4].copy_from_slice(&ABS_X.to_ne_bytes());
        bytes[EVENT_SIZE-4..].copy_from_slice(&(-32768_i32).to_ne_bytes());
        assert_eq!(decode(&bytes), Some(abs(ABS_X, -32768)));
        assert!(!is_lost(abs(ABS_X, -32768)));
        assert!(is_lost(Event { kind: EV_SYN, code: SYN_DROPPED, value: 0 }));
        for length in 0..EVENT_SIZE { assert_eq!(decode(&bytes[..length]), None); }
    }
    #[test]
    fn guide_is_explicit_and_activation_edges_are_not_repeated() {
        let mut n = Navigation::new(None);
        n.event(key(BTN_SOUTH, 1), 0);
        assert_eq!(report(&mut n, 0), ResultFrame::Idle);
        n.event(key(BTN_MODE, 1), 1);
        assert_eq!(report(&mut n, 1), ResultFrame::Action(Command::Guide));
        n.set_active(true);
        n.event(key(BTN_SOUTH, 2), 2);
        n.event(key(BTN_SOUTH, 1), 2);
        assert_eq!(report(&mut n, 2), ResultFrame::Idle);
        n.event(key(BTN_SOUTH, 0), 3);
        n.event(key(BTN_SOUTH, 1), 3);
        assert_eq!(report(&mut n, 3), ResultFrame::Action(Command::Confirm));
        assert_eq!(n.tick(10000), None);
    }
    #[test]
    fn dual_dpad_and_repeat_are_single_transaction() {
        let mut n = Navigation::new(None);
        n.set_active(true);
        n.event(key(DPAD_RIGHT, 1), 0);
        n.event(abs(HAT_X, 1), 0);
        assert_eq!(report(&mut n, 0), ResultFrame::Action(Command::Move(Direction::Right)));
        assert_eq!(n.tick(349), None);
        assert_eq!(n.tick(350), Some(Command::Move(Direction::Right)));
        assert_eq!(n.tick(9999), Some(Command::Move(Direction::Right)));
        assert_eq!(n.tick(9999), None);
        n.event(key(DPAD_RIGHT, 0), 10000);
        assert_eq!(report(&mut n, 10000), ResultFrame::Idle);
        n.event(abs(HAT_X, 0), 10001);
        assert_eq!(report(&mut n, 10001), ResultFrame::Idle);
        assert_eq!(n.tick(20000), None);
    }
    #[test]
    fn held_direction_does_not_cross_mode_boundary_and_lost_stream_is_terminal() {
        let mut n = Navigation::new(None);
        n.event(key(DPAD_DOWN, 1), 0);
        report(&mut n, 0);
        n.set_active(true);
        assert_eq!(report(&mut n, 1), ResultFrame::Idle);
        n.event(key(DPAD_DOWN, 0), 2); report(&mut n, 2);
        n.event(key(DPAD_DOWN, 1), 3);
        assert_eq!(report(&mut n, 3), ResultFrame::Action(Command::Move(Direction::Down)));
        n.event(key(BTN_SOUTH, 1), 4);
        assert_eq!(n.event(Event { kind: EV_SYN, code: SYN_DROPPED, value: 0 }, 4), ResultFrame::Lost);
        assert_eq!(report(&mut n, 5), ResultFrame::Lost);
        assert_eq!(n.tick(10000), None);
    }
    #[test]
    fn analog_calibration_and_hysteresis_cover_signed_unsigned_and_extreme_ranges() {
        for (min,max) in [(-32768,32767),(0,255),(i32::MIN,i32::MAX)] {
            assert_eq!(normalize(min,min,max), -1.0);
            assert_eq!(normalize(max,min,max), 1.0);
            let center = ((i64::from(min)+i64::from(max))/2) as i32;
            assert!(normalize(center,min,max).abs() < 0.01);
        }
        assert_eq!(analog_direction(0.59,0.0,None), None);
        assert_eq!(analog_direction(0.60,0.0,None), Some(Direction::Right));
        assert_eq!(analog_direction(0.36,0.0,Some(Direction::Right)), Some(Direction::Right));
        assert_eq!(analog_direction(0.34,0.0,Some(Direction::Right)), None);
        assert_eq!(analog_direction(0.7,0.8,Some(Direction::Right)), Some(Direction::Right));
        assert_eq!(analog_direction(0.6,0.8,Some(Direction::Right)), Some(Direction::Down));
        let mut n = Navigation::new(Some((0,255)));
        n.set_active(true);
        n.event(abs(ABS_X, 255), 1);
        assert_eq!(report(&mut n, 1), ResultFrame::Action(Command::Move(Direction::Right)));
        n.event(abs(ABS_X, 128), 2);
        report(&mut n, 2);
        assert_eq!(n.tick(10000), None);
    }
    #[test]
    fn discarding_partial_frame_does_not_replay_activation_or_held_move() {
        let mut n = Navigation::new(None);
        n.set_active(true);
        n.event(key(BTN_SOUTH, 1), 0);
        n.event(key(DPAD_RIGHT, 1), 0);
        n.discard_frame();
        assert_eq!(report(&mut n, 1), ResultFrame::Idle);
        assert_eq!(n.tick(10000), None);
        n.event(key(DPAD_RIGHT, 0), 2); report(&mut n, 2);
        n.event(key(DPAD_RIGHT, 1), 3);
        assert_eq!(report(&mut n, 3), ResultFrame::Action(Command::Move(Direction::Right)));
    }

    #[test]
    fn revoked_partial_frame_cannot_admit_later_edges_before_report() {
        for boundary in [0, 1, 2] {
            let mut n = Navigation::new(Some((-100, 100)));
            n.set_active(boundary != 1);
            n.event(abs(ABS_X, 0), 0);
            match boundary {
                0 => n.discard_frame(),
                1 => n.set_active(true),
                _ => { n.set_active(false); n.set_active(true); }
            }
            // These are fresh edges, but still members of the retired frame.
            n.event(key(BTN_MODE, 1), 1);
            n.event(key(BTN_SOUTH, 1), 1);
            n.event(abs(ABS_X, 80), 1);
            assert_eq!(report(&mut n, 2), ResultFrame::Idle);
            assert_eq!(n.tick(1000), None);
            n.event(key(BTN_MODE, 0), 3);
            n.event(key(BTN_SOUTH, 0), 3);
            assert_eq!(report(&mut n, 3), ResultFrame::Idle);
            n.event(abs(ABS_X, 0), 4);
            assert_eq!(report(&mut n, 4), ResultFrame::Idle);
            n.event(abs(ABS_X, 80), 5);
            assert_eq!(report(&mut n, 5), ResultFrame::Action(Command::Move(Direction::Right)));
            n.event(key(BTN_MODE, 1), 6);
            assert_eq!(report(&mut n, 6), ResultFrame::Action(Command::Guide));
        }
    }

    #[test]
    fn retired_frame_stays_terminal_on_sync_loss() {
        let mut n = Navigation::new(None);
        n.event(key(BTN_MODE, 1), 0);
        n.discard_frame();
        assert_eq!(n.event(Event { kind: EV_SYN, code: SYN_DROPPED, value: 0 }, 1), ResultFrame::Lost);
        assert_eq!(report(&mut n, 2), ResultFrame::Lost);
    }

    #[test]
    fn partial_frame_suppresses_repeat_until_release_is_committed() {
        let mut n = Navigation::new(None);
        n.set_active(true);
        n.event(key(DPAD_RIGHT, 1), 0);
        assert_eq!(report(&mut n, 0), ResultFrame::Action(Command::Move(Direction::Right)));
        n.event(key(DPAD_RIGHT, 0), 349);
        assert_eq!(n.tick(350), None);
        assert_eq!(report(&mut n, 351), ResultFrame::Idle);
        assert_eq!(n.tick(500), None);
    }

    #[test]
    fn mixed_frame_prioritizes_cancel_over_confirm_and_blocks_held_direction() {
        let mut n = Navigation::new(None);
        n.set_active(true);
        n.event(key(BTN_SOUTH, 1), 0);
        n.event(key(BTN_EAST, 1), 0);
        n.event(key(DPAD_LEFT, 1), 0);
        assert_eq!(report(&mut n, 0), ResultFrame::Action(Command::Cancel));
        assert_eq!(n.tick(10000), None);
        assert_eq!(report(&mut n, 1), ResultFrame::Idle);
    }

    #[test]
    fn opposing_dpad_is_not_neutral_after_claim_or_action() {
        let mut n = Navigation::new(None);
        n.event(key(DPAD_LEFT, 1), 0);
        n.event(key(DPAD_RIGHT, 1), 0);
        report(&mut n, 0);
        n.set_active(true);
        n.event(key(DPAD_LEFT, 0), 1);
        assert_eq!(report(&mut n, 1), ResultFrame::Idle);
        assert_eq!(n.tick(1000), None);
        n.event(key(DPAD_RIGHT, 0), 2);
        assert_eq!(report(&mut n, 2), ResultFrame::Idle);
        n.event(key(DPAD_RIGHT, 1), 3);
        assert_eq!(report(&mut n, 3), ResultFrame::Action(Command::Move(Direction::Right)));

        n.event(abs(HAT_X, -1), 4);
        n.event(key(BTN_SOUTH, 1), 4);
        assert_eq!(report(&mut n, 4), ResultFrame::Action(Command::Confirm));
        n.event(abs(HAT_X, 0), 5);
        assert_eq!(report(&mut n, 5), ResultFrame::Idle);
        n.event(key(DPAD_RIGHT, 0), 6);
        report(&mut n, 6);
        n.event(abs(HAT_X, -1), 7);
        assert_eq!(report(&mut n, 7), ResultFrame::Action(Command::Move(Direction::Left)));
    }

    #[test]
    fn partial_stick_frame_cannot_cross_discard_or_claim_boundary() {
        for claim in [true, false] {
            let mut n = Navigation::new(Some((-100, 100)));
            if !claim { n.set_active(true); }
            n.event(abs(ABS_X, 80), 0);
            if claim { n.set_active(true); } else { n.discard_frame(); }
            assert_eq!(report(&mut n, 1), ResultFrame::Idle);
            assert_eq!(n.tick(1000), None);
            n.event(abs(ABS_X, 50), 2);
            assert_eq!(report(&mut n, 2), ResultFrame::Idle);
            n.event(abs(ABS_X, 0), 3);
            assert_eq!(report(&mut n, 3), ResultFrame::Idle);
            n.event(abs(ABS_X, 80), 4);
            assert_eq!(report(&mut n, 4), ResultFrame::Action(Command::Move(Direction::Right)));
        }
    }

    #[test]
    fn neutral_requires_all_direction_sources_to_release() {
        let mut n = Navigation::new(Some((-100, 100)));
        n.event(abs(ABS_X, 50), 0);
        n.event(key(DPAD_UP, 1), 0);
        report(&mut n, 0);
        n.set_active(true);
        n.event(key(DPAD_UP, 0), 1);
        assert_eq!(report(&mut n, 1), ResultFrame::Idle);
        n.event(abs(ABS_X, 80), 2);
        assert_eq!(report(&mut n, 2), ResultFrame::Idle);
        n.event(abs(ABS_X, 0), 3);
        report(&mut n, 3);
        n.event(key(DPAD_DOWN, 1), 4);
        assert_eq!(report(&mut n, 4), ResultFrame::Action(Command::Move(Direction::Down)));
    }
}
