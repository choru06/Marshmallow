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

use crate::drm_probe::plan::ConnectorStatus;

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
    /// The display went away: turn the CRTC off and stop drawing, but keep
    /// the session, its clients and the scanout buffers.
    Park,
    /// The display came back with the same mode: re-commit it and redraw.
    Unpark,
    /// The display is connected but no longer offers the mode the output
    /// was lit with: light it with the closest mode it offers now.
    Refit,
}

#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) fn connector_action(parked: bool, status: ConnectorStatus) -> ConnectorAction {
    match (parked, status) {
        (_, ConnectorStatus::ModeMissing) => ConnectorAction::Refit,
        (false, ConnectorStatus::Disconnected) => ConnectorAction::Park,
        (true, ConnectorStatus::Ready) => ConnectorAction::Unpark,
        _ => ConnectorAction::Keep,
    }
}

/// Whether an output gets a fresh modeset when the system wakes from
/// sleep. A parked output stays dark until its display returns, and an
/// output that already waits for a fault retry gets its modeset from that
/// retry; a second commit in between would only race it.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) fn refresh_after_sleep(parked: bool, recovery_pending: bool) -> bool {
    !parked && !recovery_pending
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
        use ConnectorStatus::{Disconnected, Ready};
        assert_eq!(connector_action(false, Ready), ConnectorAction::Keep);
        assert_eq!(connector_action(false, Disconnected), ConnectorAction::Park);
        assert_eq!(connector_action(true, Disconnected), ConnectorAction::Keep);
        assert_eq!(connector_action(true, Ready), ConnectorAction::Unpark);
    }

    #[test]
    fn a_display_that_lost_its_mode_is_refitted_whether_lit_or_parked() {
        // Replugged with other timings, or the mode list changed while it
        // stayed connected: either way the output must not stay dark.
        assert_eq!(connector_action(true, ConnectorStatus::ModeMissing), ConnectorAction::Refit);
        assert_eq!(connector_action(false, ConnectorStatus::ModeMissing), ConnectorAction::Refit);
    }

    #[cfg(feature = "native-session")]
    #[test]
    fn disabled_primary_defers_a_hotplug_refit_until_enabled() {
        use crate::{backend::KmsTarget, test_support::TestServer};
        let mut server = TestServer::new();
        let state = &mut server.state;
        let extra = crate::backend::headless::virtual_outputs(&state.output, &[((640, 480), 60_000)]).unwrap();
        state.add_extra_outputs(extra);
        let primary = state.output.clone();
        state.take_output_out_of_layout(&primary);
        state.primary_off.requested = true;
        state.primary_dirty = false;

        state.refit_output_mode(&KmsTarget::Primary);
        assert!(!state.primary_dirty, "mode loss must not start a refit on a disabled primary");
        assert!(state.space.output_geometry(&primary).is_none());
    }

    #[cfg(feature = "native-session")]
    #[test]
    fn disabled_extra_keeps_its_connector_after_hotplug_mode_loss() {
        use crate::{
            backend::{headless, KmsTarget}, drm_probe::plan::{plan_hotplug, OwnedConnector},
            test_support::TestServer,
        };
        let mut server = TestServer::new();
        let state = &mut server.state;
        let extra = headless::virtual_outputs(&state.output, &[((640, 480), 60_000)]).unwrap();
        state.add_extra_outputs(extra);
        let output = state.extra_outputs[0].output.clone();
        state.take_output_out_of_layout(&output);
        state.extra_outputs[0].dirty = false;

        let name = output.name();
        let ready = state.refit_output_mode(&KmsTarget::Extra(name.clone()));
        let owned = [OwnedConnector { name: name.clone(), primary: false, ready, crtc: Some(2) }];
        let plan = plan_hotplug(&owned, Some(&[name]), true, &Default::default());
        assert!(!state.extra_outputs[0].dirty, "mode loss must not start a refit on a disabled extra");
        assert!(plan.retire.is_empty() && plan.adopt.is_empty(), "{plan:?}");
        assert!(state.space.output_geometry(&output).is_none());
    }

    #[test]
    fn wake_refreshes_only_lit_outputs_without_a_pending_retry() {
        assert!(refresh_after_sleep(false, false));
        assert!(!refresh_after_sleep(true, false), "a parked output stays dark");
        assert!(!refresh_after_sleep(false, true), "the pending retry does the modeset");
        assert!(!refresh_after_sleep(true, true));
    }
}
