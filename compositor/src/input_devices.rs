// SPDX-License-Identifier: GPL-3.0-or-later
//! The `input-devices` IPC reply: which input devices are connected and which
//! per-device pointer settings each of them can take.
//!
//! The shell's pointer settings read it to offer one set of settings per
//! touchpad or mouse next to the settings for every device:
//!
//! ```json
//! {"ok":true,"devices":[
//!   {"name":"ELAN0001:00 04F3:3140 Touchpad","kind":"touchpad",
//!    "supports":["tap_to_click","natural_scroll","disable_while_typing","left_handed","accel_speed","accel_profile"],
//!    "configured":true},
//!   {"name":"Logitech USB Optical Mouse","kind":"mouse",
//!    "supports":["natural_scroll","left_handed","accel_speed","accel_profile"],"configured":false}]}
//! ```
//!
//! * One row per distinct device name, sorted by name. Devices with the same
//!   name share a row, as they share one `[[input_device]]` entry: the row
//!   lists a setting when any of them can take it.
//! * `kind` is `touchpad`, `mouse`, `touchscreen`, `tablet`, `keyboard` or
//!   `other`.
//! * `supports` uses the `[[input_device]]` key names, in the order above.
//! * `configured` tells whether an exact-name entry sets a pointer setting.
//! * A device whose name an entry cannot spell (empty, padded, too long, with
//!   control characters, or `*`) has no row.
//!
//! Nothing else about a device is reported. Only the native session records
//! devices, so a nested or headless session answers with an empty list.

// Devices are recorded by the native session only.
#![cfg_attr(not(any(feature = "native-session", test)), allow(dead_code))]

use std::collections::BTreeMap;

use crate::input_mapping::{has_input_override, is_exact_rule_name, InputDeviceRule};
use crate::ipc::json_escape;

/// The `[[input_device]]` pointer keys, in the order `supports` lists them.
pub const SETTING_KEYS: [&str; 6] = [
    "tap_to_click",
    "natural_scroll",
    "disable_while_typing",
    "left_handed",
    "accel_speed",
    "accel_profile",
];

/// More rows than `[[input_device]]` entries can exist are of no use.
const MAX_ROWS: usize = crate::input_mapping::MAX_INPUT_DEVICE_RULES;

/// What a device is to its user. Devices sharing a name report the first
/// kind in this order that any of them has.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum DeviceKind {
    Touchpad,
    Mouse,
    Touchscreen,
    Tablet,
    Keyboard,
    Other,
}

/// The libinput capabilities that decide a device's kind.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Capabilities {
    pub pointer: bool,
    pub keyboard: bool,
    pub touch: bool,
    /// A pen (tablet tool) or the buttons of a tablet (tablet pad).
    pub tablet: bool,
    /// The device can tap: its tap finger count is above zero.
    pub tap: bool,
}

impl DeviceKind {
    pub fn of(capabilities: Capabilities) -> Self {
        if capabilities.pointer && capabilities.tap {
            Self::Touchpad
        } else if capabilities.tablet {
            Self::Tablet
        } else if capabilities.touch {
            Self::Touchscreen
        } else if capabilities.pointer {
            // Anything else that moves the pointer: a mouse, a trackball or
            // a pointing stick.
            Self::Mouse
        } else if capabilities.keyboard {
            Self::Keyboard
        } else {
            Self::Other
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Self::Touchpad => "touchpad",
            Self::Mouse => "mouse",
            Self::Touchscreen => "touchscreen",
            Self::Tablet => "tablet",
            Self::Keyboard => "keyboard",
            Self::Other => "other",
        }
    }
}

/// Which pointer settings a device can take, as libinput reports it.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Supports {
    pub tap_to_click: bool,
    pub natural_scroll: bool,
    pub disable_while_typing: bool,
    pub left_handed: bool,
    pub accel_speed: bool,
    pub accel_profile: bool,
}

impl Supports {
    /// In the order of [`SETTING_KEYS`].
    fn flags(self) -> [bool; 6] {
        [
            self.tap_to_click,
            self.natural_scroll,
            self.disable_while_typing,
            self.left_handed,
            self.accel_speed,
            self.accel_profile,
        ]
    }

    fn or(self, other: Self) -> Self {
        Self {
            tap_to_click: self.tap_to_click || other.tap_to_click,
            natural_scroll: self.natural_scroll || other.natural_scroll,
            disable_while_typing: self.disable_while_typing || other.disable_while_typing,
            left_handed: self.left_handed || other.left_handed,
            accel_speed: self.accel_speed || other.accel_speed,
            accel_profile: self.accel_profile || other.accel_profile,
        }
    }
}

