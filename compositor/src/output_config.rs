// SPDX-License-Identifier: GPL-3.0-or-later
//! Persistent per-output preferences; exact names take priority over `*`.

use serde::Deserialize;
use smithay::{
    desktop::layer_map_for_output,
    output::{Mode, Scale},
    utils::Transform,
    wayland::fractional_scale::with_fractional_scale,
};

/// Maximum number of persistent output entries, including the wildcard.
pub const MAX_OUTPUT_CONFIGS: usize = 32;

/// Keep relative window, pointer and restore offsets representable when
/// clients move monitors from one side of the desktop to the other.
pub(crate) fn valid_position([x, y]: [i32; 2]) -> bool {
    (-65536..=65536).contains(&x) && (-65536..=65536).contains(&y)
}

/// Physical mode dimensions and an optional refresh rate in millihertz.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ModePreference {
    pub width: i32,
    pub height: i32,
    pub refresh_mhz: Option<i32>,
}

/// Variable-refresh policy for one output. `Fullscreen` enables VRR only while
/// a fullscreen window is the top window of an unlocked session.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub enum AdaptiveSyncMode {
    #[default]
    Off,
    On,
    Fullscreen,
}

impl AdaptiveSyncMode {
    pub fn parse(value: &str) -> Result<Self, String> {
        match value.trim().to_ascii_lowercase().as_str() {
            "off" => Ok(Self::Off),
            "on" => Ok(Self::On),
            "fullscreen" => Ok(Self::Fullscreen),
            _ => Err(format!("adaptive_sync must be \"off\", \"on\" or \"fullscreen\", got {value:?}")),
        }
    }
}

/// Validated preferences. Unspecified fields preserve the output's state.
#[derive(Debug, Clone)]
pub struct OutputConfig {
    pub name: String,
    pub scale: Option<f64>,
    pub transform: Option<Transform>,
    pub position: Option<(i32, i32)>,
    pub mode: Option<ModePreference>,
    pub adaptive_sync: Option<AdaptiveSyncMode>,
}

impl PartialEq for OutputConfig {
    fn eq(&self, other: &Self) -> bool {
        self.name == other.name
            && self.scale.map(f64::to_bits) == other.scale.map(f64::to_bits)
            && self.transform == other.transform
            && self.position == other.position
            && self.mode == other.mode
            && self.adaptive_sync == other.adaptive_sync
    }
}

impl Eq for OutputConfig {}

/// A single `[[output]]` entry, validated by [`parse_output_configs`].
#[derive(Debug, Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RawOutputConfig {
    name: String,
    scale: Option<f64>,
    transform: Option<String>,
    position: Option<[i32; 2]>,
    mode: Option<String>,
    adaptive_sync: Option<String>,
}

/// Parse `WIDTHxHEIGHT[@HZ]`, rounding fractional hertz to millihertz.
pub fn parse_mode_preference(input: &str) -> Result<ModePreference, String> {
    let invalid = || {
        format!("invalid output mode {input:?}: expected WIDTHxHEIGHT[@HZ], dimensions 64..=16384 and refresh 1..=1000 Hz")
    };
    let (dimensions, refresh) = match input.trim().split_once('@') {
        Some((dimensions, refresh)) => (dimensions, Some(refresh)),
        None => (input.trim(), None),
    };
    let (width, height) = dimensions.split_once('x').ok_or_else(invalid)?;
    let dimension = |value: &str| -> Result<i32, String> {
        if value.is_empty() || !value.bytes().all(|byte| byte.is_ascii_digit()) {
            return Err(invalid());
        }
        let value: i32 = value.parse().map_err(|_| invalid())?;
        if !(64..=16384).contains(&value) {
            return Err(invalid());
        }
        Ok(value)
    };
    let width = dimension(width)?;
    let height = dimension(height)?;
    let refresh_mhz = refresh
        .map(|value| {
            let hz: f64 = value.parse().map_err(|_| invalid())?;
            if !hz.is_finite() || !(1.0..=1000.0).contains(&hz) {
                return Err(invalid());
            }
            Ok((hz * 1000.0).round() as i32)
        })
        .transpose()?;
    Ok(ModePreference {
        width,
        height,
        refresh_mhz,
    })
}

