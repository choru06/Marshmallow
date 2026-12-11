// SPDX-License-Identifier: GPL-3.0-or-later
//! Validated, ordered per-window rules and placement helpers.

use serde::Deserialize;
use smithay::utils::{Logical, Point, Rectangle, Size};

/// Maximum number of `[[window_rule]]` entries in a configuration.
pub const MAX_WINDOW_RULES: usize = 128;

/// All specified predicates must match; exact predicates are case-sensitive.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct WindowMatch {
    pub app_id: Option<String>,
    pub app_id_contains: Option<String>,
    pub title: Option<String>,
    pub title_contains: Option<String>,
}

/// Optional settings merged independently in declaration order.
#[derive(Debug, Clone, Default)]
pub struct RuleEffect {
    pub workspace: Option<u8>,
    pub floating: Option<bool>,
    pub maximized: Option<bool>,
    pub fullscreen: Option<bool>,
    pub center: Option<bool>,
    pub size: Option<(i32, i32)>,
    pub opacity: Option<f32>,
    /// Sticky always-on-top; `Some(true)` also implies floating.
    pub pin: Option<bool>,
    /// Compositor-managed frosted backdrop; `Some(false)` suppresses all blur.
    pub blur: Option<bool>,
    /// Enforced for the matching window over both `[appearance]
    /// decoration_mode` and the client's own xdg-decoration request.
    pub decoration_mode: Option<crate::focus_ring::DecorationPreference>,
}

impl PartialEq for RuleEffect {
    fn eq(&self, other: &Self) -> bool {
        self.workspace == other.workspace
            && self.floating == other.floating
            && self.pin == other.pin
            && self.blur == other.blur
            && self.decoration_mode == other.decoration_mode
            && self.maximized == other.maximized
            && self.fullscreen == other.fullscreen
            && self.center == other.center
            && self.size == other.size
            && self.opacity.map(f32::to_bits) == other.opacity.map(f32::to_bits)
    }
}

impl Eq for RuleEffect {}

/// The initial configure owns one mutually exclusive display mode.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum InitialMode {
    Normal,
    Maximized,
    Fullscreen,
}

impl RuleEffect {
    /// Resolve explicit rules before client requests; false suppresses only
    /// its own mode. A size rule never overwrites fullscreen geometry.
    pub fn initial_mode(&self, client_maximized: bool, client_fullscreen: bool) -> InitialMode {
        if self.is_floating() {
            InitialMode::Normal
        } else if self.wants_fullscreen() {
            InitialMode::Fullscreen
        } else if self.wants_maximized() {
            InitialMode::Maximized
        } else if client_fullscreen && self.fullscreen != Some(false) {
            InitialMode::Fullscreen
        } else if client_maximized && self.maximized != Some(false) {
            InitialMode::Maximized
        } else {
            InitialMode::Normal
        }
    }

    /// Explicit floating (or a pin) takes priority over both fullscreen and maximized.
    pub fn is_floating(&self) -> bool {
        self.floating == Some(true) || self.is_pinned()
    }

    /// A pinned window starts floating and stays above unpinned windows.
    pub fn is_pinned(&self) -> bool {
        self.pin == Some(true)
    }

    /// Fullscreen takes priority over maximized, unless floating is requested.
    pub fn wants_fullscreen(&self) -> bool {
        !self.is_floating() && self.fullscreen == Some(true)
    }

    /// Maximize only when neither floating nor fullscreen takes priority.
    pub fn wants_maximized(&self) -> bool {
        !self.is_floating() && self.fullscreen != Some(true) && self.maximized == Some(true)
    }
}

/// A validated matcher and the settings it contributes.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct WindowRule {
    pub matcher: WindowMatch,
    pub effect: RuleEffect,
}

/// TOML representation; validation is performed by [`parse_window_rules`].
#[derive(Debug, Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RawWindowRule {
    pub app_id: Option<String>,
    pub app_id_contains: Option<String>,
    pub title: Option<String>,
    pub title_contains: Option<String>,
    pub workspace: Option<u8>,
    pub floating: Option<bool>,
    pub maximized: Option<bool>,
    pub fullscreen: Option<bool>,
    pub center: Option<bool>,
    pub size: Option<[i32; 2]>,
    pub opacity: Option<f32>,
    pub pin: Option<bool>,
    pub blur: Option<bool>,
    pub decoration_mode: Option<String>,
}

