// SPDX-License-Identifier: GPL-3.0-or-later
//! Compositor-owned decorations for committed server-decorated toplevels.

use std::{cell::{Cell, RefCell}, collections::{hash_map::DefaultHasher, VecDeque}, hash::{Hash, Hasher}};

use smithay::{
    backend::{allocator::Fourcc, renderer::element::memory::MemoryRenderBuffer},
    desktop::Window,
    reexports::wayland_protocols::xdg::decoration::zv1::server::zxdg_toplevel_decoration_v1::Mode as DecorationMode,
    utils::{Logical, Point, Rectangle, Transform},
};

use crate::{overview_text::{centered_text_rgba, Glyphs}, wm::geometry::Edges};

pub const TITLEBAR_HEIGHT: i32 = 32;
pub const RESIZE_BORDER: i32 = 6;
const CACHE_CAPACITY: usize = 64;
const MAX_CACHE_BYTES: usize = 16 * 1024 * 1024;
const MAX_BUFFER_BYTES: usize = 8 * 1024 * 1024;
const TITLE_INSET: i32 = 72;
const TEXT_HEIGHT: i32 = 22;
// The shared rasterizer draws 192 characters and uses one lookahead to mark
// truncation. Bound title metadata as well as cached physical pixel storage.
const MAX_TITLE_CHARS: usize = 193;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum SsdButton { Close, Minimize, Maximize }

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SsdHit { Button(SsdButton), Titlebar, Resize(Edges) }

/// Only the acknowledged, committed decoration mode can change client geometry.
pub fn window_has_ssd(window: &Window, fullscreen: bool) -> bool {
    !fullscreen && window.toplevel().is_some_and(|toplevel|
        toplevel.current_state().decoration_mode == Some(DecorationMode::ServerSide))
}

pub fn titlebar_rect(window_rect: Rectangle<i32, Logical>) -> Rectangle<i32, Logical> {
    Rectangle::new((window_rect.loc.x, window_rect.loc.y - TITLEBAR_HEIGHT).into(),
        (window_rect.size.w, TITLEBAR_HEIGHT).into())
}

/// CSD callers get their exact original rectangle back.
pub fn visual_frame_rect(window_rect: Rectangle<i32, Logical>, has_ssd: bool) -> Rectangle<i32, Logical> {
    if !has_ssd { return window_rect; }
    Rectangle::new(titlebar_rect(window_rect).loc,
        (window_rect.size.w, window_rect.size.h + TITLEBAR_HEIGHT).into())
}

const BUTTONS: [(SsdButton, i32); 3] = [(SsdButton::Close, 16), (SsdButton::Minimize, 36), (SsdButton::Maximize, 56)];

/// Half-open hit regions, with the client interior deliberately excluded.
/// Call only for SSD windows; `allow_resize` is false for tiled/maximized ones.
pub fn hit_test(window_rect: Rectangle<i32, Logical>, point: Point<f64, Logical>, allow_resize: bool) -> Option<SsdHit> {
    if window_rect.size.w <= 0 || window_rect.size.h <= 0 || !point.x.is_finite() || !point.y.is_finite() { return None; }
    // Widen before adding extents, including the invisible margin.
    let x = point.x - f64::from(window_rect.loc.x);
    let y = point.y - f64::from(window_rect.loc.y) + f64::from(TITLEBAR_HEIGHT);
    let w = f64::from(window_rect.size.w);
    let h = f64::from(window_rect.size.h) + f64::from(TITLEBAR_HEIGHT);
    if x >= 0.0 && x < w && (0.0..f64::from(TITLEBAR_HEIGHT)).contains(&y) {
        let button = BUTTONS.into_iter().filter(|(_, center)|
            (f64::from(center - 11)..f64::from(center + 11)).contains(&x) && (2.0..30.0).contains(&y))
            .min_by(|(_, a), (_, b)| (x - f64::from(*a)).abs().total_cmp(&(x - f64::from(*b)).abs()));
        if let Some((button, _)) = button {
            return Some(SsdHit::Button(button));
        }
        return Some(SsdHit::Titlebar);
    }
    let margin = f64::from(RESIZE_BORDER);
    if !allow_resize || x < -margin || x >= w + margin || y < -margin || y >= h + margin { return None; }
    let edges = Edges { top: y < 0.0, bottom: y >= h, left: x < 0.0, right: x >= w };
    (edges.top || edges.bottom || edges.left || edges.right).then_some(SsdHit::Resize(edges))
}

