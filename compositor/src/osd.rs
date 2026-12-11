// SPDX-License-Identifier: GPL-3.0-or-later
//! Marshmallow frosted-glass on-screen display: a compact capsule that
//! confirms workspace, layout, reload, pin and floating changes. Pure
//! lifecycle policy plus a cached rasterizer; the renderer only blends the
//! cached buffer with a fade alpha, so fade frames allocate no pixels.

use std::{cell::{Cell, RefCell}, time::Instant};

use smithay::{
    backend::{
        allocator::Fourcc,
        renderer::element::{memory::MemoryRenderBuffer, Id},
    },
    utils::{Logical, Rectangle, Transform},
};

use crate::{
    overview_text::{centered_text_rgba, measure_text, Glyphs},
    switcher::{hex, Canvas, HudGeometry, Rect},
};

/// Fully opaque for this long, then fades out.
pub const HOLD_MS: u64 = 1100;
pub const FADE_MS: u64 = 220;
pub const HEIGHT: i32 = 42;
/// Full capsule.
pub const RADIUS: i32 = 21;
/// Gap between the capsule's bottom edge and the usable area's bottom edge.
pub const BOTTOM_GAP: i32 = 28;
/// Transparent logical border that holds the soft drop shadow.
const MARGIN: i32 = 28;
const PAD_LEFT: i32 = 16;
const PAD_RIGHT: i32 = 18;
const DOT: i32 = 12;
const GAP: i32 = 10;
const STRIP_GAP: i32 = 14;
const TEXT_HEIGHT: i32 = 22;
const MAX_TEXT_WIDTH: i32 = 360;
/// The dot strip always shows at least this many workspaces.
pub const MIN_STRIP: u8 = 4;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum OsdKind {
    /// `active` of `count` workspaces, both one-based.
    Workspace { active: u8, count: u8 },
    Layout(String),
    Reload,
    Pinned(bool),
    Floating(bool),
    /// Screen magnification in whole percent.
    Zoom(u16),
}

impl OsdKind {
    pub fn label(&self) -> String {
        match self {
            Self::Workspace { active, .. } => format!("Workspace {active}"),
            Self::Layout(name) => format!("Layout \u{b7} {name}"),
            Self::Reload => "Config reloaded".to_owned(),
            Self::Pinned(true) => "Pinned".to_owned(),
            Self::Pinned(false) => "Unpinned".to_owned(),
            Self::Floating(true) => "Floating".to_owned(),
            Self::Floating(false) => "Tiled".to_owned(),
            Self::Zoom(percent) => format!("Zoom {percent}%"),
        }
    }

    fn accent(&self) -> u32 {
        match self {
            Self::Workspace { .. } => 0xA888D4,
            Self::Layout(_) => 0x7CC7B2,
            Self::Reload => 0x86B7E8,
            Self::Pinned(_) => 0xF2A98B,
            Self::Floating(_) => 0xE59AC0,
            Self::Zoom(_) => 0x9CCBE6,
        }
    }

    fn strip(&self) -> Option<(u8, u8)> {
        match *self {
            Self::Workspace { active, count } => Some((active, count.max(active).max(MIN_STRIP).min(9))),
            _ => None,
        }
    }
}

#[derive(Debug, Clone)]
pub struct Osd {
    pub kind: OsdKind,
    pub started: Instant,
}

impl Osd {
    pub fn new(kind: OsdKind, now: Instant) -> Self { Self { kind, started: now } }

    /// `None` once the pill is gone and must be dropped.
    pub fn opacity(&self, now: Instant, animated: bool) -> Option<f32> {
        let elapsed = now.saturating_duration_since(self.started);
        opacity_at(elapsed.as_millis().min(u128::from(u64::MAX)) as u64, animated)
    }
}

