// SPDX-License-Identifier: GPL-3.0-or-later
//! Touchpad swipe policies: the three-finger viewport swipe and the three/four-finger
//! desktop swipe. Pure policy, independent of input backend.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum AxisLock {
    Pending,
    Horizontal,
    Rejected,
}

#[derive(Debug)]
pub struct ViewportSwipe {
    device: String,
    width: f64,
    previous: u8,
    next: u8,
    left_bound: f64,
    right_bound: f64,
    strip: bool,
    dx: f64,
    dy: f64,
    velocity: f64,
    last_time: u32,
    axis: AxisLock,
    invalid: bool,
}

impl ViewportSwipe {
    pub fn new(device: String, width: i32, previous: u8, next: u8, time: u32) -> Option<Self> {
        if width <= 0 || (previous == 0 && next == 0)
            || previous > 15 || next > 15 || u16::from(previous) + u16::from(next) > 15
            || width.checked_mul(i32::from(previous.max(next))).is_none()
        { return None; }
        Some(Self { device, width: f64::from(width), previous, next,
            left_bound: f64::from(width) * f64::from(next),
            right_bound: f64::from(width) * f64::from(previous),
            strip: false, dx: 0.0, dy: 0.0,
            velocity: 0.0, last_time: time, axis: AxisLock::Pending, invalid: false })
    }

    /// Exact pixel bounds rather than a page count. Positive displacement
    /// reveals content to the left; negative reveals content to the right.
    pub fn new_strip(device: String, width: i32, previous: i32, next: i32, time: u32) -> Option<Self> {
        if width <= 0 || previous < 0 || next < 0 || previous.checked_add(next)? == 0 {
            return None;
        }
        Some(Self { device, width: f64::from(width), previous: 0, next: 0,
            left_bound: f64::from(next), right_bound: f64::from(previous),
            strip: true, dx: 0.0, dy: 0.0, velocity: 0.0, last_time: time, axis: AxisLock::Pending, invalid: false })
    }

    pub fn is_strip(&self) -> bool { self.strip }

    /// Release prediction in logical pixels, bounded by the actual strip.
    /// Reuse the same velocity filter as page gestures; a stopped or
    /// reversed finger cannot add momentum in the previous direction.
    pub fn strip_release(&self, cancelled: bool, time: u32) -> Option<i32> {
        if !self.strip || cancelled || self.invalid || self.axis != AxisLock::Horizontal { return None; }
        let dx = self.displacement();
        if dx.abs() < 12.0_f64.min(self.width * 0.25) { return None; }
        let recent = time.wrapping_sub(self.last_time) <= 100;
        let momentum = if recent && self.velocity.abs() >= 0.65 && self.velocity.signum() == dx.signum() {
            (self.velocity * 120.0).clamp(-self.width, self.width)
        } else { 0.0 };
        Some((dx + momentum).clamp(-self.left_bound, self.right_bound).round() as i32)
    }

    pub fn owns_device(&self, device: &str) -> bool { self.device == device }