/// Validate rules atomically, reporting the one-based entry and invalid field.
///
/// # Errors
/// Rejects excessive rule counts, empty matchers/effects, invalid match strings,
/// out-of-range settings, and mutually exclusive modes within a single rule.
pub fn parse_window_rules(raw: Vec<RawWindowRule>) -> Result<Vec<WindowRule>, String> {
    if raw.len() > MAX_WINDOW_RULES {
        return Err(format!(
            "window_rule accepts at most {MAX_WINDOW_RULES} entries"
        ));
    }
    raw.into_iter()
        .enumerate()
        .map(|(index, raw)| {
            let error = |reason: &str| format!("window_rule[{}]: {reason}", index + 1);
            let fields = [
                ("app_id", raw.app_id.as_deref()),
                ("app_id_contains", raw.app_id_contains.as_deref()),
                ("title", raw.title.as_deref()),
                ("title_contains", raw.title_contains.as_deref()),
            ];
            if fields.iter().all(|(_, value)| value.is_none()) {
                return Err(error("at least one match criterion is required"));
            }
            for (field, value) in fields {
                if value.is_some_and(|value| value.is_empty() || value.contains('\0')) {
                    return Err(error(&format!(
                        "{field} must be non-empty and contain no NUL characters"
                    )));
                }
            }
            if raw.workspace.is_none()
                && raw.floating.is_none()
                && raw.maximized.is_none()
                && raw.fullscreen.is_none()
                && raw.center.is_none()
                && raw.size.is_none()
                && raw.opacity.is_none()
                && raw.pin.is_none()
                && raw.blur.is_none()
                && raw.decoration_mode.is_none()
            {
                return Err(error("at least one effect field is required"));
            }
            if raw.workspace.is_some_and(|value| !(1..=9).contains(&value)) {
                return Err(error("workspace must be in 1..=9"));
            }
            if raw
                .size
                .is_some_and(|size| size.iter().any(|value| !(64..=16384).contains(value)))
            {
                return Err(error("size dimensions must each be in 64..=16384"));
            }
            if raw
                .opacity
                .is_some_and(|value| !value.is_finite() || !(0.1..=1.0).contains(&value))
            {
                return Err(error("opacity must be finite and in 0.1..=1.0"));
            }
            if raw.maximized == Some(true) && raw.fullscreen == Some(true) {
                return Err(error("maximized = true conflicts with fullscreen = true"));
            }
            if raw.floating == Some(true) && raw.maximized == Some(true) {
                return Err(error("floating = true conflicts with maximized = true"));
            }
            if raw.pin == Some(true) && raw.maximized == Some(true) {
                return Err(error("pin = true conflicts with maximized = true"));
            }
            if raw.pin == Some(true) && raw.floating == Some(false) {
                return Err(error("pin = true conflicts with floating = false"));
            }
            let decoration_mode = raw
                .decoration_mode
                .as_deref()
                .map(|mode| {
                    crate::focus_ring::DecorationPreference::parse(mode)
                        .ok_or_else(|| error("decoration_mode must be client, server, force-client or force-server"))
                })
                .transpose()?;
            Ok(WindowRule {
                matcher: WindowMatch {
                    app_id: raw.app_id,
                    app_id_contains: raw.app_id_contains,
                    title: raw.title,
                    title_contains: raw.title_contains,
                },
                effect: RuleEffect {
                    workspace: raw.workspace,
                    floating: raw.floating,
                    maximized: raw.maximized,
                    fullscreen: raw.fullscreen,
                    center: raw.center,
                    size: raw.size.map(|[width, height]| (width, height)),
                    opacity: raw.opacity,
                    pin: raw.pin,
                    blur: raw.blur,
                    decoration_mode,
                },
            })
        })
        .collect()
}