fn smoothstep(t: f32) -> f32 {
    let t = t.clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

/// Opacity after `elapsed_ms`: held, faded, then gone. Without animation the
/// pill simply disappears at the end of the hold.
pub fn opacity_at(elapsed_ms: u64, animated: bool) -> Option<f32> {
    if elapsed_ms < HOLD_MS { return Some(1.0); }
    if !animated || elapsed_ms >= HOLD_MS + FADE_MS { return None; }
    Some(1.0 - smoothstep((elapsed_ms - HOLD_MS) as f32 / FADE_MS as f32))
}

/// Top-left of the capsule's buffer, centered in `usable` above its bottom edge.
pub fn buffer_origin(usable: Rectangle<i32, Logical>, geometry: &HudGeometry) -> Option<(i32, i32)> {
    let (w, _) = geometry.size;
    let x = usable.loc.x.checked_add(((usable.size.w - w) / 2).max(0))?;
    let bottom = usable.loc.y.checked_add(usable.size.h)?;
    let pill_y = bottom.checked_sub(HEIGHT)?.checked_sub(BOTTOM_GAP)?;
    Some((x, pill_y.checked_sub(MARGIN)?))
}

pub struct OsdRaster {
    /// Premultiplied RGBA8888.
    pub pixels: Vec<u8>,
    pub geometry: HudGeometry,
}

/// Logical rectangles of the strip dots; the active one is an elongated pill.
pub fn dot_rects(count: u8, active: u8, x: f32, center_y: f32) -> Vec<(Rect, bool)> {
    let mut rects = Vec::new();
    let mut pen = x;
    for index in 1..=count {
        let current = index == active;
        let width = if current { 20.0 } else { 8.0 };
        rects.push(((pen, center_y - 4.0, width, 8.0), current));
        pen += width + 6.0;
    }
    rects
}

fn strip_width(count: u8, active: u8) -> f32 {
    dot_rects(count, active, 0.0, 0.0).last().map_or(0.0, |((x, _, w, _), _)| x + w)
}

pub fn render_osd_rgba(kind: &OsdKind, scale: i32, glyphs: &mut Glyphs) -> Option<OsdRaster> {
    let scale = scale.clamp(1, 4);
    let label = kind.label();
    let text_w = ((measure_text(&label)?.ceil() as i32) + 8).clamp(16, MAX_TEXT_WIDTH);
    let strip = kind.strip();
    let strip_w = strip.map_or(0.0, |(active, count)| strip_width(count, active));
    let mut content = PAD_LEFT + DOT + GAP + text_w + PAD_RIGHT;
    if strip.is_some() { content += STRIP_GAP + strip_w.ceil() as i32; }
    let (total_w, total_h) = (content + 2 * MARGIN, HEIGHT + 2 * MARGIN);
    let mut canvas = Canvas::new(total_w, total_h, scale);
    let ink = hex(0x4B3A53);
    let pill: Rect = (MARGIN as f32, MARGIN as f32, content as f32, HEIGHT as f32);
    let radius = RADIUS as f32;

    canvas.shadow(pill, radius, 16.0, 5.0, [0.24, 0.12, 0.2], 0.30);
    canvas.fill(pill, radius, hex(0xFCF8FC), 0.86);
    canvas.ring(pill, radius, 1.5, hex(0xDDD0E6), 1.0);
    canvas.top_specular(pill, radius, 0.7);

    let center_y = MARGIN as f32 + HEIGHT as f32 / 2.0;
    let accent = hex(kind.accent());
    let dot_x = (MARGIN + PAD_LEFT) as f32;
    let dot: Rect = (dot_x, center_y - DOT as f32 / 2.0, DOT as f32, DOT as f32);
    canvas.fill((dot.0 - 2.0, dot.1 - 2.0, dot.2 + 4.0, dot.3 + 4.0), DOT as f32 / 2.0 + 2.0, accent, 0.28);
    canvas.fill(dot, DOT as f32 / 2.0, accent, 1.0);

    let text_x = dot_x + (DOT + GAP) as f32;
    if let Some(mask) = centered_text_rgba(&label, text_w, scale, glyphs) {
        canvas.mask(&mask, text_w * scale, TEXT_HEIGHT * scale,
            (text_x, center_y - TEXT_HEIGHT as f32 / 2.0), ink, 1.0);
    }
    if let Some((active, count)) = strip {
        let x = text_x + text_w as f32 + STRIP_GAP as f32;
        for (rect, current) in dot_rects(count, active, x, center_y) {
            let color = if current { hex(0xA888D4) } else { hex(0xCDBFE0) };
            canvas.fill(rect, 4.0, color, 1.0);
        }
    }

    Some(OsdRaster {
        pixels: canvas.into_pixels(),
        geometry: HudGeometry {
            raster: (total_w * scale, total_h * scale),
            size: (total_w, total_h),
            panel: Rectangle::new((MARGIN, MARGIN).into(), (content, HEIGHT).into()),
        },
    })
}

#[derive(Debug, PartialEq, Eq)]
struct OsdKey {
    text: String,
    accent: u32,
    strip: Option<(u8, u8)>,
    scale: i32,
    radius: i32,
}

struct CachedOsd {
    key: OsdKey,
    buffer: MemoryRenderBuffer,
    geometry: HudGeometry,
}

/// Render-side storage: raster cache, glyph cache, last placement (for the
/// frosted backdrop) and the blurred-backdrop cache.
#[derive(Default)]
pub struct OsdPaint {
    cache: RefCell<Option<CachedOsd>>,
    glyphs: RefCell<Glyphs>,
    /// Render identity and global logical rectangle of the capsule last drawn.
    pub(crate) pill: RefCell<Option<(Id, Rectangle<i32, Logical>)>>,
    pub(crate) blur: crate::render::backdrop::HudBlurCache,
    rasterizations: Cell<u32>,
}

impl OsdPaint {
    pub fn with_osd<T>(
        &self, kind: &OsdKind, scale: i32,
        f: impl FnOnce(&MemoryRenderBuffer, HudGeometry) -> T,
    ) -> Option<T> {
        let scale = scale.clamp(1, 4);
        let key = OsdKey { text: kind.label(), accent: kind.accent(), strip: kind.strip(), scale, radius: RADIUS };
        let mut cache = self.cache.borrow_mut();
        if cache.as_ref().map_or(true, |cached| cached.key != key) {
            let raster = render_osd_rgba(kind, scale, &mut self.glyphs.borrow_mut())?;
            self.rasterizations.set(self.rasterizations.get().wrapping_add(1));
            let buffer = MemoryRenderBuffer::from_slice(
                &raster.pixels, Fourcc::Abgr8888, raster.geometry.raster, 1, Transform::Normal, None);
            *cache = Some(CachedOsd { key, buffer, geometry: raster.geometry });
        }
        cache.as_ref().map(|cached| f(&cached.buffer, cached.geometry))
    }

    #[cfg(test)]
    pub fn rasterizations(&self) -> u32 { self.rasterizations.get() }
}


#[cfg(test)]
mod tests {
    use super::*;

    fn pixel(raster: &OsdRaster, scale: i32, lx: f32, ly: f32) -> [u8; 4] {
        let (w, _) = raster.geometry.raster;
        let (x, y) = ((lx * scale as f32) as i32, (ly * scale as f32) as i32);
        let i = ((y * w + x) * 4) as usize;
        [raster.pixels[i], raster.pixels[i + 1], raster.pixels[i + 2], raster.pixels[i + 3]]
    }

    #[test]
    fn lifecycle_holds_fades_and_expires() {
        assert_eq!(opacity_at(0, true), Some(1.0));
        assert_eq!(opacity_at(HOLD_MS - 1, true), Some(1.0));
        assert_eq!(opacity_at(HOLD_MS, true), Some(1.0));
        let mid = opacity_at(HOLD_MS + FADE_MS / 2, true).unwrap();
        assert!((mid - 0.5).abs() < 1e-3, "{mid}");
        let early = opacity_at(HOLD_MS + 20, true).unwrap();
        let late = opacity_at(HOLD_MS + 200, true).unwrap();
        assert!(1.0 > early && early > mid && mid > late && late > 0.0);
        assert_eq!(opacity_at(HOLD_MS + FADE_MS - 1, true).map(|v| v < 0.01), Some(true));
        assert_eq!(opacity_at(HOLD_MS + FADE_MS, true), None);
        assert_eq!(opacity_at(10_000, true), None);
    }

    #[test]
    fn reduced_motion_has_no_intermediate_fade_frames() {
        for elapsed in [0, 500, HOLD_MS - 1] { assert_eq!(opacity_at(elapsed, false), Some(1.0)); }
        for elapsed in [HOLD_MS, HOLD_MS + 1, HOLD_MS + 100, HOLD_MS + FADE_MS, 5_000] {
            assert_eq!(opacity_at(elapsed, false), None, "{elapsed}");
        }
    }

    #[test]
    fn osd_opacity_follows_the_wall_clock_and_a_new_osd_replaces_the_old_one() {
        let start = Instant::now();
        let mut osd = Osd::new(OsdKind::Reload, start);
        let late = start + std::time::Duration::from_millis(HOLD_MS + FADE_MS + 5);
        assert_eq!(osd.opacity(late, true), None);
        osd = Osd::new(OsdKind::Pinned(true), late);
        assert_eq!(osd.kind, OsdKind::Pinned(true));
        assert_eq!(osd.opacity(late, true), Some(1.0));
        // A clock that has not advanced (or moved back) never underflows.
        assert_eq!(osd.opacity(start, true), Some(1.0));
    }

    #[test]
    fn labels_cover_every_trigger() {
        assert_eq!(OsdKind::Workspace { active: 2, count: 4 }.label(), "Workspace 2");
        assert_eq!(OsdKind::Layout("English (US)".into()).label(), "Layout \u{b7} English (US)");
        assert_eq!(OsdKind::Reload.label(), "Config reloaded");
        assert_eq!(OsdKind::Pinned(true).label(), "Pinned");
        assert_eq!(OsdKind::Pinned(false).label(), "Unpinned");
        assert_eq!(OsdKind::Floating(true).label(), "Floating");
        assert_eq!(OsdKind::Floating(false).label(), "Tiled");
    }

    #[test]
    fn capsule_has_transparent_corners_text_ink_and_an_accent_dot() {
        let mut glyphs = Glyphs::default();
        for scale in [1, 2] {
            let raster = render_osd_rgba(&OsdKind::Reload, scale, &mut glyphs).unwrap();
            let (rw, rh) = raster.geometry.raster;
            assert_eq!(raster.pixels.len(), (rw * rh * 4) as usize);
            assert_eq!(raster.geometry.size.1, HEIGHT + 2 * MARGIN);
            assert_eq!(raster.geometry.panel.size.h, HEIGHT);
            // Outer buffer corner and the capsule's own bounding-box corner.
            assert_eq!(pixel(&raster, scale, 0.0, 0.0)[3], 0);
            let panel = raster.geometry.panel;
            let center = pixel(&raster, scale, (panel.loc.x + panel.size.w / 2) as f32, (panel.loc.y + 1) as f32);
            let corner = pixel(&raster, scale, panel.loc.x as f32 + 1.0, panel.loc.y as f32 + 1.0);
            assert!(corner[3] < 40, "capsule corner must be (nearly) empty: {corner:?}");
            assert!(center[3] > 150, "capsule body is translucent cream: {center:?}");
            // Left dot is the Reload accent (0x86B7E8), fully opaque.
            let dot = pixel(&raster, scale, (MARGIN + PAD_LEFT + DOT / 2) as f32, (MARGIN + HEIGHT / 2) as f32);
            assert_eq!(dot[3], 255);
            assert!(dot[2] > dot[0] && dot[2] >= 0xDD, "{dot:?}");
            // Dark plum ink exists in the text area.
            let ink = raster.pixels.chunks_exact(4).filter(|p| p[3] > 200 && p[0] < 140 && p[1] < 120).count();
            assert!(ink > 20, "text ink pixels: {ink}");
        }
    }

    #[test]
    fn workspace_strip_highlights_only_the_active_dot() {
        let mut glyphs = Glyphs::default();
        let raster = render_osd_rgba(&OsdKind::Workspace { active: 2, count: 4 }, 1, &mut glyphs).unwrap();
        let plain = render_osd_rgba(&OsdKind::Reload, 1, &mut glyphs).unwrap();
        assert!(raster.geometry.size.0 > 0 && plain.geometry.size.0 > 0);
        let content = raster.geometry.panel.size.w;
        let text_w = ((measure_text("Workspace 2").unwrap().ceil() as i32) + 8).clamp(16, MAX_TEXT_WIDTH);
        let x = (MARGIN + PAD_LEFT + DOT + GAP + text_w + STRIP_GAP) as f32;
        let cy = (MARGIN + HEIGHT / 2) as f32;
        let dots = dot_rects(4, 2, x, cy);
        assert_eq!(dots.len(), 4);
        assert_eq!(dots.iter().filter(|(_, active)| *active).count(), 1);
        assert!(dots[1].0 .2 > dots[0].0 .2, "active dot is elongated");
        assert!(x + strip_width(4, 2) < (MARGIN + content) as f32, "strip fits inside the capsule");
        let sample = |(rect, _): &(Rect, bool)| pixel(&raster, 1, rect.0 + rect.2 / 2.0, rect.1 + rect.3 / 2.0);
        let colors: Vec<_> = dots.iter().map(sample).collect();
        assert_eq!(colors[0], colors[2]);
        assert_eq!(colors[0], colors[3]);
        assert_ne!(colors[1], colors[0], "active dot is distinct: {colors:?}");
        assert!(colors[1][2] > 0xC0 && colors[1][1] < 0x95, "lavender active pill: {:?}", colors[1]);
        // A different active workspace moves the highlight.
        let other = render_osd_rgba(&OsdKind::Workspace { active: 3, count: 4 }, 1, &mut glyphs).unwrap();
        assert_ne!(other.pixels, raster.pixels);
    }

    #[test]
    fn strip_never_shrinks_below_four_or_beyond_nine() {
        assert_eq!(OsdKind::Workspace { active: 1, count: 1 }.strip(), Some((1, 4)));
        assert_eq!(OsdKind::Workspace { active: 7, count: 6 }.strip(), Some((7, 7)));
        assert_eq!(OsdKind::Workspace { active: 9, count: 12 }.strip(), Some((9, 9)));
        assert_eq!(OsdKind::Reload.strip(), None);
    }

    #[test]
    fn cache_hits_do_not_reraster_and_changes_do() {
        let paint = OsdPaint::default();
        let kind = OsdKind::Workspace { active: 2, count: 4 };
        for _ in 0..5 { assert!(paint.with_osd(&kind, 1, |_, _| ()).is_some()); }
        assert_eq!(paint.rasterizations(), 1);
        paint.with_osd(&kind, 2, |_, _| ()).unwrap();
        assert_eq!(paint.rasterizations(), 2, "scale is part of the key");
        paint.with_osd(&OsdKind::Workspace { active: 3, count: 4 }, 2, |_, _| ()).unwrap();
        assert_eq!(paint.rasterizations(), 3);
        paint.with_osd(&OsdKind::Pinned(true), 2, |_, _| ()).unwrap();
        paint.with_osd(&OsdKind::Pinned(true), 2, |_, _| ()).unwrap();
        assert_eq!(paint.rasterizations(), 4);
    }

    #[test]
    fn placement_is_bottom_center_of_the_usable_area() {
        let mut glyphs = Glyphs::default();
        let raster = render_osd_rgba(&OsdKind::Reload, 1, &mut glyphs).unwrap();
        let usable = Rectangle::<i32, Logical>::new((0, 32).into(), (1280, 688).into());
        let (x, y) = buffer_origin(usable, &raster.geometry).unwrap();
        let pill_bottom = y + MARGIN + HEIGHT;
        assert_eq!(pill_bottom, 720 - BOTTOM_GAP);
        let pill_center = x + MARGIN + raster.geometry.panel.size.w / 2;
        assert!((pill_center - 640).abs() <= 1, "{pill_center}");
    }

    fn count_diff(a: &[u8], b: &[u8], x: std::ops::Range<usize>, y: std::ops::Range<usize>, width: usize) -> usize {
        let mut count = 0;
        for row in y {
            for col in x.clone() {
                let i = (row * width + col) * 4;
                if a[i..i + 4] != b[i..i + 4] { count += 1; }
            }
        }
        count
    }

    #[test]
    fn state_triggers_replace_each_other_and_fade_out_of_the_frame_loop() {
        use crate::test_support::TestServer;
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 200, 150);
        assert!(server.state.osd.is_none());
        server.state.switch_workspace(2);
        assert!(matches!(server.state.osd.as_ref().map(|osd| &osd.kind), Some(OsdKind::Workspace { active: 2, .. })));
        assert!(server.state.has_active_animations(), "frames keep flowing while the OSD is visible");
        server.state.switch_workspace(1);
        server.state.activate_window(&window.window);
        server.state.toggle_pin_focused();
        assert_eq!(server.state.osd.as_ref().map(|osd| osd.kind.clone()), Some(OsdKind::Pinned(true)), "new OSD replaces old");
        server.state.toggle_pin_focused();
        assert_eq!(server.state.osd.as_ref().map(|osd| osd.kind.clone()), Some(OsdKind::Pinned(false)));
        let past = |ms: u64| Instant::now() - std::time::Duration::from_millis(ms);
        server.state.osd.as_mut().unwrap().started = past(HOLD_MS + 50);
        server.state.advance_osd();
        assert!(server.state.osd.is_some(), "mid-fade");
        server.state.osd.as_mut().unwrap().started = past(HOLD_MS + FADE_MS + 20);
        server.state.advance_osd();
        assert!(server.state.osd.is_none());
        server.state.window_fades.clear();
        server.state.closed_animations.clear();
        server.state.workspace_transition = None;
        assert!(!server.state.has_active_animations(), "an expired OSD stops the frame loop");
        server.state.config.window_animation_ms = 0;
        server.state.show_osd(OsdKind::Reload);
        server.state.osd.as_mut().unwrap().started = past(HOLD_MS + 10);
        server.state.advance_osd();
        assert!(server.state.osd.is_none(), "reduced motion drops without a fade");
    }

    #[test]
    fn keyboard_layout_switch_shows_the_layout_name_only_when_it_changes() {
        use crate::test_support::TestServer;
        let mut server = TestServer::new();
        server.state.switch_keyboard_layout();
        assert!(server.state.osd.is_none(), "a single layout never changes, so no OSD");
        let keyboard = server.state.seat.get_keyboard().unwrap();
        keyboard.set_xkb_config(&mut server.state,
            smithay::input::keyboard::XkbConfig { layout: "us,de", ..Default::default() }).unwrap();
        let before = server.state.active_keyboard_layout_name().unwrap();
        server.state.switch_keyboard_layout();
        let after = server.state.active_keyboard_layout_name().unwrap();
        assert_ne!(before, after);
        assert_eq!(server.state.osd.as_ref().map(|osd| osd.kind.clone()), Some(OsdKind::Layout(after.clone())));
        assert_eq!(server.state.osd.as_ref().unwrap().kind.label(), format!("Layout \u{b7} {after}"));
    }

    #[test]
    fn pixman_draws_a_frosted_capsule_at_bottom_center_and_removes_it_when_expired() {
        use crate::test_support::TestServer;
        let mut server = TestServer::new();
        assert!(server.state.config.appearance.blur_enabled);
        let baseline = server.screenshot_pixels();
        let width = 800;
        server.state.show_osd(OsdKind::Workspace { active: 2, count: 4 });
        let shown = server.screenshot_pixels();
        assert!(server.state.osd_paint.blur.is_populated(), "the frosted backdrop pass ran behind the capsule");
        let pill_top = 600 - BOTTOM_GAP as usize - HEIGHT as usize;
        let inside = count_diff(&baseline, &shown, 340..460, pill_top + 8..pill_top + 34, width);
        assert!(inside > 1500, "capsule paints its body at bottom center: {inside}");
        assert_eq!(count_diff(&baseline, &shown, 0..200, 0..300, width), 0, "nothing is drawn away from the capsule");
        assert_eq!(count_diff(&baseline, &shown, 0..200, pill_top..600, width), 0, "capsule is centered");
        let ink = (pill_top..pill_top + 42).flat_map(|y| (330..470).map(move |x| (x, y)))
            .filter(|&(x, y)| { let i = (y * width + x) * 4; shown[i] < 140 && shown[i + 1] < 120 && shown[i + 3] == 255 })
            .count();
        assert!(ink > 20, "text ink pixels: {ink}");
        server.state.osd.as_mut().unwrap().started = Instant::now() - std::time::Duration::from_millis(HOLD_MS + FADE_MS + 100);
        server.state.advance_osd();
        assert_eq!(server.screenshot_pixels(), baseline);
    }

    #[test]
    fn opacity_scales_the_capsule_during_the_fade() {
        use crate::test_support::TestServer;
        let mut server = TestServer::new();
        let baseline = server.screenshot_pixels();
        server.state.show_osd(OsdKind::Reload);
        let full = server.screenshot_pixels();
        server.state.osd.as_mut().unwrap().started = Instant::now() - std::time::Duration::from_millis(HOLD_MS + FADE_MS / 2);
        let half = server.screenshot_pixels();
        let i = ((600 - BOTTOM_GAP as usize - 3) * 800 + 400) * 4;
        let delta = |a: &[u8]| (0..3).map(|c| (i32::from(a[i + c]) - i32::from(baseline[i + c])).abs()).sum::<i32>();
        assert!(delta(&full) > 0 && delta(&half) > 0 && delta(&half) < delta(&full),
            "half-faded sits between: {} {}", delta(&half), delta(&full));
    }
}