/// What is recorded about one connected device.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DeviceFacts {
    /// The libinput device name an `[[input_device]]` entry matches.
    pub name: String,
    pub kind: DeviceKind,
    pub supports: Supports,
}

/// One row of the reply.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DeviceRow {
    pub name: String,
    pub kind: DeviceKind,
    pub supports: Supports,
    pub configured: bool,
}

impl DeviceRow {
    fn to_json(&self) -> String {
        let supports: Vec<String> = SETTING_KEYS
            .iter()
            .zip(self.supports.flags())
            .filter(|(_, supported)| *supported)
            .map(|(key, _)| json_escape(key))
            .collect();
        format!(
            "{{\"name\":{},\"kind\":{},\"supports\":[{}],\"configured\":{}}}",
            json_escape(&self.name),
            json_escape(self.kind.as_str()),
            supports.join(","),
            self.configured
        )
    }
}

/// The connected input devices, by backend device id.
#[derive(Debug, Default)]
pub struct ConnectedDevices {
    by_id: BTreeMap<String, DeviceFacts>,
}

impl ConnectedDevices {
    /// A device was added. An id that is already known is replaced.
    pub fn connected(&mut self, id: String, facts: DeviceFacts) {
        self.by_id.insert(id, facts);
    }

    pub fn removed(&mut self, id: &str) {
        self.by_id.remove(id);
    }

    /// Every device is gone at once, as when the session is paused.
    pub fn clear(&mut self) {
        self.by_id.clear();
    }

    /// One row per distinct device name, sorted by name.
    pub fn rows(&self, rules: &[InputDeviceRule]) -> Vec<DeviceRow> {
        let mut rows: BTreeMap<&str, DeviceRow> = BTreeMap::new();
        for facts in self.by_id.values() {
            if !is_exact_rule_name(&facts.name) {
                continue;
            }
            rows.entry(facts.name.as_str())
                .and_modify(|row| {
                    row.kind = row.kind.min(facts.kind);
                    row.supports = row.supports.or(facts.supports);
                })
                .or_insert_with(|| DeviceRow {
                    name: facts.name.clone(),
                    kind: facts.kind,
                    supports: facts.supports,
                    configured: has_input_override(rules, &facts.name),
                });
        }
        rows.into_values().take(MAX_ROWS).collect()
    }

    /// The whole reply to `input-devices`.
    pub fn reply(&self, rules: &[InputDeviceRule]) -> String {
        let rows: Vec<String> = self.rows(rules).iter().map(DeviceRow::to_json).collect();
        format!("{{\"ok\":true,\"devices\":[{}]}}", rows.join(","))
    }
}

#[cfg(test)]
mod tests {
    #![allow(clippy::expect_used, clippy::unwrap_used)]

    use super::*;
    use crate::ipc::IpcRequest;
    use crate::test_support::TestServer;

    const ALL: Supports = Supports {
        tap_to_click: true,
        natural_scroll: true,
        disable_while_typing: true,
        left_handed: true,
        accel_speed: true,
        accel_profile: true,
    };
    const MOUSE: Supports = Supports {
        tap_to_click: false,
        natural_scroll: true,
        disable_while_typing: false,
        left_handed: true,
        accel_speed: true,
        accel_profile: true,
    };
    const NONE: Supports = Supports {
        tap_to_click: false,
        natural_scroll: false,
        disable_while_typing: false,
        left_handed: false,
        accel_speed: false,
        accel_profile: false,
    };

    fn facts(name: &str, kind: DeviceKind, supports: Supports) -> DeviceFacts {
        DeviceFacts {
            name: name.into(),
            kind,
            supports,
        }
    }

    fn rules(text: &str) -> Vec<InputDeviceRule> {
        crate::config::parse(text).unwrap().input_devices
    }

