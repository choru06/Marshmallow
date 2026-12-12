// SPDX-License-Identifier: GPL-3.0-or-later
//! Turning the primary output off and on, and the laptop lid.
//!
//! The primary output keeps its backend (the DRM device, the seat's event
//! queue) while it is dark: only its display goes off and it leaves the
//! layout, and another output takes the primary role
//! ([`State::layout_primary`]). It can leave the layout only while another
//! output stays in it.
use smithay::{
    output::Output,
    reexports::calloop::{timer::{TimeoutAction, Timer}, RegistrationToken},
};
use tracing::{info, warn};

use crate::state::State;

/// Why the primary output is off, besides its display being unplugged.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
#[derive(Debug, Default)]
pub(crate) struct PrimaryOff {
    /// Turned off through output management or by the lid. A hotplug event
    /// must not turn it back on behind the user's back.
    pub(crate) requested: bool,
    /// The laptop lid is closed.
    pub(crate) lid_closed: bool,
    /// The output the closed lid turned off, to turn on when it opens.
    pub(crate) lid_output: Option<String>,
    restore_timer: Option<RegistrationToken>,
    /// During an output configuration, records whether a head change asked
    /// for a policy pass. None outside the hardware transaction.
    deferred_check: Option<bool>,
}

/// Connector names of built-in panels, which a closed lid covers.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) fn is_built_in_panel(connector: &str) -> bool {
    ["eDP", "LVDS", "DSI"].iter().any(|prefix| connector.starts_with(prefix))
}

impl State {
    /// Turn the primary display off (leaving the layout, when another output
    /// is in it) or on again (coming back into the layout).
    pub(crate) fn set_primary_enabled(&mut self, enabled: bool) -> Result<(), String> {
        let in_layout = self.space.output_geometry(&self.output).is_some();
        #[cfg(not(feature = "native-session"))]
        {
            let _ = in_layout;
            if enabled { return Ok(()); }
            Err("displays can only be turned on or off in a native session".into())
        }
        #[cfg(feature = "native-session")]
        {
            use super::Backend;
            if in_layout == enabled {
                self.primary_off.requested = !enabled;
                return Ok(());
            }
            if !enabled && !self.other_output_in_layout(&self.output.clone()) {
                return Err("the last output in the layout cannot be turned off".into());
            }
            let Backend::Headless(backend) = &mut self.backend else { return Err("missing native backend".into()) };
            if !backend.is_native() { return Err("displays can only be turned on or off in a native session".into()); }
            if backend.is_suspended() { return Err("the session is paused".into()); }
            let output = self.output.clone();
            if enabled {
                self.enable_parked_output(&output)?;
                self.primary_off.requested = false;
                self.primary_dirty = true;
                self.return_output_to_layout(&output);
                self.reapply_gamma_after_resume();
                info!(output = %output.name(), "primary display turned on");
            } else {
                backend.park_kms();
                self.primary_off.requested = true;
                self.take_output_out_of_layout(&output);
                info!(output = %output.name(), to = %self.layout_primary().name(), "primary display turned off; another output is primary now");
                self.finish_multi_lock();
            }
            self.output_layout_changed();
            self.needs_redraw = true;
            Ok(())
        }
    }

    /// The primary display went dark on its own (unplugged): leave the
    /// layout when another output can take over.
    #[cfg_attr(not(feature = "native-session"), allow(dead_code))]
    pub(crate) fn primary_display_lost(&mut self) {
        let output = self.output.clone();
        if self.space.output_geometry(&output).is_none() { return; }
        if self.other_output_in_layout(&output) {
            self.take_output_out_of_layout(&output);
            info!(output = %output.name(), to = %self.layout_primary().name(), "primary display is gone; another output is primary now");
            self.output_layout_changed();
        } else if self.primary_off.lid_output.as_ref().is_some_and(|name| {
            self.extra_outputs.iter().any(|extra| extra.output.name() == *name)
        }) {
            // A parked external primary must not count as a monitor during
            // panel recovery, including retries after a failed modeset.
            self.take_output_out_of_layout(&output);
            self.apply_lid_policy();
        } else {
            // Keep the desktop's coordinates while the only connector is
            // parked, but don't let a held drag survive the blackout.
            self.cancel_window_grabs_for_output(&output);
            return;
        }
        crate::handlers::output_management::sync_outputs(self);
    }

    /// The primary display is lit again: come back into the layout.
    #[cfg_attr(not(feature = "native-session"), allow(dead_code))]
    pub(crate) fn primary_display_returned(&mut self) {
        let output = self.output.clone();
        if self.space.output_geometry(&output).is_some() {
            if self.lock.is_locked() {
                self.update_focus();
                self.refresh_workspace_pointer();
            }
            return;
        }
        self.return_output_to_layout(&output);
        self.output_layout_changed();
        crate::handlers::output_management::sync_outputs(self);
    }

    /// The laptop lid opened or closed.
    pub(crate) fn set_lid_closed(&mut self, closed: bool) {
        if self.primary_off.lid_closed == closed { return; }
        self.primary_off.lid_closed = closed;
        info!(closed, "laptop lid switch");
        self.apply_lid_policy();
    }