/// Validate all entries atomically, rejecting duplicate exact names or wildcards.
pub fn parse_output_configs(raw: Vec<RawOutputConfig>) -> Result<Vec<OutputConfig>, String> {
    if raw.len() > MAX_OUTPUT_CONFIGS {
        return Err(format!(
            "at most {MAX_OUTPUT_CONFIGS} output entries are allowed"
        ));
    }
    let mut configs: Vec<OutputConfig> = Vec::with_capacity(raw.len());
    for entry in raw {
        let error = |message: &str| format!("output {:?}: {message}", entry.name);
        if entry.name.trim().is_empty() || entry.name.contains('\0') {
            return Err(error("name must be nonempty and cannot contain NUL"));
        }
        if configs.iter().any(|config| config.name == entry.name) {
            return Err(error("duplicate output name"));
        }
        if entry
            .scale
            .is_some_and(|scale| !scale.is_finite() || !(0.25..=4.0).contains(&scale))
        {
            return Err(error("scale must be a finite number in 0.25..=4.0"));
        }
        if entry.position.is_some_and(|position| !valid_position(position)) {
            return Err(error("position coordinates must be in -65536..=65536"));
        }
        let transform = entry
            .transform
            .as_deref()
            .map(crate::input_config::parse_output_transform)
            .transpose()
            .map_err(|message| error(&message))?;
        let mode = entry
            .mode
            .as_deref()
            .map(parse_mode_preference)
            .transpose()
            .map_err(|message| error(&message))?;
        let adaptive_sync = entry
            .adaptive_sync
            .as_deref()
            .map(AdaptiveSyncMode::parse)
            .transpose()
            .map_err(|message| error(&message))?;
        configs.push(OutputConfig {
            name: entry.name,
            adaptive_sync,
            scale: entry.scale,
            transform,
            position: entry.position.map(|[x, y]| (x, y)),
            mode,
        });
    }
    Ok(configs)
}

impl crate::state::State {
    /// The native primary can have a stable published name (NATIVE-1)
    /// while additional outputs are published under their connector names.
    pub(crate) fn output_preference(&self, name: &str) -> Option<&OutputConfig> {
        #[cfg(feature = "native-session")]
        let connector = self.output_backend(&self.output)
            .and_then(|backend| backend.connector_name())
            .filter(|_| self.output.name() == name);
        #[cfg(not(feature = "native-session"))]
        let connector = None;
        match_display_preference(&self.config.outputs, name, connector)
    }
}

fn match_display_preference<'a>(
    configs: &'a [OutputConfig], name: &str, connector: Option<&str>,
) -> Option<&'a OutputConfig> {
    configs
        .iter()
        .find(|config| config.name == name)
        .or_else(|| connector.and_then(|physical| configs.iter().find(|config| config.name == physical)))
        .or_else(|| configs.iter().find(|config| config.name == "*"))
}

/// Convert a validated scale, normalizing near-integer values.
pub fn smithay_scale(scale: f64) -> Scale {
    let rounded = scale.round();
    if (scale - rounded).abs() < 1e-6 {
        Scale::Integer(rounded as i32)
    } else {
        Scale::Fractional(scale)
    }
}

fn configured_mode(
    preference: ModePreference,
    current: Option<Mode>,
    fixed_target: bool,
) -> Option<Mode> {
    let mode = Mode {
        size: (preference.width, preference.height).into(),
        // Initialized outputs have a mode; 60 Hz also supports uninitialized
        // virtual outputs when only dimensions were configured.
        refresh: preference
            .refresh_mhz
            .unwrap_or_else(|| current.map_or(60_000, |mode| mode.refresh)),
    };
    // A KMS connector or nested host owns the actual framebuffer dimensions.
    // Merely changing Smithay's metadata cannot perform a hardware/host resize.
    if fixed_target && current != Some(mode) {
        None
    } else {
        Some(mode)
    }
}

/// Apply matching preferences at startup or after publishing a reloaded config.
/// Returns whether any output changed; locked sessions defer all changes.
pub fn apply_output_configs(state: &mut crate::state::State) -> bool {
    state.pending_output_configs = state.outputs().map(|output| output.name()).collect();
    apply_deferred_output_configs(state)
}

