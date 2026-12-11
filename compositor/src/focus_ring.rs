// SPDX-License-Identifier: GPL-3.0-or-later
//! Marshmallow focus ring: `[appearance]` configuration, non-overlapping
//! four-bar frame geometry and damage-tracked solid-colour render elements.
//!
//! The ring is drawn *outside* the window rectangle and its four bars never
//! overlap each other, so translucent colours never double-blend at corners
//! and application content is never covered.

use std::cell::Cell;
use std::path::PathBuf;

use crate::wallpaper::WallpaperMode;

use serde::Deserialize;
use smithay::{
    backend::renderer::{
        element::{solid::SolidColorRenderElement, Id, Kind},
        utils::CommitCounter,
        Color32F,
    },
    utils::{Logical, Rectangle, Scale},
};

pub const MAX_RING_WIDTH: i32 = 16;
pub const MAX_RING_GAP: i32 = 16;
/// `#F4B6C2` Marshmallow strawberry cream.
pub const DEFAULT_ACTIVE_COLOR: [f32; 4] = [0.956_862_75, 0.713_725_5, 0.760_784_3, 1.0];
/// `#4A3B52A6` soft muted plum.
pub const DEFAULT_INACTIVE_COLOR: [f32; 4] = [0.290_196_1, 0.231_372_55, 0.321_568_64, 166.0 / 255.0];
/// Number of inactive windows that get a stable ring identity.
pub const MAX_INACTIVE_SLOTS: usize = 16;
/// Default desktop backdrop `#1F1A24` (matches existing `CLEAR_COLOR`).
pub const DEFAULT_BACKGROUND_COLOR: [f32; 4] = [0.12, 0.10, 0.14, 1.0];
/// Inactive windows are drawn fully opaque unless configured otherwise.
pub const DEFAULT_INACTIVE_OPACITY: f32 = 1.0;
/// Lowest accepted inactive-window opacity.
pub const MIN_INACTIVE_OPACITY: f32 = 0.2;
pub const MAX_CORNER_RADIUS: i32 = 32;
pub const DEFAULT_CORNER_RADIUS: i32 = 12;
pub const MAX_SHADOW_RADIUS: i32 = 64;
pub const DEFAULT_SHADOW_RADIUS: i32 = 24;
pub const MAX_SHADOW_OFFSET_Y: i32 = 32;
pub const DEFAULT_SHADOW_OFFSET_Y: i32 = 8;
pub const MAX_SHADOW_OPACITY: f32 = 0.8;
pub const DEFAULT_SHADOW_OPACITY: f32 = 0.24;
/// `#231820` warm Marshmallow espresso-plum; softer than pure black.
pub const DEFAULT_SHADOW_COLOR: [f32; 4] = [0.137_254_9, 0.094_117_65, 0.125_490_2, 1.0];

/// Which side draws window decorations when a client negotiates xdg-decoration.
///
/// `Client`/`Server` are the compositor's preference: they answer a client
/// that has not asked for a mode (or has unset it), and an explicit
/// `set_mode` from the client wins. `ForceClient`/`ForceServer` ignore the
/// client's request. A matching `[[window_rule]] decoration_mode` is always
/// enforced for that window, whichever spelling it uses.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub enum DecorationPreference {
    #[default]
    Client,
    Server,
    ForceClient,
    ForceServer,
}

impl DecorationPreference {
    /// Accepts `client`/`csd`, `server`/`ssd`, `force-client`/`force-csd` and
    /// `force-server`/`force-ssd` (ASCII case-insensitive, `_` for `-`).
    pub fn parse(value: &str) -> Option<Self> {
        match value.to_ascii_lowercase().replace('_', "-").as_str() {
            "client" | "csd" => Some(Self::Client),
            "server" | "ssd" => Some(Self::Server),
            "force-client" | "force-csd" => Some(Self::ForceClient),
            "force-server" | "force-ssd" => Some(Self::ForceServer),
            _ => None,
        }
    }

    /// Whether this preference, taken on its own, picks server-side decorations.
    pub fn server_side(self) -> bool {
        matches!(self, Self::Server | Self::ForceServer)
    }

    /// Whether the client's own request is ignored.
    pub fn forced(self) -> bool {
        matches!(self, Self::ForceClient | Self::ForceServer)
    }

    /// Server-side decorations for one toplevel? `rule` is the matching
    /// window rule (always enforced), `global` is `[appearance]
    /// decoration_mode`, and `requested_server` is the client's last
    /// `set_mode` (`None` before it asks or after `unset_mode`).
    pub fn resolve_server_side(rule: Option<Self>, global: Self, requested_server: Option<bool>) -> bool {
        if let Some(rule) = rule {
            return rule.server_side();
        }
        if global.forced() {
            return global.server_side();
        }
        requested_server.unwrap_or_else(|| global.server_side())
    }
}

pub const DEFAULT_MODAL_DIM_STRENGTH: f32 = 0.28;
pub const MAX_MODAL_DIM_STRENGTH: f32 = 0.7;

/// Validated `[appearance]` settings.
#[derive(Debug, Clone)]
pub struct AppearanceConfig {
    pub focus_ring_width: i32,
    pub focus_ring_gap: i32,
    pub focus_ring_color: [f32; 4],
    pub inactive_border_color: [f32; 4],
    /// Desktop backdrop colour; always opaque (alpha is forced to 1.0).
    pub background_color: [f32; 4],
    /// Opacity multiplier for inactive windows, `MIN_INACTIVE_OPACITY..=1.0`.
    pub inactive_opacity: f32,
    /// Enable backdrop blur for translucent surfaces.
    pub blur_enabled: bool,
    /// Blur radius, clamped to `0..=32`.
    pub blur_radius: u8,
    /// Blur pass count, clamped to `1..=6`.
    pub blur_passes: u8,
    /// Finite noise amount, clamped to `0.0..=0.10`.
    pub blur_noise: f32,
    /// Finite saturation multiplier, clamped to `0.5..=1.6`.
    pub blur_saturation: f32,
    /// Finite brightness multiplier, clamped to `0.7..=1.3`.
    pub blur_brightness: f32,
    /// Also allow backdrop blur for layer-shell surfaces.
    pub blur_layer_surfaces: bool,
    pub wallpaper: Option<PathBuf>,
    pub wallpaper_mode: WallpaperMode,
    pub inner_gap: i32,
    pub outer_gap: i32,
    pub decoration_mode: DecorationPreference,
    /// Window corner radius in logical px, `0..=32`; 0 keeps square 4-bar rings.
    pub corner_radius: i32,
    pub shadow_enabled: bool,
    /// Active-window shadow blur radius, `0..=64`.
    pub shadow_radius: i32,
    /// Downward shift of the diffuse shadow layer, `-32..=32`.
    pub shadow_offset_y: i32,
    /// Peak shadow opacity, `0.0..=0.8`.
    pub shadow_opacity: f32,
    pub shadow_color: [f32; 4],
    /// Dim a parented modal's parent window while the modal has focus.
    pub dim_behind_modal: bool,
    /// Scrim opacity over the parent, `0.0..=MAX_MODAL_DIM_STRENGTH`.
    pub modal_dim_strength: f32,
}

