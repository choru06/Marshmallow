// SPDX-License-Identifier: GPL-3.0-or-later
//! A monotonic, output-rate-aware demand frame clock. Used by headless
//! output now; the native backend can use the same interval calculation
//! for no-damage timer fallback, rather than hard-coding 60 Hz.

use std::time::{Duration, Instant};

pub(super) struct FrameClock {
    interval: Duration,
    last_start: Option<Instant>,
}

impl FrameClock {
    pub(super) fn new(refresh_millihertz: i32) -> Option<Self> {
        Some(Self { interval: Self::interval_for(refresh_millihertz)?, last_start: None })
    }

    /// Use the same conservative period for demand pacing and protocol feedback.
    /// A rounded-up nanosecond avoids advertising a faster rate than the output.
    pub(super) fn interval_for(refresh_millihertz: i32) -> Option<Duration> {
        let rate = u64::try_from(refresh_millihertz).ok().filter(|rate| *rate > 0)?;
        Some(Duration::from_nanos(1_000_000_000_000_u64.div_ceil(rate)))
    }

    pub(super) fn delay_at(&self, now: Instant) -> Duration {
        self.last_start.map_or(Duration::ZERO, |last| {
            self.interval.saturating_sub(now.saturating_duration_since(last))
        })
    }

    pub(super) fn started_at(&mut self, now: Instant) {
        // Pace from actual frame start, never attempt a catch-up burst.
        self.last_start = Some(now);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn supports_fractional_and_high_refresh_rates() {
        for (rate, expected_ns) in [
            (59_940, 16_683_351),
            (60_000, 16_666_667),
            (144_000, 6_944_445),
            (240_000, 4_166_667),
        ] {
            assert_eq!(FrameClock::new(rate).map(|clock| clock.interval.as_nanos()), Some(expected_ns));
        }
        assert!(FrameClock::new(0).is_none());
        assert!(FrameClock::new(-1).is_none());
    }

    #[test]
    fn presentation_interval_matches_pacing_at_fractional_rates() {
        for rate in [1, 59_940, 60_000, 144_000, 240_000, 1_000_000] {
            let clock = FrameClock::new(rate).unwrap();
            assert_eq!(FrameClock::interval_for(rate), Some(clock.interval));
            let nanos = clock.interval.as_nanos();
            assert!(nanos * u128::try_from(rate).unwrap() >= 1_000_000_000_000);
            assert!((nanos - 1) * u128::try_from(rate).unwrap() < 1_000_000_000_000);
        }
        assert_eq!(FrameClock::interval_for(0), None);
        assert_eq!(FrameClock::interval_for(-1), None);
    }

    #[test]
    fn idle_is_immediate_and_active_is_paced_without_catch_up() {
        let mut clock = FrameClock::new(100_000).unwrap();
        let t = Instant::now();
        assert_eq!(clock.delay_at(t), Duration::ZERO);
        clock.started_at(t);
        assert_eq!(clock.delay_at(t + Duration::from_millis(3)), Duration::from_millis(7));
        let after_idle = t + Duration::from_secs(1);
        assert_eq!(clock.delay_at(after_idle), Duration::ZERO);
        clock.started_at(after_idle);
        assert_eq!(clock.delay_at(after_idle), Duration::from_millis(10));
    }
}