    /// A closed lid turns the built-in panel off while another output can
    /// show the desktop; an open lid turns back on the panel the lid turned
    /// off. Also runs after displays come and go, so plugging a monitor into
    /// a closed laptop moves the desktop there, and unplugging the last one
    /// lights the panel again.
    pub(crate) fn apply_lid_policy(&mut self) {
        if let Some(needed) = &mut self.primary_off.deferred_check {
            *needed = true;
            return;
        }
        self.cancel_lid_restore_timer();
        if let Some(name) = self.primary_off.lid_output.clone() {
            self.restore_lid_output(name, 0);
            return;
        }
        if !self.primary_off.lid_closed { return; }
        let Some(panel) = self.built_in_panel() else { return };
        if self.other_output_in_layout(&panel) {
            self.disable_lid_panel(&panel);
        }
    }

    fn disable_lid_panel(&mut self, panel: &Output) {
        if self.space.output_geometry(panel).is_none() { return; }
        match self.set_output_enabled(panel, false) {
            Ok(()) => {
                info!(output = %panel.name(), "lid closed; built-in panel turned off");
                self.primary_off.lid_output = Some(panel.name());
                crate::handlers::output_management::sync_outputs(self);
            }
            Err(err) => warn!(output = %panel.name(), %err, "cannot turn the built-in panel off"),
        }
    }

    fn restore_lid_output(&mut self, name: String, attempt: u32) {
        let Some(panel) = self.outputs().find(|output| output.name() == name).cloned() else { return };
        if self.primary_off.lid_closed && self.other_output_in_layout(&panel) {
            // Hotplug can recreate a lid-owned panel already mapped.
            self.disable_lid_panel(&panel);
            return;
        }
        match self.set_output_enabled(&panel, true) {
            Ok(()) => {
                self.forget_lid_restore_for(&panel);
                crate::handlers::output_management::sync_outputs(self);
            }
            Err(err) => {
                warn!(output = %name, %err, "cannot turn the built-in panel back on");
                // A busy CRTC need not generate another connector or lid event.
                // After the short KMS retry budget, a fresh probe can try again.
                if attempt >= super::kms_recovery::MAX_ATTEMPTS { return; }
                let next = attempt + 1;
                let timer = Timer::from_duration(super::kms_recovery::backoff(next));
                match self.loop_handle.insert_source(timer, move |_, _, state| {
                    state.primary_off.restore_timer = None;
                    if state.primary_off.lid_output.as_deref() == Some(&name) {
                        state.restore_lid_output(name.clone(), next);
                    }
                    TimeoutAction::Drop
                }) {
                    Ok(token) => self.primary_off.restore_timer = Some(token),
                    Err(err) => warn!(%err, "cannot schedule a lid panel restore retry"),
                }
            }
        }
    }

    pub(crate) fn forget_lid_restore_for(&mut self, output: &Output) {
        if self.primary_off.lid_output.as_ref().is_some_and(|name| *name == output.name()) {
            self.primary_off.lid_output = None;
            self.cancel_lid_restore_timer();
        }
    }

    fn cancel_lid_restore_timer(&mut self) {
        if let Some(timer) = self.primary_off.restore_timer.take() {
            self.loop_handle.remove(timer);
        }
    }

    pub(crate) fn with_deferred_lid_policy<T>(&mut self, configure: impl FnOnce(&mut Self) -> T) -> T {
        self.primary_off.deferred_check = Some(false);
        let result = configure(self);
        if self.primary_off.deferred_check.take() == Some(true) {
            self.apply_lid_policy();
        }
        result
    }

    /// The output on a built-in panel connector, if there is one.
    fn built_in_panel(&self) -> Option<Output> {
        #[cfg(feature = "native-session")]
        {
            if let super::Backend::Headless(backend) = &self.backend {
                if backend.connector_name().is_some_and(is_built_in_panel) {
                    return Some(self.output.clone());
                }
            }
            self.extra_outputs.iter()
                .find(|extra| extra.backend.connector_name().is_some_and(is_built_in_panel))
                .map(|extra| extra.output.clone())
        }
        #[cfg(not(feature = "native-session"))]
        {
            None
        }
    }
}

#[cfg(test)]
mod tests {
    use super::is_built_in_panel;

