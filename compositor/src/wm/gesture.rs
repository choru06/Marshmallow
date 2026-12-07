// SPDX-License-Identifier: GPL-3.0-or-later
//! Three-finger horizontal viewport swipe. Pure policy, independent of input backend.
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
    previous: bool,
    next: bool,
    dx: f64,
    dy: f64,
    velocity: f64,
    last_time: u32,
    axis: AxisLock,
}

impl ViewportSwipe {
    pub fn new(device: String, width: i32, previous: bool, next: bool, time: u32) -> Option<Self> {
        if width <= 0 || !(previous || next) { return None; }
        Some(Self { device, width: f64::from(width), previous, next, dx: 0.0, dy: 0.0,
            velocity: 0.0, last_time: time, axis: AxisLock::Pending })
    }

    pub fn owns_device(&self, device: &str) -> bool { self.device == device }

    pub fn update(&mut self, dx: f64, dy: f64, time: u32) {
        if !dx.is_finite() || !dy.is_finite() || self.axis == AxisLock::Rejected { return; }
        // Keep accumulation bounded even for synthetic or malformed input.
        let bound = self.width * 2.0;
        let dx = dx.clamp(-bound, bound);
        self.dx = (self.dx + dx).clamp(-bound, bound);
        self.dy = (self.dy + dy.clamp(-bound, bound)).clamp(-bound, bound);
        let dt = time.wrapping_sub(self.last_time);
        if (1..=100).contains(&dt) {
            let sample = (dx / f64::from(dt)).clamp(-4.0, 4.0);
            self.velocity = self.velocity * 0.35 + sample * 0.65;
        } else if dt != 0 { self.velocity = 0.0; }
        self.last_time = time;

        if self.axis == AxisLock::Pending && self.dx.abs().max(self.dy.abs()) >= 12.0 {
            if self.dx.abs() >= self.dy.abs() * 1.25 {
                self.axis = AxisLock::Horizontal;
            } else if self.dy.abs() >= self.dx.abs() * 1.25 || self.dx.abs().max(self.dy.abs()) >= 40.0 {
                self.axis = AxisLock::Rejected;
            }
        }
    }

    fn displacement(&self) -> f64 {
        if self.axis != AxisLock::Horizontal { return 0.0; }
        let min = if self.next { -self.width } else { 0.0 };
        let max = if self.previous { self.width } else { 0.0 };
        self.dx.clamp(min, max)
    }

    pub fn offset(&self) -> i32 { self.displacement().round() as i32 }

    /// Some(true) = next, Some(false) = previous, None = settle back.
    /// A recent fast flick can finish a short swipe, but a stale velocity,
    /// a reversal, or a cancelled gesture cannot select another direction.
    pub fn target(&self, cancelled: bool, time: u32) -> Option<bool> {
        if cancelled || self.axis != AxisLock::Horizontal { return None; }
        let dx = self.displacement();
        if dx == 0.0 { return None; }
        let threshold = (self.width * 0.2).clamp(48.0, 160.0).min(self.width * 0.5);
        let recent = time.wrapping_sub(self.last_time) <= 100;
        let flick = recent && self.velocity.abs() >= 0.65
            && self.velocity.signum() == dx.signum()
            && dx.abs() >= 24.0_f64.min(threshold)
            && dx.abs() + self.velocity.abs() * 120.0 >= threshold;
        (dx.abs() >= threshold || flick).then_some(dx < 0.0)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn swipe_identity_does_not_accept_other_device_events() {
        let swipe = ViewportSwipe::new("touchpad-a".into(), 1000, true, true, 0).unwrap();
        assert!(swipe.owns_device("touchpad-a"));
        assert!(!swipe.owns_device("touchpad-b"));
    }

    #[test]
    fn horizontal_lock_rejects_vertical_diagonal_and_small_motion() {
        for (dx, dy) in [(1.0, 1.0), (10.0, 40.0), (50.0, 50.0)] {
            let mut swipe = ViewportSwipe::new("test".into(), 1000, true, true, 0).unwrap();
            swipe.update(dx, dy, 20);
            assert_eq!(swipe.offset(), 0);
            assert_eq!(swipe.target(false, 20), None);
        }
        let mut swipe = ViewportSwipe::new("test".into(), 1000, true, true, 0).unwrap();
        swipe.update(20.0, 3.0, 20);
        swipe.update(200.0, 300.0, 80);
        assert_eq!(swipe.offset(), 220);
        assert_eq!(swipe.target(false, 80), Some(false));
    }

    #[test]
    fn swipe_clamps_to_adjacent_page_and_cancels_at_edges() {
        assert!(ViewportSwipe::new("test".into(), 0, true, true, 0).is_none());
        assert!(ViewportSwipe::new("test".into(), 1000, false, false, 0).is_none());
        let mut swipe = ViewportSwipe::new("test".into(), 1000, false, true, 0).unwrap();
        swipe.update(300.0, 0.0, 20);
        assert_eq!(swipe.offset(), 0);
        assert_eq!(swipe.target(false, 20), None);
        swipe.update(-5000.0, 0.0, 40);
        assert_eq!(swipe.offset(), -1000);
        assert_eq!(swipe.target(false, 40), Some(true));
        assert_eq!(swipe.target(true, 40), None);
        swipe.update(f64::NAN, f64::INFINITY, 50);
        assert_eq!(swipe.offset(), -1000);
    }

    #[test]
    fn fast_flick_settles_but_stale_velocity_or_reversal_does_not() {
        let mut swipe = ViewportSwipe::new("test".into(), 1000, true, true, u32::MAX - 9).unwrap();
        swipe.update(-60.0, 0.0, 10);
        assert_eq!(swipe.target(false, 20), Some(true));
        assert_eq!(swipe.target(false, 150), None);
        swipe.update(30.0, 0.0, 30);
        assert_eq!(swipe.offset(), -30);
        assert_eq!(swipe.target(false, 30), None);
        let mut slow = ViewportSwipe::new("test".into(), 1000, true, true, 0).unwrap();
        slow.update(-100.0, 0.0, 200);
        assert_eq!(slow.target(false, 200), None);
        slow.update(-80.0, 0.0, 400);
        assert_eq!(slow.target(false, 400), Some(true));
    }
}
