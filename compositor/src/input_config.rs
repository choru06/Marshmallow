// SPDX-License-Identifier: GPL-3.0-or-later
//! Per-device libinput settings and output transform parsing.
//!
//! Every setting is optional: `None` keeps the libinput default of the device.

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
}

impl PartialEq for InputDeviceConfig {
    fn eq(&self, other: &Self) -> bool {
        self.natural_scroll == other.natural_scroll
            && self.tap_to_click == other.tap_to_click
            && self.tap_and_drag == other.tap_and_drag
            && self.disable_while_typing == other.disable_while_typing
            && self.left_handed == other.left_handed
            && self.accel_profile == other.accel_profile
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
}

/// Apply only the configured settings the device actually supports.
#[cfg(feature = "native-session")]
pub fn apply_libinput_device(device: &mut smithay::reexports::input::Device, config: &InputDeviceConfig) {
    use smithay::reexports::input::AccelProfile as LibAccel;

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
    if config.tap_to_click.is_some() || config.tap_and_drag.is_some() {
        if device.config_tap_finger_count() > 0 {
            if let Some(enabled) = config.tap_to_click {
                report("tap_to_click", device.config_tap_set_enabled(enabled));
            }
            if let Some(enabled) = config.tap_and_drag {
                report("tap_and_drag", device.config_tap_set_drag_enabled(enabled));
            }
        } else {
            unsupported("tap");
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
    fn default_leaves_everything_unset() {
        let config = InputDeviceConfig::default();
        assert_eq!(config.natural_scroll, None);
        assert_eq!(config.accel_profile, None);
        assert!(config.validate().is_ok());
    }
}
