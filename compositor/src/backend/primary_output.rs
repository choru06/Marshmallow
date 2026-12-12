// SPDX-License-Identifier: GPL-3.0-or-later
//! Turning the primary output off and on, and the laptop lid.
//!
//! The primary output keeps its backend (the DRM device, the seat's event
//! queue) while it is dark: only its display goes off and it leaves the
//! layout, and another output takes the primary role
//! ([`State::layout_primary`]). It can leave the layout only while another
//! output stays in it.
use smithay::output::Output;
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
                if backend.parked() {
                    backend.unpark_kms(&output)?;
                }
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
        if self.space.output_geometry(&output).is_none() || !self.other_output_in_layout(&output) {
            return;
        }
        self.take_output_out_of_layout(&output);
        info!(output = %output.name(), to = %self.layout_primary().name(), "primary display is gone; another output is primary now");
        self.output_layout_changed();
        crate::handlers::output_management::sync_outputs(self);
    }

    /// The primary display is lit again: come back into the layout.
    #[cfg_attr(not(feature = "native-session"), allow(dead_code))]
    pub(crate) fn primary_display_returned(&mut self) {
        let output = self.output.clone();
        if self.space.output_geometry(&output).is_some() { return; }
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
        let lit_by_lid = |state: &mut State, name: &str| {
            let Some(output) = state.outputs().find(|output| output.name() == name).cloned() else { return };
            if let Err(err) = state.set_output_enabled(&output, true) {
                warn!(output = %name, %err, "cannot turn the built-in panel back on");
            }
        };
        if !self.primary_off.lid_closed {
            if let Some(name) = self.primary_off.lid_output.take() {
                lit_by_lid(self, &name);
                crate::handlers::output_management::sync_outputs(self);
            }
            return;
        }
        if let Some(name) = self.primary_off.lid_output.clone() {
            // Nothing else is left to show the desktop: light the panel.
            if !self.outputs().any(|output| self.space.output_geometry(output).is_some()) {
                self.primary_off.lid_output = None;
                lit_by_lid(self, &name);
                crate::handlers::output_management::sync_outputs(self);
            }
            return;
        }
        let Some(panel) = self.built_in_panel() else { return };
        if self.space.output_geometry(&panel).is_none() || !self.other_output_in_layout(&panel) {
            return;
        }
        match self.set_output_enabled(&panel, false) {
            Ok(()) => {
                info!(output = %panel.name(), "lid closed; built-in panel turned off");
                self.primary_off.lid_output = Some(panel.name());
                crate::handlers::output_management::sync_outputs(self);
            }
            Err(err) => warn!(output = %panel.name(), %err, "cannot turn the built-in panel off"),
        }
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
