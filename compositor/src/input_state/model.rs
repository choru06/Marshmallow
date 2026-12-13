// SPDX-License-Identifier: GPL-3.0-or-later
//! The input facts and the device bookkeeping behind them. Std-only: no
//! compositor or Smithay types, so the rules can be tested on their own.
//!
//! Only booleans and one enum leave this module. It never sees text, cursor
//! rectangles or key codes.

use std::collections::BTreeSet;

/// The kind of device the user last pointed with.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum PointingKind {
    /// Mouse, touchpad or another pointer device. Also the value before any
    /// pointing input has been seen.
    #[default]
    Pointer,
    Touch,
    /// A tablet tool.
    Pen,
}

impl PointingKind {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Pointer => "pointer",
            Self::Touch => "touch",
            Self::Pen => "pen",
        }
    }
}

/// What IPC clients may learn about input.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub struct InputFacts {
    pub tablet_mode: bool,
    pub touch_present: bool,
    pub pointing: PointingKind,
    pub text_input_active: bool,
}

impl InputFacts {
    /// The four members without surrounding braces, shared by the `status`
    /// reply and the `input` event. Every value is a JSON literal or a fixed
    /// word, so nothing needs escaping.
    pub fn json_fields(&self) -> String {
        format!(
            "\"tablet_mode\":{},\"touch_present\":{},\"pointing\":\"{}\",\"text_input_active\":{}",
            self.tablet_mode,
            self.touch_present,
            self.pointing.as_str(),
            self.text_input_active,
        )
    }
}

/// Device-side state. Devices are tracked by id, so a repeated add, toggle or
/// removal cannot leave a count out of step.
#[derive(Debug, Default)]
pub struct InputState {
    /// Devices whose tablet-mode switch is on.
    tablet_mode_devices: BTreeSet<String>,
    /// Connected touch screens.
    touch_devices: BTreeSet<String>,
    pointing: PointingKind,
}

impl InputState {
    pub fn device_added(&mut self, device: &str, touch: bool) {
        if touch {
            self.remember_touch_device(device);
        }
    }

    /// A removed device can no longer report its switch turning off.
    pub fn device_removed(&mut self, device: &str) {
        self.touch_devices.remove(device);
        self.tablet_mode_devices.remove(device);
    }

    pub fn set_tablet_mode(&mut self, device: &str, on: bool) {
        if !on {
            self.tablet_mode_devices.remove(device);
        } else if !self.tablet_mode_devices.contains(device) {
            self.tablet_mode_devices.insert(device.to_owned());
        }
    }

    /// Keyboard input is never passed here, so typing keeps the last kind.
    pub fn pointed_with(&mut self, kind: PointingKind) {
        self.pointing = kind;
    }

    /// A finger went down. A nested backend delivers touches without ever
    /// announcing a device, so the touch itself also proves a touch screen.
    pub fn touched(&mut self, device: &str) {
        self.remember_touch_device(device);
        self.pointing = PointingKind::Touch;
    }

    /// `text_input_active` is the focused client's state; it is withheld
    /// while the session is locked.
    pub fn facts(&self, text_input_active: bool, locked: bool) -> InputFacts {
        InputFacts {
            tablet_mode: !self.tablet_mode_devices.is_empty(),
            touch_present: !self.touch_devices.is_empty(),
            pointing: self.pointing,
            text_input_active: text_input_active && !locked,
        }
    }

