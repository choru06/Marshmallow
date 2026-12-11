// SPDX-License-Identifier: GPL-3.0-or-later
//! Recovery policy for KMS scanout faults.
//!
//! A single failed render, a rejected flip, a lost page-flip completion or a
//! flip that never completed used to stop the event loop, and every client
//! with it. A fault now only pauses the affected output: it waits a short,
//! growing delay, re-commits its mode with the last presented buffer and
//! draws again. A display that is unplugged is parked instead of failed,
//! because unplugging a monitor is a user action, not an error.
//!
//! The session still ends when the same output keeps failing without
//! presenting a single frame in between, because a GPU that can no longer
//! scan out leaves the user in front of a black screen with no way back to
//! the login manager. A secondary output that keeps failing is removed and
//! its windows move to the remaining outputs instead.

use std::{io, time::Duration};

/// Faults tolerated in a row before giving up. With the delays below the
/// last retry happens about seven seconds after the first fault.
pub const MAX_ATTEMPTS: u32 = 8;
const FIRST_DELAY: Duration = Duration::from_millis(50);
const MAX_DELAY: Duration = Duration::from_secs(2);

/// What to do with an output after one more fault.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Recovery {
    /// Stop drawing to the output and try again after this delay.
    RetryAfter(Duration),
    /// The output failed `MAX_ATTEMPTS + 1` times without presenting a frame.
    GiveUp,
}

/// Consecutive faults of one output. Any presented frame resets it.
#[derive(Debug, Default, Clone)]
pub struct RecoveryBudget {
    failures: u32,
}

impl RecoveryBudget {
    pub fn record_failure(&mut self) -> Recovery {
        self.failures = self.failures.saturating_add(1);
        if self.failures > MAX_ATTEMPTS {
            Recovery::GiveUp
        } else {
            Recovery::RetryAfter(backoff(self.failures))
        }
    }

    pub fn record_success(&mut self) {
        self.failures = 0;
    }

    pub fn failures(&self) -> u32 {
        self.failures
    }
}

/// 50 ms, 100 ms, 200 ms ... capped at two seconds.
pub fn backoff(failures: u32) -> Duration {
    let shift = failures.saturating_sub(1).min(16);
    FIRST_DELAY.saturating_mul(1u32 << shift).min(MAX_DELAY)
}

/// The kernel rejected an atomic commit without queueing anything: another
/// commit on the same CRTC is still in flight (EBUSY), or the call was
/// interrupted. The same framebuffer can be submitted again on a later frame,
/// so the output must not be treated as broken.
pub fn is_transient_commit_error(err: &io::Error) -> bool {
    use smithay::reexports::rustix::io::Errno;
    err.raw_os_error().map(Errno::from_raw_os_error)
        .is_some_and(|errno| errno == Errno::BUSY || errno == Errno::AGAIN || errno == Errno::INTR)
}

/// The primary output's reaction to a connector change.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub enum ConnectorAction {
    /// Nothing changed for this output.
    Keep,
    /// The display went away or lost its mode: turn the CRTC off and stop
    /// drawing, but keep the session, its clients and the scanout buffers.
    Park,
    /// The display came back with the same mode: re-commit it and redraw.
    Unpark,
}

#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub fn connector_action(parked: bool, ready: bool) -> ConnectorAction {
    match (parked, ready) {
        (false, false) => ConnectorAction::Park,
        (true, true) => ConnectorAction::Unpark,
        _ => ConnectorAction::Keep,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn backoff_grows_and_is_capped() {
        let delays: Vec<u128> = (1..=MAX_ATTEMPTS).map(|n| backoff(n).as_millis()).collect();
        assert_eq!(delays, [50, 100, 200, 400, 800, 1600, 2000, 2000]);
        assert_eq!(backoff(u32::MAX), MAX_DELAY);
        // Even a run of faults that never presents gives up within ten seconds.
        let total: Duration = (1..=MAX_ATTEMPTS).map(backoff).sum();
        assert!(total < Duration::from_secs(10), "{total:?}");
    }

    #[test]
    fn budget_gives_up_only_after_consecutive_failures() {
        let mut budget = RecoveryBudget::default();
        for attempt in 1..=MAX_ATTEMPTS {
            assert_eq!(budget.record_failure(), Recovery::RetryAfter(backoff(attempt)));
        }
        assert_eq!(budget.record_failure(), Recovery::GiveUp);
        assert_eq!(budget.record_failure(), Recovery::GiveUp);
    }

    #[test]
    fn one_presented_frame_restores_the_full_budget() {
        let mut budget = RecoveryBudget::default();
        for _ in 0..MAX_ATTEMPTS {
            budget.record_failure();
        }
        budget.record_success();
        assert_eq!(budget.failures(), 0);
        assert_eq!(budget.record_failure(), Recovery::RetryAfter(backoff(1)));
    }

    #[test]
    fn busy_and_interrupted_commits_are_transient() {
        for errno in [16, 11, 4] {
            // EBUSY, EAGAIN, EINTR on every Linux architecture we build for.
            assert!(is_transient_commit_error(&io::Error::from_raw_os_error(errno)), "{errno}");
        }
        for errno in [22, 13, 19, 5] {
            // EINVAL, EACCES, ENODEV, EIO mean the request itself is wrong
            // or the device is gone; those need a fresh modeset.
            assert!(!is_transient_commit_error(&io::Error::from_raw_os_error(errno)), "{errno}");
        }
        assert!(!is_transient_commit_error(&io::Error::other("no errno")));
    }

    #[test]
    fn unplugging_parks_and_replugging_unparks() {
        assert_eq!(connector_action(false, true), ConnectorAction::Keep);
        assert_eq!(connector_action(false, false), ConnectorAction::Park);
        assert_eq!(connector_action(true, false), ConnectorAction::Keep);
        assert_eq!(connector_action(true, true), ConnectorAction::Unpark);
    }
}
