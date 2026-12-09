// SPDX-License-Identifier: GPL-3.0-or-later
//! A monotonic, output-rate-aware demand frame clock shared by headless and
//! nested output. A future native backend can reuse its interval calculation
//! for the no-damage timer fallback.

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

/// One requested frame, from timer arming until the host delivers its redraw.
/// The pending bit covers both stages so event-loop maintenance cannot queue
/// another timer while waiting for the host to become drawable.
pub(super) struct FrameScheduler {
    clock: FrameClock,
    pending: bool,
}

impl FrameScheduler {
    pub(super) fn new(refresh_millihertz: i32) -> Option<Self> {
        Some(Self { clock: FrameClock::new(refresh_millihertz)?, pending: false })
    }

    pub(super) fn request_at(&mut self, now: Instant) -> Option<Duration> {
        if self.pending {
            return None;
        }
        self.pending = true;
        Some(self.clock.delay_at(now))
    }

    pub(super) fn started_at(&mut self, now: Instant) {
        self.pending = false;
        self.clock.started_at(now);
    }

    pub(super) fn cancel(&mut self) {
        self.pending = false;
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

    #[test]
    fn nested_requests_coalesce_until_the_host_actually_starts_a_frame() {
        let mut scheduler = FrameScheduler::new(100_000).unwrap();
        let t = Instant::now();
        assert_eq!(scheduler.request_at(t), Some(Duration::ZERO));
        for millis in [0, 3, 10, 500] {
            assert_eq!(scheduler.request_at(t + Duration::from_millis(millis)), None);
        }
        // A delayed host starts the next interval at actual presentation work,
        // not at the stale timer deadline. No catch-up burst follows it.
        scheduler.started_at(t + Duration::from_millis(500));
        assert_eq!(scheduler.request_at(t + Duration::from_millis(503)), Some(Duration::from_millis(7)));
        assert_eq!(scheduler.request_at(t + Duration::from_millis(510)), None);
    }

    #[test]
    fn suspended_or_failed_requests_can_retry_without_bypassing_pacing() {
        let mut scheduler = FrameScheduler::new(100_000).unwrap();
        let t = Instant::now();
        scheduler.started_at(t);
        assert_eq!(scheduler.request_at(t + Duration::from_millis(3)), Some(Duration::from_millis(7)));
        scheduler.cancel();
        assert_eq!(scheduler.request_at(t + Duration::from_millis(4)), Some(Duration::from_millis(6)));
        scheduler.cancel();
        assert_eq!(scheduler.request_at(t + Duration::from_secs(1)), Some(Duration::ZERO));
        // Even a render that failed consumed its scheduled attempt.
        scheduler.started_at(t + Duration::from_secs(1));
        assert_eq!(scheduler.request_at(t + Duration::from_secs(1)), Some(Duration::from_millis(10)));
    }
}