pub(crate) fn apply_deferred_output_configs(state: &mut crate::state::State) -> bool {
    if state.lock.is_locked() || state.pending_output_configs.is_empty() {
        return false;
    }
    let pending = std::mem::take(&mut state.pending_output_configs);
    if state.config.outputs.is_empty() {
        return false;
    }
    // Detach the small preference set before mutating the space and state.
    // Each secondary output owns its backend, including in mixed sessions.
    let configured: Vec<_> = std::iter::once((None, &state.output))
        .chain(
            state
                .extra_outputs
                .iter()
                .enumerate()
                .map(|(index, extra)| (Some(index), &extra.output)),
        )
        .filter(|(_, output)| pending.contains(&output.name()))
        .filter_map(|(index, output)| {
            state.output_preference(&output.name())
                .map(|config| (index, output.clone(), config.clone()))
        })
        .collect();
    let pointer = state.prepare_output_moves(configured.iter().filter_map(|(_, output, config)| {
        Some((output, config.position?))
    }));
    let mut changed = false;
    for (index, output, config) in configured {
        let current = output.current_mode();
        let mode = config.mode.and_then(|preference| {
            use crate::backend::Backend;
            let backend = match index {
                None => match &mut state.backend {
                    Backend::Headless(backend) => Some(backend),
                    Backend::Winit(_) => None,
                },
                Some(index) => Some(&mut state.extra_outputs[index].backend),
            };
            let fixed = backend.as_ref().map_or(true, |backend| backend.is_kms());
            let Some(mode) = configured_mode(preference, current, fixed) else {
                tracing::warn!(output = %output.name(), ?preference,
                    "configured mode requires a real backend modeset; preserving current mode");
                return None;
            };
            if Some(mode) == current {
                return None;
            }
            // Only a pure virtual target can be resized here. Allocate before
            // publishing; failure preserves the previous mode and buffer.
            let backend = backend?;
            match backend.prepare_virtual_mode(current, mode) {
                Ok(()) => Some(mode),
                Err(err) => {
                    tracing::warn!(output = %output.name(), %err, "configured virtual mode rejected");
                    None
                }
            }
        });
        let transform = config
            .transform
            .filter(|transform| *transform != output.current_transform());
        let scale = config.scale.map(smithay_scale).filter(|scale| {
            let current = output.current_scale();
            scale.fractional_scale() != current.fractional_scale()
                || scale.integer_scale() != current.integer_scale()
        });
        let position = config.position.map(Into::into).filter(|position| {
            *position != output.current_location()
                || state
                    .space
                    .output_geometry(&output)
                    .is_some_and(|geometry| geometry.loc != *position)
        });
        if mode.is_none() && transform.is_none() && scale.is_none() && position.is_none() {
            continue;
        }
        let mapped = state.space.output_geometry(&output).is_some();
        if mode.is_some() || transform.is_some() || scale.is_some() {
            state.cancel_window_grabs_for_output(&output);
        }
        output.change_current_state(mode, transform, scale, position);
        // Reset damage history against the actual newly accepted geometry.
        // A previous partial-damage region must never address an old target.
        match index {
            None => {
                if let crate::backend::Backend::Headless(backend) = &mut state.backend {
                    backend.reset_damage(&output);
                }
            }
            Some(index) => state.extra_outputs[index].backend.reset_damage(&output),
        }
        if mapped {
            state.space.map_output(&output, output.current_location());
        }
        changed = true;
    }
    if !changed {
        return false;
    }
    state.finish_output_layout(pointer);
    true
}

