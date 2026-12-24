// SPDX-License-Identifier: GPL-3.0-or-later
//! Per-device libinput settings and output transform parsing.
//!
//! Every setting is optional: `None` keeps the libinput default of the device.
//! More exactly, an unset key leaves the device as it is: it is not written,
//! so a key removed from the config keeps its last value on a connected
//! device until that device is plugged in again or the session restarts.

use smithay::utils::Transform;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AccelProfile {
    Flat,
    Adaptive,
}

impl AccelProfile {
    pub fn parse(value: &str) -> Result<Self, String> {
        match value.trim().to_ascii_lowercase().as_str() {
            "flat" => Ok(Self::Flat),
            "adaptive" => Ok(Self::Adaptive),
            _ => Err(format!("accel_profile must be \"flat\" or \"adaptive\", got {value:?}")),
        }
    }
}

/// libinput scroll method: which finger/button pattern turns motion into scroll.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ScrollMethod {
    NoScroll,
    TwoFinger,
    Edge,
    OnButtonDown,
}

impl ScrollMethod {
    pub fn parse(value: &str) -> Result<Self, String> {
        match value.trim().to_ascii_lowercase().as_str() {
            "none" | "no-scroll" => Ok(Self::NoScroll),
            "two-finger" | "twofinger" => Ok(Self::TwoFinger),
            "edge" => Ok(Self::Edge),
            "on-button-down" | "button-down" => Ok(Self::OnButtonDown),
            _ => Err(format!(
                "scroll_method must be \"none\", \"two-finger\", \"edge\" or \"on-button-down\", got {value:?}"
            )),
        }
    }
}

/// libinput click method for clickpads without distinct physical buttons.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ClickMethod {
    ButtonAreas,
    Clickfinger,
}

impl ClickMethod {
    pub fn parse(value: &str) -> Result<Self, String> {
        match value.trim().to_ascii_lowercase().as_str() {
            "button-areas" | "buttonareas" => Ok(Self::ButtonAreas),
            "clickfinger" => Ok(Self::Clickfinger),
            _ => Err(format!(
                "click_method must be \"button-areas\" or \"clickfinger\", got {value:?}"
            )),
        }
    }
}

/// Which tap maps to which button: 1/2/3 fingers.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TapButtonMap {
    LeftRightMiddle,
    LeftMiddleRight,
}

impl TapButtonMap {
    pub fn parse(value: &str) -> Result<Self, String> {
        match value.trim().to_ascii_lowercase().as_str() {
            "lrm" | "left-right-middle" => Ok(Self::LeftRightMiddle),
            "lmr" | "left-middle-right" => Ok(Self::LeftMiddleRight),
            _ => Err(format!(
                "tap_button_map must be \"left-right-middle\" or \"left-middle-right\", got {value:?}"
            )),
        }
    }
}

#[derive(Debug, Clone, Default)]
pub struct InputDeviceConfig {
    pub natural_scroll: Option<bool>,
    pub tap_to_click: Option<bool>,
    pub tap_and_drag: Option<bool>,
    pub disable_while_typing: Option<bool>,
    pub left_handed: Option<bool>,
    /// Pointer acceleration, `-1.0..=1.0`.
    pub accel_speed: Option<f64>,
    pub accel_profile: Option<AccelProfile>,
    pub scroll_method: Option<ScrollMethod>,
    pub click_method: Option<ClickMethod>,
    pub middle_emulation: Option<bool>,
    pub tap_button_map: Option<TapButtonMap>,
}

impl PartialEq for InputDeviceConfig {
    fn eq(&self, other: &Self) -> bool {
        self.natural_scroll == other.natural_scroll
            && self.tap_to_click == other.tap_to_click
            && self.tap_and_drag == other.tap_and_drag
            && self.disable_while_typing == other.disable_while_typing
            && self.left_handed == other.left_handed
            && self.accel_profile == other.accel_profile
            && self.scroll_method == other.scroll_method
            && self.click_method == other.click_method
            && self.middle_emulation == other.middle_emulation
            && self.tap_button_map == other.tap_button_map
            && match (self.accel_speed, other.accel_speed) {
                (Some(a), Some(b)) => a.total_cmp(&b).is_eq(),
                (None, None) => true,
                _ => false,
            }
    }
}

impl Eq for InputDeviceConfig {}

impl InputDeviceConfig {
    pub fn validate(&self) -> Result<(), String> {
        if let Some(speed) = self.accel_speed {
            if !speed.is_finite() || !(-1.0..=1.0).contains(&speed) {
                return Err("accel_speed must be a finite number between -1.0 and 1.0".into());
            }
        }
        Ok(())
    }