    #[test]
    fn kind_follows_the_capabilities() {
        let with = |pointer, keyboard, touch, tablet, tap| Capabilities {
            pointer,
            keyboard,
            touch,
            tablet,
            tap,
        };
        for (capabilities, kind, name) in [
            (with(true, false, false, false, true), DeviceKind::Touchpad, "touchpad"),
            (with(true, false, false, false, false), DeviceKind::Mouse, "mouse"),
            // A mouse with extra keys still moves the pointer.
            (with(true, true, false, false, false), DeviceKind::Mouse, "mouse"),
            (with(true, true, false, false, true), DeviceKind::Touchpad, "touchpad"),
            (with(false, false, true, false, false), DeviceKind::Touchscreen, "touchscreen"),
            (with(false, false, false, true, false), DeviceKind::Tablet, "tablet"),
            (with(true, false, false, true, false), DeviceKind::Tablet, "tablet"),
            (with(false, true, false, false, false), DeviceKind::Keyboard, "keyboard"),
            // Tapping alone does not make a pointer device.
            (with(false, true, false, false, true), DeviceKind::Keyboard, "keyboard"),
            (with(false, false, false, false, false), DeviceKind::Other, "other"),
            (Capabilities::default(), DeviceKind::Other, "other"),
        ] {
            assert_eq!(DeviceKind::of(capabilities), kind, "{capabilities:?}");
            assert_eq!(kind.as_str(), name);
        }
    }

