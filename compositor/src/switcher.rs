// SPDX-License-Identifier: GPL-3.0-or-later
//! Live `Alt+Tab` window switcher: pure selection state plus the Marshmallow
//! frosted-acrylic HUD rasterizer. The state is generic over the window handle
//! so it is unit-testable without a Wayland display.

use std::{
    cell::RefCell,
    collections::hash_map::DefaultHasher,
    hash::{Hash, Hasher},
    ops::Range,
    rc::Rc,
};

use smithay::{
    backend::{
        allocator::Fourcc,
        renderer::element::{memory::MemoryRenderBuffer, Id},
    },
    desktop::Window,
    utils::{Logical, Rectangle, Transform},
};

use crate::{
    app_icons::AppIcons,
    overview_text::{centered_text_rgba, monogram_rgba, Glyphs},
    window_effects::rounded_rect_sdf,
};

/// Cards shown at once; more windows scroll around the selection.
pub const MAX_VISIBLE: usize = 6;
pub const PANEL_RADIUS: i32 = 18;
const CARD_W: i32 = 132;
const CARD_H: i32 = 112;
const CARD_GAP: i32 = 10;
const PAD: i32 = 18;
/// Transparent logical border that holds the soft drop shadow.
const MARGIN: i32 = 28;
const CARD_RADIUS: f32 = 12.0;
/// Logical edge of a card's letter badge, or of the app icon drawn in its place.
pub(crate) const BADGE: i32 = 48;
/// Opacity of a minimized window's badge or icon.
pub(crate) const MINIMIZED_DIM: f32 = 0.72;

#[derive(Debug, Clone)]
pub struct SwitcherEntry<W = Window> {
    pub window: W,
    pub title: String,
    pub app_id: String,
    pub minimized: bool,
    pub workspace: u8,
}

#[derive(Debug, Clone)]
pub struct WindowSwitcher<W = Window> {
    pub entries: Vec<SwitcherEntry<W>>,
    pub selected: usize,
    /// The Alt/Super chord that opened the switcher is still held.
    pub active_modifier_held: bool,
}

impl<W: PartialEq> WindowSwitcher<W> {
    /// Skip the first MRU card only when the user already has window focus.
    pub fn open_from_entries(entries: Vec<SwitcherEntry<W>>, has_focus: bool, reverse: bool) -> Option<Self> {
        if entries.is_empty() {
            return None;
        }
        let selected = match entries.len() {
            len if reverse => len - 1,
            len if has_focus && len > 1 => 1,
            _ => 0,
        };
        Some(Self { entries, selected, active_modifier_held: true })
    }

    pub fn step(&mut self, reverse: bool) {
        let len = self.entries.len();
        if len == 0 {
            return;
        }
        self.selected = if reverse { (self.selected + len - 1) % len } else { (self.selected + 1) % len };
    }

    #[allow(dead_code)]
    pub fn selected_window(&self) -> Option<&W> {
        self.entries.get(self.selected).map(|entry| &entry.window)
    }

    pub fn selected_entry(&self) -> Option<&SwitcherEntry<W>> {
        self.entries.get(self.selected)
    }

    /// Returns `false` when no entries remain and the HUD must close.
    pub fn remove_window(&mut self, window: &W) -> bool {
        if let Some(index) = self.entries.iter().position(|entry| &entry.window == window) {
            self.entries.remove(index);
            if index < self.selected {
                self.selected -= 1;
            }
        }
        self.selected = self.selected.min(self.entries.len().saturating_sub(1));
        !self.entries.is_empty()
    }

    /// Entries drawn as cards: a window of at most [`MAX_VISIBLE`] around the selection.
    pub fn visible_range(&self) -> Range<usize> {
        let len = self.entries.len();
        if len <= MAX_VISIBLE {
            return 0..len;
        }
        let start = self.selected.saturating_sub(MAX_VISIBLE / 2 - 1).min(len - MAX_VISIBLE);
        start..start + MAX_VISIBLE
    }
}