    /// No key is set, so applying this changes nothing on any device.
    pub fn is_unset(&self) -> bool {
        *self == Self::default()
    }

    /// These settings with every key `over` sets taken from `over` instead.
    #[cfg_attr(not(any(feature = "native-session", test)), allow(dead_code))]
    pub fn overlaid(&self, over: &Self) -> Self {
        Self {
            natural_scroll: over.natural_scroll.or(self.natural_scroll),
            tap_to_click: over.tap_to_click.or(self.tap_to_click),
            tap_and_drag: over.tap_and_drag.or(self.tap_and_drag),
            disable_while_typing: over.disable_while_typing.or(self.disable_while_typing),
            left_handed: over.left_handed.or(self.left_handed),
            accel_speed: over.accel_speed.or(self.accel_speed),
            accel_profile: over.accel_profile.or(self.accel_profile),
            scroll_method: over.scroll_method.or(self.scroll_method),
            click_method: over.click_method.or(self.click_method),
            middle_emulation: over.middle_emulation.or(self.middle_emulation),
            tap_button_map: over.tap_button_map.or(self.tap_button_map),
        }
    }
}

/// Apply only the configured settings the device actually supports.
#[cfg(feature = "native-session")]
pub fn apply_libinput_device(device: &mut smithay::reexports::input::Device, config: &InputDeviceConfig) {
    use smithay::reexports::input::{
        AccelProfile as LibAccel, ClickMethod as LibClick, ScrollMethod as LibScroll,
        TapButtonMap as LibTapMap,
    };

    let name = device.name().to_owned();
    let report = |what: &str, result: Result<(), smithay::reexports::input::DeviceConfigError>| {
        if let Err(err) = result {
            tracing::warn!("input device {name:?}: cannot set {what}: {err:?}");
        }
    };
    let unsupported = |what: &str| tracing::debug!("input device {name:?}: {what} unsupported, skipped");

    if let Some(enabled) = config.natural_scroll {
        if device.config_scroll_has_natural_scroll() {
            report("natural_scroll", device.config_scroll_set_natural_scroll_enabled(enabled));
        } else {
            unsupported("natural_scroll");
        }
    }
    if config.tap_to_click.is_some()
        || config.tap_and_drag.is_some()
        || config.tap_button_map.is_some()
    {
        if device.config_tap_finger_count() > 0 {
            if let Some(enabled) = config.tap_to_click {
                report("tap_to_click", device.config_tap_set_enabled(enabled));
            }
            if let Some(enabled) = config.tap_and_drag {
                report("tap_and_drag", device.config_tap_set_drag_enabled(enabled));
            }
            if let Some(map) = config.tap_button_map {
                let wanted = match map {
                    TapButtonMap::LeftRightMiddle => LibTapMap::LeftRightMiddle,
                    TapButtonMap::LeftMiddleRight => LibTapMap::LeftMiddleRight,
                };
                report("tap_button_map", device.config_tap_set_button_map(wanted));
            }
        } else {
            unsupported("tap");
        }
    }
    if let Some(method) = config.scroll_method {
        let wanted = match method {
            ScrollMethod::NoScroll => LibScroll::NoScroll,
            ScrollMethod::TwoFinger => LibScroll::TwoFinger,
            ScrollMethod::Edge => LibScroll::Edge,
            ScrollMethod::OnButtonDown => LibScroll::OnButtonDown,
        };
        if device.config_scroll_methods().contains(&wanted) {
            report("scroll_method", device.config_scroll_set_method(wanted));
        } else {
            unsupported("scroll_method");
        }
    }
    if let Some(method) = config.click_method {
        let wanted = match method {
            ClickMethod::ButtonAreas => LibClick::ButtonAreas,
            ClickMethod::Clickfinger => LibClick::Clickfinger,
        };
        if device.config_click_methods().contains(&wanted) {
            report("click_method", device.config_click_set_method(wanted));
        } else {
            unsupported("click_method");
        }
    }
    if let Some(enabled) = config.middle_emulation {
        if device.config_middle_emulation_is_available() {
            report("middle_emulation", device.config_middle_emulation_set_enabled(enabled));
        } else {
            unsupported("middle_emulation");
        }
    }
    if let Some(enabled) = config.disable_while_typing {
        if device.config_dwt_is_available() {
            report("disable_while_typing", device.config_dwt_set_enabled(enabled));
        } else {
            unsupported("disable_while_typing");
        }
    }
    if let Some(enabled) = config.left_handed {
        if device.config_left_handed_is_available() {
            report("left_handed", device.config_left_handed_set(enabled));
        } else {
            unsupported("left_handed");
        }
    }
    if config.accel_speed.is_some() || config.accel_profile.is_some() {
        if device.config_accel_is_available() {
            if let Some(speed) = config.accel_speed {
                report("accel_speed", device.config_accel_set_speed(speed));
            }
            if let Some(profile) = config.accel_profile {
                let wanted = match profile {
                    AccelProfile::Flat => LibAccel::Flat,
                    AccelProfile::Adaptive => LibAccel::Adaptive,
                };
                if device.config_accel_profiles().contains(&wanted) {
                    report("accel_profile", device.config_accel_set_profile(wanted));
                } else {
                    unsupported("accel_profile");
                }
            }
        } else {
            unsupported("accel");
        }
    }
}