    fn remember_touch_device(&mut self, device: &str) {
        // Every touch-down passes through here; only a new device allocates.
        if !self.touch_devices.contains(device) {
            self.touch_devices.insert(device.to_owned());
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn facts(state: &InputState) -> InputFacts {
        state.facts(false, false)
    }

    #[test]
    fn nothing_is_reported_before_any_input() {
        assert_eq!(facts(&InputState::default()), InputFacts {
            tablet_mode: false,
            touch_present: false,
            pointing: PointingKind::Pointer,
            text_input_active: false,
        });
    }

    #[test]
    fn touch_is_present_while_any_touch_device_is_connected() {
        let mut state = InputState::default();
        state.device_added("mouse", false);
        assert!(!facts(&state).touch_present, "a mouse is not a touch screen");
        state.device_added("panel", true);
        state.device_added("panel", true);
        state.device_added("external", true);
        assert!(facts(&state).touch_present);
        state.device_removed("panel");
        assert!(facts(&state).touch_present, "the external touch screen is still connected");
        state.device_removed("external");
        state.device_removed("external");
        state.device_removed("mouse");
        assert!(!facts(&state).touch_present);
    }

    #[test]
    fn a_touch_from_an_unannounced_device_proves_a_touch_screen() {
        let mut state = InputState::default();
        state.touched("nested");
        assert!(facts(&state).touch_present);
        assert_eq!(facts(&state).pointing, PointingKind::Touch);
        state.device_removed("nested");
        assert!(!facts(&state).touch_present);
        assert_eq!(facts(&state).pointing, PointingKind::Touch, "unplugging is not pointing");
    }

    #[test]
    fn tablet_mode_follows_the_switch_of_each_device() {
        let mut state = InputState::default();
        state.set_tablet_mode("hinge", false);
        assert!(!facts(&state).tablet_mode);
        state.set_tablet_mode("hinge", true);
        state.set_tablet_mode("hinge", true);
        assert!(facts(&state).tablet_mode);
        state.set_tablet_mode("dock", true);
        state.set_tablet_mode("hinge", false);
        assert!(facts(&state).tablet_mode, "another switch is still on");
        state.set_tablet_mode("dock", false);
        assert!(!facts(&state).tablet_mode);
    }

    #[test]
    fn removing_the_switch_device_leaves_tablet_mode() {
        let mut state = InputState::default();
        state.set_tablet_mode("hinge", true);
        state.device_removed("lid");
        assert!(facts(&state).tablet_mode, "an unrelated device does not matter");
        state.device_removed("hinge");
        assert!(!facts(&state).tablet_mode);
    }

    #[test]
    fn pointing_is_the_last_kind_used() {
        let mut state = InputState::default();
        state.touched("panel");
        assert_eq!(facts(&state).pointing, PointingKind::Touch);
        state.pointed_with(PointingKind::Pen);
        assert_eq!(facts(&state).pointing, PointingKind::Pen);
        state.pointed_with(PointingKind::Pointer);
        assert_eq!(facts(&state).pointing, PointingKind::Pointer);
        // Topology and switches are not pointing.
        state.touched("panel");
        state.device_added("mouse", false);
        state.set_tablet_mode("hinge", true);
        assert_eq!(facts(&state).pointing, PointingKind::Touch);
    }

    #[test]
    fn text_input_is_withheld_while_locked() {
        let state = InputState::default();
        assert!(state.facts(true, false).text_input_active);
        assert!(!state.facts(true, true).text_input_active);
        assert!(!state.facts(false, false).text_input_active);
        assert!(!state.facts(false, true).text_input_active);
    }

    #[test]
    fn locking_hides_nothing_else() {
        let mut state = InputState::default();
        state.touched("panel");
        state.set_tablet_mode("hinge", true);
        assert_eq!(state.facts(true, true), InputFacts {
            tablet_mode: true,
            touch_present: true,
            pointing: PointingKind::Touch,
            text_input_active: false,
        });
    }

    #[test]
    fn json_fields_use_the_ipc_names_and_words() {
        assert_eq!(
            InputFacts::default().json_fields(),
            r#""tablet_mode":false,"touch_present":false,"pointing":"pointer","text_input_active":false"#
        );
        let facts = InputFacts {
            tablet_mode: true,
            touch_present: true,
            pointing: PointingKind::Touch,
            text_input_active: true,
        };
        assert_eq!(
            facts.json_fields(),
            r#""tablet_mode":true,"touch_present":true,"pointing":"touch","text_input_active":true"#
        );
        assert_eq!(PointingKind::Pen.as_str(), "pen");
    }

    #[test]
    fn json_fields_form_an_object_with_exactly_four_members() {
        let json = format!("{{{}}}", InputFacts { pointing: PointingKind::Pen, ..InputFacts::default() }.json_fields());
        let members: Vec<&str> = json.trim_matches(|c| c == '{' || c == '}').split(',').collect();
        let keys: Vec<&str> = members.iter().map(|member| member.split(':').next().unwrap_or("")).collect();
        assert_eq!(keys, ["\"tablet_mode\"", "\"touch_present\"", "\"pointing\"", "\"text_input_active\""]);
        assert!(json.contains("\"pointing\":\"pen\""));
    }
}