/// Keys the HUD handles while it is open.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SwitcherKey {
    Cancel,
    Confirm,
    Step(bool),
}

/// Geometry of a rasterized HUD, all logical except `raster`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct HudGeometry {
    /// Buffer size in physical pixels.
    pub raster: (i32, i32),
    /// Buffer size in logical pixels (panel plus shadow margin).
    pub size: (i32, i32),
    /// Panel rectangle relative to the buffer's top-left.
    pub panel: Rectangle<i32, Logical>,
}

#[derive(Debug)]
pub struct HudRaster {
    /// Premultiplied RGBA8888.
    pub pixels: Vec<u8>,
    pub geometry: HudGeometry,
}

pub(crate) fn hex(rgb: u32) -> [f32; 3] {
    [(rgb >> 16 & 0xff) as f32 / 255.0, (rgb >> 8 & 0xff) as f32 / 255.0, (rgb & 0xff) as f32 / 255.0]
}

fn smoothstep(t: f32) -> f32 {
    let t = t.clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

fn coverage(d: f32, aa: f32) -> f32 {
    (0.5 - d / aa).clamp(0.0, 1.0)
}

/// Deterministic pastel from a stable key (the app id, else the title).
fn pastel(key: &str) -> [f32; 3] {
    let mut hasher = DefaultHasher::new();
    key.to_lowercase().hash(&mut hasher);
    let hue = (hasher.finish() % 360) as f32;
    let (s, l) = (0.55_f32, 0.82_f32);
    let c = (1.0 - (2.0 * l - 1.0).abs()) * s;
    let x = c * (1.0 - ((hue / 60.0) % 2.0 - 1.0).abs());
    let m = l - c / 2.0;
    let (r, g, b) = match (hue / 60.0) as u32 {
        0 => (c, x, 0.0),
        1 => (x, c, 0.0),
        2 => (0.0, c, x),
        3 => (0.0, x, c),
        4 => (x, 0.0, c),
        _ => (c, 0.0, x),
    };
    [r + m, g + m, b + m]
}

fn monogram_char(entry_title: &str, app_id: &str) -> char {
    entry_title.chars().chain(app_id.chars()).find(|ch| ch.is_alphanumeric())
        .map_or('?', |ch| ch.to_uppercase().next().unwrap_or(ch))
}

/// Premultiplied float canvas addressed in logical coordinates.
pub(crate) struct Canvas {
    w: i32,
    h: i32,
    scale: f32,
    px: Vec<[f32; 4]>,
}

pub(crate) type Rect = (f32, f32, f32, f32);

impl Canvas {
    pub(crate) fn new(logical_w: i32, logical_h: i32, scale: i32) -> Self {
        let (w, h) = (logical_w * scale, logical_h * scale);
        Self { w, h, scale: scale as f32, px: vec![[0.0; 4]; (w * h) as usize] }
    }

    fn over(&mut self, x: i32, y: i32, rgb: [f32; 3], alpha: f32) {
        if alpha <= 0.0 || x < 0 || y < 0 || x >= self.w || y >= self.h {
            return;
        }
        let a = alpha.min(1.0);
        let pixel = &mut self.px[(y * self.w + x) as usize];
        let keep = 1.0 - a;
        for c in 0..3 {
            pixel[c] = rgb[c] * a + pixel[c] * keep;
        }
        pixel[3] = a + pixel[3] * keep;
    }

    /// Visit every pixel near a rounded rectangle with `(lx, ly, signed distance)`.
    fn shape(&mut self, rect: Rect, radius: f32, pad: f32, paint: impl Fn(f32, f32, f32) -> Option<([f32; 3], f32)>) {
        let (rx, ry, rw, rh) = rect;
        let s = self.scale;
        let x0 = (((rx - pad) * s).floor() as i32).max(0);
        let y0 = (((ry - pad) * s).floor() as i32).max(0);
        let x1 = (((rx + rw + pad) * s).ceil() as i32).min(self.w);
        let y1 = (((ry + rh + pad) * s).ceil() as i32).min(self.h);
        let (cx, cy, hw, hh) = (rx + rw / 2.0, ry + rh / 2.0, rw / 2.0, rh / 2.0);
        for y in y0..y1 {
            let ly = (y as f32 + 0.5) / s;
            for x in x0..x1 {
                let lx = (x as f32 + 0.5) / s;
                let d = rounded_rect_sdf(lx - cx, ly - cy, hw, hh, radius);
                if let Some((rgb, a)) = paint(lx, ly, d) {
                    self.over(x, y, rgb, a);
                }
            }
        }
    }

    pub(crate) fn fill(&mut self, rect: Rect, radius: f32, rgb: [f32; 3], alpha: f32) {
        let aa = 1.0 / self.scale;
        self.shape(rect, radius, 1.0, |_, _, d| Some((rgb, alpha * coverage(d, aa))));
    }

    pub(crate) fn ring(&mut self, rect: Rect, radius: f32, thickness: f32, rgb: [f32; 3], alpha: f32) {
        let aa = 1.0 / self.scale;
        self.shape(rect, radius, 1.0, |_, _, d| {
            Some((rgb, alpha * coverage(d, aa) * (1.0 - coverage(d + thickness, aa))))
        });
    }

    /// Soft shadow of `rect` shifted down by `offset`, hidden under `rect` itself.
    pub(crate) fn shadow(&mut self, rect: Rect, radius: f32, blur: f32, offset: f32, rgb: [f32; 3], alpha: f32) {
        let aa = 1.0 / self.scale;
        let (rx, ry, rw, rh) = rect;
        let (cx, cy, hw, hh) = (rx + rw / 2.0, ry + rh / 2.0, rw / 2.0, rh / 2.0);
        let shifted = (rx, ry + offset, rw, rh);
        self.shape(shifted, radius, blur + 1.0, |lx, ly, d| {
            let falloff = 1.0 - smoothstep((d + 0.5 * blur) / (1.5 * blur));
            let own = rounded_rect_sdf(lx - cx, ly - cy, hw, hh, radius);
            Some((rgb, alpha * falloff * (own / aa + 0.5).clamp(0.0, 1.0)))
        });
    }

    /// Thin bright highlight hugging the top edge of the shape.
    pub(crate) fn top_specular(&mut self, rect: Rect, radius: f32, alpha: f32) {
        let aa = 1.0 / self.scale;
        let top = rect.1;
        let reach = radius * 1.6;
        self.shape(rect, radius, 1.0, |_, ly, d| {
            let edge = coverage(d, aa) * (1.0 - coverage(d + 1.5, aa));
            let weight = (1.0 - (ly - top) / reach).clamp(0.0, 1.0);
            Some(([1.0, 1.0, 1.0], alpha * edge * weight))
        });
    }

    /// Tint a premultiplied-white coverage mask (physical pixels) onto the canvas.
    pub(crate) fn mask(&mut self, mask: &[u8], mw: i32, mh: i32, origin: (f32, f32), rgb: [f32; 3], alpha: f32) {
        let ox = (origin.0 * self.scale).round() as i32;
        let oy = (origin.1 * self.scale).round() as i32;
        for y in 0..mh {
            for x in 0..mw {
                let cover = f32::from(mask[((y * mw + x) * 4 + 3) as usize]) / 255.0;
                if cover > 0.0 {
                    self.over(ox + x, oy + y, rgb, cover * alpha);
                }
            }
        }
    }

    pub(crate) fn into_pixels(self) -> Vec<u8> {
        let mut out = Vec::with_capacity(self.px.len() * 4);
        for p in self.px {
            let a = (p[3].clamp(0.0, 1.0) * 255.0).round() as u8;
            for c in 0..3 {
                out.push(((p[c].clamp(0.0, 1.0) * 255.0).round() as u8).min(a));
            }
            out.push(a);
        }
        out
    }
}

/// Logical `(x, y, w, h)` of card `slot` (relative to the HUD buffer).
fn card_rect(slot: usize) -> Rect {
    ((MARGIN + PAD + slot as i32 * (CARD_W + CARD_GAP)) as f32, (MARGIN + PAD) as f32, CARD_W as f32, CARD_H as f32)
}

/// Logical `(x, y, w, h)` of card `slot`'s badge (relative to the HUD buffer).
pub(crate) fn badge_rect(slot: usize) -> Rect {
    let card = card_rect(slot);
    (card.0 + ((CARD_W - BADGE) / 2) as f32, card.1 + 22.0, BADGE as f32, BADGE as f32)
}

/// Logical size of the HUD buffer (panel plus shadow margin) for `count` cards.
pub(crate) fn hud_size(count: usize) -> (i32, i32) {
    let count = count.clamp(1, MAX_VISIBLE) as i32;
    let panel_w = 2 * PAD + count * CARD_W + (count - 1) * CARD_GAP;
    (panel_w + 2 * MARGIN, 2 * PAD + CARD_H + 2 * MARGIN)
}

/// Rasterize the frosted HUD for the current selection. `icons[slot]` marks
/// visible cards whose app icon is drawn over the badge by the renderer: the
/// letter badge is left out there, and every other pixel is unchanged.
pub fn render_hud_rgba<W: PartialEq>(
    switcher: &WindowSwitcher<W>, scale: i32, glyphs: &mut Glyphs, icons: &[bool],
) -> Option<HudRaster> {
    let range = switcher.visible_range();
    let count = range.len();
    if count == 0 {
        return None;
    }
    let scale = scale.clamp(1, 4);
    let (total_w, total_h) = hud_size(count);
    let (panel_w, panel_h) = (total_w - 2 * MARGIN, total_h - 2 * MARGIN);
    let mut canvas = Canvas::new(total_w, total_h, scale);
    let ink = hex(0x4B3A53);
    let panel: Rect = (MARGIN as f32, MARGIN as f32, panel_w as f32, panel_h as f32);
    let radius = PANEL_RADIUS as f32;

    canvas.shadow(panel, radius, 22.0, 6.0, [0.24, 0.12, 0.2], 0.34);
    canvas.fill(panel, radius, hex(0xFCF8FC), 0.88);
    canvas.ring(panel, radius, 1.5, hex(0xDDD0E6), 1.0);
    canvas.top_specular(panel, radius, 0.7);

    for (slot, index) in range.enumerate() {
        let entry = &switcher.entries[index];
        let selected = index == switcher.selected;
        let card = card_rect(slot);
        if selected {
            canvas.shadow(card, CARD_RADIUS, 9.0, 3.0, [0.3, 0.18, 0.4], 0.30);
            canvas.fill(card, CARD_RADIUS, hex(0xEDE2F7), 1.0);
            canvas.ring(card, CARD_RADIUS, 2.0, hex(0xA888D4), 1.0);
        } else {
            canvas.fill(card, CARD_RADIUS, hex(0xF5EFF7), 1.0);
        }
        let dim = if entry.minimized { MINIMIZED_DIM } else { 1.0 };
        if !icons.get(slot).copied().unwrap_or(false) {
            let badge = badge_rect(slot);
            let key = if entry.app_id.is_empty() { entry.title.as_str() } else { entry.app_id.as_str() };
            canvas.fill(badge, 14.0, pastel(key), dim);
            let glyph = monogram_char(&entry.title, &entry.app_id);
            let size = BADGE * scale;
            if let Some(mask) = monogram_rgba(glyph, 26.0 * scale as f32, size) {
                canvas.mask(&mask, size, size, (badge.0, badge.1), ink, dim);
            }
        }
        let label = if !entry.title.is_empty() { entry.title.as_str() }
            else if !entry.app_id.is_empty() { entry.app_id.as_str() } else { "Window" };
        let text_w = CARD_W - 12;
        if let Some(mask) = centered_text_rgba(label, text_w, scale, glyphs) {
            canvas.mask(&mask, text_w * scale, 22 * scale, (card.0 + 6.0, card.1 + 78.0), ink, dim);
        }
        if entry.minimized {
            let pill: Rect = (card.0 + (CARD_W - 46) as f32, card.1 + 4.0, 40.0, 18.0);
            canvas.fill(pill, 9.0, hex(0xF5D491), 0.96);
            if let Some(mask) = centered_text_rgba("MIN", 40, scale, glyphs) {
                canvas.mask(&mask, 40 * scale, 22 * scale, (pill.0, pill.1 - 2.0), hex(0x6B4F1D), 1.0);
            }
        }
    }

    Some(HudRaster {
        pixels: canvas.into_pixels(),
        geometry: HudGeometry {
            raster: (total_w * scale, total_h * scale),
            size: (total_w, total_h),
            panel: Rectangle::new((MARGIN, MARGIN).into(), (panel_w, panel_h).into()),
        },
    })
}

struct CachedHud {
    key: u64,
    buffer: MemoryRenderBuffer,
    geometry: HudGeometry,
}

/// Render-side storage for the switcher: raster cache, glyphs, last panel
/// placement (for the frosted backdrop), the blurred-backdrop cache and the
/// app icon cache shared with the Overview paint.
#[derive(Default)]
pub struct SwitcherPaint {
    cache: RefCell<Option<CachedHud>>,
    glyphs: RefCell<Glyphs>,
    pub(crate) icons: Rc<AppIcons>,
    /// Render identity and global logical rectangle of the panel last drawn.
    pub(crate) panel: RefCell<Option<(Id, Rectangle<i32, Logical>)>>,
    pub(crate) blur: crate::render::backdrop::HudBlurCache,
}

fn content_key<W: PartialEq>(switcher: &WindowSwitcher<W>, scale: i32, icons: &[bool]) -> u64 {
    let mut hasher = DefaultHasher::new();
    scale.hash(&mut hasher);
    icons.hash(&mut hasher);
    switcher.selected.hash(&mut hasher);
    switcher.entries.len().hash(&mut hasher);
    for index in switcher.visible_range() {
        let entry = &switcher.entries[index];
        (&entry.title, &entry.app_id, entry.minimized).hash(&mut hasher);
    }
    hasher.finish()
}

impl SwitcherPaint {
    /// Paint sharing `icons` with the Overview, so each app ID is resolved once.
    pub fn with_icons(icons: Rc<AppIcons>) -> Self {
        Self { icons, ..Self::default() }
    }

    /// The cached HUD raster; `icons` is as for [`render_hud_rgba`].
    pub fn with_hud<W: PartialEq, T>(
        &self, switcher: &WindowSwitcher<W>, scale: i32, icons: &[bool],
        f: impl FnOnce(&MemoryRenderBuffer, HudGeometry) -> T,
    ) -> Option<T> {
        let scale = scale.clamp(1, 4);
        let key = content_key(switcher, scale, icons);
        let mut cache = self.cache.borrow_mut();
        if cache.as_ref().map_or(true, |cached| cached.key != key) {
            let raster = render_hud_rgba(switcher, scale, &mut self.glyphs.borrow_mut(), icons)?;
            let buffer = MemoryRenderBuffer::from_slice(
                &raster.pixels, Fourcc::Abgr8888, raster.geometry.raster, 1, Transform::Normal, None);
            *cache = Some(CachedHud { key, buffer, geometry: raster.geometry });
        }
        cache.as_ref().map(|cached| f(&cached.buffer, cached.geometry))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn entry(id: u32, minimized: bool) -> SwitcherEntry<u32> {
        SwitcherEntry { window: id, title: format!("Window {id}"), app_id: format!("app.{id}"), minimized, workspace: 1 }
    }

    fn entries(count: u32) -> Vec<SwitcherEntry<u32>> {
        (0..count).map(|id| entry(id, false)).collect()
    }

    #[test]
    fn open_preselects_the_previous_window() {
        assert!(WindowSwitcher::<u32>::open_from_entries(vec![], true, false).is_none());
        assert_eq!(WindowSwitcher::open_from_entries(entries(1), true, false).unwrap().selected, 0);
        assert_eq!(WindowSwitcher::open_from_entries(entries(1), true, true).unwrap().selected, 0);
        assert_eq!(WindowSwitcher::open_from_entries(entries(4), true, false).unwrap().selected, 1);
        assert_eq!(WindowSwitcher::open_from_entries(entries(4), true, true).unwrap().selected, 3);
        assert_eq!(WindowSwitcher::open_from_entries(entries(2), true, true).unwrap().selected, 1);
    }

    #[test]
    fn step_wraps_in_both_directions() {
        let mut switcher = WindowSwitcher::open_from_entries(entries(3), true, false).unwrap();
        assert_eq!(switcher.selected_window(), Some(&1));
        switcher.step(false);
        assert_eq!(switcher.selected, 2);
        switcher.step(false);
        assert_eq!(switcher.selected, 0);
        switcher.step(true);
        assert_eq!(switcher.selected, 2);
        switcher.step(true);
        switcher.step(true);
        assert_eq!(switcher.selected, 0);
    }

    #[test]
    fn remove_window_keeps_selection_valid_and_reports_empty() {
        let mut switcher = WindowSwitcher::open_from_entries(entries(4), true, false).unwrap();
        switcher.selected = 2;
        assert!(switcher.remove_window(&0));
        assert_eq!(switcher.selected_window(), Some(&2), "earlier removal follows the selection");
        assert!(switcher.remove_window(&2));
        assert_eq!(switcher.selected_window(), Some(&3), "removing the selection picks the next card");
        assert!(switcher.remove_window(&3));
        assert_eq!(switcher.selected_window(), Some(&1), "last card clamps backwards");
        assert!(switcher.remove_window(&99));
        assert!(!switcher.remove_window(&1));
        assert_eq!(switcher.selected_window(), None);
    }

    #[test]
    fn visible_range_scrolls_around_the_selection() {
        let mut switcher = WindowSwitcher::open_from_entries(entries(10), true, false).unwrap();
        assert_eq!(switcher.visible_range(), 0..6);
        switcher.selected = 5;
        assert_eq!(switcher.visible_range(), 3..9);
        switcher.selected = 9;
        assert_eq!(switcher.visible_range(), 4..10);
        for selected in 0..10 {
            switcher.selected = selected;
            assert!(switcher.visible_range().contains(&selected));
        }
    }

    fn alpha_at(raster: &HudRaster, x: i32, y: i32, scale: i32) -> [u8; 4] {
        let width = raster.geometry.raster.0;
        let i = (((y * scale) * width + x * scale) * 4) as usize;
        [raster.pixels[i], raster.pixels[i + 1], raster.pixels[i + 2], raster.pixels[i + 3]]
    }

    #[test]
    fn hud_raster_is_rounded_frosted_and_marks_the_selected_card() {
        let mut switcher = WindowSwitcher::open_from_entries(entries(3), true, false).unwrap();
        switcher.entries[2].minimized = true;
        let mut glyphs = Glyphs::default();
        let raster = render_hud_rgba(&switcher, 1, &mut glyphs, &[]).unwrap();
        let (w, h) = raster.geometry.raster;
        assert_eq!(raster.pixels.len(), (w * h * 4) as usize);
        assert!(raster.pixels.chunks_exact(4).any(|p| p[3] > 0));
        // Premultiplied invariants hold everywhere.
        assert!(raster.pixels.chunks_exact(4).all(|p| p[0] <= p[3] && p[1] <= p[3] && p[2] <= p[3]));
        // Far corner and the panel's rounded corner are transparent-ish, the center is not.
        assert_eq!(alpha_at(&raster, 0, 0, 1)[3], 0);
        let panel = raster.geometry.panel;
        let corner = alpha_at(&raster, panel.loc.x, panel.loc.y, 1)[3];
        let center = alpha_at(&raster, panel.loc.x + panel.size.w / 2, panel.loc.y + 4, 1)[3];
        assert!(corner < 120, "rounded corner must not be solid: {corner}");
        assert!(center > 200, "panel body is acrylic: {center}");
        // Selected (slot 1) and unselected (slot 0) cards differ in the same spot.
        let probe = |slot: usize| {
            let (x, y, _, ch) = card_rect(slot);
            alpha_at(&raster, x as i32 + 20, (y + ch) as i32 - 6, 1)
        };
        assert_ne!(probe(0), probe(1));
        assert_ne!(probe(1), probe(2));
        // The accent ring is a different, stronger color than the card fill.
        let (x, y, _, _) = card_rect(1);
        assert_ne!(alpha_at(&raster, x as i32 + 60, y as i32, 1), alpha_at(&raster, x as i32 + 60, y as i32 + 8, 1));
    }

    #[test]
    fn hud_rasterizes_at_hidpi_and_scrolls_long_lists() {
        let mut switcher = WindowSwitcher::open_from_entries(entries(9), true, false).unwrap();
        let mut glyphs = Glyphs::default();
        let one = render_hud_rgba(&switcher, 1, &mut glyphs, &[]).unwrap();
        let two = render_hud_rgba(&switcher, 2, &mut glyphs, &[]).unwrap();
        assert_eq!(two.geometry.raster, (one.geometry.raster.0 * 2, one.geometry.raster.1 * 2));
        assert_eq!(one.geometry.size, two.geometry.size);
        switcher.selected = 8;
        let scrolled = render_hud_rgba(&switcher, 1, &mut glyphs, &[]).unwrap();
        assert_eq!(scrolled.geometry, one.geometry, "six cards regardless of scroll position");
        assert_ne!(scrolled.pixels, one.pixels);
    }

    #[test]
    fn icon_slots_leave_out_only_their_letter_badge() {
        let switcher = WindowSwitcher::open_from_entries(entries(3), true, false).unwrap();
        let mut glyphs = Glyphs::default();
        let plain = render_hud_rgba(&switcher, 1, &mut glyphs, &[]).unwrap();
        assert_eq!(render_hud_rgba(&switcher, 1, &mut glyphs, &[false; 3]).unwrap().pixels, plain.pixels);
        let iconned = render_hud_rgba(&switcher, 1, &mut glyphs, &[false, true, false]).unwrap();
        assert_eq!(iconned.geometry, plain.geometry);
        let (bx, by, bw, bh) = badge_rect(1);
        let inside = |x: i32, y: i32| {
            x >= bx as i32 && x < (bx + bw) as i32 && y >= by as i32 && y < (by + bh) as i32
        };
        let (w, h) = plain.geometry.raster;
        let mut changed = 0;
        for y in 0..h {
            for x in 0..w {
                let (before, after) = (alpha_at(&plain, x, y, 1), alpha_at(&iconned, x, y, 1));
                if inside(x, y) {
                    changed += usize::from(before != after);
                } else {
                    assert_eq!(before, after, "pixel {x},{y} outside the icon slot changed");
                }
            }
        }
        assert!(changed > (bw * bh) as usize / 2, "the letter badge is left out: {changed}");
        // The icon slot shows the plain card beneath the icon.
        let (cx, cy) = ((bx + bw / 2.0) as i32, (by + bh / 2.0) as i32);
        assert_eq!(alpha_at(&iconned, cx, cy, 1), alpha_at(&iconned, cx, by as i32 - 6, 1));
        assert_ne!(alpha_at(&plain, cx, cy, 1), alpha_at(&plain, cx, by as i32 - 6, 1));
    }

    #[test]
    fn pastel_is_stable_and_light() {
        assert_eq!(pastel("org.kde.konsole"), pastel("ORG.KDE.KONSOLE"));
        assert_ne!(pastel("firefox"), pastel("foot"));
        assert!(pastel("anything").iter().all(|c| *c >= 0.5));
    }
}