    #[cfg(feature = "native-session")]
    fn two_outputs() -> crate::test_support::TestServer {
        let mut server = crate::test_support::TestServer::new();
        let extra = crate::backend::headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)]).unwrap();
        server.state.add_extra_outputs(extra);
        server
    }

    #[cfg(feature = "native-session")]
    fn lid_disabled_primary() -> crate::test_support::TestServer {
        let mut server = two_outputs();
        let state = &mut server.state;
        let panel = state.output.clone();
        state.take_output_out_of_layout(&panel);
        state.primary_off.requested = true;
        state.primary_off.lid_closed = true;
        state.primary_off.lid_output = Some(panel.name());
        server
    }

    #[cfg(feature = "native-session")]
    #[test]
    fn opening_the_lid_retries_a_failed_restore_without_a_second_switch_event() {
        use std::time::{Duration, Instant};
        let mut server = lid_disabled_primary();
        let panel = server.state.output.clone();
        // A headless primary cannot perform the native enable while unmapped.
        server.state.set_lid_closed(false);
        assert!(server.state.space.output_geometry(&panel).is_none());
        assert_eq!(server.state.primary_off.lid_output, Some(panel.name()));

        // Simulate the display recovering before the retry. The real enable
        // now succeeds on the mapped primary and releases the off request.
        server.state.return_output_to_layout(&panel);
        let deadline = Instant::now() + Duration::from_secs(2);
        while server.state.primary_off.lid_output.is_some() && Instant::now() < deadline {
            server.pump();
        }
        assert!(server.state.primary_off.lid_output.is_none());
        assert!(!server.state.primary_off.requested);
    }

    #[cfg(feature = "native-session")]
    #[test]
    fn losing_the_last_monitor_keeps_a_failed_lid_restore_pending() {
        let mut server = lid_disabled_primary();
        let state = &mut server.state;
        let panel = state.output.clone();
        state.retire_extra_output(0);
        assert!(state.space.outputs().next().is_none());
        assert_eq!(state.primary_off.lid_output, Some(panel.name()));
    }

    #[cfg(feature = "native-session")]
    fn lid_disabled_secondary() -> crate::test_support::TestServer {
        let mut server = two_outputs();
        let state = &mut server.state;
        let panel = state.extra_outputs[0].output.clone();
        state.set_output_enabled(&panel, false).unwrap();
        state.primary_off.lid_closed = true;
        state.primary_off.lid_output = Some(panel.name());
        server
    }

    #[cfg(feature = "native-session")]
    #[test]
    fn unplugging_the_external_primary_hands_the_desktop_to_the_lid_disabled_panel() {
        let mut server = lid_disabled_secondary();
        let state = &mut server.state;
        let panel = state.extra_outputs[0].output.clone();
        state.primary_display_lost();
        state.apply_lid_policy();

        assert_eq!(state.layout_primary(), panel);
        assert!(state.space.output_geometry(&panel).is_some());
        assert!(state.primary_off.lid_output.is_none());
    }

    #[cfg(feature = "native-session")]
    #[test]
    fn a_readopted_panel_stays_off_while_the_lid_is_closed_and_the_monitor_is_present() {
        let mut server = lid_disabled_secondary();
        let state = &mut server.state;

        // A failed resume retires the old head. Hotplug maps its replacement.
        state.retire_extra_output(0);
        let extra = crate::backend::headless::virtual_outputs(&state.output, &[((640, 480), 60_000)]).unwrap();
        state.add_extra_outputs(extra);
        state.apply_lid_policy();
        let replacement = &state.extra_outputs[0].output;
        assert!(state.space.output_geometry(replacement).is_none());
        state.set_lid_closed(false);
        assert!(state.space.output_geometry(&state.extra_outputs[0].output).is_some());
    }

    #[cfg(feature = "native-session")]
    #[test]
    fn lid_recovery_only_enables_the_panel_disabled_by_the_lid() {
        let mut server = two_outputs();
        let state = &mut server.state;
        let panel = state.extra_outputs[0].output.clone();
        state.set_output_enabled(&panel, false).unwrap();
        state.primary_off.lid_closed = true;
        state.primary_display_lost();
        state.apply_lid_policy();
        assert!(state.space.output_geometry(&panel).is_none(), "manual off must survive unplug");
        assert!(state.space.output_geometry(&state.output).is_some(), "keep the parked desktop");
        state.set_lid_closed(false);
        state.apply_lid_policy();
        assert!(state.space.output_geometry(&panel).is_none(), "manual off must survive lid open");
        state.primary_display_returned();

        // The lid-owned output may be temporarily absent from a connector
        // probe. When it returns, reconciliation can enable the same output.
        state.primary_off.lid_output = Some(panel.name());
        let absent = state.extra_outputs.pop().unwrap();
        state.apply_lid_policy();
        assert_eq!(state.primary_off.lid_output, Some(panel.name()));
        state.extra_outputs.push(absent);
        let owned: Vec<_> = state.outputs().cloned().collect();
        let hotplug = crate::native_session::Hotplug::shared(false);
        crate::native_session::adopt_connected_displays(state, &hotplug);
        assert_eq!(state.outputs().cloned().collect::<Vec<_>>(), owned);
        assert!(state.space.output_geometry(&panel).is_some());
        assert!(state.primary_off.lid_output.is_none());
    }

    #[test]
    fn built_in_panels_are_recognized_by_connector_name() {
        for name in ["eDP-1", "eDP-2", "LVDS-1", "DSI-1"] {
            assert!(is_built_in_panel(name), "{name}");
        }
        for name in ["HDMI-A-1", "DP-1", "DP-2", "VGA-1", "NATIVE-1", "Virtual-1"] {
            assert!(!is_built_in_panel(name), "{name}");
        }
    }
}