impl Default for AppearanceConfig {
    fn default() -> Self {
        Self {
            focus_ring_width: 2,
            focus_ring_gap: 0,
            focus_ring_color: DEFAULT_ACTIVE_COLOR,
            inactive_border_color: DEFAULT_INACTIVE_COLOR,
            background_color: DEFAULT_BACKGROUND_COLOR,
            inactive_opacity: DEFAULT_INACTIVE_OPACITY,
            blur_enabled: true,
            blur_radius: 12,
            blur_passes: 3,
            blur_noise: 0.02,
            blur_saturation: 1.12,
            blur_brightness: 1.04,
            blur_layer_surfaces: true,
            wallpaper: None,
            wallpaper_mode: WallpaperMode::Fill,
            inner_gap: 0,
            outer_gap: 0,
            decoration_mode: DecorationPreference::Client,
            corner_radius: DEFAULT_CORNER_RADIUS,
            shadow_enabled: true,
            shadow_radius: DEFAULT_SHADOW_RADIUS,
            shadow_offset_y: DEFAULT_SHADOW_OFFSET_Y,
            shadow_opacity: DEFAULT_SHADOW_OPACITY,
            shadow_color: DEFAULT_SHADOW_COLOR,
            dim_behind_modal: true,
            modal_dim_strength: DEFAULT_MODAL_DIM_STRENGTH,
        }
    }
}

impl AppearanceConfig {
    /// Opaque framebuffer clear colour for the desktop backdrop.
    pub fn background_clear_color(&self) -> Color32F {
        let c = self.background_color;
        Color32F::new(c[0], c[1], c[2], 1.0)
    }
}

fn color_bits(c: &[f32; 4]) -> [u32; 4] {
    [c[0].to_bits(), c[1].to_bits(), c[2].to_bits(), c[3].to_bits()]
}

impl PartialEq for AppearanceConfig {
    fn eq(&self, other: &Self) -> bool {
        self.focus_ring_width == other.focus_ring_width
            && self.focus_ring_gap == other.focus_ring_gap
            && color_bits(&self.focus_ring_color) == color_bits(&other.focus_ring_color)
            && color_bits(&self.inactive_border_color) == color_bits(&other.inactive_border_color)
            && color_bits(&self.background_color) == color_bits(&other.background_color)
            && self.inactive_opacity.to_bits() == other.inactive_opacity.to_bits()
            && self.blur_enabled == other.blur_enabled
            && self.blur_radius == other.blur_radius
            && self.blur_passes == other.blur_passes
            && self.blur_noise.to_bits() == other.blur_noise.to_bits()
            && self.blur_saturation.to_bits() == other.blur_saturation.to_bits()
            && self.blur_brightness.to_bits() == other.blur_brightness.to_bits()
            && self.blur_layer_surfaces == other.blur_layer_surfaces
            && self.wallpaper == other.wallpaper
            && self.wallpaper_mode == other.wallpaper_mode
            && self.inner_gap == other.inner_gap
            && self.outer_gap == other.outer_gap
            && self.decoration_mode == other.decoration_mode
            && self.corner_radius == other.corner_radius
            && self.shadow_enabled == other.shadow_enabled
            && self.shadow_radius == other.shadow_radius
            && self.shadow_offset_y == other.shadow_offset_y
            && self.shadow_opacity.to_bits() == other.shadow_opacity.to_bits()
            && color_bits(&self.shadow_color) == color_bits(&other.shadow_color)
            && self.dim_behind_modal == other.dim_behind_modal
            && self.modal_dim_strength.to_bits() == other.modal_dim_strength.to_bits()
    }
}
impl Eq for AppearanceConfig {}

/// Raw `[appearance]` table as written in `compositor.toml`.
#[derive(Debug, Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RawAppearanceConfig {
    pub focus_ring_width: Option<i32>,
    pub focus_ring_gap: Option<i32>,
    pub focus_ring_color: Option<String>,
    pub inactive_border_color: Option<String>,
    pub background_color: Option<String>,
    pub inactive_opacity: Option<f32>,
    pub blur_enabled: Option<bool>,
    // Accept signed values so clamping happens before narrowing to u8.
    pub blur_radius: Option<i32>,
    pub blur_passes: Option<i32>,
    pub blur_noise: Option<f32>,
    pub blur_saturation: Option<f32>,
    pub blur_brightness: Option<f32>,
    pub blur_layer_surfaces: Option<bool>,
    pub wallpaper: Option<String>,
    pub wallpaper_mode: Option<String>,
    pub inner_gap: Option<i32>,
    pub outer_gap: Option<i32>,
    pub dim_behind_modal: Option<bool>,
    pub modal_dim_strength: Option<f32>,
    pub decoration_mode: Option<String>,
    pub corner_radius: Option<i32>,
    pub shadow_enabled: Option<bool>,
    pub shadow_radius: Option<i32>,
    pub shadow_offset_y: Option<i32>,
    pub shadow_opacity: Option<f32>,
    pub shadow_color: Option<String>,
}

/// Parse `#RRGGBB` or `#RRGGBBAA` into straight (non-premultiplied) RGBA.
pub fn parse_hex_color(input: &str) -> Result<[f32; 4], String> {
    let digits = input
        .strip_prefix('#')
        .ok_or_else(|| format!("color `{input}` must start with `#`"))?;
    if digits.len() != 6 && digits.len() != 8 {
        return Err(format!("color `{input}` must be #RRGGBB or #RRGGBBAA"));
    }
    if !digits.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Err(format!("color `{input}` contains a non-hexadecimal digit"));
    }
    let channel = |i: usize| -> Result<f32, String> {
        u8::from_str_radix(&digits[i * 2..i * 2 + 2], 16)
            .map(|v| f32::from(v) / 255.0)
            .map_err(|_| format!("color `{input}` is not valid hexadecimal"))
    };
    let alpha = if digits.len() == 8 { channel(3)? } else { 1.0 };
    Ok([channel(0)?, channel(1)?, channel(2)?, alpha])
}