pub fn parse_output_transform(value: &str) -> Result<Transform, String> {
    match value.trim().to_ascii_lowercase().as_str() {
        "normal" | "0" => Ok(Transform::Normal),
        "90" => Ok(Transform::_90),
        "180" => Ok(Transform::_180),
        "270" => Ok(Transform::_270),
        "flipped" => Ok(Transform::Flipped),
        "flipped-90" => Ok(Transform::Flipped90),
        "flipped-180" => Ok(Transform::Flipped180),
        "flipped-270" => Ok(Transform::Flipped270),
        _ => Err(format!(
            "transform must be normal, 90, 180, 270, flipped, flipped-90, flipped-180 or flipped-270, got {value:?}"
        )),
    }
}

pub fn format_output_transform(transform: Transform) -> &'static str {
    match transform {
        Transform::Normal => "normal",
        Transform::_90 => "90",
        Transform::_180 => "180",
        Transform::_270 => "270",
        Transform::Flipped => "flipped",
        Transform::Flipped90 => "flipped-90",
        Transform::Flipped180 => "flipped-180",
        Transform::Flipped270 => "flipped-270",
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const ALL: [Transform; 8] = [
        Transform::Normal,
        Transform::_90,
        Transform::_180,
        Transform::_270,
        Transform::Flipped,
        Transform::Flipped90,
        Transform::Flipped180,
        Transform::Flipped270,
    ];

    #[test]
    fn transform_roundtrip() {
        for transform in ALL {
            assert_eq!(parse_output_transform(format_output_transform(transform)), Ok(transform));
        }
    }

    #[test]
    fn transform_aliases_and_case() {
        assert_eq!(parse_output_transform("0"), Ok(Transform::Normal));
        assert_eq!(parse_output_transform(" NORMAL "), Ok(Transform::Normal));
        assert_eq!(parse_output_transform("Flipped-270"), Ok(Transform::Flipped270));
    }

    #[test]
    fn transform_rejects_invalid() {
        for bad in ["", "45", "-90", "flip", "flipped-0", "flipped-45", "normal 90"] {
            assert!(parse_output_transform(bad).is_err(), "{bad:?}");
        }
    }

    #[test]
    fn accel_profile_parse() {
        assert_eq!(AccelProfile::parse("flat"), Ok(AccelProfile::Flat));
        assert_eq!(AccelProfile::parse("Adaptive"), Ok(AccelProfile::Adaptive));
        assert!(AccelProfile::parse("custom").is_err());
        assert!(AccelProfile::parse("").is_err());
    }

    #[test]
    fn validate_accel_speed() {
        let with = |speed| InputDeviceConfig { accel_speed: speed, ..Default::default() };
        assert!(with(None).validate().is_ok());
        for ok in [-1.0, 0.0, 1.0, 0.5] {
            assert!(with(Some(ok)).validate().is_ok(), "{ok}");
        }
        for bad in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY, 1.0001, -1.0001, 5.0] {
            assert!(with(Some(bad)).validate().is_err(), "{bad}");
        }
    }

    #[test]
    fn scroll_click_and_tap_map_parse() {
        assert_eq!(ScrollMethod::parse("two-finger"), Ok(ScrollMethod::TwoFinger));
        assert_eq!(ScrollMethod::parse("TwoFinger"), Ok(ScrollMethod::TwoFinger));
        assert_eq!(ScrollMethod::parse("edge"), Ok(ScrollMethod::Edge));
        assert_eq!(ScrollMethod::parse("on-button-down"), Ok(ScrollMethod::OnButtonDown));
        assert_eq!(ScrollMethod::parse("none"), Ok(ScrollMethod::NoScroll));
        assert!(ScrollMethod::parse("three-finger").is_err());
        assert!(ScrollMethod::parse("").is_err());
        assert_eq!(ClickMethod::parse("button-areas"), Ok(ClickMethod::ButtonAreas));
        assert_eq!(ClickMethod::parse("clickfinger"), Ok(ClickMethod::Clickfinger));
        assert!(ClickMethod::parse("areas").is_err());
        assert_eq!(TapButtonMap::parse("lrm"), Ok(TapButtonMap::LeftRightMiddle));
        assert_eq!(TapButtonMap::parse("left-middle-right"), Ok(TapButtonMap::LeftMiddleRight));
        assert!(TapButtonMap::parse("rml").is_err());
    }

    #[test]
    fn input_device_config_equality_covers_new_fields() {
        let base = InputDeviceConfig::default();
        for changed in [
            InputDeviceConfig { scroll_method: Some(ScrollMethod::Edge), ..Default::default() },
            InputDeviceConfig { click_method: Some(ClickMethod::Clickfinger), ..Default::default() },
            InputDeviceConfig { middle_emulation: Some(true), ..Default::default() },
            InputDeviceConfig { tap_button_map: Some(TapButtonMap::LeftMiddleRight), ..Default::default() },
        ] {
            assert_ne!(base, changed);
            assert_eq!(changed, changed);
        }
    }

    #[test]
    fn overlay_takes_each_set_key_and_keeps_the_rest() {
        let global = InputDeviceConfig {
            natural_scroll: Some(true),
            tap_to_click: Some(true),
            accel_speed: Some(0.25),
            accel_profile: Some(AccelProfile::Adaptive),
            scroll_method: Some(ScrollMethod::TwoFinger),
            ..Default::default()
        };
        let over = InputDeviceConfig {
            natural_scroll: Some(false),
            left_handed: Some(true),
            accel_speed: Some(-0.5),
            ..Default::default()
        };
        assert_eq!(
            global.overlaid(&over),
            InputDeviceConfig {
                natural_scroll: Some(false),
                tap_to_click: Some(true),
                left_handed: Some(true),
                accel_speed: Some(-0.5),
                accel_profile: Some(AccelProfile::Adaptive),
                scroll_method: Some(ScrollMethod::TwoFinger),
                ..Default::default()
            }
        );
        // Nothing set on either side stays unset: the device is left as it is.
        let merged = global.overlaid(&over);
        assert_eq!(merged.disable_while_typing, None);
        assert_eq!(merged.tap_and_drag, None);
        assert_eq!(global.overlaid(&InputDeviceConfig::default()), global);
        assert_eq!(InputDeviceConfig::default().overlaid(&over), over);

        let every = InputDeviceConfig {
            natural_scroll: Some(true),
            tap_to_click: Some(false),
            tap_and_drag: Some(true),
            disable_while_typing: Some(false),
            left_handed: Some(true),
            accel_speed: Some(1.0),
            accel_profile: Some(AccelProfile::Flat),
            scroll_method: Some(ScrollMethod::Edge),
            click_method: Some(ClickMethod::Clickfinger),
            middle_emulation: Some(true),
            tap_button_map: Some(TapButtonMap::LeftMiddleRight),
        };
        assert_eq!(global.overlaid(&every), every);
        assert_eq!(every.overlaid(&InputDeviceConfig::default()), every);
    }

    #[test]
    fn unset_means_no_key_at_all() {
        assert!(InputDeviceConfig::default().is_unset());
        for set in [
            InputDeviceConfig { natural_scroll: Some(false), ..Default::default() },
            InputDeviceConfig { accel_speed: Some(0.0), ..Default::default() },
            InputDeviceConfig { tap_button_map: Some(TapButtonMap::LeftRightMiddle), ..Default::default() },
        ] {
            assert!(!set.is_unset(), "{set:?}");
        }
    }

    #[test]
    fn default_leaves_everything_unset() {
        let config = InputDeviceConfig::default();
        assert_eq!(config.natural_scroll, None);
        assert_eq!(config.accel_profile, None);
        assert_eq!(config.scroll_method, None);
        assert_eq!(config.click_method, None);
        assert_eq!(config.middle_emulation, None);
        assert_eq!(config.tap_button_map, None);
        assert!(config.validate().is_ok());
    }
}
