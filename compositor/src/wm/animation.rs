// SPDX-License-Identifier: GPL-3.0-or-later
//! Bounded, time-based horizontal page transitions. No renderer or client state.
use std::time::Duration;

pub const DEFAULT_VIEWPORT_ANIMATION_MS: u16 = 180;
pub const MAX_VIEWPORT_ANIMATION_MS: u16 = 500;
pub const DEFAULT_WINDOW_ANIMATION_MS: u16 = 160;
pub const MAX_WINDOW_ANIMATION_MS: u16 = 500;

#[derive(Debug, Clone, Copy)]
pub struct ViewportSlide {
    start: i32,
    elapsed: Duration,
    duration: Duration,
}

impl ViewportSlide {
    pub fn new(start: i32, duration_ms: u16) -> Option<Self> {
        if start == 0 || duration_ms == 0 || duration_ms > MAX_VIEWPORT_ANIMATION_MS {
            return None;
        }
        Some(Self { start, elapsed: Duration::ZERO, duration: Duration::from_millis(u64::from(duration_ms)) })
    }

    /// Cubic ease-out; use elapsed monotonic time rather than frame count.
    pub fn offset(&self) -> i32 {
        let remaining = 1.0 - (self.elapsed.as_secs_f64() / self.duration.as_secs_f64()).min(1.0);
        (f64::from(self.start) * remaining.powi(3)).round() as i32
    }

    pub fn advance(&mut self, delta: Duration) {
        self.elapsed = self.elapsed.saturating_add(delta).min(self.duration);
    }

    pub fn finished(&self) -> bool { self.elapsed >= self.duration }
}

/// A retargetable visual translation, separate from committed layout.
/// Starting a new target preserves the current interpolated position.
#[derive(Debug, Clone, Copy, Default)]
pub struct ReorderMotion {
    target: i32,
    slide: Option<ViewportSlide>,
}

impl ReorderMotion {
    pub fn offset(&self) -> i32 {
        self.target.saturating_add(self.slide.as_ref().map_or(0, ViewportSlide::offset))
    }

    pub fn retarget(&mut self, target: i32, duration_ms: u16) {
        if self.target == target { return; }
        let current = self.offset();
        self.target = target;
        self.slide = current.checked_sub(target).and_then(|delta| ViewportSlide::new(delta, duration_ms));
    }

    pub fn advance(&mut self, elapsed: Duration) -> bool {
        let Some(slide) = self.slide.as_mut() else { return false; };
        slide.advance(elapsed);
        if slide.finished() { self.slide = None; }
        true
    }
}

/// Opacity-only lifecycle transition. A caller can reverse the direction
/// from the last displayed sample without changing client geometry.
#[derive(Debug, Clone, Copy)]
pub struct OpacityTransition {
    start: f32,
    target: f32,
    elapsed: Duration,
    duration: Duration,
}

impl OpacityTransition {
    pub fn new(start: f32, target: f32, duration_ms: u16) -> Option<Self> {
        if !(0.0..=1.0).contains(&start) || !(0.0..=1.0).contains(&target)
            || start == target || duration_ms == 0 || duration_ms > MAX_WINDOW_ANIMATION_MS {
            return None;
        }
        Some(Self { start, target, elapsed: Duration::ZERO, duration: Duration::from_millis(u64::from(duration_ms)) })
    }

    pub fn alpha(&self) -> f32 {
        let t = (self.elapsed.as_secs_f64() / self.duration.as_secs_f64()).min(1.0);
        let eased = (t * t * (3.0 - 2.0 * t)) as f32;
        (self.start + (self.target - self.start) * eased).clamp(0.0, 1.0)
    }

    pub fn advance(&mut self, delta: Duration) {
        self.elapsed = self.elapsed.saturating_add(delta).min(self.duration);
    }