/// Apply the blur settings independently of focus-ring and wallpaper validation.
fn parse_blur_appearance(raw: &RawAppearanceConfig, config: &mut AppearanceConfig) -> Result<(), String> {
    if let Some(enabled) = raw.blur_enabled {
        config.blur_enabled = enabled;
    }
    if let Some(radius) = raw.blur_radius {
        config.blur_radius = radius.clamp(0, 32) as u8;
    }
    if let Some(passes) = raw.blur_passes {
        config.blur_passes = passes.clamp(1, 6) as u8;
    }
    for (name, value, min, max, target) in [
        ("blur_noise", raw.blur_noise, 0.0, 0.10, &mut config.blur_noise),
        ("blur_saturation", raw.blur_saturation, 0.5, 1.6, &mut config.blur_saturation),
        ("blur_brightness", raw.blur_brightness, 0.7, 1.3, &mut config.blur_brightness),
    ] {
        if let Some(value) = value {
            if !value.is_finite() {
                return Err(format!("appearance.{name} must be finite, got {value}"));
            }
            *target = value.clamp(min, max);
        }
    }
    if let Some(enabled) = raw.blur_layer_surfaces {
        config.blur_layer_surfaces = enabled;
    }
    Ok(())
}

/// Validate the raw table, filling unspecified keys with defaults.
pub fn parse_appearance(raw: RawAppearanceConfig) -> Result<AppearanceConfig, String> {
    let mut config = AppearanceConfig::default();
    parse_blur_appearance(&raw, &mut config)?;
    config.wallpaper = raw.wallpaper.and_then(|path| {
        if path.trim().is_empty() || path.contains('\0') { return None; }
        let path = if let Some(rest) = path.strip_prefix("~/") {
            PathBuf::from(std::env::var_os("HOME")?).join(rest)
        } else { PathBuf::from(path) };
        path.is_absolute().then_some(path)
    });
    if let Some(mode) = raw.wallpaper_mode {
        config.wallpaper_mode = match mode.to_ascii_lowercase().as_str() {
            "fill" => WallpaperMode::Fill,
            "fit" => WallpaperMode::Fit,
            "center" => WallpaperMode::Center,
            _ => return Err("appearance.wallpaper_mode must be fill, fit or center".into()),
        };
    }
    if let Some(mode) = raw.decoration_mode {
        config.decoration_mode = DecorationPreference::parse(&mode)
            .ok_or("appearance.decoration_mode must be client, server, force-client or force-server")?;
    }
    for (name, value, max, target) in [
        ("inner_gap", raw.inner_gap, 32, &mut config.inner_gap),
        ("outer_gap", raw.outer_gap, 64, &mut config.outer_gap),
    ] {
        if let Some(value) = value {
            if !(0..=max).contains(&value) {
                return Err(format!("appearance.{name} must be 0..={max}, got {value}"));
            }
            *target = value;
        }
    }
    if let Some(width) = raw.focus_ring_width {
        if !(0..=MAX_RING_WIDTH).contains(&width) {
            return Err(format!("appearance.focus_ring_width must be 0..={MAX_RING_WIDTH}, got {width}"));
        }
        config.focus_ring_width = width;
    }
    if let Some(gap) = raw.focus_ring_gap {
        if !(0..=MAX_RING_GAP).contains(&gap) {
            return Err(format!("appearance.focus_ring_gap must be 0..={MAX_RING_GAP}, got {gap}"));
        }
        config.focus_ring_gap = gap;
    }
    if let Some(color) = raw.focus_ring_color {
        config.focus_ring_color =
            parse_hex_color(&color).map_err(|e| format!("appearance.focus_ring_color: {e}"))?;
    }
    if let Some(color) = raw.inactive_border_color {
        config.inactive_border_color =
            parse_hex_color(&color).map_err(|e| format!("appearance.inactive_border_color: {e}"))?;
    }
    if let Some(color) = raw.background_color {
        let mut parsed =
            parse_hex_color(&color).map_err(|e| format!("appearance.background_color: {e}"))?;
        // The desktop clear colour is always opaque.
        parsed[3] = 1.0;
        config.background_color = parsed;
    }
    if let Some(opacity) = raw.inactive_opacity {
        if !opacity.is_finite() || !(MIN_INACTIVE_OPACITY..=1.0).contains(&opacity) {
            return Err(format!(
                "appearance.inactive_opacity must be {MIN_INACTIVE_OPACITY}..=1.0, got {opacity}"
            ));
        }
        config.inactive_opacity = opacity;
    }
    for (name, value, range, target) in [
        ("corner_radius", raw.corner_radius, 0..=MAX_CORNER_RADIUS, &mut config.corner_radius),
        ("shadow_radius", raw.shadow_radius, 0..=MAX_SHADOW_RADIUS, &mut config.shadow_radius),
        ("shadow_offset_y", raw.shadow_offset_y, -MAX_SHADOW_OFFSET_Y..=MAX_SHADOW_OFFSET_Y, &mut config.shadow_offset_y),
    ] {
        if let Some(value) = value {
            if !range.contains(&value) {
                return Err(format!(
                    "appearance.{name} must be {}..={}, got {value}", range.start(), range.end()));
            }
            *target = value;
        }
    }
    if let Some(enabled) = raw.shadow_enabled {
        config.shadow_enabled = enabled;
    }
    if let Some(opacity) = raw.shadow_opacity {
        if !opacity.is_finite() || !(0.0..=MAX_SHADOW_OPACITY).contains(&opacity) {
            return Err(format!(
                "appearance.shadow_opacity must be 0.0..={MAX_SHADOW_OPACITY}, got {opacity}"
            ));
        }
        config.shadow_opacity = opacity;
    }
    if let Some(color) = raw.shadow_color {
        config.shadow_color =
            parse_hex_color(&color).map_err(|e| format!("appearance.shadow_color: {e}"))?;
    }
    if let Some(enabled) = raw.dim_behind_modal { config.dim_behind_modal = enabled; }
    if let Some(strength) = raw.modal_dim_strength {
        if !strength.is_finite() {
            return Err(format!("appearance.modal_dim_strength must be finite, got {strength}"));
        }
        config.modal_dim_strength = strength.clamp(0.0, MAX_MODAL_DIM_STRENGTH);
    }
    Ok(config)
}