    #[test]
    fn reply_is_one_escaped_object_sorted_by_name() {
        let mut devices = ConnectedDevices::default();
        assert_eq!(devices.reply(&[]), r#"{"ok":true,"devices":[]}"#);

        devices.connected("event7".into(), facts("Logitech USB Optical Mouse", DeviceKind::Mouse, MOUSE));
        devices.connected("event4".into(), facts("ELAN0001:00 04F3:3140 Touchpad", DeviceKind::Touchpad, ALL));
        devices.connected("event3".into(), facts("AT Translated Set 2 keyboard", DeviceKind::Keyboard, NONE));
        devices.connected("event9".into(), facts("Odd \"name\" \\ 마우스", DeviceKind::Mouse, Supports { natural_scroll: true, ..NONE }));
        let rules = rules(concat!(
            "[[input_device]]\nname = \"ELAN0001:00 04F3:3140 Touchpad\"\nnatural_scroll = true\n",
            "[[input_device]]\nname = \"Logitech USB Optical Mouse\"\nmap_to_output = \"DP-1\"\n",
            "[[input_device]]\nname = \"*\"\nmap_to_output = \"eDP-1\"\n",
        ));
        assert_eq!(
            devices.reply(&rules),
            concat!(
                r#"{"ok":true,"devices":["#,
                r#"{"name":"AT Translated Set 2 keyboard","kind":"keyboard","supports":[],"configured":false},"#,
                r#"{"name":"ELAN0001:00 04F3:3140 Touchpad","kind":"touchpad","supports":["#,
                r#""tap_to_click","natural_scroll","disable_while_typing","left_handed","accel_speed","accel_profile"],"configured":true},"#,
                // An entry that only maps the device to an output configures no pointer setting.
                r#"{"name":"Logitech USB Optical Mouse","kind":"mouse","supports":["#,
                r#""natural_scroll","left_handed","accel_speed","accel_profile"],"configured":false},"#,
                r#"{"name":"Odd \"name\" \\ 마우스","kind":"mouse","supports":["natural_scroll"],"configured":false}]}"#
            )
        );
        // Nothing but the name, kind, settings and the flag is ever reported.
        let reply = devices.reply(&rules);
        for hidden in ["event", "DP-1", "map_to_output"] {
            assert!(!reply.contains(hidden), "{hidden} leaked: {reply}");
        }
    }

    #[test]
    fn supports_lists_each_key_alone_in_a_fixed_order() {
        let single = [
            Supports { tap_to_click: true, ..NONE },
            Supports { natural_scroll: true, ..NONE },
            Supports { disable_while_typing: true, ..NONE },
            Supports { left_handed: true, ..NONE },
            Supports { accel_speed: true, ..NONE },
            Supports { accel_profile: true, ..NONE },
        ];
        for (supports, key) in single.into_iter().zip(SETTING_KEYS) {
            let mut devices = ConnectedDevices::default();
            devices.connected("a".into(), facts("d", DeviceKind::Mouse, supports));
            assert_eq!(
                devices.reply(&[]),
                format!(r#"{{"ok":true,"devices":[{{"name":"d","kind":"mouse","supports":["{key}"],"configured":false}}]}}"#)
            );
        }
        assert_eq!(Supports::default(), NONE);
        assert_eq!(ALL.flags(), [true; 6]);
    }

    #[test]
    fn devices_with_one_name_share_a_row() {
        let mut devices = ConnectedDevices::default();
        // Two identical mice, and a receiver that shows up as keyboard and mouse.
        devices.connected("event5".into(), facts("Twin Mouse", DeviceKind::Mouse, Supports { natural_scroll: true, ..NONE }));
        devices.connected("event6".into(), facts("Twin Mouse", DeviceKind::Mouse, Supports { left_handed: true, ..NONE }));
        devices.connected("event1".into(), facts("USB Receiver", DeviceKind::Keyboard, NONE));
        devices.connected("event2".into(), facts("USB Receiver", DeviceKind::Mouse, MOUSE));
        devices.connected("event8".into(), facts("USB Receiver", DeviceKind::Other, NONE));
        let rules = rules("[[input_device]]\nname = \"Twin Mouse\"\nleft_handed = true\n");
        assert_eq!(
            devices.rows(&rules),
            vec![
                DeviceRow {
                    name: "Twin Mouse".into(),
                    kind: DeviceKind::Mouse,
                    supports: Supports { natural_scroll: true, left_handed: true, ..NONE },
                    configured: true,
                },
                DeviceRow {
                    name: "USB Receiver".into(),
                    kind: DeviceKind::Mouse,
                    supports: MOUSE,
                    configured: false,
                },
            ]
        );
        // The row stays while one of the two is still connected.
        devices.removed("event5");
        assert_eq!(devices.rows(&rules)[0].supports, Supports { left_handed: true, ..NONE });
        devices.removed("event6");
        assert_eq!(devices.rows(&rules).len(), 1);
        devices.removed("event6");
        devices.removed("never-added");
        assert_eq!(devices.rows(&rules).len(), 1);
        // The same id again replaces what was known about it.
        devices.connected("event2".into(), facts("USB Receiver", DeviceKind::Other, NONE));
        assert_eq!(devices.rows(&rules)[0].kind, DeviceKind::Keyboard);
        devices.clear();
        assert_eq!(devices.reply(&rules), r#"{"ok":true,"devices":[]}"#);
    }

    #[test]
    fn names_an_entry_cannot_spell_have_no_row_and_the_reply_stays_bounded() {
        let mut devices = ConnectedDevices::default();
        let long = "n".repeat(257);
        for (id, name) in ["", " ", "*", " padded", "padded ", "line\nbreak", "tab\tname", long.as_str()].into_iter().enumerate() {
            devices.connected(format!("bad{id}"), facts(name, DeviceKind::Mouse, MOUSE));
        }
        assert_eq!(devices.reply(&[]), r#"{"ok":true,"devices":[]}"#);

        for index in 0..MAX_ROWS + 40 {
            devices.connected(format!("event{index}"), facts(&format!("Mouse {index:03} {}", "\"".repeat(120)), DeviceKind::Mouse, ALL));
        }
        let rows = devices.rows(&[]);
        assert_eq!(rows.len(), MAX_ROWS);
        assert!(rows.windows(2).all(|pair| pair[0].name < pair[1].name));
        assert!(rows[0].name.starts_with("Mouse 000 "));
        assert!(devices.reply(&[]).len() < crate::ipc::MAX_RESPONSE_BYTES / 4);
    }

    #[test]
    fn the_request_lists_recorded_devices_and_follows_the_config() {
        let mut server = TestServer::new();
        // Nested and headless sessions record no device.
        assert_eq!(server.state.handle_ipc_request(IpcRequest::InputDevices), r#"{"ok":true,"devices":[]}"#);

        server.state.connected_inputs.connected("event4".into(), facts("Pad", DeviceKind::Touchpad, ALL));
        server.state.connected_inputs.connected("event7".into(), facts("Mouse", DeviceKind::Mouse, MOUSE));
        let unconfigured = concat!(
            r#"{"ok":true,"devices":["#,
            r#"{"name":"Mouse","kind":"mouse","supports":["natural_scroll","left_handed","accel_speed","accel_profile"],"configured":false},"#,
            r#"{"name":"Pad","kind":"touchpad","supports":["#,
            r#""tap_to_click","natural_scroll","disable_while_typing","left_handed","accel_speed","accel_profile"],"configured":false}]}"#
        );
        assert_eq!(server.state.handle_ipc_request(IpcRequest::InputDevices), unconfigured);

        server.state.config.input_devices = rules("[[input_device]]\nname = \"Mouse\"\nnatural_scroll = false\n");
        let configured = server.state.handle_ipc_request(IpcRequest::InputDevices);
        assert_eq!(configured, unconfigured.replacen(r#""configured":false"#, r#""configured":true"#, 1));
        // Reading the list is allowed on the lock screen: it changes nothing.
        server.state.lock = crate::state::LockState::Locked;
        assert_eq!(server.state.handle_ipc_request(IpcRequest::InputDevices), configured);
    }
}