    pub fn update(&mut self, dx: f64, dy: f64, time: u32) {
        if self.invalid || self.axis == AxisLock::Rejected { return; }
        if !dx.is_finite() || !dy.is_finite() {
            // The last painted offset is still useful for the normal cancel
            // animation. It is no longer proof of an intentional release.
            // Freeze the entire physical transaction until its terminal event.
            self.invalid = true;
            self.velocity = 0.0;
            return;
        }
        // Keep accumulation bounded even for synthetic or malformed input.
        let bound = self.left_bound.max(self.right_bound).max(self.width.min(40.0));
        let dx = dx.clamp(-bound, bound);
        let min = -self.left_bound;
        let max = self.right_bound;
        // Saturate the displacement itself rather than retaining invisible
        // overscroll debt. Reversing at an edge moves immediately.
        self.dx = if self.axis == AxisLock::Horizontal {
            (self.dx + dx).clamp(min, max)
        } else {
            (self.dx + dx).clamp(-bound, bound)
        };
        self.dy = (self.dy + dy.clamp(-bound, bound)).clamp(-bound, bound);
        let dt = time.wrapping_sub(self.last_time);
        if (1..=100).contains(&dt) {
            let sample = (dx / f64::from(dt)).clamp(-4.0, 4.0);
            // Preserve the old response at 20 ms, but decay by elapsed time
            // rather than event count. Splitting a constant-velocity movement
            // into smaller samples must not change its release prediction.
            let retention = 0.35_f64.powf(f64::from(dt) / 20.0);
            let alpha = 1.0 - retention;
            // A direction change invalidates the old momentum immediately.
            self.velocity = if sample == 0.0 || self.velocity.signum() != sample.signum() {
                sample * alpha
            } else {
                self.velocity * retention + sample * alpha
            };
        } else if dt != 0 || dx == 0.0 || self.velocity.signum() != dx.signum() {
            // A millisecond timestamp can cover several device samples.
            // Never reuse forward momentum after a same-tick reversal or
            // stop, and never invent a speed from a zero-duration interval.
            self.velocity = 0.0;
        }
        self.last_time = time;

        let deadzone = 12.0_f64.min(self.width * 0.25);
        if self.axis == AxisLock::Pending && self.dx.abs().max(self.dy.abs()) >= deadzone {
            if self.dx.abs() >= self.dy.abs() * 1.25 {
                self.axis = AxisLock::Horizontal;
                self.dx = self.dx.clamp(min, max);
            } else if self.dy.abs() >= self.dx.abs() * 1.25 || self.dx.abs().max(self.dy.abs()) >= 40.0 {
                self.axis = AxisLock::Rejected;
            }
        }
    }

    fn displacement(&self) -> f64 {
        if self.axis != AxisLock::Horizontal { return 0.0; }
        let min = -self.left_bound;
        let max = self.right_bound;
        self.dx.clamp(min, max)
    }

    pub fn offset(&self) -> i32 { self.displacement().round() as i32 }

    /// Signed relative page number: positive is next, negative previous.
    /// A recent same-direction flick predicts up to one extra page of
    /// travel; stale velocity and reversal never add momentum.
    pub fn target(&self, cancelled: bool, time: u32) -> Option<i8> {
        if self.strip || cancelled || self.invalid || self.axis != AxisLock::Horizontal { return None; }
        let dx = self.displacement();
        if dx == 0.0 { return None; }
        let threshold = (self.width * 0.2).clamp(48.0, 160.0).min(self.width * 0.5);
        let recent = time.wrapping_sub(self.last_time) <= 100;
        let flick = recent && self.velocity.abs() >= 0.65
            && self.velocity.signum() == dx.signum()
            && dx.abs() >= 24.0_f64.min(threshold)
            && dx.abs() + self.velocity.abs() * 120.0 >= threshold;
        if dx.abs() < threshold && !flick { return None; }
        let projection = if flick { (self.velocity.abs() * 120.0).min(self.width) } else { 0.0 };
        let available = if dx < 0.0 { self.next } else { self.previous };
        let pages = ((dx.abs() + projection) / self.width).round()
            .clamp(1.0, f64::from(available)) as i8;
        Some(if dx < 0.0 { pages } else { -pages })
    }
}

/// What a completed three/four-finger touchpad swipe asks the desktop to do.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DesktopAction {
    OpenOverview,
    CloseOverview,
    NextWorkspace,
    PreviousWorkspace,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum DesktopAxis {
    Pending,
    Horizontal,
    Vertical,
}

/// Next or previous workspace, clamped to `1..=9`; `None` at either edge.
pub fn step_workspace(current: u8, forward: bool) -> Option<u8> {
    if !(1..=9).contains(&current) { return None; }
    if forward { (current < 9).then(|| current + 1) } else { (current > 1).then(|| current - 1) }
}

/// Three/four-finger desktop swipe. Pure policy: it only accumulates motion
/// and decides the action; the shell validates and performs it. Swipe left
/// (negative `dx`) goes to the next workspace, exactly like `ViewportSwipe`
/// reveals content to the right.
#[derive(Debug)]
pub struct DesktopSwipe {
    device: String,
    /// Three-finger swipes in a viewport layout keep horizontal motion for
    /// `ViewportSwipe`; only the vertical Overview gesture applies.
    vertical_only: bool,
    /// Overview is open: only the downward close gesture applies.
    overview_open: bool,
    dx: f64,
    dy: f64,
    axis: DesktopAxis,
    invalid: bool,
}