/// Four strictly disjoint bars `[top, bottom, left, right]` framing `rect`,
/// separated from it by `gap` and `width` thick. `None` when nothing should
/// be drawn (or the coordinates would overflow).
pub fn ring_bars(rect: Rectangle<i32, Logical>, width: i32, gap: i32) -> Option<[Rectangle<i32, Logical>; 4]> {
    if width <= 0 || rect.size.w <= 0 || rect.size.h <= 0 {
        return None;
    }
    let gap = gap.max(0);
    let inset = gap.checked_add(width)?;
    let side = gap.checked_mul(2)?;
    let outer_x = rect.loc.x.checked_sub(inset)?;
    let outer_y = rect.loc.y.checked_sub(inset)?;
    let outer_w = rect.size.w.checked_add(inset.checked_mul(2)?)?;
    let side_h = rect.size.h.checked_add(side)?;
    let bottom_y = rect.loc.y.checked_add(rect.size.h)?.checked_add(gap)?;
    let right_x = rect.loc.x.checked_add(rect.size.w)?.checked_add(gap)?;
    let side_y = rect.loc.y.checked_sub(gap)?;
    // Overflow guard for the far edges of the outer frame.
    outer_x.checked_add(outer_w)?;
    bottom_y.checked_add(width)?;
    Some([
        Rectangle::new((outer_x, outer_y).into(), (outer_w, width).into()),
        Rectangle::new((outer_x, bottom_y).into(), (outer_w, width).into()),
        Rectangle::new((outer_x, side_y).into(), (width, side_h).into()),
        Rectangle::new((right_x, side_y).into(), (width, side_h).into()),
    ])
}

/// Stable identities and content version shared by the four bars of a ring.
struct RingSlot {
    ids: [Id; 4],
    content: Cell<(Option<[u32; 4]>, CommitCounter)>,
}

impl Default for RingSlot {
    fn default() -> Self {
        Self {
            ids: std::array::from_fn(|_| Id::new()),
            content: Cell::new((None, CommitCounter::default())),
        }
    }
}

impl RingSlot {
    fn commit_for(&self, color: [f32; 4]) -> CommitCounter {
        let bits = color_bits(&color);
        let (previous, mut commit) = self.content.get();
        if previous != Some(bits) {
            commit.increment();
            self.content.set((Some(bits), commit));
        }
        commit
    }
}

/// Stable render identities so the damage tracker only repaints on change.
pub struct FocusRingPaint {
    active: RingSlot,
    inactive: [RingSlot; MAX_INACTIVE_SLOTS],
    /// Cached rounded-ring and drop-shadow buffers (see `window_effects`).
    pub(crate) effects: crate::window_effects::WindowEffectsCache,
}

impl Default for FocusRingPaint {
    fn default() -> Self {
        Self {
            active: RingSlot::default(),
            inactive: std::array::from_fn(|_| RingSlot::default()),
            effects: Default::default(),
        }
    }
}