/// Merge every matching rule, overriding only fields explicitly set later.
///
/// Substring predicates compare Unicode lowercase strings (not full case folding).
/// Missing metadata fails only predicates that require that metadata. Use the
/// mode helpers on the result to resolve modes accumulated across rules.
pub fn evaluate_rules(
    rules: &[WindowRule],
    app_id: Option<&str>,
    title: Option<&str>,
) -> RuleEffect {
    let mut effect = RuleEffect::default();
    for rule in rules {
        let matcher = &rule.matcher;
        if matches_metadata(
            matcher.app_id.as_deref(),
            matcher.app_id_contains.as_deref(),
            app_id,
        ) && matches_metadata(
            matcher.title.as_deref(),
            matcher.title_contains.as_deref(),
            title,
        ) {
            effect.workspace = rule.effect.workspace.or(effect.workspace);
            effect.floating = rule.effect.floating.or(effect.floating);
            effect.maximized = rule.effect.maximized.or(effect.maximized);
            effect.fullscreen = rule.effect.fullscreen.or(effect.fullscreen);
            effect.center = rule.effect.center.or(effect.center);
            effect.size = rule.effect.size.or(effect.size);
            effect.opacity = rule.effect.opacity.or(effect.opacity);
            effect.pin = rule.effect.pin.or(effect.pin);
            effect.blur = rule.effect.blur.or(effect.blur);
            effect.decoration_mode = rule.effect.decoration_mode.or(effect.decoration_mode);
        }
    }
    effect
}

fn matches_metadata(exact: Option<&str>, contains: Option<&str>, value: Option<&str>) -> bool {
    if exact.is_none() && contains.is_none() {
        return true;
    }
    let Some(value) = value else {
        return false;
    };
    exact.map_or(true, |expected| value == expected)
        && contains.map_or(true, |needle| {
            value.to_lowercase().contains(&needle.to_lowercase())
        })
}