impl DesktopSwipe {
    pub const DEADZONE: f64 = 14.0;
    pub const AXIS_RATIO: f64 = 1.25;
    pub const VERTICAL_COMMIT: f64 = 55.0;
    pub const HORIZONTAL_COMMIT: f64 = 60.0;
    const BOUND: f64 = 4000.0;

    pub fn new(device: String, fingers: u32, vertical_only: bool, overview_open: bool) -> Option<Self> {
        if !(3..=4).contains(&fingers) { return None; }
        Some(Self { device, vertical_only, overview_open, dx: 0.0, dy: 0.0, axis: DesktopAxis::Pending, invalid: false })
    }

    pub fn owns_device(&self, device: &str) -> bool { self.device == device }

    pub fn update(&mut self, dx: f64, dy: f64) {
        if self.invalid { return; }
        if !dx.is_finite() || !dy.is_finite() {
            // A malformed sample taints the whole physical transaction.
            self.invalid = true;
            return;
        }
        self.dx = (self.dx + dx).clamp(-Self::BOUND, Self::BOUND);
        self.dy = (self.dy + dy).clamp(-Self::BOUND, Self::BOUND);
        if self.axis != DesktopAxis::Pending { return; }
        if self.dx.abs().max(self.dy.abs()) < Self::DEADZONE { return; }
        if self.dy.abs() > self.dx.abs() * Self::AXIS_RATIO {
            self.axis = DesktopAxis::Vertical;
        } else if self.dx.abs() > self.dy.abs() * Self::AXIS_RATIO {
            self.axis = DesktopAxis::Horizontal;
        }
    }

    /// The action for the gesture's terminal event. Cancelled, invalid,
    /// undecided or short swipes do nothing.
    pub fn action(&self, cancelled: bool) -> Option<DesktopAction> {
        if cancelled || self.invalid { return None; }
        match self.axis {
            DesktopAxis::Vertical if !self.overview_open && self.dy <= -Self::VERTICAL_COMMIT => Some(DesktopAction::OpenOverview),
            DesktopAxis::Vertical if self.overview_open && self.dy >= Self::VERTICAL_COMMIT => Some(DesktopAction::CloseOverview),
            DesktopAxis::Horizontal if !self.vertical_only && !self.overview_open => {
                if self.dx <= -Self::HORIZONTAL_COMMIT { Some(DesktopAction::NextWorkspace) }
                else if self.dx >= Self::HORIZONTAL_COMMIT { Some(DesktopAction::PreviousWorkspace) }
                else { None }
            }
            _ => None,
        }
    }
}

/// Drag-edge scrolling uses wall-clock time, not the number of motion
/// events. Keep the fractional origin until the next frame.
#[derive(Debug)]
pub struct StripEdgeScroll {
    original: i32,
    maximum: i32,
    scroll: f64,
}

impl StripEdgeScroll {
    pub fn new(before: i32, after: i32) -> Option<Self> {
        if before < 0 || after < 0 { return None; }
        Some(Self { original: before, maximum: before.checked_add(after)?, scroll: f64::from(before) })
    }

    pub fn origin(&self) -> i32 { self.scroll.round() as i32 }
    pub fn offset(&self) -> i32 { self.original - self.origin() }

    pub fn advance(&mut self, x: f64, width: i32, elapsed: std::time::Duration) -> bool {
        if !x.is_finite() || width <= 0 { return false; }
        let width = f64::from(width);
        let zone = 48.0_f64.min(width / 4.0);
        let left = ((zone - x) / zone).clamp(0.0, 1.0);
        let right = ((x - (width - zone)) / zone).clamp(0.0, 1.0);
        let velocity = (right * right - left * left) * 900.0;
        let old = self.origin();
        self.scroll = (self.scroll + velocity * elapsed.as_secs_f64().min(0.05))
            .clamp(0.0, f64::from(self.maximum));
        self.origin() != old
    }