    pub fn finished(&self) -> bool { self.elapsed >= self.duration }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn lifecycle_fades_are_monotonic_bounded_and_reversible() {
        for (start, end) in [(0.15, 1.0), (1.0, 0.0), (0.2, 0.8)] {
            let mut fade = OpacityTransition::new(start, end, 160).unwrap();
            assert_eq!(fade.alpha(), start);
            let mut previous = start;
            for _ in 0..10 {
                fade.advance(Duration::from_millis(16));
                let alpha = fade.alpha();
                assert!((0.0..=1.0).contains(&alpha));
                if start < end { assert!(alpha >= previous); }
                else { assert!(alpha <= previous); }
                previous = alpha;
            }
            assert!(fade.finished());
            assert!((fade.alpha() - end).abs() < 1e-6);
        }
        let mut fade = OpacityTransition::new(1.0, 0.0, 160).unwrap();
        fade.advance(Duration::from_millis(80));
        assert_eq!(fade.alpha(), 0.5);
        let mut reverse = OpacityTransition::new(fade.alpha(), 1.0, 160).unwrap();
        assert_eq!(reverse.alpha(), fade.alpha());
        reverse.advance(Duration::MAX);
        assert!(reverse.finished());
        assert_eq!(reverse.alpha(), 1.0);
    }

    #[test]
    fn lifecycle_fades_reject_invalid_duration_and_opacity() {
        for (start, end, duration) in [(0.0, 1.0, 0), (0.0, 1.0, 501),
            (f32::NAN, 1.0, 160), (0.0, f32::INFINITY, 160),
            (-0.1, 1.0, 160), (0.0, 1.1, 160), (0.5, 0.5, 160)] {
            assert!(OpacityTransition::new(start, end, duration).is_none());
        }
    }

    #[test]
    fn independent_settle_slides_share_wall_clock_and_finish_together() {
        let starts = [-1100, -3, 0, 17, 540];
        let mut slides = starts.map(|start| ViewportSlide::new(start, 180));
        for (start, slide) in starts.into_iter().zip(&slides) {
            assert_eq!(slide.as_ref().map_or(0, ViewportSlide::offset), start);
        }
        for slide in slides.iter_mut().flatten() {
            slide.advance(Duration::from_millis(90));
        }
        let middle = slides.map(|slide| slide.map_or(0, |slide| slide.offset()));
        assert_eq!(middle, [-138, 0, 0, 2, 68]);
        // No advancement during a grab; wall-clock time during the pause
        // is not accumulated into the next advancement.
        let frozen = slides;
        assert_eq!(frozen.map(|slide| slide.map_or(0, |slide| slide.offset())), middle);
        for slide in slides.iter_mut().flatten() {
            slide.advance(Duration::from_millis(90));
            assert!(slide.finished());
            assert_eq!(slide.offset(), 0);
        }
        assert!(starts.into_iter().all(|start| ViewportSlide::new(start, 0).is_none()));
    }

    #[test]
    fn reorder_motion_retargets_continuously_and_respects_reduced_motion() {
        let mut motion = ReorderMotion::default();
        motion.retarget(-500, 180);
        assert_eq!(motion.offset(), 0);
        assert!(motion.advance(Duration::from_millis(90)));
        let before = motion.offset();
        assert!((-500..0).contains(&before));
        motion.retarget(500, 180);
        assert_eq!(motion.offset(), before);
        assert!(motion.advance(Duration::from_millis(180)));
        assert_eq!(motion.offset(), 500);
        assert!(!motion.advance(Duration::from_millis(10)));
        motion.retarget(0, 0);
        assert_eq!(motion.offset(), 0);
    }

    #[test]
    fn slide_is_monotonic_bidirectional_and_ends_exactly_at_zero() {
        for start in [-1280, 1280] {
            let mut slide = ViewportSlide::new(start, 180).unwrap();
            assert_eq!(slide.offset(), start);
            let mut previous = start.abs();
            for _ in 0..180 {
                slide.advance(Duration::from_millis(1));
                assert!(slide.offset().abs() <= previous);
                previous = slide.offset().abs();
            }
            assert!(slide.finished());
            assert_eq!(slide.offset(), 0);
        }
    }

    #[test]
    fn time_not_frame_count_controls_progress_and_bounds() {
        let mut a = ViewportSlide::new(1000, 200).unwrap();
        let mut b = a;
        a.advance(Duration::from_millis(100));
        for _ in 0..4 { b.advance(Duration::from_millis(25)); }
        assert_eq!(a.offset(), 125);
        assert_eq!(a.offset(), b.offset());
        a.advance(Duration::MAX);
        assert!(a.finished());
        assert_eq!(a.offset(), 0);
        assert!(ViewportSlide::new(100, 0).is_none());
        assert!(ViewportSlide::new(0, 180).is_none());
        assert!(ViewportSlide::new(100, 501).is_none());
    }
}