fn raster_bytes(width: i32, scale: i32) -> Option<usize> {
    if width <= 0 { return None; }
    let count = (width as usize).checked_mul(TITLEBAR_HEIGHT as usize)?
        .checked_mul(scale as usize)?.checked_mul(scale as usize)?.checked_mul(4)?;
    (count <= MAX_BUFFER_BYTES).then_some(count)
}

fn over(pixel: &mut [u8], rgb: [u8; 3], alpha: f32) {
    let alpha = alpha.clamp(0.0, 1.0);
    // Most samples are empty glyph space or the opaque titlebar base.
    if alpha == 0.0 { return; }
    if alpha == 1.0 {
        pixel[..3].copy_from_slice(&rgb);
        pixel[3] = 255;
        return;
    }
    #[cfg(test)]
    tests::BLENDS.set(tests::BLENDS.get() + 1);
    let a = (alpha * 255.0).round() as u8;
    for (dst, color) in pixel[..3].iter_mut().zip(rgb) {
        *dst = (f32::from(color) * alpha + f32::from(*dst) * (1.0 - alpha)).round() as u8;
    }
    pixel[3] = (f32::from(a) + f32::from(pixel[3]) * (1.0 - alpha)).round() as u8;
}

fn segment_distance(x: f32, y: f32, a: (f32, f32), b: (f32, f32)) -> f32 {
    let (dx, dy) = (b.0 - a.0, b.1 - a.1);
    let t = (((x - a.0) * dx + (y - a.1) * dy) / (dx * dx + dy * dy)).clamp(0.0, 1.0);
    (x - a.0 - t * dx).hypot(y - a.1 - t * dy)
}

fn symbol_distance(button: SsdButton, maximized: bool, x: f32, y: f32) -> f32 {
    match button {
        SsdButton::Close => segment_distance(x, y, (-2.0, -2.0), (2.0, 2.0))
            .min(segment_distance(x, y, (-2.0, 2.0), (2.0, -2.0))),
        SsdButton::Minimize => segment_distance(x, y, (-2.5, 0.0), (2.5, 0.0)),
        SsdButton::Maximize if !maximized => segment_distance(x, y, (-2.5, 0.0), (2.5, 0.0))
            .min(segment_distance(x, y, (0.0, -2.5), (0.0, 2.5))),
        SsdButton::Maximize => {
            // Two crisp, overlapping square outlines denote restore.
            let square = |cx: f32, cy: f32| {
                let (qx, qy) = ((x - cx).abs() - 1.75, (y - cy).abs() - 1.75);
                (qx.max(0.0).hypot(qy.max(0.0)) + qx.max(qy).min(0.0)).abs()
            };
            square(-0.75, 0.75).min(square(0.75, -0.75))
        }
    }
}