/// Center a window, keeping its top-left at or after the usable area's origin.
/// Oversized windows align to the usable origin on each overflowing axis.
pub fn compute_centered_origin(
    usable: Rectangle<i32, Logical>,
    size: Size<i32, Logical>,
) -> Point<i32, Logical> {
    let x = usable
        .loc
        .x
        .saturating_add(usable.size.w.saturating_sub(size.w).max(0) / 2);
    let y = usable
        .loc
        .y
        .saturating_add(usable.size.h.saturating_sub(size.h).max(0) / 2);
    (x, y).into()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn valid_raw() -> RawWindowRule {
        RawWindowRule {
            app_id: Some("org.example.Editor".into()),
            workspace: Some(2),
            ..RawWindowRule::default()
        }
    }

    fn effect(raw: RawWindowRule, app_id: Option<&str>, title: Option<&str>) -> RuleEffect {
        evaluate_rules(
            &parse_window_rules(vec![raw]).expect("valid rule"),
            app_id,
            title,
        )
    }

    #[test]
    fn initial_modes_resolve_client_requests_and_explicit_true_false() {
        use InitialMode::*;
        for client_maximized in [false, true] {
            for client_fullscreen in [false, true] {
                for floating in [None, Some(false), Some(true)] {
                    for maximized in [None, Some(false), Some(true)] {
                        for fullscreen in [None, Some(false), Some(true)] {
                            let effect = RuleEffect { floating, maximized, fullscreen, ..RuleEffect::default() };
                            let expected = if floating == Some(true) { Normal }
                                else if fullscreen == Some(true) { Fullscreen }
                                else if maximized == Some(true) { Maximized }
                                else if client_fullscreen && fullscreen != Some(false) { Fullscreen }
                                else if client_maximized && maximized != Some(false) { Maximized }
                                else { Normal };
                            assert_eq!(effect.initial_mode(client_maximized, client_fullscreen), expected);
                        }
                    }
                }
            }
        }
    }

    #[test]
    fn parses_blur_and_decoration_mode_and_rejects_unknown_mode() {
        use crate::focus_ring::DecorationPreference as D;
        for (text, expected) in [("server", D::Server), ("SSD", D::Server), ("client", D::Client), ("csd", D::Client), ("force-server", D::ForceServer), ("force-client", D::ForceClient)] {
            let e = effect(
                RawWindowRule { app_id: Some("kitty".into()), blur: Some(true), decoration_mode: Some(text.into()), ..RawWindowRule::default() },
                Some("kitty"), None,
            );
            assert_eq!(e.blur, Some(true));
            assert_eq!(e.decoration_mode, Some(expected));
        }
        assert_eq!(effect(RawWindowRule { blur: Some(false), ..valid_raw() }, Some("org.example.Editor"), None).blur, Some(false));
        let error = parse_window_rules(vec![RawWindowRule { decoration_mode: Some("both".into()), ..valid_raw() }])
            .expect_err("unknown mode");
        assert!(error.contains("window_rule[1]") && error.contains("decoration_mode must be client, server, force-client or force-server"), "{error}");
        assert!(parse_window_rules(vec![RawWindowRule { app_id: Some("a".into()), blur: Some(true), ..RawWindowRule::default() }]).is_ok());
        assert!(parse_window_rules(vec![RawWindowRule { app_id: Some("a".into()), decoration_mode: Some("server".into()), ..RawWindowRule::default() }]).is_ok());
    }

    #[test]
    fn later_rules_override_blur_and_decoration_mode_independently() {
        use crate::focus_ring::DecorationPreference as D;
        let rules = parse_window_rules(vec![
            RawWindowRule { app_id: Some("kitty".into()), blur: Some(true), decoration_mode: Some("server".into()), ..RawWindowRule::default() },
            RawWindowRule { app_id_contains: Some("KIT".into()), blur: Some(false), ..RawWindowRule::default() },
            RawWindowRule { title: Some("other".into()), decoration_mode: Some("client".into()), ..RawWindowRule::default() },
        ]).unwrap();
        let e = evaluate_rules(&rules, Some("kitty"), Some("t"));
        assert_eq!((e.blur, e.decoration_mode), (Some(false), Some(D::Server)));
        let e = evaluate_rules(&rules, Some("kitty"), Some("other"));
        assert_eq!((e.blur, e.decoration_mode), (Some(false), Some(D::Client)));
        let e = evaluate_rules(&rules, Some("foot"), None);
        assert_eq!((e.blur, e.decoration_mode), (None, None));
    }

    #[test]
    fn rejects_empty_matcher() {
        assert!(parse_window_rules(vec![RawWindowRule {
            workspace: Some(2),
            ..RawWindowRule::default()
        }])
        .is_err());
    }

    #[test]
    fn rejects_empty_effect() {
        assert!(parse_window_rules(vec![RawWindowRule {
            app_id: Some("editor".into()),
            ..RawWindowRule::default()
        }])
        .is_err());
    }

    #[test]
    fn rejects_empty_and_nul_strings_in_every_match_field() {
        for value in ["", "bad\0value"] {
            for field in 0..4 {
                let mut raw = valid_raw();
                match field {
                    0 => raw.app_id = Some(value.into()),
                    1 => raw.app_id_contains = Some(value.into()),
                    2 => raw.title = Some(value.into()),
                    _ => raw.title_contains = Some(value.into()),
                }
                assert!(
                    parse_window_rules(vec![raw]).is_err(),
                    "field {field}: {value:?}"
                );
            }
        }
    }

    #[test]
    fn rejects_workspaces_outside_one_through_nine() {
        for workspace in [0, 10, u8::MAX] {
            assert!(
                parse_window_rules(vec![RawWindowRule {
                    workspace: Some(workspace),
                    ..valid_raw()
                }])
                .is_err(),
                "workspace {workspace}"
            );
        }
    }

    #[test]
    fn rejects_invalid_size_on_either_axis() {
        for size in [
            [63, 64],
            [64, 63],
            [16385, 64],
            [64, 16385],
            [-1, 100],
            [100, 0],
        ] {
            assert!(
                parse_window_rules(vec![RawWindowRule {
                    size: Some(size),
                    ..valid_raw()
                }])
                .is_err(),
                "size {size:?}"
            );
        }
    }

    #[test]
    fn rejects_non_finite_and_out_of_range_opacity() {
        for opacity in [f32::NAN, f32::INFINITY, f32::NEG_INFINITY, 0.0, 0.099, 1.5] {
            assert!(
                parse_window_rules(vec![RawWindowRule {
                    opacity: Some(opacity),
                    ..valid_raw()
                }])
                .is_err(),
                "opacity {opacity}"
            );
        }
    }

    #[test]
    fn accepts_inclusive_numeric_boundaries() {
        for (workspace, size, opacity) in [(1, [64, 16384], 0.1), (9, [16384, 64], 1.0)] {
            let rules = parse_window_rules(vec![RawWindowRule {
                workspace: Some(workspace),
                size: Some(size),
                opacity: Some(opacity),
                ..valid_raw()
            }])
            .expect("inclusive bounds");
            assert_eq!(rules[0].effect.workspace, Some(workspace));
            assert_eq!(rules[0].effect.size, Some((size[0], size[1])));
            assert_eq!(rules[0].effect.opacity, Some(opacity));
        }
    }

    #[test]
    fn accepts_empty_rule_list_and_at_most_128_rules() {
        assert!(parse_window_rules(Vec::new()).expect("no rules").is_empty());
        assert_eq!(
            parse_window_rules((0..128).map(|_| valid_raw()).collect())
                .expect("128 rules")
                .len(),
            128
        );
        assert!(parse_window_rules((0..129).map(|_| valid_raw()).collect()).is_err());
    }

    #[test]
    fn rejects_conflicting_true_modes_in_one_rule() {
        for floating in [false, true] {
            assert!(parse_window_rules(vec![RawWindowRule {
                floating: Some(floating),
                maximized: Some(true),
                fullscreen: Some(!floating),
                ..valid_raw()
            }])
            .is_err());
        }
    }

    #[test]
    fn accepts_false_as_an_effect_and_as_a_non_conflicting_mode() {
        for field in 0..4 {
            let mut raw = RawWindowRule {
                app_id: Some("editor".into()),
                ..RawWindowRule::default()
            };
            match field {
                0 => raw.floating = Some(false),
                1 => raw.maximized = Some(false),
                2 => raw.fullscreen = Some(false),
                _ => raw.center = Some(false),
            }
            assert!(parse_window_rules(vec![raw]).is_ok());
        }
        assert!(parse_window_rules(vec![RawWindowRule {
            floating: Some(false),
            maximized: Some(true),
            fullscreen: Some(false),
            ..valid_raw()
        }])
        .is_ok());
    }

    #[test]
    fn errors_identify_the_one_based_rule_and_field() {
        let error = parse_window_rules(vec![
            valid_raw(),
            RawWindowRule {
                workspace: Some(0),
                ..valid_raw()
            },
        ])
        .expect_err("invalid second entry");
        assert!(error.contains("window_rule[2]"), "{error}");
        assert!(error.contains("workspace"), "{error}");
    }

    #[test]
    fn deserializes_toml_rules_and_rejects_unknown_fields() {
        let raw: RawWindowRule =
            toml::from_str("app_id = 'editor'\nsize = [640, 480]\nopacity = 0.5\ncenter = false")
                .expect("TOML rule");
        let actual = effect(raw, Some("editor"), None);
        assert_eq!(actual.size, Some((640, 480)));
        assert_eq!(actual.opacity, Some(0.5));
        assert_eq!(actual.center, Some(false));
        assert!(toml::from_str::<RawWindowRule>(
            "app_id = 'editor'\nfloating = true\nbogus = true"
        )
        .is_err());
    }

    #[test]
    fn exact_app_id_and_title_are_case_sensitive() {
        let rules = parse_window_rules(vec![RawWindowRule {
            title: Some("Read Me".into()),
            ..valid_raw()
        }])
        .expect("exact rule");
        assert_eq!(
            evaluate_rules(&rules, Some("org.example.Editor"), Some("Read Me")).workspace,
            Some(2)
        );
        assert_eq!(
            evaluate_rules(&rules, Some("org.example.editor"), Some("Read Me")),
            RuleEffect::default()
        );
        assert_eq!(
            evaluate_rules(&rules, Some("org.example.Editor"), Some("read me")),
            RuleEffect::default()
        );
        assert_eq!(
            evaluate_rules(&rules, Some("prefix.org.example.Editor"), Some("Read Me")),
            RuleEffect::default()
        );
    }

    #[test]
    fn substring_matching_lowercases_both_ascii_and_utf8() {
        let raw = RawWindowRule {
            app_id_contains: Some("ÉDItEUR".into()),
            title_contains: Some("ÖFFNEN".into()),
            workspace: Some(3),
            ..RawWindowRule::default()
        };
        assert_eq!(
            effect(
                raw,
                Some("org.example.éditeur"),
                Some("Datei öffnen — 한글")
            )
            .workspace,
            Some(3)
        );
    }

    #[test]
    fn all_four_predicates_are_required() {
        let rules = parse_window_rules(vec![RawWindowRule {
            app_id_contains: Some("EXAMPLE".into()),
            title: Some("README".into()),
            title_contains: Some("read".into()),
            ..valid_raw()
        }])
        .expect("AND rule");
        assert_eq!(
            evaluate_rules(&rules, Some("org.example.Editor"), Some("README")).workspace,
            Some(2)
        );
        for (app_id, title) in [
            ("org.other.Editor", "README"),
            ("org.example.Editor", "readme"),
        ] {
            assert_eq!(
                evaluate_rules(&rules, Some(app_id), Some(title)),
                RuleEffect::default()
            );
        }
        let impossible = parse_window_rules(vec![RawWindowRule {
            app_id_contains: Some("browser".into()),
            ..valid_raw()
        }])
        .expect("valid but unsatisfiable matcher");
        assert_eq!(
            evaluate_rules(&impossible, Some("org.example.Editor"), Some("README")),
            RuleEffect::default()
        );
        let impossible = parse_window_rules(vec![RawWindowRule {
            title: Some("README".into()),
            title_contains: Some("other".into()),
            ..valid_raw()
        }])
        .expect("valid but unsatisfiable title matcher");
        assert_eq!(
            evaluate_rules(&impossible, Some("org.example.Editor"), Some("README")),
            RuleEffect::default()
        );
    }

    #[test]
    fn missing_required_metadata_never_matches() {
        for field in 0..4 {
            let mut raw = RawWindowRule {
                workspace: Some(2),
                ..RawWindowRule::default()
            };
            match field {
                0 => raw.app_id = Some("editor".into()),
                1 => raw.app_id_contains = Some("editor".into()),
                2 => raw.title = Some("editor".into()),
                _ => raw.title_contains = Some("editor".into()),
            }
            let rules = parse_window_rules(vec![raw]).expect("metadata matcher");
            assert_eq!(evaluate_rules(&rules, None, None), RuleEffect::default());
            let (app_id, title) = if field < 2 {
                (Some("editor"), None)
            } else {
                (None, Some("editor"))
            };
            assert_eq!(evaluate_rules(&rules, app_id, title).workspace, Some(2));
        }
    }

    #[test]
    fn later_matching_rules_override_all_specified_fields_and_skip_non_matches() {
        let rules = parse_window_rules(vec![
            RawWindowRule {
                floating: Some(true),
                maximized: Some(false),
                fullscreen: Some(false),
                center: Some(true),
                size: Some([800, 600]),
                opacity: Some(0.8),
                ..valid_raw()
            },
            RawWindowRule {
                workspace: Some(4),
                floating: Some(false),
                maximized: Some(true),
                center: Some(false),
                size: Some([640, 480]),
                opacity: Some(0.6),
                ..valid_raw()
            },
            RawWindowRule {
                app_id: Some("other".into()),
                workspace: Some(9),
                ..RawWindowRule::default()
            },
        ])
        .expect("ordered rules");
        assert_eq!(
            evaluate_rules(&rules, Some("org.example.Editor"), None),
            RuleEffect {
                workspace: Some(4),
                floating: Some(false),
                maximized: Some(true),
                fullscreen: Some(false),
                center: Some(false),
                size: Some((640, 480)),
                opacity: Some(0.6),
                pin: None,
                blur: None,
                decoration_mode: None,
            }
        );
    }

    #[test]
    fn later_rules_preserve_untouched_fields_and_can_override_fullscreen() {
        let rules = parse_window_rules(vec![
            RawWindowRule {
                center: Some(true),
                size: Some([800, 600]),
                opacity: Some(0.8),
                ..valid_raw()
            },
            RawWindowRule {
                app_id: Some("org.example.Editor".into()),
                fullscreen: Some(true),
                ..RawWindowRule::default()
            },
            RawWindowRule {
                app_id: Some("org.example.Editor".into()),
                fullscreen: Some(false),
                ..RawWindowRule::default()
            },
        ])
        .expect("independent fields");
        assert_eq!(
            evaluate_rules(&rules, Some("org.example.Editor"), None),
            RuleEffect {
                workspace: Some(2),
                center: Some(true),
                size: Some((800, 600)),
                opacity: Some(0.8),
                fullscreen: Some(false),
                ..RuleEffect::default()
            }
        );
        assert_eq!(
            evaluate_rules(&rules, Some("other"), None),
            RuleEffect::default()
        );
        assert_eq!(evaluate_rules(&[], None, None), RuleEffect::default());
    }

    #[test]
    fn merged_modes_resolve_floating_then_fullscreen_then_maximized() {
        let rules = parse_window_rules(vec![
            RawWindowRule {
                maximized: Some(true),
                ..valid_raw()
            },
            RawWindowRule {
                fullscreen: Some(true),
                ..valid_raw()
            },
            RawWindowRule {
                floating: Some(true),
                ..valid_raw()
            },
            RawWindowRule {
                floating: Some(false),
                ..valid_raw()
            },
            RawWindowRule {
                fullscreen: Some(false),
                ..valid_raw()
            },
        ])
        .expect("conflicts across rules are resolved by helpers");
        for (count, expected) in [
            (0, (false, false, false)),
            (1, (false, false, true)),
            (2, (false, true, false)),
            (3, (true, false, false)),
            (4, (false, true, false)),
            (5, (false, false, true)),
        ] {
            let effect = evaluate_rules(&rules[..count], Some("org.example.Editor"), None);
            assert_eq!(
                (
                    effect.is_floating(),
                    effect.wants_fullscreen(),
                    effect.wants_maximized()
                ),
                expected
            );
        }
    }

    #[test]
    fn pin_rule_implies_floating_and_pinned() {
        let result = effect(
            RawWindowRule { pin: Some(true), ..valid_raw() },
            Some("org.example.Editor"),
            None,
        );
        assert!(result.is_pinned());
        assert!(result.is_floating());
        let fullscreen = effect(
            RawWindowRule { pin: Some(true), fullscreen: Some(true), ..valid_raw() },
            Some("org.example.Editor"),
            None,
        );
        assert!(!fullscreen.wants_fullscreen());
        // `pin` alone is a valid effect.
        assert!(parse_window_rules(vec![RawWindowRule {
            app_id: Some("x".into()),
            pin: Some(true),
            ..RawWindowRule::default()
        }])
        .is_ok());
    }

    #[test]
    fn pin_rule_rejects_conflicting_modes() {
        for raw in [
            RawWindowRule { pin: Some(true), maximized: Some(true), ..valid_raw() },
            RawWindowRule { pin: Some(true), floating: Some(false), ..valid_raw() },
        ] {
            assert!(parse_window_rules(vec![raw]).is_err());
        }
        assert!(!effect(
            RawWindowRule { pin: Some(false), ..valid_raw() },
            Some("org.example.Editor"),
            None,
        )
        .is_pinned());
    }

    #[test]
    fn effect_equality_compares_opacity_bits_and_remains_reflexive_for_nan() {
        fn assert_eq_trait<T: Eq>() {}
        assert_eq_trait::<WindowRule>();
        let nan = RuleEffect {
            opacity: Some(f32::from_bits(0x7fc0_0001)),
            ..RuleEffect::default()
        };
        assert_eq!(nan, nan.clone());
        assert_ne!(
            nan,
            RuleEffect {
                opacity: Some(f32::from_bits(0x7fc0_0002)),
                ..nan.clone()
            }
        );
        assert_ne!(
            RuleEffect {
                opacity: Some(0.0),
                ..RuleEffect::default()
            },
            RuleEffect {
                opacity: Some(-0.0),
                ..RuleEffect::default()
            }
        );
        assert_ne!(
            RuleEffect::default(),
            RuleEffect {
                opacity: Some(0.0),
                ..RuleEffect::default()
            }
        );
    }

    #[test]
    fn centers_normal_window_relative_to_usable_origin() {
        let usable = Rectangle::new((100, 50).into(), (1000, 800).into());
        assert_eq!(
            compute_centered_origin(usable, (400, 200).into()),
            (400, 350).into()
        );
        let negative = Rectangle::new((-1000, -800).into(), (1000, 800).into());
        assert_eq!(
            compute_centered_origin(negative, (400, 200).into()),
            (-700, -500).into()
        );
    }

    #[test]
    fn clamps_oversized_windows_independently_on_each_axis() {
        let usable = Rectangle::new((100, 50).into(), (1000, 800).into());
        for (size, expected) in [
            ((1200, 1000), (100, 50)),
            ((1200, 200), (100, 350)),
            ((400, 1000), (400, 50)),
            ((1000, 800), (100, 50)),
        ] {
            assert_eq!(
                compute_centered_origin(usable, size.into()),
                expected.into()
            );
        }
    }

    #[test]
    fn centered_origin_does_not_overflow_at_integer_boundaries() {
        let usable = Rectangle::new((i32::MAX - 1, i32::MAX - 1).into(), (1000, 800).into());
        assert_eq!(
            compute_centered_origin(usable, (64, 64).into()),
            (i32::MAX, i32::MAX).into()
        );
        let usable = Rectangle::new((i32::MIN, i32::MIN).into(), (64, 64).into());
        assert_eq!(
            compute_centered_origin(usable, (i32::MAX, i32::MAX).into()),
            usable.loc
        );
    }
}