/// Send provisional scales immediately. Rendering can refine the choice
/// once scanout feedback arrives for the new layout.
pub(crate) fn update_surface_scales(state: &mut crate::state::State) {
    state.space.refresh();
    for window in state.space.elements() {
        let scale = state
            .space
            .outputs_for_element(window)
            .into_iter()
            .map(|output| output.current_scale().fractional_scale())
            .fold(None::<f64>, |max, scale| {
                Some(max.map_or(scale, |max| max.max(scale)))
            })
            .unwrap_or_else(|| state.layout_primary().current_scale().fractional_scale());
        window.with_surfaces(|_, data| {
            with_fractional_scale(data, |fractional| fractional.set_preferred_scale(scale));
        });
    }
    for output in state.space.outputs() {
        let scale = output.current_scale().fractional_scale();
        for layer in layer_map_for_output(output).layers() {
            layer.with_surfaces(|_, data| {
                with_fractional_scale(data, |fractional| fractional.set_preferred_scale(scale));
            });
        }
    }
    for window in &state.unmapped {
        let scale = state.placement_output_for(window).current_scale().fractional_scale();
        window.with_surfaces(|_, data| {
            with_fractional_scale(data, |fractional| fractional.set_preferred_scale(scale));
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use smithay::wayland::compositor::with_states;

    fn raw(name: &str) -> RawOutputConfig {
        RawOutputConfig {
            name: name.into(),
            ..RawOutputConfig::default()
        }
    }

    fn config(name: &str) -> OutputConfig {
        OutputConfig {
            name: name.into(),
            scale: None,
            transform: None,
            position: None,
            mode: None,
            adaptive_sync: None,
        }
    }

    #[test]
    fn modes_parse_dimensions_and_optional_millihertz() {
        for (input, width, height, refresh_mhz) in [
            ("1920x1080", 1920, 1080, None),
            ("2560x1440@144", 2560, 1440, Some(144_000)),
            ("1920x1080@59.94", 1920, 1080, Some(59_940)),
            ("64x64@1", 64, 64, Some(1_000)),
            ("16384x16384@1000", 16384, 16384, Some(1_000_000)),
            ("1920x1080@59.9404", 1920, 1080, Some(59_940)),
        ] {
            assert_eq!(
                parse_mode_preference(input),
                Ok(ModePreference {
                    width,
                    height,
                    refresh_mhz
                }),
                "{input}"
            );
        }
    }

    #[test]
    fn malformed_modes_and_out_of_range_values_are_rejected() {
        for input in [
            "",
            "1920",
            "1920X1080",
            "1920x",
            "x1080",
            "1920x1080x60",
            "1920x1080@",
            "1920x1080@60@60",
            "0x1080",
            "1920x0",
            "63x1080",
            "1920x63",
            "16385x1080",
            "1920x16385",
            "999999999999x1080",
            "-1920x1080",
            "1920x1080@0",
            "1920x1080@0.9999",
            "1920x1080@1000.0001",
            "1920x1080@1001",
            "1920x1080@-60",
            "1920x1080@NaN",
            "1920x1080@inf",
            "1920x1080@-inf",
            "1920x1080@hello",
            "1920x1080\0",
        ] {
            assert!(parse_mode_preference(input).is_err(), "accepted {input:?}");
        }
    }

    #[test]
    fn adaptive_sync_accepts_known_modes_and_rejects_others() {
        for (input, expected) in [("off", AdaptiveSyncMode::Off), ("on", AdaptiveSyncMode::On),
                                  (" Fullscreen ", AdaptiveSyncMode::Fullscreen)] {
            assert_eq!(AdaptiveSyncMode::parse(input), Ok(expected));
        }
        for input in ["", "true", "always", "fullscreen,on"] {
            assert!(AdaptiveSyncMode::parse(input).is_err(), "accepted {input:?}");
        }
        let rejected = parse_output_configs(vec![RawOutputConfig {
            adaptive_sync: Some("maybe".into()), ..raw("DP-1")
        }]);
        assert!(rejected.unwrap_err().contains("adaptive_sync"));
        assert_eq!(AdaptiveSyncMode::default(), AdaptiveSyncMode::Off);
        assert_eq!(parse_output_configs(vec![raw("DP-1")]).unwrap()[0].adaptive_sync, None);
    }

    #[test]
    fn output_preferences_parse_all_fields() {
        let parsed = parse_output_configs(vec![
            RawOutputConfig {
                name: "eDP-1".into(),
                scale: Some(1.5),
                transform: Some("flipped-90".into()),
                position: Some([-1920, 100]),
                mode: Some("1920x1080@59.94".into()),
                adaptive_sync: Some("Fullscreen".into()),
            },
            raw("*"),
        ])
        .unwrap();
        assert_eq!(
            parsed,
            vec![
                OutputConfig {
                    name: "eDP-1".into(),
                    scale: Some(1.5),
                    transform: Some(Transform::Flipped90),
                    position: Some((-1920, 100)),
                    mode: Some(ModePreference {
                        width: 1920,
                        height: 1080,
                        refresh_mhz: Some(59_940)
                    }),
                    adaptive_sync: Some(AdaptiveSyncMode::Fullscreen),
                },
                config("*")
            ]
        );
        assert_eq!(parse_output_configs(Vec::new()).unwrap(), Vec::new());
    }

    #[test]
    fn output_count_limit_is_inclusive() {
        let entries = (0..MAX_OUTPUT_CONFIGS)
            .map(|i| raw(&format!("DP-{i}")))
            .collect();
        assert_eq!(
            parse_output_configs(entries).unwrap().len(),
            MAX_OUTPUT_CONFIGS
        );
        let entries = (0..=MAX_OUTPUT_CONFIGS)
            .map(|i| raw(&format!("DP-{i}")))
            .collect();
        assert!(parse_output_configs(entries).is_err());
    }

    #[test]
    fn empty_nul_and_duplicate_output_names_are_rejected() {
        for name in ["", "  \t\n", "DP-1\0", "\0DP-1"] {
            assert!(parse_output_configs(vec![raw(name)]).is_err(), "{name:?}");
        }
        for name in ["DP-1", "*"] {
            assert!(parse_output_configs(vec![raw(name), raw(name)]).is_err());
        }
        assert!(parse_output_configs(vec![raw("DP-1"), raw("dp-1")]).is_ok());
    }

    #[test]
    fn invalid_scales_are_rejected_and_boundaries_are_accepted() {
        for scale in [
            f64::NAN,
            f64::INFINITY,
            f64::NEG_INFINITY,
            -1.0,
            0.0,
            0.249,
            4.001,
        ] {
            assert!(
                parse_output_configs(vec![RawOutputConfig {
                    scale: Some(scale),
                    ..raw("DP-1")
                }])
                .is_err(),
                "{scale}"
            );
        }
        for scale in [0.25, 1.0, 1.5, 4.0] {
            let parsed = parse_output_configs(vec![RawOutputConfig {
                scale: Some(scale),
                ..raw("DP-1")
            }])
            .unwrap();
            assert_eq!(parsed[0].scale, Some(scale));
        }
    }

    #[test]
    fn positions_are_checked_on_both_axes() {
        for position in [[-65537, 0], [65537, 0], [0, -65537], [0, 65537]] {
            assert!(parse_output_configs(vec![RawOutputConfig {
                position: Some(position),
                ..raw("DP-1")
            }])
            .is_err());
        }
        for position in [[-65536, 65536], [65536, -65536]] {
            let parsed = parse_output_configs(vec![RawOutputConfig {
                position: Some(position),
                ..raw("DP-1")
            }])
            .unwrap();
            assert_eq!(parsed[0].position, Some((position[0], position[1])));
        }
    }

    #[test]
    fn transform_aliases_use_the_shared_parser() {
        for (name, transform) in [
            ("normal", Transform::Normal),
            ("90", Transform::_90),
            ("180", Transform::_180),
            ("270", Transform::_270),
            ("flipped", Transform::Flipped),
            ("flipped-90", Transform::Flipped90),
            ("flipped-180", Transform::Flipped180),
            ("flipped-270", Transform::Flipped270),
        ] {
            let parsed = parse_output_configs(vec![RawOutputConfig {
                transform: Some(name.into()),
                ..raw("DP-1")
            }])
            .unwrap();
            assert_eq!(parsed[0].transform, Some(transform));
        }
        assert!(parse_output_configs(vec![RawOutputConfig {
            transform: Some("45".into()),
            ..raw("DP-1")
        }])
        .is_err());
        assert!(parse_output_configs(vec![RawOutputConfig {
            mode: Some("0x1080".into()),
            ..raw("DP-1")
        }])
        .is_err());
    }

    #[test]
    fn raw_config_rejects_unknown_fields_and_missing_name() {
        assert!(toml::from_str::<RawOutputConfig>("name = 'DP-1'\nscle = 2.0").is_err());
        assert!(toml::from_str::<RawOutputConfig>("scale = 2.0").is_err());
        let parsed: RawOutputConfig = toml::from_str("name = 'DP-1'\nscale = 1.25").unwrap();
        assert_eq!(
            parse_output_configs(vec![parsed]).unwrap()[0].scale,
            Some(1.25)
        );
    }

    #[test]
    fn exact_match_beats_wildcard_in_either_order() {
        for configs in [
            vec![config("*"), config("DP-1")],
            vec![config("DP-1"), config("*")],
        ] {
            assert_eq!(match_display_preference(&configs, "DP-1", None).unwrap().name, "DP-1");
            assert_eq!(match_display_preference(&configs, "eDP-1", None).unwrap().name, "*");
        }
    }

    #[test]
    fn primary_alias_then_connector_then_wildcard_select_one_complete_preference() {
        let configs = [config("*"), config("eDP-1"), config("NATIVE-1")];
        let choose = |len| match_display_preference(&configs[..len], "NATIVE-1", Some("eDP-1")).unwrap().name.as_str();
        assert_eq!(choose(3), "NATIVE-1");
        assert_eq!(choose(2), "eDP-1");
        assert_eq!(choose(1), "*");
        assert!(match_display_preference(&configs[1..2], "NATIVE-1", None).is_none());
    }

    #[test]
    fn unmatched_output_has_no_config() {
        assert!(match_display_preference(&[], "DP-1", None).is_none());
        assert!(match_display_preference(&[config("DP-1")], "dp-1", None).is_none());
    }

    #[test]
    fn smithay_scales_choose_integer_only_near_an_integer() {
        for (scale, expected) in [(1.0, 1), (2.0, 2), (4.0, 4), (2.0000005, 2), (1.9999995, 2)] {
            assert!(matches!(smithay_scale(scale), Scale::Integer(value) if value == expected));
        }
        for scale in [0.25, 1.25, 1.5, 1.999998, 2.000002] {
            assert!(matches!(smithay_scale(scale), Scale::Fractional(value) if value == scale));
        }
    }

    #[test]
    fn output_equality_is_reflexive_for_nan_and_distinguishes_scale_bits() {
        let mut a = config("DP-1");
        a.scale = Some(f64::NAN);
        assert_eq!(a, a.clone());
        let mut b = a.clone();
        b.scale = Some(f64::from_bits(f64::NAN.to_bits() + 1));
        assert_ne!(a, b);
        a.scale = Some(0.0);
        b.scale = Some(-0.0);
        assert_ne!(a, b);
    }

    #[test]
    fn non_native_modes_keep_refresh_unless_explicitly_configured() {
        let current = Some(Mode {
            size: (800, 600).into(),
            refresh: 59_940,
        });
        let preference = ModePreference {
            width: 1920,
            height: 1080,
            refresh_mhz: None,
        };
        assert_eq!(
            configured_mode(preference, current, false),
            Some(Mode {
                size: (1920, 1080).into(),
                refresh: 59_940
            })
        );
        assert_eq!(
            configured_mode(
                ModePreference {
                    refresh_mhz: Some(144_000),
                    ..preference
                },
                current,
                false
            ),
            Some(Mode {
                size: (1920, 1080).into(),
                refresh: 144_000
            })
        );
        assert_eq!(
            configured_mode(preference, None, false),
            Some(Mode {
                size: (1920, 1080).into(),
                refresh: 60_000
            })
        );
    }

    #[test]
    fn native_modes_never_change_size_or_refresh() {
        let current = Some(Mode {
            size: (1920, 1080).into(),
            refresh: 59_940,
        });
        let preference = ModePreference {
            width: 1920,
            height: 1080,
            refresh_mhz: None,
        };
        assert_eq!(configured_mode(preference, current, true), current);
        assert_eq!(
            configured_mode(
                ModePreference {
                    refresh_mhz: Some(59_940),
                    ..preference
                },
                current,
                true
            ),
            current
        );
        assert_eq!(
            configured_mode(
                ModePreference {
                    refresh_mhz: Some(60_000),
                    ..preference
                },
                current,
                true
            ),
            None
        );
        assert_eq!(
            configured_mode(
                ModePreference {
                    width: 2560,
                    ..preference
                },
                current,
                true
            ),
            None
        );
        assert_eq!(configured_mode(preference, None, true), None);
    }

    #[test]
    fn an_output_preference_change_does_not_remap_a_disabled_monitor() {
        let mut server = crate::test_support::TestServer::new();
        let state = &mut server.state;
        let extras = crate::backend::headless::virtual_outputs(&state.output, &[((640, 480), 60_000)]).unwrap();
        state.add_extra_outputs(extras);
        let output = state.extra_outputs[0].output.clone();
        state.take_output_out_of_layout(&output);
        state.config.outputs = vec![OutputConfig {
            scale: Some(2.0),
            position: Some((-320, 0)),
            ..config(&output.name())
        }];
        assert!(apply_output_configs(state));
        assert!(state.space.output_geometry(&output).is_none());
        state.return_output_to_layout(&output);
        let restored = state.output_rect(&output);
        assert_eq!(restored.loc, (-320, 0).into());
        assert_eq!(restored.size, (320, 240).into());
    }

    #[test]
    fn connecting_another_monitor_respects_live_layout_overrides() {
        let mut server = crate::test_support::TestServer::new();
        let state = &mut server.state;
        state.config.outputs = vec![OutputConfig { scale: Some(1.5), ..config("*") }];
        assert!(apply_output_configs(state));
        state.output.change_current_state(None, None, Some(Scale::Integer(2)), None);
        let extras = crate::backend::headless::virtual_outputs(&state.output, &[((640, 480), 60_000)]).unwrap();
        state.add_extra_outputs(extras);
        assert_eq!(state.output.current_scale().fractional_scale(), 2.0);
        assert_eq!(state.extra_outputs[0].output.current_scale().fractional_scale(), 1.5);
    }

    #[test]
    fn connecting_while_locked_applies_only_new_monitor_preferences_on_unlock() {
        use smithay::wayland::session_lock::SessionLockHandler;
        let mut server = crate::test_support::TestServer::new();
        let state = &mut server.state;
        state.config.outputs = vec![OutputConfig { scale: Some(2.0), ..config("*") }];
        state.lock = crate::state::LockState::Locked;
        let extras = crate::backend::headless::virtual_outputs(&state.output, &[((640, 480), 60_000)]).unwrap();
        state.add_extra_outputs(extras);
        let output = state.extra_outputs[0].output.clone();
        assert_eq!(output.current_scale().fractional_scale(), 1.0);
        state.unlock();
        assert_eq!(output.current_scale().fractional_scale(), 2.0);
        assert_eq!(state.output.current_scale().fractional_scale(), 1.0);
        output.change_current_state(None, None, Some(Scale::Integer(1)), None);
        state.lock = crate::state::LockState::Locked;
        state.unlock();
        assert_eq!(output.current_scale().fractional_scale(), 1.0);
    }

    #[test]
    fn swapping_monitors_preserves_window_ownership_pointer_and_restore_geometry() {
        let mut server = crate::test_support::TestServer::new();
        let extras = crate::backend::headless::virtual_outputs(&server.state.output, &[((800, 600), 60_000)]).unwrap();
        server.state.add_extra_outputs(extras);
        let mut client = server.connect();
        let panel = server.window(&mut client, 160, 120);
        let external = server.window(&mut client, 160, 120);
        let state = &mut server.state;
        state.space.map_element(panel.window.clone(), (50, 65), false);
        state.space.map_element(external.window.clone(), (900, 80), false);
        state.set_maximized(&external.window, true);
        server.pointer_motion((100.25, 110.5).into());
        let state = &mut server.state;
        state.config.outputs = vec![
            OutputConfig { position: Some((800, 0)), ..config(&state.output.name()) },
            OutputConfig { position: Some((0, 0)), ..config(&state.extra_outputs[0].output.name()) },
        ];
        assert!(apply_output_configs(state));
        assert_eq!(state.space.element_location(&panel.window), Some((850, 65).into()));
        assert_eq!(state.space.element_location(&external.window), Some((0, 0).into()));
        assert_eq!(state.seat.get_pointer().unwrap().current_location(), (900.25, 110.5).into());
        state.set_maximized(&external.window, false);
        assert_eq!(state.space.element_location(&external.window), Some((100, 80).into()));
    }

    #[test]
    fn moving_an_output_keeps_hidden_and_minimized_windows_on_that_display() {
        let mut server = crate::test_support::TestServer::new();
        let extras = crate::backend::headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)]).unwrap();
        server.state.add_extra_outputs(extras);
        let mut client = server.connect();
        let hidden = server.window(&mut client, 160, 120);
        server.state.space.map_element(hidden.window.clone(), (880, 40), false);
        // Each display shows its own workspace; switch the one that holds the window.
        let display = server.state.extra_outputs[0].output.clone();
        let screen = server.state.screen_of_output(&display);
        assert!(server.state.switch_workspace_on(screen, 2));
        let minimized = server.window(&mut client, 160, 120);
        let state = &mut server.state;
        state.space.map_element(minimized.window.clone(), (900, 130), false);
        state.minimize(&minimized.window);
        state.config.outputs = vec![OutputConfig {
            position: Some((-640, -90)),
            ..config(&state.extra_outputs[0].output.name())
        }];
        assert!(apply_output_configs(state));
        assert!(state.space.element_location(&hidden.window).is_none());
        assert!(state.space.element_location(&minimized.window).is_none());
        state.restore(&minimized.window);
        assert_eq!(state.space.element_location(&minimized.window), Some((-540, 40).into()));
        assert!(state.switch_workspace_on(screen, 1));
        assert_eq!(state.space.element_location(&hidden.window), Some((-560, -50).into()));
    }

    #[test]
    fn applying_configs_updates_both_outputs_and_is_idempotent() {
        let mut server = crate::test_support::TestServer::new();
        let extras = crate::backend::headless::virtual_outputs(
            &server.state.output,
            &[((640, 480), 75_000)],
        )
        .unwrap();
        server.state.add_extra_outputs(extras);
        let primary_name = server.state.output.name();
        server.state.config.outputs = vec![
            OutputConfig {
                scale: Some(1.5),
                transform: Some(Transform::_90),
                position: Some((-100, 200)),
                mode: Some(ModePreference {
                    width: 1024,
                    height: 768,
                    refresh_mhz: None,
                }),
                ..config(&primary_name)
            },
            OutputConfig {
                scale: Some(2.0),
                position: Some((700, 0)),
                ..config("*")
            },
        ];
        server.state.needs_redraw = false;
        assert!(apply_output_configs(&mut server.state));
        let primary = &server.state.output;
        assert_eq!(
            primary.current_mode(),
            Some(Mode {
                size: (1024, 768).into(),
                refresh: 60_000
            })
        );
        assert_eq!(primary.current_scale().fractional_scale(), 1.5);
        assert_eq!(primary.current_transform(), Transform::_90);
        assert_eq!(primary.current_location(), (-100, 200).into());
        assert_eq!(
            server.state.space.output_geometry(primary).unwrap().loc,
            (-100, 200).into()
        );
        let secondary = &server.state.extra_outputs[0].output;
        assert_eq!(secondary.current_scale().fractional_scale(), 2.0);
        assert_eq!(secondary.current_location(), (700, 0).into());
        assert_eq!(
            server.state.space.output_geometry(secondary).unwrap().loc,
            (700, 0).into()
        );
        assert_eq!(secondary.current_mode().unwrap().refresh, 75_000);
        assert!(server.state.needs_redraw);
        server.state.needs_redraw = false;
        assert!(!apply_output_configs(&mut server.state));
        assert!(!server.state.needs_redraw);
    }

    #[test]
    fn virtual_modes_render_and_oversized_requests_preserve_the_previous_mode() {
        let mut server = crate::test_support::TestServer::new();
        let before = server.state.output.current_mode().unwrap();
        server.state.config.outputs = vec![OutputConfig {
            mode: Some(ModePreference {
                width: 960, height: 720, refresh_mhz: Some(75_000),
            }),
            ..config("*")
        }];
        assert!(apply_output_configs(&mut server.state));
        let accepted = server.state.output.current_mode().unwrap();
        assert_eq!(accepted.size, (960, 720).into());
        assert_eq!(accepted.refresh, 75_000);
        assert_ne!(before, accepted);
        server.state.render_frame();
        assert_eq!(server.screenshot_pixels().len(), 960 * 720 * 4);

        // The parser accepts dimensions individually; the actual allocation
        // gate rejects their product before changing any advertised mode.
        server.state.config.outputs[0].mode = Some(ModePreference {
            width: 16384, height: 16384, refresh_mhz: Some(144_000),
        });
        assert!(!apply_output_configs(&mut server.state));
        assert_eq!(server.state.output.current_mode(), Some(accepted));
        server.state.render_frame();
        assert_eq!(server.screenshot_pixels().len(), 960 * 720 * 4);
    }

    #[test]
    fn locked_empty_unmatched_and_unspecified_configs_do_not_change_outputs() {
        let mut server = crate::test_support::TestServer::new();
        server.state.needs_redraw = false;
        assert!(!apply_output_configs(&mut server.state));
        server.state.config.outputs = vec![OutputConfig {
            scale: Some(2.0),
            ..config("unmatched")
        }];
        assert!(!apply_output_configs(&mut server.state));
        server.state.config.outputs = vec![config("*")];
        assert!(!apply_output_configs(&mut server.state));
        server.state.config.outputs[0].scale = Some(2.0);
        server.state.lock = crate::state::LockState::Locked;
        assert!(!apply_output_configs(&mut server.state));
        assert_eq!(server.state.output.current_scale().fractional_scale(), 1.0);
        assert!(!server.state.needs_redraw);
        server.state.lock = crate::state::LockState::Unlocked;
        assert!(apply_output_configs(&mut server.state));
    }

    #[test]
    fn pending_window_uses_its_chosen_monitor_scale_across_reload_and_removal() {
        let mut server = crate::test_support::TestServer::new();
        let extras = crate::backend::headless::virtual_outputs(&server.state.output, &[((800, 600), 60_000)]).unwrap();
        let external = extras[0].output.clone();
        external.change_current_state(None, None, Some(Scale::Integer(2)), None);
        server.state.add_extra_outputs(extras);
        server.pointer_motion((900.0, 100.0).into());
        let mut client = server.connect();
        let qh = client.queue.handle();
        let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
        let _scale = client.watch_scale(&surface);
        server.roundtrip(&mut client);
        assert_eq!(client.last_scale(&surface), Some(120));
        let xdg = client.data.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
        let _role = xdg.get_toplevel(&qh, ());
        surface.commit();
        server.roundtrip(&mut client);
        assert_eq!(client.last_scale(&surface), Some(240));
        let root = server.surface(&client, &surface);
        let preference = || with_states(&root, |states| {
            with_fractional_scale(states, |fractional| fractional.preferred_scale())
        });
        server.pointer_motion((80.0, 80.0).into());
        assert_eq!(server.state.fractional_scale_for_surface(&root), 2.0);
        server.state.config.outputs = vec![OutputConfig {
            scale: Some(1.5), ..config(&external.name())
        }];
        assert!(apply_output_configs(&mut server.state));
        assert_eq!(preference(), Some(1.5));
        server.roundtrip(&mut client);
        assert_eq!(client.last_scale(&surface), Some(180));
        server.state.retire_extra_output(0);
        assert_eq!(preference(), Some(1.0));
        server.roundtrip(&mut client);
        assert_eq!(client.last_scale(&surface), Some(120));
    }

    #[test]
    fn fractional_scale_reaches_spanning_windows_subsurfaces_and_layers() {
        use wayland_protocols_wlr::layer_shell::v1::client::zwlr_layer_shell_v1::Layer;

        let mut server = crate::test_support::TestServer::new();
        let extras = crate::backend::headless::virtual_outputs(
            &server.state.output,
            &[((640, 480), 60_000)],
        )
        .unwrap();
        server.state.add_extra_outputs(extras);
        let mut client = server.connect();
        let window = server.window(&mut client, 100, 80);
        server
            .state
            .space
            .map_element(window.window.clone(), (10, 10), false);
        let qh = client.queue.handle();
        let compositor = client.data.compositor.as_ref().unwrap();
        let child = compositor.create_surface(&qh, ());
        let _subsurface = client.data.subcompositor.as_ref().unwrap().get_subsurface(
            &child,
            &window.surface,
            &qh,
            (),
        );
        let child_buffer = server.buffer(&mut client, 20, 20);
        child.attach(Some(&child_buffer), 0, 0);
        child.commit();
        window.surface.commit();
        let surface = client
            .data
            .compositor
            .as_ref()
            .unwrap()
            .create_surface(&qh, ());
        let layer = client.data.layer_shell.as_ref().unwrap().get_layer_surface(
            &surface,
            None,
            Layer::Overlay,
            "output-scale-test".into(),
            &qh,
            (),
        );
        layer.set_size(100, 20);
        surface.commit();
        server.roundtrip(&mut client);
        let (_, serial, _, _) = client
            .data
            .layer_configures
            .iter()
            .find(|(candidate, _, _, _)| candidate == &layer)
            .unwrap();
        layer.ack_configure(*serial);
        let layer_buffer = server.buffer(&mut client, 100, 20);
        surface.attach(Some(&layer_buffer), 0, 0);
        surface.commit();
        server.roundtrip(&mut client);
        assert_eq!(
            layer_map_for_output(&server.state.output).layers().count(),
            1
        );

        server.state.config.outputs = vec![
            OutputConfig {
                scale: Some(1.5),
                ..config(&server.state.output.name())
            },
            OutputConfig {
                scale: Some(2.0),
                position: Some((0, 0)),
                ..config("*")
            },
        ];
        assert!(apply_output_configs(&mut server.state));
        assert_eq!(
            server.state.space.outputs_for_element(&window.window).len(),
            2
        );
        for surface in [&window.server_surface, &server.surface(&client, &child)] {
            let scale = with_states(surface, |states| {
                with_fractional_scale(states, |fractional| fractional.preferred_scale())
            });
            assert_eq!(scale, Some(2.0));
        }
        let scale = with_states(&server.surface(&client, &surface), |states| {
            with_fractional_scale(states, |fractional| fractional.preferred_scale())
        });
        assert_eq!(scale, Some(1.5));
    }
}
