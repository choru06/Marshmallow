// SPDX-License-Identifier: GPL-3.0-or-later
//! Bounded, time-based horizontal page transitions. No renderer or client state.
use std::time::Duration;

pub const DEFAULT_VIEWPORT_ANIMATION_MS: u16 = 180;
pub const MAX_VIEWPORT_ANIMATION_MS: u16 = 500;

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

#[cfg(test)]
mod tests {
    use super::*;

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