    pub fn moving(&self, x: f64, width: i32) -> bool {
        if !x.is_finite() || width <= 0 { return false; }
        let width = f64::from(width);
        let zone = 48.0_f64.min(width / 4.0);
        (x < zone && self.scroll > 0.0) || (x > width - zone && self.scroll < f64::from(self.maximum))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn constant_velocity_settles_equally_across_sample_intervals() {
        for start in [0u32, u32::MAX - 219] {
            for direction in [-1.0_f64, 1.0] {
                for step in [1u32, 2, 4, 5, 8, 10, 20, 40] {
                    let mut page = ViewportSwipe::new("page".into(), 1000, 4, 4, start).unwrap();
                    let mut strip = ViewportSwipe::new_strip("strip".into(), 1000, 4000, 4000, start).unwrap();
                    let base = start.wrapping_add(200);
                    // Move beyond one page, then sample the same 40 ms of
                    // constant-speed movement following a stale velocity.
                    for swipe in [&mut page, &mut strip] {
                        swipe.update(direction * 1370.0, 0.0, base);
                        for elapsed in (step..=40).step_by(step as usize) {
                            swipe.update(direction * f64::from(step), 0.0, base.wrapping_add(elapsed));
                        }
                        assert_eq!(swipe.offset(), (direction * 1410.0) as i32);
                        assert!((swipe.velocity - direction * 0.8775).abs() < 1e-10);
                    }
                    let end = base.wrapping_add(40);
                    assert_eq!(page.target(false, end), Some((-direction * 2.0) as i8));
                    assert_eq!(strip.strip_release(false, end), Some((direction * 1515.0) as i32));
                    assert_eq!(page.target(true, end), None);
                    assert_eq!(strip.strip_release(true, end), None);
                    assert_eq!(page.target(false, end.wrapping_add(101)), Some(-direction as i8));
                    assert_eq!(strip.strip_release(false, end.wrapping_add(101)), Some(strip.offset()));
                }
            }
        }
    }

    #[test]
    fn same_timestamp_stop_or_reversal_invalidates_momentum() {
        for direction in [-1.0_f64, 1.0] {
            for delta in [0.0, -direction] {
                let mut page = ViewportSwipe::new("page".into(), 1000, 4, 4, 0).unwrap();
                let mut strip = ViewportSwipe::new_strip("strip".into(), 1000, 4000, 4000, 0).unwrap();
                for swipe in [&mut page, &mut strip] {
                    swipe.update(direction * 1400.0, 0.0, 20);
                    assert!(swipe.velocity.abs() > 0.65);
                    swipe.update(delta, 0.0, 20);
                    assert_eq!(swipe.velocity, 0.0);
                    assert_eq!(swipe.offset(), (direction * 1400.0 + delta) as i32);
                }
                assert_eq!(page.target(false, 20), Some(-direction as i8));
                assert_eq!(strip.strip_release(false, 20), Some(strip.offset()));
            }
        }
    }

    #[test]
    fn irregular_intervals_and_same_timestamp_forward_motion_are_bounded() {
        let mut swipe = ViewportSwipe::new_strip("strip".into(), 1000, 4000, 4000, 0).unwrap();
        swipe.update(-1370.0, 0.0, 200);
        let mut time = 200;
        for dt in [3u32, 7, 1, 13, 16] {
            time += dt;
            swipe.update(-f64::from(dt), 0.0, time);
        }
        assert_eq!(swipe.strip_release(false, time), Some(-1515));
        let velocity = swipe.velocity;
        swipe.update(-1.0, 0.0, time);
        assert_eq!(swipe.velocity, velocity);
        assert_eq!(swipe.offset(), -1411);
        swipe.update(-1.0, 0.0, time + 101);
        assert_eq!(swipe.velocity, 0.0);
        assert_eq!(swipe.strip_release(false, time + 101), Some(-1412));
    }

    #[test]
    fn edge_scroll_uses_elapsed_time_and_exact_bounds() {
        use std::time::Duration;
        let mut scroll = StripEdgeScroll::new(100, 1000).unwrap();
        assert_eq!(scroll.offset(), 0);
        assert!(!scroll.moving(500.0, 1000));
        assert!(scroll.advance(1000.0, 1000, Duration::from_millis(20)));
        assert_eq!(scroll.origin(), 118);
        assert_eq!(scroll.offset(), -18);
        assert!(!scroll.advance(500.0, 1000, Duration::from_millis(20)));
        for _ in 0..100 { scroll.advance(1000.0, 1000, Duration::from_secs(1)); }
        assert_eq!(scroll.origin(), 1100);
        assert!(!scroll.moving(1000.0, 1000));
        assert!(scroll.moving(0.0, 1000));
        scroll.advance(0.0, 1000, Duration::from_secs(1));
        assert_eq!(scroll.origin(), 1055);
        for _ in 0..100 { scroll.advance(0.0, 1000, Duration::from_millis(50)); }
        assert_eq!(scroll.origin(), 0);
        assert_eq!(scroll.offset(), 100);
        assert!(!scroll.moving(0.0, 1000));
        assert!(StripEdgeScroll::new(i32::MAX, 1).is_none());
    }

    #[test]
    fn strip_swipe_has_exact_pixel_bounds_and_velocity_projection() {
        let mut swipe = ViewportSwipe::new_strip("strip".into(), 1000, 237, 1683, u32::MAX - 9).unwrap();
        assert!(swipe.is_strip());
        swipe.update(-350.0, 2.0, 10);
        assert_eq!(swipe.offset(), -350);
        assert_eq!(swipe.strip_release(false, 20), Some(-662));
        assert_eq!(swipe.strip_release(false, 150), Some(-350));
        assert_eq!(swipe.target(false, 20), None);
        swipe.update(-5000.0, 0.0, 30);
        assert_eq!(swipe.offset(), -1683);
        swipe.update(20.0, 0.0, 50);
        assert_eq!(swipe.offset(), -1663);
        assert_eq!(swipe.strip_release(false, 50), Some(-1663));
        assert_eq!(swipe.strip_release(true, 50), None);
        swipe.update(5000.0, 0.0, 70);
        swipe.update(5000.0, 0.0, 90);
        assert_eq!(swipe.offset(), 237);
        assert_eq!(swipe.strip_release(false, 90), Some(237));
        assert!(ViewportSwipe::new_strip("strip".into(), 1000, 0, 0, 0).is_none());
        assert!(ViewportSwipe::new_strip("strip".into(), 1000, i32::MAX, 1, 0).is_none());
    }

    #[test]
    fn strip_swipe_rejects_vertical_and_tiny_motions() {
        for (dx, dy) in [(1.0, 1.0), (10.0, 40.0), (50.0, 50.0)] {
            let mut swipe = ViewportSwipe::new_strip("strip".into(), 1000, 200, 300, 0).unwrap();
            swipe.update(dx, dy, 20);
            assert_eq!(swipe.offset(), 0);
            assert_eq!(swipe.strip_release(false, 20), None);
        }
    }

    #[test]
    fn reversing_or_stopping_discards_momentum_and_small_outputs_remain_navigable() {
        let mut swipe = ViewportSwipe::new("test".into(), 1000, 1, 4, 0).unwrap();
        swipe.update(-1400.0, 0.0, 20);
        assert_eq!(swipe.target(false, 20), Some(2));
        swipe.update(1.0, 0.0, 21);
        assert_eq!(swipe.target(false, 21), Some(1));
        swipe.update(-1.0, 0.0, 22);
        swipe.update(0.0, 0.0, 23);
        assert_eq!(swipe.target(false, 23), Some(1));
        let mut tiny = ViewportSwipe::new("test".into(), 3, 0, 1, 0).unwrap();
        tiny.update(-3.0, 0.0, 200);
        assert_eq!(tiny.offset(), -3);
        assert_eq!(tiny.target(false, 200), Some(1));
    }

    #[test]
    fn multipage_swipe_selects_nearest_page_and_clamps_momentum() {
        let mut swipe = ViewportSwipe::new("test".into(), 1000, 2, 4, 0).unwrap();
        swipe.update(-2600.0, 0.0, 200);
        assert_eq!(swipe.offset(), -2600);
        assert_eq!(swipe.target(false, 200), Some(3));
        swipe.update(-5000.0, 0.0, 220);
        assert_eq!(swipe.offset(), -4000);
        assert_eq!(swipe.target(false, 220), Some(4));
        // No debt after hitting the limit: reverse by exactly 200 pixels.
        swipe.update(200.0, 0.0, 240);
        assert_eq!(swipe.offset(), -3800);
        assert_eq!(swipe.target(true, 240), None);

        let mut previous = ViewportSwipe::new("test".into(), 1000, 3, 0, 0).unwrap();
        previous.update(1600.0, 0.0, 200);
        assert_eq!(previous.target(false, 200), Some(-2));
        assert_eq!(previous.target(false, 350), Some(-2));

        let mut flick = ViewportSwipe::new("test".into(), 1000, 0, 4, 0).unwrap();
        flick.update(-1400.0, 0.0, 20);
        assert_eq!(flick.target(false, 20), Some(2));
        assert_eq!(flick.target(false, 150), Some(1));
        assert!(ViewportSwipe::new("test".into(), i32::MAX, 0, 2, 0).is_none());
        assert!(ViewportSwipe::new("test".into(), 1000, 8, 8, 0).is_none());
    }

    #[test]
    fn same_timestamp_reversal_or_stop_invalidates_flick_momentum() {
        for delta in [1.0, 0.0] {
            let mut swipe = ViewportSwipe::new("pad".into(), 1000, 1, 1, 0).unwrap();
            swipe.update(-60.0, 0.0, 20);
            assert_eq!(swipe.target(false, 20), Some(1));
            swipe.update(delta, 0.0, 20);
            assert_eq!(swipe.target(false, 20), None);
        }
        let mut swipe = ViewportSwipe::new_strip("pad".into(), 1000, 100, 1000, 0).unwrap();
        swipe.update(-60.0, 0.0, 20);
        swipe.update(1.0, 0.0, 20);
        assert_eq!(swipe.strip_release(false, 20), Some(-59));
        let mut swipe = ViewportSwipe::new("pad".into(), 1000, 1, 1, 0).unwrap();
        swipe.update(-60.0, 0.0, 20);
        swipe.update(-1.0, 0.0, 20);
        assert_eq!(swipe.target(false, 20), Some(1));
    }

    #[test]
    fn swipe_identity_does_not_accept_other_device_events() {
        let swipe = ViewportSwipe::new("touchpad-a".into(), 1000, 1, 1, 0).unwrap();
        assert!(swipe.owns_device("touchpad-a"));
        assert!(!swipe.owns_device("touchpad-b"));
    }

    #[test]
    fn horizontal_lock_rejects_vertical_diagonal_and_small_motion() {
        for (dx, dy) in [(1.0, 1.0), (10.0, 40.0), (50.0, 50.0)] {
            let mut swipe = ViewportSwipe::new("test".into(), 1000, 1, 1, 0).unwrap();
            swipe.update(dx, dy, 20);
            assert_eq!(swipe.offset(), 0);
            assert_eq!(swipe.target(false, 20), None);
        }
        let mut swipe = ViewportSwipe::new("test".into(), 1000, 1, 1, 0).unwrap();
        swipe.update(20.0, 3.0, 20);
        swipe.update(200.0, 300.0, 80);
        assert_eq!(swipe.offset(), 220);
        assert_eq!(swipe.target(false, 80), Some(-1));
    }

    #[test]
    fn swipe_clamps_to_adjacent_page_and_cancels_at_edges() {
        assert!(ViewportSwipe::new("test".into(), 0, 1, 1, 0).is_none());
        assert!(ViewportSwipe::new("test".into(), 1000, 0, 0, 0).is_none());
        let mut swipe = ViewportSwipe::new("test".into(), 1000, 0, 1, 0).unwrap();
        swipe.update(300.0, 0.0, 20);
        assert_eq!(swipe.offset(), 0);
        assert_eq!(swipe.target(false, 20), None);
        swipe.update(-5000.0, 0.0, 40);
        assert_eq!(swipe.offset(), -1000);
        assert_eq!(swipe.target(false, 40), Some(1));
        assert_eq!(swipe.target(true, 40), None);
        swipe.update(f64::NAN, f64::INFINITY, 50);
        assert_eq!(swipe.offset(), -1000);
        assert_eq!(swipe.target(false, 50), None);
    }

    #[test]
    fn fast_flick_settles_but_stale_velocity_or_reversal_does_not() {
        let mut swipe = ViewportSwipe::new("test".into(), 1000, 1, 1, u32::MAX - 9).unwrap();
        swipe.update(-60.0, 0.0, 10);
        assert_eq!(swipe.target(false, 20), Some(1));
        assert_eq!(swipe.target(false, 150), None);
        swipe.update(30.0, 0.0, 30);
        assert_eq!(swipe.offset(), -30);
        assert_eq!(swipe.target(false, 30), None);
        let mut slow = ViewportSwipe::new("test".into(), 1000, 1, 1, 0).unwrap();
        slow.update(-100.0, 0.0, 200);
        assert_eq!(slow.target(false, 200), None);
        slow.update(-80.0, 0.0, 400);
        assert_eq!(slow.target(false, 400), Some(1));
    }

    #[test]
    fn invalid_sample_retires_release_intent_without_moving_the_painted_viewport() {
        for sign in [-1.0, 1.0] {
            for (bad_x, bad_y) in [(f64::NAN, 0.0), (0.0, f64::INFINITY),
                (f64::NEG_INFINITY, 1.0)] {
                let mut page = ViewportSwipe::new("pad".into(), 1000, 2, 2, 0).unwrap();
                let mut strip = ViewportSwipe::new_strip("pad".into(), 1000, 2000, 2000, 0).unwrap();
                for swipe in [&mut page, &mut strip] {
                    swipe.update(sign * 240.0, 0.0, 20);
                }
                assert!(page.target(false, 20).is_some());
                assert!(strip.strip_release(false, 20).is_some());
                for swipe in [&mut page, &mut strip] {
                    let offset = swipe.offset();
                    swipe.update(bad_x, bad_y, 21);
                    assert_eq!(swipe.offset(), offset);
                    // A later well-formed sample cannot resurrect this gesture.
                    swipe.update(sign * 200.0, 0.0, 22);
                    assert_eq!(swipe.offset(), offset);
                    assert_eq!(swipe.velocity, 0.0);
                }
                assert_eq!(page.target(false, 23), None);
                assert_eq!(strip.strip_release(false, 23), None);
            }
        }
        let mut fresh = ViewportSwipe::new("pad".into(), 1000, 1, 1, 100).unwrap();
        fresh.update(-240.0, 0.0, 120);
        assert_eq!(fresh.target(false, 120), Some(1));
    }

    fn desktop(fingers: u32) -> DesktopSwipe { DesktopSwipe::new("pad".into(), fingers, false, false).unwrap() }

    fn drag(swipe: &mut DesktopSwipe, dx: f64, dy: f64) {
        for _ in 0..10 { swipe.update(dx / 10.0, dy / 10.0); }
    }

    #[test]
    fn desktop_swipe_up_opens_and_down_closes_overview() {
        for fingers in [3, 4] {
            let mut up = desktop(fingers);
            drag(&mut up, 3.0, -80.0);
            assert_eq!(up.action(false), Some(DesktopAction::OpenOverview));
            // An open Overview only listens for the downward close.
            let mut down = DesktopSwipe::new("pad".into(), fingers, false, true).unwrap();
            drag(&mut down, -3.0, 80.0);
            assert_eq!(down.action(false), Some(DesktopAction::CloseOverview));
            let mut wrong_way = DesktopSwipe::new("pad".into(), fingers, false, true).unwrap();
            drag(&mut wrong_way, 0.0, -80.0);
            assert_eq!(wrong_way.action(false), None);
            let mut closed_down = desktop(fingers);
            drag(&mut closed_down, 0.0, 80.0);
            assert_eq!(closed_down.action(false), None);
        }
    }

    #[test]
    fn desktop_swipe_left_is_next_and_right_is_previous_like_viewport_swipe() {
        for fingers in [3, 4] {
            let mut left = desktop(fingers);
            drag(&mut left, -90.0, 4.0);
            assert_eq!(left.action(false), Some(DesktopAction::NextWorkspace));
            let mut right = desktop(fingers);
            drag(&mut right, 90.0, -4.0);
            assert_eq!(right.action(false), Some(DesktopAction::PreviousWorkspace));
        }
        // Same sign convention as the viewport swipe: leftward is "next".
        let mut page = ViewportSwipe::new("pad".into(), 1000, 4, 4, 0).unwrap();
        page.update(-600.0, 0.0, 10);
        assert!(page.target(false, 500).unwrap() > 0);
    }

    #[test]
    fn desktop_swipe_ignores_small_cancelled_and_undecided_motion() {
        let mut small = desktop(3);
        drag(&mut small, -10.0, 2.0);
        assert_eq!(small.action(false), None, "inside the deadzone");
        let mut short = desktop(3);
        drag(&mut short, -40.0, 0.0);
        assert_eq!(short.action(false), None, "locked but short of the commit distance");
        let mut short_up = desktop(3);
        drag(&mut short_up, 0.0, -40.0);
        assert_eq!(short_up.action(false), None);
        let mut cancelled = desktop(4);
        drag(&mut cancelled, -120.0, 0.0);
        assert_eq!(cancelled.action(true), None);
        let mut diagonal = desktop(3);
        drag(&mut diagonal, -100.0, -100.0);
        assert_eq!(diagonal.action(false), None, "ambiguous diagonals never lock an axis");
    }

    #[test]
    fn desktop_swipe_axis_lock_is_sticky() {
        let mut swipe = desktop(3);
        drag(&mut swipe, 0.0, -20.0);
        // Later sideways motion cannot turn a vertical swipe into a workspace switch.
        drag(&mut swipe, -300.0, 0.0);
        assert_eq!(swipe.action(false), None);
    }

    #[test]
    fn desktop_swipe_non_finite_input_invalidates_the_whole_sequence() {
        for (dx, dy) in [(f64::NAN, 0.0), (0.0, f64::INFINITY), (f64::NEG_INFINITY, f64::NAN)] {
            let mut swipe = desktop(3);
            drag(&mut swipe, -100.0, 0.0);
            swipe.update(dx, dy);
            drag(&mut swipe, -100.0, 0.0);
            assert_eq!(swipe.action(false), None);
        }
    }

    #[test]
    fn desktop_swipe_requires_three_or_four_fingers_and_respects_layout_ownership() {
        for fingers in [0, 1, 2, 5, 10] {
            assert!(DesktopSwipe::new("pad".into(), fingers, false, false).is_none());
        }
        // Viewport layouts keep three-finger horizontal motion for ViewportSwipe.
        let mut layout = DesktopSwipe::new("pad".into(), 3, true, false).unwrap();
        drag(&mut layout, -120.0, 0.0);
        assert_eq!(layout.action(false), None);
        let mut vertical = DesktopSwipe::new("pad".into(), 3, true, false).unwrap();
        drag(&mut vertical, 0.0, -120.0);
        assert_eq!(vertical.action(false), Some(DesktopAction::OpenOverview));
        assert!(desktop(3).owns_device("pad") && !desktop(3).owns_device("other"));
    }

    #[test]
    fn workspace_stepping_clamps_at_one_and_nine() {
        assert_eq!(step_workspace(1, false), None);
        assert_eq!(step_workspace(1, true), Some(2));
        assert_eq!(step_workspace(5, false), Some(4));
        assert_eq!(step_workspace(8, true), Some(9));
        assert_eq!(step_workspace(9, true), None);
        assert_eq!(step_workspace(0, true), None);
        assert_eq!(step_workspace(10, false), None);
    }
}