#[allow(clippy::too_many_arguments)]
fn render_titlebar_rgba(title: &str, width: i32, scale: i32, corner_radius: i32,
    active: bool, maximized: bool, hovered: Option<SsdButton>, glyphs: &mut Glyphs) -> Option<Vec<u8>> {
    let scale = scale.clamp(1, 4);
    let mut pixels = vec![0; raster_bytes(width, scale)?];
    let (w, h) = (width * scale, TITLEBAR_HEIGHT * scale);
    let radius = if maximized { 0 } else { corner_radius.clamp(0, TITLEBAR_HEIGHT.min(width / 2)) } as f32;
    let background = if active { [251, 247, 251] } else { [241, 235, 242] };
    let ink = if active { [75, 58, 83] } else { [123, 110, 130] };
    let text_width = (width - 2 * TITLE_INSET).max(0);
    let text = if title.is_empty() { None } else { centered_text_rgba(title, text_width, scale, glyphs) };
    let text_top = (TITLEBAR_HEIGHT - TEXT_HEIGHT) / 2 * scale;
    let text_left = TITLE_INSET * scale;
    let raster_scale = scale as f32;
    for row in 0..h {
        let y = (row as f32 + 0.5) / raster_scale;
        for column in 0..w {
            let x = (column as f32 + 0.5) / raster_scale;
            let offset = ((row * w + column) * 4) as usize;
            let pixel = &mut pixels[offset..offset + 4];
            let corner_x = if x < radius { radius - x } else if x > width as f32 - radius { x - width as f32 + radius } else { 0.0 };
            let coverage = if y < radius && corner_x > 0.0 {
                (0.5 - (corner_x.hypot(radius - y) - radius) * raster_scale).clamp(0.0, 1.0)
            } else { 1.0 };
            if coverage <= 0.0 { continue; }
            let color = if y >= 31.0 { [231, 221, 232] } else if active && y < 1.0 {
                background.map(|c| (f32::from(c) + (255.0 - f32::from(c)) * 0.08).round() as u8)
            } else { background };
            over(pixel, color, 1.0);
            for (button, center) in BUTTONS {
                let (dx, dy) = (x - center as f32, y - 16.0);
                if dx.abs() > 7.0 || dy.abs() > 7.0 { continue; }
                let hover = hovered == Some(button);
                let color = match (button, hover) {
                    (SsdButton::Close, false) => [244, 169, 180],
                    (SsdButton::Close, true) => [232, 124, 142],
                    (SsdButton::Minimize, false) => [245, 212, 145],
                    (SsdButton::Minimize, true) => [230, 184, 92],
                    (SsdButton::Maximize, false) => [156, 216, 184],
                    (SsdButton::Maximize, true) => [110, 196, 152],
                };
                let color = if !active && !hover {
                    std::array::from_fn(|i| (f32::from(color[i]) * 0.6 + f32::from(background[i]) * 0.4).round() as u8)
                } else { color };
                let dot = (0.5 - (dx.hypot(dy) - 6.0) * raster_scale).clamp(0.0, 1.0);
                over(pixel, color, dot);
                if hover {
                    let symbol = (0.5 - (symbol_distance(button, maximized, dx, dy) - 0.55) * raster_scale).clamp(0.0, 1.0);
                    over(pixel, [78, 57, 69], symbol * dot);
                }
            }
            if let Some(text) = &text {
                let tx = column - text_left;
                let ty = row - text_top;
                if tx >= 0 && tx < text_width * scale && ty >= 0 && ty < TEXT_HEIGHT * scale {
                    let offset = ((ty * text_width * scale + tx) * 4) as usize;
                    over(pixel, ink, f32::from(text[offset + 3]) / 255.0);
                }
            }
            // Mask after compositing, so all partially covered pixels remain premultiplied.
            for channel in pixel { *channel = (f32::from(*channel) * coverage).round() as u8; }
        }
    }
    Some(pixels)
}

#[derive(Clone, Copy, PartialEq, Eq)]
struct Key {
    slot: usize,
    width: i32,
    scale: i32,
    corner_radius: i32,
    active: bool,
    maximized: bool,
    hovered: Option<SsdButton>,
    title_hash: u64,
}

struct Entry { key: Key, title: String, buffer: MemoryRenderBuffer, bytes: usize }

/// LRU bounded by both entry count and physical raster bytes. Cache hits do
/// not allocate pixels, rerasterize glyphs, or create a new render identity.
#[derive(Default)]
pub struct Titlebars {
    entries: RefCell<VecDeque<Entry>>,
    glyphs: RefCell<Glyphs>,
    bytes: Cell<usize>,
    #[cfg(test)]
    generated: Cell<usize>,
}