/// Build the ring's solid-colour elements for one window rectangle.
pub fn build_ring_elements(
    paint: &FocusRingPaint,
    rect: Rectangle<i32, Logical>,
    scale: Scale<f64>,
    opacity: f32,
    config: &AppearanceConfig,
    active: bool,
    inactive_slot: usize,
) -> Vec<SolidColorRenderElement> {
    if config.focus_ring_width <= 0 || !(opacity > 0.0) || (!active && inactive_slot >= MAX_INACTIVE_SLOTS) {
        return Vec::new();
    }
    let c = if active { config.focus_ring_color } else { config.inactive_border_color };
    let a = c[3] * opacity.min(1.0);
    if !(a > 0.0) {
        return Vec::new();
    }
    let Some(bars) = ring_bars(rect, config.focus_ring_width, config.focus_ring_gap) else {
        return Vec::new();
    };
    let slot = if active { &paint.active } else { &paint.inactive[inactive_slot] };
    let rgba = [c[0] * a, c[1] * a, c[2] * a, a];
    // Smithay's damage_since compares commits, not the solid element's
    // embedded colour. Geometry alone cannot invalidate a colour-only edit.
    let commit = slot.commit_for(rgba);
    let color = Color32F::new(rgba[0], rgba[1], rgba[2], rgba[3]);
    bars.iter()
        .zip(slot.ids.iter())
        .map(|(bar, id)| {
            let physical = bar.to_physical_precise_round(scale);
            SolidColorRenderElement::new(id.clone(), physical, commit, color, Kind::Unspecified)
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn blur_settings_are_accepted_in_appearance_table() {
        let result = crate::config::parse(
            "[appearance]\n\
             blur_enabled = false\n\
             blur_radius = 8\n\
             blur_passes = 2\n\
             blur_noise = 0.04\n\
             blur_saturation = 1.2\n\
             blur_brightness = 1.1\n\
             blur_layer_surfaces = false\n",
        );
        assert!(result.is_ok(), "blur settings should parse: {result:?}");
    }

    #[test]
    fn blur_defaults_apply_when_appearance_keys_are_omitted() -> Result<(), Box<dyn std::error::Error>> {
        for config in [
            AppearanceConfig::default(),
            parse_appearance(RawAppearanceConfig::default())?,
            crate::config::parse("")?.appearance,
            crate::config::parse("[appearance]\n")?.appearance,
        ] {
            assert!(config.blur_enabled);
            assert_eq!((config.blur_radius, config.blur_passes), (12_u8, 3_u8));
            assert_eq!(
                [config.blur_noise, config.blur_saturation, config.blur_brightness],
                [0.02, 1.12, 1.04],
            );
            assert!(config.blur_layer_surfaces);
        }
        Ok(())
    }

    #[test]
    fn blur_overrides_preserve_in_range_values() -> Result<(), Box<dyn std::error::Error>> {
        let config = crate::config::parse(
            "[appearance]\n\
             blur_enabled = false\n\
             blur_radius = 8\n\
             blur_passes = 2\n\
             blur_noise = 0.04\n\
             blur_saturation = 1.2\n\
             blur_brightness = 1.1\n\
             blur_layer_surfaces = false\n",
        )?.appearance;
        assert!(!config.blur_enabled);
        assert_eq!((config.blur_radius, config.blur_passes), (8_u8, 2_u8));
        assert_eq!(
            [config.blur_noise, config.blur_saturation, config.blur_brightness],
            [0.04, 1.2, 1.1],
        );
        assert!(!config.blur_layer_surfaces);
        Ok(())
    }

    #[test]
    fn blur_integer_settings_clamp_to_supported_ranges() -> Result<(), Box<dyn std::error::Error>> {
        for (radius, passes, expected) in [
            (i32::MIN, i32::MIN, (0_u8, 1_u8)),
            (-1, -1, (0, 1)),
            (0, 0, (0, 1)),
            (12, 3, (12, 3)),
            (32, 6, (32, 6)),
            (33, 7, (32, 6)),
            (255, 255, (32, 6)),
            (i32::MAX, i32::MAX, (32, 6)),
        ] {
            let config = crate::config::parse(&format!(
                "[appearance]\nblur_radius = {radius}\nblur_passes = {passes}\n",
            ))?.appearance;
            assert_eq!((config.blur_radius, config.blur_passes), expected);
        }
        Ok(())
    }

    #[test]
    fn blur_finite_float_settings_clamp_to_supported_ranges() -> Result<(), Box<dyn std::error::Error>> {
        for (values, expected) in [
            ([f32::MIN; 3], [0.0, 0.5, 0.7]),
            ([-0.01, 0.49, 0.69], [0.0, 0.5, 0.7]),
            ([0.0, 0.5, 0.7], [0.0, 0.5, 0.7]),
            ([0.04, 1.2, 1.1], [0.04, 1.2, 1.1]),
            ([0.10, 1.6, 1.3], [0.10, 1.6, 1.3]),
            ([0.11, 1.61, 1.31], [0.10, 1.6, 1.3]),
            ([f32::MAX; 3], [0.10, 1.6, 1.3]),
        ] {
            let config = parse_appearance(RawAppearanceConfig {
                blur_noise: Some(values[0]),
                blur_saturation: Some(values[1]),
                blur_brightness: Some(values[2]),
                ..Default::default()
            })?;
            assert_eq!(
                [config.blur_noise, config.blur_saturation, config.blur_brightness],
                expected,
            );
        }
        Ok(())
    }

    #[test]
    fn blur_rejects_non_finite_raw_floats_with_field_context() {
        for name in ["blur_noise", "blur_saturation", "blur_brightness"] {
            for value in [f32::NAN, f32::INFINITY, f32::NEG_INFINITY] {
                let mut raw = RawAppearanceConfig::default();
                match name {
                    "blur_noise" => raw.blur_noise = Some(value),
                    "blur_saturation" => raw.blur_saturation = Some(value),
                    "blur_brightness" => raw.blur_brightness = Some(value),
                    _ => unreachable!(),
                }
                let result = parse_appearance(raw);
                let prefix = format!("appearance.{name}");
                assert!(
                    matches!(&result, Err(error) if error.starts_with(&prefix)),
                    "{name} = {value} should be rejected with field context: {result:?}",
                );
            }
        }
    }

    #[test]
    fn blur_rejects_non_finite_toml_floats_with_field_context() {
        for name in ["blur_noise", "blur_saturation", "blur_brightness"] {
            for value in ["nan", "+nan", "-nan", "inf", "+inf", "-inf", "1e100"] {
                let result = crate::config::parse(&format!("[appearance]\n{name} = {value}\n"));
                let field = format!("appearance.{name}");
                assert!(
                    matches!(&result, Err(error) if error.to_string().contains(&field)),
                    "{name} = {value} should be rejected with field context: {result:?}",
                );
            }
        }
    }

    #[test]
    fn blur_setting_changes_affect_config_equality() -> Result<(), Box<dyn std::error::Error>> {
        let base = AppearanceConfig::default();
        for setting in [
            "blur_enabled = false",
            "blur_radius = 0",
            "blur_passes = 1",
            "blur_noise = 0.0",
            "blur_saturation = 0.5",
            "blur_brightness = 0.7",
            "blur_layer_surfaces = false",
        ] {
            let config = crate::config::parse(&format!("[appearance]\n{setting}\n"))?.appearance;
            assert_ne!(base, config, "{setting} must affect reload equality");
            assert_eq!(config, config.clone());
        }
        Ok(())
    }

    #[test]
    fn blur_float_equality_preserves_existing_bitwise_eq_contract() {
        let config = AppearanceConfig {
            blur_noise: f32::NAN,
            blur_saturation: f32::NAN,
            blur_brightness: f32::NAN,
            ..Default::default()
        };
        assert_eq!(config, config.clone());
        for field in ["blur_noise", "blur_saturation", "blur_brightness"] {
            let mut changed = config.clone();
            match field {
                "blur_noise" => changed.blur_noise = 0.0,
                "blur_saturation" => changed.blur_saturation = 1.0,
                "blur_brightness" => changed.blur_brightness = 1.0,
                _ => unreachable!(),
            }
            assert_ne!(config, changed, "{field} must use its own bits");
        }
    }

    fn r(x: i32, y: i32, w: i32, h: i32) -> Rectangle<i32, Logical> {
        Rectangle::new((x, y).into(), (w, h).into())
    }

    fn close(a: [f32; 4], b: [f32; 4]) -> bool {
        a.iter().zip(b.iter()).all(|(x, y)| (x - y).abs() < 1e-6)
    }

    #[test]
    fn wallpaper_paths_modes_and_defaults_are_validated() {
        let defaults = parse_appearance(RawAppearanceConfig::default()).unwrap();
        assert!(defaults.wallpaper.is_none());
        assert_eq!(defaults.wallpaper_mode, WallpaperMode::Fill);
        assert_eq!((defaults.inner_gap, defaults.outer_gap), (0, 0));
        for (text, expected) in [("fill", WallpaperMode::Fill), ("FiT", WallpaperMode::Fit), ("CENTER", WallpaperMode::Center)] {
            let cfg = parse_appearance(RawAppearanceConfig {
                wallpaper: Some("/tmp/desktop.png".into()), wallpaper_mode: Some(text.into()), ..Default::default()
            }).unwrap();
            assert_eq!(cfg.wallpaper, Some(PathBuf::from("/tmp/desktop.png")));
            assert_eq!(cfg.wallpaper_mode, expected);
            assert_ne!(cfg, defaults);
        }
        let cfg = parse_appearance(RawAppearanceConfig { wallpaper: Some("~/desktop.png".into()), ..Default::default() }).unwrap();
        let expected = std::env::var_os("HOME").map(PathBuf::from).filter(|path| path.is_absolute()).map(|path| path.join("desktop.png"));
        assert_eq!(cfg.wallpaper, expected);
        for path in ["", "  ", "relative.png", "/tmp/bad\0.png"] {
            assert!(parse_appearance(RawAppearanceConfig { wallpaper: Some(path.into()), ..Default::default() }).unwrap().wallpaper.is_none());
        }
        assert!(parse_appearance(RawAppearanceConfig { wallpaper_mode: Some("stretch".into()), ..Default::default() }).is_err());
        let decoration = |s: &str| parse_appearance(RawAppearanceConfig { decoration_mode: Some(s.into()), ..Default::default() });
        assert_eq!(AppearanceConfig::default().decoration_mode, DecorationPreference::Client);
        for s in ["client", "csd", "CLIENT"] {
            assert_eq!(decoration(s).unwrap().decoration_mode, DecorationPreference::Client);
        }
        for s in ["server", "ssd", "Server"] {
            assert_eq!(decoration(s).unwrap().decoration_mode, DecorationPreference::Server);
        }
        for s in ["force-client", "force-csd", "FORCE_CLIENT"] {
            assert_eq!(decoration(s).unwrap().decoration_mode, DecorationPreference::ForceClient);
        }
        for s in ["force-server", "force-ssd", "Force_Server"] {
            assert_eq!(decoration(s).unwrap().decoration_mode, DecorationPreference::ForceServer);
        }
        assert!(decoration("both").is_err());
        assert!(decoration("force").is_err());
        assert!(decoration("").is_err());
    }

    #[test]
    fn decoration_policy_honours_client_requests_unless_forced() {
        use DecorationPreference::{Client, ForceClient, ForceServer, Server};
        let resolve = DecorationPreference::resolve_server_side;
        // No request: the global preference answers.
        assert!(!resolve(None, Client, None));
        assert!(resolve(None, Server, None));
        // A client that asks for server-side decorations gets them by default,
        // and one that draws its own keeps doing so under a server preference.
        assert!(resolve(None, Client, Some(true)));
        assert!(!resolve(None, Server, Some(false)));
        // Forced global modes ignore the request.
        assert!(!resolve(None, ForceClient, Some(true)));
        assert!(resolve(None, ForceServer, Some(false)));
        // A matching window rule is enforced whichever spelling it uses.
        for (rule, server) in [(Client, false), (ForceClient, false), (Server, true), (ForceServer, true)] {
            for global in [Client, Server, ForceClient, ForceServer] {
                for requested in [None, Some(false), Some(true)] {
                    assert_eq!(resolve(Some(rule), global, requested), server, "{rule:?} {global:?} {requested:?}");
                }
            }
        }
    }

    #[test]
    fn tiling_gap_bounds_and_config_equality() {
        for (inner, outer) in [(0, 0), (32, 64), (12, 24)] {
            let cfg = parse_appearance(RawAppearanceConfig { inner_gap: Some(inner), outer_gap: Some(outer), ..Default::default() }).unwrap();
            assert_eq!((cfg.inner_gap, cfg.outer_gap), (inner, outer));
            assert_eq!(cfg == AppearanceConfig::default(), inner == 0 && outer == 0);
        }
        for (inner, outer) in [(-1, 0), (33, 0), (0, -1), (0, 65)] {
            assert!(parse_appearance(RawAppearanceConfig { inner_gap: Some(inner), outer_gap: Some(outer), ..Default::default() }).is_err());
        }
    }

    #[test]
    fn appearance_accepts_wallpaper_and_tiling_gaps() {
        let raw = toml::from_str::<RawAppearanceConfig>(
            "wallpaper = '/tmp/wallpaper.png'\nwallpaper_mode = 'FiT'\ninner_gap = 12\nouter_gap = 24\n");
        assert!(raw.is_ok(), "appearance wallpaper/gap keys should be accepted: {raw:?}");
    }

    #[test]
    fn hex_six_and_eight_digits() {
        assert!(close(parse_hex_color("#FF0000").unwrap(), [1.0, 0.0, 0.0, 1.0]));
        assert!(close(parse_hex_color("#00ff0080").unwrap(), [0.0, 1.0, 0.0, 128.0 / 255.0]));
        assert!(close(parse_hex_color("#aBcDeF").unwrap(), parse_hex_color("#ABCDEF").unwrap()));
        assert!(close(parse_hex_color("#F4B6C2").unwrap(), DEFAULT_ACTIVE_COLOR));
        assert!(close(parse_hex_color("#4A3B52A6").unwrap(), DEFAULT_INACTIVE_COLOR));
    }

    #[test]
    fn hex_rejects_bad_input() {
        for bad in ["", "#", "FF0000", "#FFF", "#FF00000", "#FF000000F", "#GG0000", "#ff 000", "#+f0000", "#ééé"] {
            assert!(parse_hex_color(bad).is_err(), "{bad:?} should be rejected");
        }
    }

    #[test]
    fn appearance_defaults_and_overrides() {
        assert_eq!(parse_appearance(RawAppearanceConfig::default()).unwrap(), AppearanceConfig::default());
        let cfg = parse_appearance(RawAppearanceConfig {
            focus_ring_width: Some(4),
            focus_ring_gap: Some(3),
            focus_ring_color: Some("#112233".into()),
            inactive_border_color: Some("#44556677".into()),
            ..Default::default()
        })
        .unwrap();
        assert_eq!((cfg.focus_ring_width, cfg.focus_ring_gap), (4, 3));
        assert!(close(cfg.focus_ring_color, parse_hex_color("#112233").unwrap()));
        assert!(close(cfg.inactive_border_color, parse_hex_color("#44556677").unwrap()));
    }

    #[test]
    fn appearance_rejects_out_of_range() {
        let width = |w| RawAppearanceConfig { focus_ring_width: Some(w), ..Default::default() };
        let gap = |g| RawAppearanceConfig { focus_ring_gap: Some(g), ..Default::default() };
        assert!(parse_appearance(width(-1)).is_err());
        assert!(parse_appearance(width(MAX_RING_WIDTH + 1)).is_err());
        assert!(parse_appearance(width(0)).is_ok());
        assert!(parse_appearance(width(MAX_RING_WIDTH)).is_ok());
        assert!(parse_appearance(gap(-1)).is_err());
        assert!(parse_appearance(gap(MAX_RING_GAP + 1)).is_err());
        assert!(parse_appearance(gap(MAX_RING_GAP)).is_ok());
        let bad_color = RawAppearanceConfig { focus_ring_color: Some("red".into()), ..Default::default() };
        assert!(parse_appearance(bad_color).is_err());
    }

    #[test]
    fn raw_rejects_unknown_fields() {
        assert!(toml::from_str::<RawAppearanceConfig>("focus_ring_width = 2\nbogus = 1").is_err());
        assert!(toml::from_str::<RawAppearanceConfig>("focus_ring_width = 2").is_ok());
    }

    #[test]
    fn background_color_default_parse_and_opaque() {
        let cfg = AppearanceConfig::default();
        assert!(close(cfg.background_color, DEFAULT_BACKGROUND_COLOR));
        assert!(close(parse_hex_color("#1F1A24").unwrap(), [0.121_568_63, 0.101_960_786, 0.141_176_47, 1.0]));
        let raw = |s: &str| RawAppearanceConfig { background_color: Some(s.into()), ..Default::default() };
        let cfg = parse_appearance(raw("#102030")).unwrap();
        assert!(close(cfg.background_color, parse_hex_color("#102030").unwrap()));
        // Translucent backdrops are forced opaque.
        let cfg = parse_appearance(raw("#10203040")).unwrap();
        assert_eq!(cfg.background_color[3], 1.0);
        let clear = cfg.background_clear_color();
        assert_eq!(clear.a(), 1.0);
        let err = parse_appearance(raw("blue")).unwrap_err();
        assert!(err.starts_with("appearance.background_color: "), "{err}");
        let mut other = AppearanceConfig::default();
        other.background_color[0] += 0.01;
        assert_ne!(AppearanceConfig::default(), other);
    }

    #[test]
    fn modal_dim_defaults_and_clamps() {
        let defaults = parse_appearance(RawAppearanceConfig::default()).unwrap();
        assert!(defaults.dim_behind_modal);
        assert_eq!(defaults.modal_dim_strength, 0.28);
        let raw = |on, strength| RawAppearanceConfig { dim_behind_modal: on, modal_dim_strength: strength, ..Default::default() };
        assert!(!parse_appearance(raw(Some(false), None)).unwrap().dim_behind_modal);
        for (input, expected) in [(0.0, 0.0), (0.5, 0.5), (0.7, 0.7), (0.9, 0.7), (-1.0, 0.0)] {
            assert_eq!(parse_appearance(raw(None, Some(input))).unwrap().modal_dim_strength, expected);
        }
        assert!(parse_appearance(raw(None, Some(f32::NAN))).is_err());
        assert!(toml::from_str::<RawAppearanceConfig>("dim_behind_modal = \"yes\"").is_err());
        assert!(toml::from_str::<RawAppearanceConfig>("dim_behind_modal = false
modal_dim_strength = 0.4").is_ok());
    }

    #[test]
    fn inactive_opacity_bounds() {
        let op = |v| RawAppearanceConfig { inactive_opacity: Some(v), ..Default::default() };
        for ok in [0.2, 0.85, 1.0] {
            assert_eq!(parse_appearance(op(ok)).unwrap().inactive_opacity, ok);
        }
        for bad in [0.19, 1.1, 0.0, -0.5, f32::NAN, f32::INFINITY, f32::NEG_INFINITY] {
            let err = parse_appearance(op(bad)).unwrap_err();
            assert!(err.starts_with("appearance.inactive_opacity"), "{err}");
        }
        assert_eq!(AppearanceConfig::default().inactive_opacity, DEFAULT_INACTIVE_OPACITY);
        let mut other = AppearanceConfig::default();
        other.inactive_opacity = 0.5;
        assert_ne!(AppearanceConfig::default(), other);
    }

    #[test]
    fn window_effect_defaults_and_overrides() {
        let d = AppearanceConfig::default();
        assert_eq!(d.corner_radius, 12);
        assert!(d.shadow_enabled);
        assert_eq!((d.shadow_radius, d.shadow_offset_y), (24, 8));
        assert_eq!(d.shadow_opacity, 0.24);
        assert!(close(d.shadow_color, parse_hex_color("#231820").unwrap()));
        assert_eq!(parse_appearance(RawAppearanceConfig::default()).unwrap(), d);
        let cfg = parse_appearance(RawAppearanceConfig {
            corner_radius: Some(0),
            shadow_enabled: Some(false),
            shadow_radius: Some(64),
            shadow_offset_y: Some(-32),
            shadow_opacity: Some(0.8),
            shadow_color: Some("#11223344".into()),
            ..Default::default()
        })
        .unwrap();
        assert_eq!((cfg.corner_radius, cfg.shadow_radius, cfg.shadow_offset_y), (0, 64, -32));
        assert!(!cfg.shadow_enabled);
        assert_eq!(cfg.shadow_opacity, 0.8);
        assert!(close(cfg.shadow_color, parse_hex_color("#11223344").unwrap()));
        assert_ne!(cfg, d);
        for tweak in [
            |c: &mut AppearanceConfig| c.corner_radius += 1,
            |c: &mut AppearanceConfig| c.shadow_enabled = false,
            |c: &mut AppearanceConfig| c.shadow_radius += 1,
            |c: &mut AppearanceConfig| c.shadow_offset_y += 1,
            |c: &mut AppearanceConfig| c.shadow_opacity += 0.01,
            |c: &mut AppearanceConfig| c.shadow_color[0] += 0.01,
        ] {
            let mut other = d.clone();
            tweak(&mut other);
            assert_ne!(d, other);
        }
        let raw = toml::from_str::<RawAppearanceConfig>(
            "corner_radius = 8\nshadow_enabled = true\nshadow_radius = 20\nshadow_offset_y = 6\nshadow_opacity = 0.3\nshadow_color = '#000000'\n");
        assert!(raw.is_ok(), "{raw:?}");
    }

    #[test]
    fn window_effect_ranges_are_enforced() {
        let p = |raw: RawAppearanceConfig| parse_appearance(raw);
        let radius = |v| RawAppearanceConfig { corner_radius: Some(v), ..Default::default() };
        assert!(p(radius(0)).is_ok() && p(radius(32)).is_ok());
        assert!(p(radius(-1)).is_err() && p(radius(33)).is_err());
        let sr = |v| RawAppearanceConfig { shadow_radius: Some(v), ..Default::default() };
        assert!(p(sr(0)).is_ok() && p(sr(64)).is_ok());
        assert!(p(sr(-1)).is_err() && p(sr(65)).is_err());
        let so = |v| RawAppearanceConfig { shadow_offset_y: Some(v), ..Default::default() };
        assert!(p(so(-32)).is_ok() && p(so(32)).is_ok());
        assert!(p(so(-33)).is_err() && p(so(33)).is_err());
        let op = |v| RawAppearanceConfig { shadow_opacity: Some(v), ..Default::default() };
        assert!(p(op(0.0)).is_ok() && p(op(0.8)).is_ok());
        for bad in [-0.01, 0.81, f32::NAN, f32::INFINITY] {
            let err = p(op(bad)).unwrap_err();
            assert!(err.starts_with("appearance.shadow_opacity"), "{err}");
        }
        for bad in ["black", "#12", "#GGGGGG"] {
            let err = p(RawAppearanceConfig { shadow_color: Some(bad.into()), ..Default::default() }).unwrap_err();
            assert!(err.starts_with("appearance.shadow_color: "), "{err}");
        }
        let rgb = p(RawAppearanceConfig { shadow_color: Some("#102030".into()), ..Default::default() }).unwrap();
        assert_eq!(rgb.shadow_color[3], 1.0);
    }

    fn assert_disjoint(rect: Rectangle<i32, Logical>, bars: &[Rectangle<i32, Logical>; 4]) {
        for (i, a) in bars.iter().enumerate() {
            assert!(!a.overlaps(rect), "bar {i} overlaps window");
            for (j, b) in bars.iter().enumerate().skip(i + 1) {
                assert!(!a.overlaps(*b), "bars {i} and {j} overlap");
            }
        }
    }

    #[test]
    fn bars_exact_bounds_gap_zero() {
        let rect = r(100, 50, 300, 200);
        let bars = ring_bars(rect, 2, 0).unwrap();
        assert_eq!(bars[0], r(98, 48, 304, 2));
        assert_eq!(bars[1], r(98, 250, 304, 2));
        assert_eq!(bars[2], r(98, 50, 2, 200));
        assert_eq!(bars[3], r(400, 50, 2, 200));
        assert_disjoint(rect, &bars);
    }

    #[test]
    fn bars_exact_bounds_gap_four() {
        let rect = r(100, 50, 300, 200);
        let bars = ring_bars(rect, 3, 4).unwrap();
        assert_eq!(bars[0], r(93, 43, 314, 3));
        assert_eq!(bars[1], r(93, 254, 314, 3));
        assert_eq!(bars[2], r(93, 46, 3, 208));
        assert_eq!(bars[3], r(404, 46, 3, 208));
        assert_disjoint(rect, &bars);
        // Union area equals outer area minus the inner gap-expanded hole.
        let area: i32 = bars.iter().map(|b| b.size.w * b.size.h).sum();
        assert_eq!(area, 314 * 214 - 308 * 208);
    }

    #[test]
    fn bars_none_for_empty() {
        assert!(ring_bars(r(0, 0, 10, 10), 0, 0).is_none());
        assert!(ring_bars(r(0, 0, 10, 10), -1, 0).is_none());
        assert!(ring_bars(r(0, 0, 0, 10), 2, 0).is_none());
        assert!(ring_bars(r(0, 0, 10, 0), 2, 0).is_none());
        assert!(ring_bars(r(i32::MAX - 1, 0, 10, 10), 2, 0).is_none());
    }

    #[test]
    fn appearance_eq_sensitivity() {
        let base = AppearanceConfig::default();
        assert_eq!(base, base.clone());
        let mut w = base.clone();
        w.focus_ring_width += 1;
        assert_ne!(base, w);
        let mut c = base.clone();
        c.focus_ring_color[1] += 0.01;
        assert_ne!(base, c);
        let mut i = base.clone();
        i.inactive_border_color[3] = 0.5;
        assert_ne!(base, i);
        // NaN is reflexively equal under bitwise comparison.
        let mut n = base.clone();
        n.focus_ring_color[0] = f32::NAN;
        assert_eq!(n, n.clone());
    }

    #[test]
    fn elements_respect_gates() {
        let paint = FocusRingPaint::default();
        let cfg = AppearanceConfig::default();
        let scale = Scale::from(1.0);
        let rect = r(10, 10, 100, 100);
        assert_eq!(build_ring_elements(&paint, rect, scale, 1.0, &cfg, true, 0).len(), 4);
        assert_eq!(build_ring_elements(&paint, rect, scale, 1.0, &cfg, false, MAX_INACTIVE_SLOTS - 1).len(), 4);
        assert!(build_ring_elements(&paint, rect, scale, 1.0, &cfg, false, MAX_INACTIVE_SLOTS).is_empty());
        assert!(build_ring_elements(&paint, rect, scale, 0.0, &cfg, true, 0).is_empty());
        let mut off = cfg.clone();
        off.focus_ring_width = 0;
        assert!(build_ring_elements(&paint, rect, scale, 1.0, &off, true, 0).is_empty());
        let mut clear = cfg.clone();
        clear.focus_ring_color[3] = 0.0;
        assert!(build_ring_elements(&paint, rect, scale, 1.0, &clear, true, 0).is_empty());
    }

    #[test]
    fn ring_damage_tracks_color_and_opacity_without_geometry_changes() {
        use smithay::{
            backend::renderer::{damage::OutputDamageTracker, element::Element},
            utils::Transform,
        };

        let paint = FocusRingPaint::default();
        let mut cfg = AppearanceConfig::default();
        let scale = Scale::from(1.0);
        let rect = r(10, 10, 100, 100);
        let mut tracker = OutputDamageTracker::new((200, 200), scale, Transform::Normal);
        let first = build_ring_elements(&paint, rect, scale, 1.0, &cfg, true, 0);
        assert!(tracker.damage_output(0, &first).unwrap().0.is_some());
        let same = build_ring_elements(&paint, rect, scale, 1.0, &cfg, true, 0);
        assert!(tracker.damage_output(1, &same).unwrap().0.is_none());

        cfg.focus_ring_color = [0.0, 1.0, 0.0, 1.0];
        let recolored = build_ring_elements(&paint, rect, scale, 1.0, &cfg, true, 0);
        for (old, new) in same.iter().zip(&recolored) {
            assert_eq!(old.id(), new.id());
            assert_eq!(old.geometry(scale), new.geometry(scale));
            assert_ne!(old.current_commit(), new.current_commit());
        }
        assert!(tracker.damage_output(1, &recolored).unwrap().0.is_some());
        assert!(tracker.damage_output(1, &recolored).unwrap().0.is_none());

        let faded = build_ring_elements(&paint, rect, scale, 0.5, &cfg, true, 0);
        assert_ne!(recolored[0].current_commit(), faded[0].current_commit());
        assert!(tracker.damage_output(1, &faded).unwrap().0.is_some());
        let faded_again = build_ring_elements(&paint, rect, scale, 0.5, &cfg, true, 0);
        assert!(tracker.damage_output(1, &faded_again).unwrap().0.is_none());
    }

    #[test]
    fn ring_slots_keep_independent_color_commits() {
        use smithay::backend::renderer::element::Element;

        let paint = FocusRingPaint::default();
        let mut cfg = AppearanceConfig::default();
        let scale = Scale::from(1.0);
        let rect = r(10, 10, 100, 100);
        let active = build_ring_elements(&paint, rect, scale, 1.0, &cfg, true, 0);
        let inactive = build_ring_elements(&paint, rect, scale, 1.0, &cfg, false, 0);
        let other = build_ring_elements(&paint, rect, scale, 1.0, &cfg, false, 1);
        cfg.inactive_border_color = [1.0, 0.0, 0.0, 1.0];
        let updated = build_ring_elements(&paint, rect, scale, 1.0, &cfg, false, 0);
        assert_eq!(inactive[0].id(), updated[0].id());
        assert_ne!(inactive[0].current_commit(), updated[0].current_commit());
        let active_again = build_ring_elements(&paint, rect, scale, 1.0, &cfg, true, 0);
        assert_eq!(active[0].current_commit(), active_again[0].current_commit());

        // Restoring the original colour on another slot must not dirty it.
        cfg.inactive_border_color = DEFAULT_INACTIVE_COLOR;
        let other_again = build_ring_elements(&paint, rect, scale, 1.0, &cfg, false, 1);
        assert_eq!(other[0].current_commit(), other_again[0].current_commit());
    }

}