impl Titlebars {
    #[allow(clippy::too_many_arguments)]
    pub fn with_buffer<T>(&self, slot: usize, title: &str, width: i32, scale: i32, corner_radius: i32,
        active: bool, maximized: bool, hovered: Option<SsdButton>, f: impl FnOnce(&MemoryRenderBuffer) -> T) -> Option<T> {
        let scale = scale.clamp(1, 4);
        let bytes = raster_bytes(width, scale)?;
        let title = &title[..title.char_indices().nth(MAX_TITLE_CHARS).map_or(title.len(), |(index, _)| index)];
        let mut hash = DefaultHasher::new();
        title.hash(&mut hash);
        let key = Key { slot, width, scale, corner_radius, active, maximized, hovered, title_hash: hash.finish() };
        let mut entries = self.entries.borrow_mut();
        // Comparing text as well avoids treating a title-hash collision as a hit.
        if let Some(index) = entries.iter().position(|entry| entry.key == key && entry.title == title) {
            if index != 0 { let entry = entries.remove(index)?; entries.push_front(entry); }
        } else {
            let pixels = render_titlebar_rgba(title, width, scale, corner_radius, active, maximized, hovered, &mut self.glyphs.borrow_mut())?;
            while entries.len() >= CACHE_CAPACITY || self.bytes.get() + bytes > MAX_CACHE_BYTES {
                let entry = entries.pop_back()?;
                self.bytes.set(self.bytes.get() - entry.bytes);
            }
            let buffer = MemoryRenderBuffer::from_slice(&pixels, Fourcc::Abgr8888,
                (width * scale, TITLEBAR_HEIGHT * scale), scale, Transform::Normal, None);
            entries.push_front(Entry { key, title: title.to_owned(), buffer, bytes });
            self.bytes.set(self.bytes.get() + bytes);
            #[cfg(test)]
            self.generated.set(self.generated.get() + 1);
        }
        entries.front().map(|entry| f(&entry.buffer))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn client() -> Rectangle<i32, Logical> {
        Rectangle::new((100, 200).into(), (300, 180).into())
    }

    #[test]
    fn titlebar_is_above_client_and_frame_includes_it_without_changing_csd() {
        assert_eq!(titlebar_rect(client()), Rectangle::new((100, 168).into(), (300, 32).into()));
        assert_eq!(visual_frame_rect(client(), true), Rectangle::new((100, 168).into(), (300, 212).into()));
        assert_eq!(visual_frame_rect(client(), false), client());
    }

    #[test]
    fn buttons_and_titlebar_have_priority_over_the_outer_border() {
        for (x, button) in [(116.0, SsdButton::Close), (136.0, SsdButton::Minimize), (156.0, SsdButton::Maximize)] {
            assert_eq!(hit_test(client(), (x, 184.0).into(), true), Some(SsdHit::Button(button)));
            assert_eq!(hit_test(client(), (x + 9.0, 171.0).into(), false), Some(SsdHit::Button(button)));
        }
        assert_eq!(hit_test(client(), (250.0, 184.0).into(), true), Some(SsdHit::Titlebar));
    }

    #[test]
    fn overlapping_button_targets_choose_nearest_dot_with_stable_ties() {
        // Adjacent 22px targets overlap by 2px. Do not let the left button
        // steal a point that lies closer to the next button's visible dot.
        for (x, button) in [
            (125.25, SsdButton::Close), (126.0, SsdButton::Close),
            (126.25, SsdButton::Minimize), (145.25, SsdButton::Minimize),
            (146.0, SsdButton::Minimize), (146.25, SsdButton::Maximize),
        ] {
            assert_eq!(hit_test(client(), (x, 184.0).into(), false), Some(SsdHit::Button(button)), "{x}");
        }
        for point in [(104.99, 184.0), (167.0, 184.0), (116.0, 169.99), (116.0, 198.0)] {
            assert_eq!(hit_test(client(), point.into(), false), Some(SsdHit::Titlebar));
        }
    }

    #[test]
    fn outer_border_resolves_all_eight_resize_directions() {
        // The decorated frame is [100,400) x [168,380), with 6px outside.
        for (point, top, bottom, left, right) in [
            ((250.0, 165.0), true, false, false, false),
            ((250.0, 383.0), false, true, false, false),
            ((97.0, 250.0), false, false, true, false),
            ((403.0, 250.0), false, false, false, true),
            ((97.0, 165.0), true, false, true, false),
            ((403.0, 165.0), true, false, false, true),
            ((97.0, 383.0), false, true, true, false),
            ((403.0, 383.0), false, true, false, true),
        ] {
            assert_eq!(hit_test(client(), point.into(), true), Some(SsdHit::Resize(Edges { top, bottom, left, right })), "{point:?}");
            assert_eq!(hit_test(client(), point.into(), false), None, "resize disabled at {point:?}");
        }
    }

    #[test]
    fn outer_corner_margins_include_near_boundary_and_exclude_far_boundary() {
        for (point, top, bottom, left, right) in [
            ((94.0, 162.0), true, false, true, false),
            ((405.999, 162.0), true, false, false, true),
            ((94.0, 385.999), false, true, true, false),
            ((405.999, 385.999), false, true, false, true),
        ] {
            assert_eq!(hit_test(client(), point.into(), true), Some(SsdHit::Resize(Edges { top, bottom, left, right })), "{point:?}");
        }
        for point in [(93.999, 162.0), (406.0, 162.0), (94.0, 386.0), (405.999, 386.0)] {
            assert_eq!(hit_test(client(), point.into(), true), None, "{point:?}");
        }
    }

    #[test]
    fn client_interior_and_points_outside_six_pixel_margin_are_untouched() {
        for point in [(100.0, 200.0), (250.0, 250.0), (399.9, 379.9), (93.9, 250.0), (406.0, 250.0), (250.0, 161.9), (250.0, 386.0)] {
            assert_eq!(hit_test(client(), point.into(), true), None, "{point:?}");
        }
        assert_eq!(hit_test(client(), (94.0, 250.0).into(), true), Some(SsdHit::Resize(Edges { left: true, ..Edges::default() })));
    }

    #[test]
    fn hit_testing_rejects_empty_geometry_and_nonfinite_points() {
        for size in [(0, 180), (300, 0), (0, 0)] {
            assert_eq!(hit_test(Rectangle::new((100, 200).into(), size.into()), (116.0, 184.0).into(), true), None);
        }
        for point in [(f64::NAN, 184.0), (116.0, f64::INFINITY)] {
            assert_eq!(hit_test(client(), point.into(), true), None);
        }
    }

    fn pixels(title: &str, active: bool, maximized: bool, hovered: Option<SsdButton>, radius: i32, scale: i32) -> Vec<u8> {
        render_titlebar_rgba(title, 400, scale, radius, active, maximized, hovered, &mut Glyphs::default()).unwrap()
    }

    fn pixel(pixels: &[u8], width: i32, x: i32, y: i32) -> &[u8] {
        let offset = ((y * width + x) * 4) as usize;
        &pixels[offset..offset + 4]
    }

    thread_local! {
        pub(super) static BLENDS: Cell<usize> = const { Cell::new(0) };
    }

    #[test]
    fn titlebar_blends_only_partial_coverage() {
        BLENDS.set(0);
        let rgba = render_titlebar_rgba("Marshmallow", 1280, 2, 12, true, false,
            Some(SsdButton::Close), &mut Glyphs::default()).unwrap();
        let blends = BLENDS.get();
        let mut hash = DefaultHasher::new();
        rgba.hash(&mut hash);
        eprintln!("1280x32 @2x: {blends} blends, RGBA hash {:016x}", hash.finish());
        assert_eq!(pixel(&rgba, 2560, 400, 32), &[251, 247, 251, 255]);
        assert!(blends > 0 && blends < rgba.len() / 4 / 10, "{blends} blends");
    }

    #[test]
    fn transparent_and_opaque_sources_preserve_exact_rgba() {
        for (alpha, expected) in [
            (0.0, [0, 255, 0, 255]),
            (1.0 / 255.0, [1, 254, 0, 255]),
            (254.0 / 255.0, [254, 1, 0, 255]),
            (1.0, [255, 0, 0, 255]),
        ] {
            let mut dst = [0, 255, 0, 255];
            over(&mut dst, [255, 0, 0], alpha);
            assert_eq!(dst, expected, "alpha {alpha}");
        }
    }

    #[test]
    fn active_and_inactive_surfaces_use_the_requested_pastels() {
        let active = pixels("", true, false, None, 12, 1);
        let inactive = pixels("", false, false, None, 12, 1);
        assert_eq!(pixel(&active, 400, 200, 12), &[251, 247, 251, 255]);
        assert_eq!(pixel(&inactive, 400, 200, 12), &[241, 235, 242, 255]);
        assert_eq!(pixel(&active, 400, 200, 31), &[231, 221, 232, 255]);
        assert!(pixel(&active, 400, 200, 0)[1] > pixel(&active, 400, 200, 1)[1]);
    }

    #[test]
    fn every_hovered_button_changes_its_pixels_and_inactive_hover_restores_color() {
        let resting = pixels("", true, false, None, 12, 1);
        let muted = pixels("", false, false, None, 12, 1);
        for (button, x) in [(SsdButton::Close, 16), (SsdButton::Minimize, 36), (SsdButton::Maximize, 56)] {
            let hover = pixels("", true, false, Some(button), 12, 1);
            let inactive_hover = pixels("", false, false, Some(button), 12, 1);
            assert_ne!(pixel(&resting, 400, x, 12), pixel(&hover, 400, x, 12));
            assert_ne!(pixel(&resting, 400, x, 12), pixel(&muted, 400, x, 12));
            assert_eq!(pixel(&hover, 400, x, 12), pixel(&inactive_hover, 400, x, 12));
        }
    }

    #[test]
    fn maximize_hover_uses_a_distinct_restore_symbol_when_maximized() {
        let maximize = pixels("", true, false, Some(SsdButton::Maximize), 0, 1);
        let restore = pixels("", true, true, Some(SsdButton::Maximize), 0, 1);
        assert_ne!(maximize, restore);
    }

    #[test]
    fn title_ink_is_centered_and_does_not_overlap_buttons_even_when_truncated() {
        let empty = pixels("", true, false, None, 12, 1);
        let title = pixels("Marshmallow", true, false, None, 12, 1);
        let mut ink = Vec::new();
        for y in 2..30 {
            for x in 0..400 {
                if pixel(&title, 400, x, y) != pixel(&empty, 400, x, y) { ink.push(x); }
            }
        }
        assert!(!ink.is_empty(), "title must have visible ink");
        let left = *ink.iter().min().unwrap();
        let right = *ink.iter().max().unwrap();
        assert!((left + right - 399).abs() <= 5, "title ink bounds {left}..{right}");
        let long = pixels(&"A very long title ".repeat(50), true, false, None, 12, 1);
        for y in 0..32 {
            for x in (0..72).chain(328..400) {
                assert_eq!(pixel(&long, 400, x, y), pixel(&empty, 400, x, y));
            }
        }
        assert_ne!(long, empty);
    }

    #[test]
    fn rounding_only_cuts_top_corners_and_maximized_is_square() {
        for scale in [1, 2, 4] {
            let square = pixels("", true, false, None, 0, scale);
            let rounded = pixels("", true, false, None, 12, scale);
            let maximized = pixels("", true, true, None, 12, scale);
            assert_eq!(pixel(&square, 400 * scale, 0, 0)[3], 255);
            assert_eq!(pixel(&rounded, 400 * scale, 0, 0)[3], 0);
            assert_eq!(pixel(&rounded, 400 * scale, 400 * scale - 1, 0)[3], 0);
            assert_eq!(pixel(&rounded, 400 * scale, 0, 32 * scale - 1)[3], 255);
            assert_eq!(square, maximized);
            assert!(rounded.chunks_exact(4).all(|p| p[..3].iter().all(|c| *c <= p[3])));
        }
    }

    #[test]
    fn titlebar_cache_reuses_buffers_and_invalidates_each_visual_input() {
        let cache = Titlebars::default();
        let first = cache.with_buffer(3, "Title", 400, 1, 12, true, false, None, |buffer| buffer as *const _ as usize).unwrap();
        let again = cache.with_buffer(3, "Title", 400, 1, 12, true, false, None, |buffer| buffer as *const _ as usize).unwrap();
        assert_eq!(first, again);
        assert_eq!(cache.generated.get(), 1);
        for (slot, title, width, scale, radius, active, maximized, hovered) in [
            (4, "Title", 400, 1, 12, true, false, None),
            (3, "Other", 400, 1, 12, true, false, None),
            (3, "Title", 401, 1, 12, true, false, None),
            (3, "Title", 400, 2, 12, true, false, None),
            (3, "Title", 400, 1, 0, true, false, None),
            (3, "Title", 400, 1, 12, false, false, None),
            (3, "Title", 400, 1, 12, true, true, None),
            (3, "Title", 400, 1, 12, true, false, Some(SsdButton::Close)),
        ] {
            cache.with_buffer(slot, title, width, scale, radius, active, maximized, hovered, |_| ()).unwrap();
        }
        assert_eq!(cache.generated.get(), 9);
        cache.with_buffer(3, "Title", 400, 1, 12, true, false, None, |_| ()).unwrap();
        assert_eq!(cache.generated.get(), 9, "returning to a cached resting frame must not rerasterize");
    }

    #[test]
    fn titlebar_cache_evicts_least_recently_used_entry() {
        let cache = Titlebars::default();
        for slot in 0..CACHE_CAPACITY {
            cache.with_buffer(slot, "", 80, 1, 0, true, false, None, |_| ()).unwrap();
        }
        cache.with_buffer(0, "", 80, 1, 0, true, false, None, |_| ()).unwrap();
        cache.with_buffer(CACHE_CAPACITY, "", 80, 1, 0, true, false, None, |_| ()).unwrap();
        let before = cache.generated.get();
        cache.with_buffer(0, "", 80, 1, 0, true, false, None, |_| ()).unwrap();
        assert_eq!(cache.generated.get(), before, "recently used entry survives");
        cache.with_buffer(1, "", 80, 1, 0, true, false, None, |_| ()).unwrap();
        assert_eq!(cache.generated.get(), before + 1, "oldest entry is regenerated");
        assert_eq!(cache.entries.borrow().len(), CACHE_CAPACITY);
    }

    #[test]
    fn cache_byte_budget_and_raster_dimensions_are_bounded() {
        let cache = Titlebars::default();
        for slot in 0..10 {
            cache.with_buffer(slot, "", 1024, 4, 12, true, false, None, |_| ()).unwrap();
            assert!(cache.bytes.get() <= MAX_CACHE_BYTES);
            assert_eq!(cache.bytes.get(), cache.entries.borrow().iter().map(|entry| entry.bytes).sum::<usize>());
        }
        assert!(cache.entries.borrow().len() < 10, "byte budget evicts before entry budget");
        for width in [0, -1, i32::MAX] {
            assert!(cache.with_buffer(0, "", width, 4, 0, true, false, None, |_| ()).is_none());
        }
    }

    #[test]
    fn cache_does_not_retain_or_hash_an_unbounded_title_suffix() {
        let cache = Titlebars::default();
        let prefix = "\u{1f36c}".repeat(193);
        let title = format!("{prefix}{}", "unrendered title text ".repeat(10_000));
        cache.with_buffer(0, &title, 400, 1, 12, true, false, None, |_| ()).unwrap();
        assert!(cache.entries.borrow().front().unwrap().title.len() <= 193 * 4);
        cache.with_buffer(0, &prefix, 400, 1, 12, true, false, None, |_| ()).unwrap();
        assert_eq!(cache.generated.get(), 1, "unrendered suffixes must not invalidate identical pixels");
    }

    #[test]
    fn every_rounded_corner_sample_is_symmetric_and_client_join_is_opaque() {
        for scale in [1, 2, 4] {
            let rounded = pixels("", true, false, None, 12, scale);
            let width = 400 * scale;
            for y in 0..12 * scale {
                for x in 0..10 * scale {
                    assert_eq!(pixel(&rounded, width, x, y), pixel(&rounded, width, width - 1 - x, y));
                }
            }
            for x in 0..width {
                assert_eq!(pixel(&rounded, width, x, 32 * scale - 1)[3], 255);
            }
        }
    }

    #[test]
    fn only_committed_server_mode_enables_ssd_and_fullscreen_always_disables_it() {
        use crate::test_support::TestServer;
        let mut server = TestServer::new();
        let mut client = server.connect();
        let test = server.window(&mut client, 200, 150);
        let toplevel = test.window.toplevel().unwrap();
        assert!(!window_has_ssd(&test.window, false), "apps without decoration stay CSD");
        toplevel.with_pending_state(|state| state.decoration_mode = Some(DecorationMode::ServerSide));
        assert!(!window_has_ssd(&test.window, false), "pending mode must not move CSD geometry");
        toplevel.send_configure();
        server.roundtrip(&mut client);
        test.xdg.ack_configure(client.latest_configure(&test.xdg));
        test.surface.commit();
        server.roundtrip(&mut client);
        assert!(window_has_ssd(&test.window, false));
        assert!(!window_has_ssd(&test.window, true));
        toplevel.with_pending_state(|state| state.decoration_mode = Some(DecorationMode::ClientSide));
        toplevel.send_configure();
        server.roundtrip(&mut client);
        assert!(window_has_ssd(&test.window, false), "pending CSD must not hide committed SSD");
        test.xdg.ack_configure(client.latest_configure(&test.xdg));
        test.surface.commit();
        server.roundtrip(&mut client);
        assert!(!window_has_ssd(&test.window, false));
    }
}
