// SPDX-License-Identifier: GPL-3.0-or-later
//! Pure-Rust window depth effects: soft multi-layer drop shadows, an
//! anti-aliased rounded focus ring with a liquid-glass specular rim, and a
//! bounded LRU cache of the generated `MemoryRenderBuffer`s.
//!
//! Everything is analytic (signed distance fields), allocation-free once
//! cached, shader-free (so it works on GLES and Pixman alike) and `unsafe`-free.
//! Buffers are premultiplied RGBA8888 (`Fourcc::Abgr8888`).

use std::{cell::{Cell, RefCell}, collections::VecDeque};

use smithay::{
    backend::{
        allocator::Fourcc,
        renderer::element::{memory::MemoryRenderBuffer, Id},
    },
    utils::{Logical, Rectangle, Transform},
};

use crate::focus_ring::AppearanceConfig;

/// Largest raster edge in physical pixels; larger windows are stretched.
const MAX_EDGE: i32 = 4096;
/// Maximum number of cached buffers.
pub const CACHE_CAPACITY: usize = 64;
/// CPU RGBA payload retained by this cache (renderer-side textures and
/// in-flight render elements have separate ownership).
const CACHE_BYTE_BUDGET: usize = 256 * 1024 * 1024;
/// Inactive windows get a flatter, tighter resting shadow.
pub const INACTIVE_OPACITY_FACTOR: f32 = 0.55;
pub const INACTIVE_RADIUS_FACTOR: f32 = 0.75;
/// Peak brightening of the top-edge specular glint.
const SPECULAR_STRENGTH: f32 = 0.12;

/// Exact signed distance to a rounded box centred on the origin.
/// Negative inside, zero on the edge, positive outside.
pub fn rounded_rect_sdf(px: f32, py: f32, half_w: f32, half_h: f32, radius: f32) -> f32 {
    let r = radius.max(0.0).min(half_w).min(half_h);
    let qx = px.abs() - (half_w - r);
    let qy = py.abs() - (half_h - r);
    if qx <= 0.0 || qy <= 0.0 {
        qx.max(qy) - r
    } else {
        qx.hypot(qy) - r
    }
}

fn smoothstep(t: f32) -> f32 {
    let t = t.clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

/// 1 deep inside the shape, falling smoothly to exactly 0 at `d >= r`.
fn falloff(d: f32, r: f32) -> f32 {
    1.0 - smoothstep((d + 0.5 * r) / (1.5 * r))
}

/// Pixel coverage of an SDF value for an anti-aliasing width of `aa`.
fn coverage(d: f32, aa: f32) -> f32 {
    (0.5 - d / aa).clamp(0.0, 1.0)
}

/// Validated shadow inputs derived from `[appearance]`.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct ShadowParams {
    pub radius: i32,
    pub offset_y: i32,
    pub opacity: f32,
    pub color: [f32; 4],
    pub corner_radius: i32,
}

impl ShadowParams {
    /// `None` when shadows are disabled or would be invisible.
    pub fn from_config(config: &AppearanceConfig) -> Option<Self> {
        let usable = config.shadow_enabled
            && config.shadow_opacity > 0.0
            && config.shadow_radius > 0
            && config.shadow_color[3] > 0.0;
        usable.then_some(Self {
            radius: config.shadow_radius,
            offset_y: config.shadow_offset_y,
            opacity: config.shadow_opacity,
            color: config.shadow_color,
            corner_radius: config.corner_radius,
        })
    }

    /// Active windows are elevated; inactive windows rest closer to the surface.
    fn effective(&self, active: bool) -> (f32, f32) {
        if active {
            (self.radius as f32, self.opacity)
        } else {
            (self.radius as f32 * INACTIVE_RADIUS_FACTOR, self.opacity * INACTIVE_OPACITY_FACTOR)
        }
    }

    /// Logical padding around the window rectangle that the shadow occupies.
    pub fn margin(&self, active: bool) -> i32 {
        let (radius, _) = self.effective(active);
        radius.ceil() as i32 + self.offset_y.abs() + 2
    }

    fn hash(&self) -> u64 {
        let mut h = Fnv::new();
        h.write(self.radius as u32);
        h.write(self.offset_y as u32);
        h.write(self.opacity.to_bits());
        h.write(self.corner_radius as u32);
        for c in self.color {
            h.write(c.to_bits());
        }
        h.0
    }
}

/// Whether a window should receive a drop shadow.
pub fn shadow_applies(config: &AppearanceConfig, fullscreen: bool, maximized: bool, tiled: bool) -> bool {
    let flush_tiled = tiled && config.inner_gap == 0 && config.outer_gap == 0;
    !fullscreen && !maximized && !flush_tiled && ShadowParams::from_config(config).is_some()
}

/// Whether the anti-aliased rounded ring replaces the four solid bars.
pub fn rounded_ring_applies(config: &AppearanceConfig) -> bool {
    config.corner_radius > 0 && config.focus_ring_width > 0
}

/// Whether a window's client content is clipped to the rounded outline. This is
/// independent of the focus ring, so ringless windows round too. Fullscreen,
/// maximized and flush-tiled windows keep the exact unclipped fast path.
pub fn content_clip_applies(config: &AppearanceConfig, fullscreen: bool, maximized: bool, tiled: bool) -> bool {
    let flush_tiled = tiled && config.inner_gap == 0 && config.outer_gap == 0;
    config.corner_radius > 0 && !fullscreen && !maximized && !flush_tiled
}

/// A generated premultiplied RGBA8888 raster.
#[derive(Debug)]
pub struct Raster {
    pub pixels: Vec<u8>,
    pub width: i32,
    pub height: i32,
    /// Logical padding between the raster edge and the window rectangle.
    pub margin: i32,
}

fn raster_dims(logical_w: i64, logical_h: i64, scale: i32) -> Option<(i32, i32)> {
    if logical_w <= 0 || logical_h <= 0 {
        return None;
    }
    let scale = i64::from(scale.clamp(1, 4));
    let w = (logical_w * scale).clamp(1, i64::from(MAX_EDGE)) as i32;
    let h = (logical_h * scale).clamp(1, i64::from(MAX_EDGE)) as i32;
    Some((w, h))
}

fn premultiplied(color: [f32; 3], alpha: f32, out: &mut [u8]) {
    let a = alpha.clamp(0.0, 1.0);
    let alpha8 = (a * 255.0).round() as u8;
    for (dst, c) in out.iter_mut().zip(color) {
        *dst = ((c.clamp(0.0, 1.0) * a * 255.0).round() as u8).min(alpha8);
    }
    out[3] = alpha8;
}

// For qx <= 0 the SDF is max(qx, qy) - r. If the x term wins
// here, every relevant coverage/falloff is already saturated. Otherwise
// only qy matters. Use the exact sample coordinates, including when one
// axis was capped at MAX_EDGE: opposite pixels need not round symmetrically.
fn flat_x(px: f32, hw: f32, hh: f32, radius: f32, depth: f32) -> bool {
    let r = radius.max(0.0).min(hw).min(hh);
    let qx = px.abs() - (hw - r);
    qx <= 0.0 && qx - r < -depth
}

fn flat_columns(width: i32, flat: impl Fn(i32) -> bool) -> std::ops::Range<i32> {
    let start = (0..width).find(|&x| flat(x)).unwrap_or(width);
    let end = (start..width).rfind(|&x| flat(x)).map_or(start, |x| x + 1);
    start..end
}

// Rows start zeroed. Touch the uniform middle only if it carries colour.
fn render_row(row: &mut [u8], flat: &std::ops::Range<i32>, sample: impl Fn(i32, &mut [u8])) {
    let (left, rest) = row.split_at_mut(flat.start as usize * 4);
    let (middle, right) = rest.split_at_mut(flat.len() * 4);
    for (x, pixel) in left.chunks_exact_mut(4).enumerate() {
        sample(x as i32, pixel);
    }
    if !middle.is_empty() {
        let mut rgba = [0; 4];
        sample(flat.start, &mut rgba);
        if rgba != [0; 4] {
            for pixel in middle.chunks_exact_mut(4) {
                pixel.copy_from_slice(&rgba);
            }
        }
    }
    for (x, pixel) in right.chunks_exact_mut(4).enumerate() {
        sample(flat.end + x as i32, pixel);
    }
}

/// Two-layer soft shadow: a tight ambient contact layer plus a wide diffused
/// layer shifted down by `offset_y`. The window interior is punched out
/// (with an anti-aliased edge) so translucent windows are not double-darkened.
pub fn render_window_shadow_rgba(
    win_w: i32, win_h: i32, params: &ShadowParams, scale: i32, active: bool,
) -> Option<Raster> {
    let (radius, opacity) = params.effective(active);
    if radius <= 0.0 || !(opacity > 0.0) {
        return None;
    }
    let margin = params.margin(active);
    let total_w = i64::from(win_w) + 2 * i64::from(margin);
    let total_h = i64::from(win_h) + 2 * i64::from(margin);
    let (rw, rh) = raster_dims(total_w, total_h, scale).filter(|_| win_w > 0 && win_h > 0)?;
    let (dx, dy) = (total_w as f32 / rw as f32, total_h as f32 / rh as f32);
    let aa = dx.max(dy);
    let (half_w, half_h) = (win_w as f32 * 0.5, win_h as f32 * 0.5);
    let corner = params.corner_radius as f32;
    let offset = params.offset_y as f32;
    let ambient_radius = (radius * 0.18).max(2.0);
    let strength = opacity * params.color[3];
    let rgb = [params.color[0], params.color[1], params.color[2]];
    let mut pixels = vec![0u8; rw as usize * rh as usize * 4];
    let x_at = |col: i32| (col as f32 + 0.5) * dx - margin as f32 - half_w;
    // Both layers reach full strength at -radius / 2. Their vertical
    // offsets change qy only, even for negative offsets.
    let depth = aa.max(0.5 * radius).max(0.5 * ambient_radius);
    let flat = flat_columns(rw, |x| flat_x(x_at(x), half_w, half_h, corner, depth));
    for (row, line) in pixels.chunks_exact_mut(rw as usize * 4).enumerate() {
        let py = (row as f32 + 0.5) * dy - margin as f32 - half_h;
        render_row(line, &flat, |col, pixel| {
            let px = x_at(col);
            let d_win = rounded_rect_sdf(px, py, half_w, half_h, corner);
            // Hidden beneath the window itself: stay transparent.
            if d_win < -aa {
                return;
            }
            let diffuse = falloff(rounded_rect_sdf(px, py - offset, half_w, half_h, corner), radius);
            let ambient = 0.6 * falloff(
                rounded_rect_sdf(px, py - offset * 0.25, half_w, half_h, corner), ambient_radius);
            let combined = 1.0 - (1.0 - diffuse) * (1.0 - ambient);
            let alpha = combined * strength * (d_win / aa + 0.5).clamp(0.0, 1.0);
            if alpha <= 0.0 {
                return;
            }
            premultiplied(rgb, alpha, pixel);
        });
    }
    Some(Raster { pixels, width: rw, height: rh, margin })
}

/// Geometry of the rounded ring: logical outset of the outer edge.
pub fn ring_outset(width: i32, gap: i32) -> i32 {
    width.max(0) + gap.max(0)
}

/// Anti-aliased rounded border `width` thick (separated from the window by
/// `gap`), with an optional top-edge liquid-glass specular glint. The inside
/// of the ring is fully transparent.
#[allow(clippy::too_many_arguments)]
pub fn render_rounded_focus_ring_rgba(
    win_w: i32, win_h: i32, corner_radius: i32, width: i32, gap: i32,
    color: [f32; 4], scale: i32, specular: bool,
) -> Option<Raster> {
    if win_w <= 0 || win_h <= 0 || width <= 0 || color[3] <= 0.0 {
        return None;
    }
    let outset = ring_outset(width, gap);
    let total_w = i64::from(win_w) + 2 * i64::from(outset);
    let total_h = i64::from(win_h) + 2 * i64::from(outset);
    let (rw, rh) = raster_dims(total_w, total_h, scale)?;
    let (dx, dy) = (total_w as f32 / rw as f32, total_h as f32 / rh as f32);
    let aa = dx.max(dy);
    let corner = corner_radius.max(0) as f32;
    let gap_f = gap.max(0) as f32;
    let outset_f = outset as f32;
    let (hole_hw, hole_hh) = (win_w as f32 * 0.5 + gap_f, win_h as f32 * 0.5 + gap_f);
    let (out_hw, out_hh) = (win_w as f32 * 0.5 + outset_f, win_h as f32 * 0.5 + outset_f);
    let fade_len = (corner * 2.0).max(10.0) + outset_f;
    let mut pixels = vec![0u8; rw as usize * rh as usize * 4];
    let x_at = |col: i32| (col as f32 + 0.5) * dx - total_w as f32 * 0.5;
    let flat = flat_columns(rw, |x| {
        let px = x_at(x);
        flat_x(px, out_hw, out_hh, corner + outset_f, aa)
            && flat_x(px, hole_hw, hole_hh, corner + gap_f, aa)
    });
    for (row, line) in pixels.chunks_exact_mut(rw as usize * 4).enumerate() {
        let ly = (row as f32 + 0.5) * dy;
        let py = ly - total_h as f32 * 0.5;
        let glint = if specular {
            let t = (1.0 - ly / fade_len).clamp(0.0, 1.0);
            SPECULAR_STRENGTH * t * t
        } else {
            0.0
        };
        render_row(line, &flat, |col, pixel| {
            let px = x_at(col);
            let outer = coverage(rounded_rect_sdf(px, py, out_hw, out_hh, corner + outset_f), aa);
            if outer <= 0.0 {
                return;
            }
            let hole = coverage(rounded_rect_sdf(px, py, hole_hw, hole_hh, corner + gap_f), aa);
            let ring = outer * (1.0 - hole);
            if ring <= 0.0 {
                return;
            }
            let lift = |c: f32| ((c + (1.0 - c) * glint) * (1.0 + glint)).min(1.0);
            let rgb = [lift(color[0]), lift(color[1]), lift(color[2])];
            premultiplied(rgb, ring * color[3], pixel);
        });
    }
    Some(Raster { pixels, width: rw, height: rh, margin: outset })
}

/// Parent-only modal veil with the same antialiased corner cutout as its ring.
fn render_modal_scrim_rgba(win_w: i32, win_h: i32, radius: i32, color: [f32; 4], scale: i32) -> Option<Raster> {
    let (rw, rh) = raster_dims(i64::from(win_w), i64::from(win_h), scale)?;
    let (dx, dy) = (win_w as f32 / rw as f32, win_h as f32 / rh as f32);
    let (hw, hh) = (win_w as f32 * 0.5, win_h as f32 * 0.5);
    let mut pixels = vec![0; rw as usize * rh as usize * 4];
    let aa = dx.max(dy);
    let x_at = |col: i32| (col as f32 + 0.5) * dx - hw;
    let flat = flat_columns(rw, |x| flat_x(x_at(x), hw, hh, radius as f32, aa));
    for (row, line) in pixels.chunks_exact_mut(rw as usize * 4).enumerate() {
        let py = (row as f32 + 0.5) * dy - hh;
        render_row(line, &flat, |col, pixel| {
            let d = rounded_rect_sdf(x_at(col), py, hw, hh, radius as f32);
            premultiplied([color[0], color[1], color[2]], coverage(d, aa) * color[3], pixel);
        });
    }
    Some(Raster { pixels, width: rw, height: rh, margin: 0 })
}

/// Marshmallow frosted pastel drop-zone: translucent lavender-cream glass, a
/// crisp 2px lavender border and a faint inner top specular sheen.
pub fn render_drop_preview_rgba(w: i32, h: i32, radius: i32, scale: i32) -> Option<Raster> {
    let (rw, rh) = raster_dims(i64::from(w), i64::from(h), scale)?;
    let (dx, dy) = (w as f32 / rw as f32, h as f32 / rh as f32);
    let aa = dx.max(dy);
    let (hw, hh) = (w as f32 * 0.5, h as f32 * 0.5);
    let r = radius.max(0) as f32;
    let fill = [0.95, 0.90, 0.98, 0.30];
    let border = [0.69, 0.56, 0.85, 0.85];
    let border_w = 2.0_f32;
    let mut pixels = vec![0u8; rw as usize * rh as usize * 4];
    for row in 0..rh {
        let ly = (row as f32 + 0.5) * dy;
        for col in 0..rw {
            let d = rounded_rect_sdf((col as f32 + 0.5) * dx - hw, ly - hh, hw, hh, r);
            let outer = coverage(d, aa);
            if outer <= 0.0 { continue; }
            // 1 on the border band, 0 in the interior.
            let band = outer * (1.0 - coverage(d + border_w, aa));
            let sheen = (1.0 - ly / (r.max(10.0) * 1.6)).clamp(0.0, 1.0);
            let sheen = 0.22 * sheen * sheen * (1.0 - band);
            // Premultiplied "over": border above the glass fill.
            let fa = fill[3] * outer * (1.0 - band);
            let ba = border[3] * band;
            let mut a = ba + fa * (1.0 - ba);
            let mut rgb = [0.0_f32; 3];
            for c in 0..3 {
                rgb[c] = border[c] * ba + fill[c] * fa * (1.0 - ba);
            }
            let sa = sheen * outer;
            for c in rgb.iter_mut() { *c = *c * (1.0 - sa) + sa; }
            a = a * (1.0 - sa) + sa;
            let i = (row as usize * rw as usize + col as usize) * 4;
            let a8 = (a.clamp(0.0, 1.0) * 255.0).round() as u8;
            pixels[i] = ((rgb[0].clamp(0.0, 1.0) * 255.0).round() as u8).min(a8);
            pixels[i + 1] = ((rgb[1].clamp(0.0, 1.0) * 255.0).round() as u8).min(a8);
            pixels[i + 2] = ((rgb[2].clamp(0.0, 1.0) * 255.0).round() as u8).min(a8);
            pixels[i + 3] = a8;
        }
    }
    Some(Raster { pixels, width: rw, height: rh, margin: 0 })
}

struct Fnv(u64);

impl Fnv {
    fn new() -> Self {
        Self(0xcbf2_9ce4_8422_2325)
    }

    fn write(&mut self, v: u32) {
        for b in v.to_le_bytes() {
            self.0 = (self.0 ^ u64::from(b)).wrapping_mul(0x0100_0000_01b3);
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Layer {
    Shadow,
    Ring,
    ModalScrim,
    DropPreview,
}

/// Quantised identity of a generated buffer. `slot` keeps buffers of
/// different windows distinct so the damage tracker never sees one element
/// id at two locations.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
struct Key {
    layer: Layer,
    slot: usize,
    width: i32,
    height: i32,
    corner_radius: i32,
    scale: i32,
    active: bool,
    params: u64,
}

struct Entry {
    key: Key,
    buffer: MemoryRenderBuffer,
    size: (i32, i32),
    margin: i32,
}

impl Entry {
    fn byte_len(&self) -> usize {
        // Raster dimensions are positive and bounded by MAX_EDGE.
        self.size.0 as usize * self.size.1 as usize * 4
    }
}

/// Where a cached buffer lands relative to its window rectangle.
#[derive(Clone, Copy, Debug)]
pub struct Placement {
    /// Raster size in physical pixels.
    pub raster: (i32, i32),
    /// Logical padding around the window rectangle.
    pub margin: i32,
}

/// Bounded LRU cache of effect buffers; a static frame allocates nothing.
#[derive(Default)]
pub struct WindowEffectsCache {
    entries: RefCell<VecDeque<Entry>>,
    generated: Cell<u64>,
    /// Frosted backdrop of the drag-snap drop zone (see `render::backdrop`).
    pub(crate) drop_blur: crate::render::backdrop::HudBlurCache,
    /// Identity and rectangle of the drop zone drawn this frame, consumed by
    /// the backdrop pass.
    pub(crate) drop_panel: RefCell<Option<(Id, Rectangle<i32, Logical>)>>,
}

impl WindowEffectsCache {
    pub fn with_modal_scrim<T>(
        &self, win_w: i32, win_h: i32, radius: i32, color: [f32; 4], scale: i32,
        f: impl FnOnce(&MemoryRenderBuffer, Placement) -> T,
    ) -> Option<T> {
        let scale = scale.clamp(1, 4);
        let mut hash = Fnv::new();
        for channel in color { hash.write(channel.to_bits()); }
        let key = Key { layer: Layer::ModalScrim, slot: 0, width: win_w, height: win_h,
            corner_radius: radius, scale, active: false, params: hash.0 };
        self.get_or_insert(key, || render_modal_scrim_rgba(win_w, win_h, radius, color, scale), f)
    }

    /// Frosted drag-snap drop preview, cached by (w, h, radius, scale).
    pub fn with_drop_preview<T>(
        &self, w: i32, h: i32, radius: i32, scale: i32,
        f: impl FnOnce(&MemoryRenderBuffer, Placement) -> T,
    ) -> Option<T> {
        let scale = scale.clamp(1, 4);
        let key = Key { layer: Layer::DropPreview, slot: 0, width: w, height: h,
            corner_radius: radius, scale, active: false, params: 0 };
        self.get_or_insert(key, || render_drop_preview_rgba(w, h, radius, scale), f)
    }

    fn get_or_insert<T>(
        &self, key: Key, make: impl FnOnce() -> Option<Raster>,
        f: impl FnOnce(&MemoryRenderBuffer, Placement) -> T,
    ) -> Option<T> {
        let mut entries = self.entries.borrow_mut();
        if let Some(index) = entries.iter().position(|e| e.key == key) {
            if index != 0 {
                if let Some(entry) = entries.remove(index) {
                    entries.push_front(entry);
                }
            }
        } else {
            let raster = make()?;
            let bytes = raster.pixels.len();
            if bytes > CACHE_BYTE_BUDGET {
                return None;
            }
            // The active window and first inactive window both use slot 0.
            // They also need independent raster scales on a mixed-DPI desk.
            // Evicting a sibling here changes the damage ID on every frame.
            entries.retain(|e| !(e.key.layer == key.layer && e.key.slot == key.slot
                && e.key.active == key.active && e.key.scale == key.scale));
            // Evict before copying the new raster into MemoryRenderBuffer.
            // A count cap alone admits 64 * 64 MiB of RGBA payload.
            let mut retained_bytes: usize = entries.iter().map(Entry::byte_len).sum();
            while retained_bytes > CACHE_BYTE_BUDGET - bytes || entries.len() >= CACHE_CAPACITY {
                let evicted = entries.pop_back()?;
                retained_bytes -= evicted.byte_len();
            }
            let buffer = MemoryRenderBuffer::from_slice(
                &raster.pixels, Fourcc::Abgr8888, (raster.width, raster.height), 1,
                Transform::Normal, None);
            entries.push_front(Entry {
                key, buffer, size: (raster.width, raster.height), margin: raster.margin,
            });
            self.generated.set(self.generated.get() + 1);
        }
        entries.front().map(|e| f(&e.buffer, Placement { raster: e.size, margin: e.margin }))
    }

    pub fn with_shadow<T>(
        &self, slot: usize, win_w: i32, win_h: i32, params: &ShadowParams, scale: i32, active: bool,
        f: impl FnOnce(&MemoryRenderBuffer, Placement) -> T,
    ) -> Option<T> {
        let scale = scale.clamp(1, 4);
        let key = Key {
            layer: Layer::Shadow, slot, width: win_w, height: win_h,
            corner_radius: params.corner_radius, scale, active, params: params.hash(),
        };
        self.get_or_insert(key, || render_window_shadow_rgba(win_w, win_h, params, scale, active), f)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn with_ring<T>(
        &self, slot: usize, win_w: i32, win_h: i32, corner_radius: i32, width: i32, gap: i32,
        color: [f32; 4], scale: i32, active: bool,
        f: impl FnOnce(&MemoryRenderBuffer, Placement) -> T,
    ) -> Option<T> {
        let scale = scale.clamp(1, 4);
        let mut h = Fnv::new();
        h.write(width as u32);
        h.write(gap as u32);
        for c in color {
            h.write(c.to_bits());
        }
        let key = Key {
            layer: Layer::Ring, slot, width: win_w, height: win_h,
            corner_radius, scale, active, params: h.0,
        };
        self.get_or_insert(key, || {
            render_rounded_focus_ring_rgba(win_w, win_h, corner_radius, width, gap, color, scale, active)
        }, f)
    }

    #[cfg(test)]
    fn len(&self) -> usize {
        self.entries.borrow().len()
    }

    #[cfg(test)]
    fn generated(&self) -> u64 {
        self.generated.get()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::focus_ring::{parse_hex_color, AppearanceConfig};

    fn params() -> ShadowParams {
        ShadowParams::from_config(&AppearanceConfig::default()).unwrap()
    }

    fn px(r: &Raster, x: i32, y: i32) -> [u8; 4] {
        let i = ((y * r.width + x) * 4) as usize;
        [r.pixels[i], r.pixels[i + 1], r.pixels[i + 2], r.pixels[i + 3]]
    }

    // Full per-pixel scans from 1781e5c0, kept independent of the span optimization.
    fn reference_shadow(
        win_w: i32, win_h: i32, params: &ShadowParams, scale: i32, active: bool,
    ) -> Option<Raster> {
        let (radius, opacity) = params.effective(active);
        if radius <= 0.0 || !(opacity > 0.0) {
            return None;
        }
        let margin = params.margin(active);
        let total_w = i64::from(win_w) + 2 * i64::from(margin);
        let total_h = i64::from(win_h) + 2 * i64::from(margin);
        let (rw, rh) = raster_dims(total_w, total_h, scale).filter(|_| win_w > 0 && win_h > 0)?;
        let (dx, dy) = (total_w as f32 / rw as f32, total_h as f32 / rh as f32);
        let aa = dx.max(dy);
        let (half_w, half_h) = (win_w as f32 * 0.5, win_h as f32 * 0.5);
        let corner = params.corner_radius as f32;
        let offset = params.offset_y as f32;
        let ambient_radius = (radius * 0.18).max(2.0);
        let strength = opacity * params.color[3];
        let rgb = [params.color[0], params.color[1], params.color[2]];
        let mut pixels = vec![0u8; rw as usize * rh as usize * 4];
        for row in 0..rh {
            let py = (row as f32 + 0.5) * dy - margin as f32 - half_h;
            for col in 0..rw {
                let px = (col as f32 + 0.5) * dx - margin as f32 - half_w;
                let d_win = rounded_rect_sdf(px, py, half_w, half_h, corner);
                // Hidden beneath the window itself: stay transparent.
                if d_win < -aa {
                    continue;
                }
                let diffuse = falloff(rounded_rect_sdf(px, py - offset, half_w, half_h, corner), radius);
                let ambient = 0.6 * falloff(
                    rounded_rect_sdf(px, py - offset * 0.25, half_w, half_h, corner), ambient_radius);
                let combined = 1.0 - (1.0 - diffuse) * (1.0 - ambient);
                let alpha = combined * strength * (d_win / aa + 0.5).clamp(0.0, 1.0);
                if alpha <= 0.0 {
                    continue;
                }
                let i = (row as usize * rw as usize + col as usize) * 4;
                premultiplied(rgb, alpha, &mut pixels[i..i + 4]);
            }
        }
        Some(Raster { pixels, width: rw, height: rh, margin })
    }

    #[allow(clippy::too_many_arguments)]
    fn reference_ring(
        win_w: i32, win_h: i32, corner_radius: i32, width: i32, gap: i32,
        color: [f32; 4], scale: i32, specular: bool,
    ) -> Option<Raster> {
        if win_w <= 0 || win_h <= 0 || width <= 0 || color[3] <= 0.0 {
            return None;
        }
        let outset = ring_outset(width, gap);
        let total_w = i64::from(win_w) + 2 * i64::from(outset);
        let total_h = i64::from(win_h) + 2 * i64::from(outset);
        let (rw, rh) = raster_dims(total_w, total_h, scale)?;
        let (dx, dy) = (total_w as f32 / rw as f32, total_h as f32 / rh as f32);
        let aa = dx.max(dy);
        let corner = corner_radius.max(0) as f32;
        let gap_f = gap.max(0) as f32;
        let outset_f = outset as f32;
        let (hole_hw, hole_hh) = (win_w as f32 * 0.5 + gap_f, win_h as f32 * 0.5 + gap_f);
        let (out_hw, out_hh) = (win_w as f32 * 0.5 + outset_f, win_h as f32 * 0.5 + outset_f);
        let fade_len = (corner * 2.0).max(10.0) + outset_f;
        let mut pixels = vec![0u8; rw as usize * rh as usize * 4];
        for row in 0..rh {
            let ly = (row as f32 + 0.5) * dy;
            let py = ly - total_h as f32 * 0.5;
            let glint = if specular {
                let t = (1.0 - ly / fade_len).clamp(0.0, 1.0);
                SPECULAR_STRENGTH * t * t
            } else {
                0.0
            };
            for col in 0..rw {
                let px = (col as f32 + 0.5) * dx - total_w as f32 * 0.5;
                let outer = coverage(rounded_rect_sdf(px, py, out_hw, out_hh, corner + outset_f), aa);
                if outer <= 0.0 {
                    continue;
                }
                let hole = coverage(rounded_rect_sdf(px, py, hole_hw, hole_hh, corner + gap_f), aa);
                let ring = outer * (1.0 - hole);
                if ring <= 0.0 {
                    continue;
                }
                let lift = |c: f32| ((c + (1.0 - c) * glint) * (1.0 + glint)).min(1.0);
                let rgb = [lift(color[0]), lift(color[1]), lift(color[2])];
                let i = (row as usize * rw as usize + col as usize) * 4;
                premultiplied(rgb, ring * color[3], &mut pixels[i..i + 4]);
            }
        }
        Some(Raster { pixels, width: rw, height: rh, margin: outset })
    }

    /// Parent-only modal veil with the same antialiased corner cutout as its ring.
    fn reference_scrim(win_w: i32, win_h: i32, radius: i32, color: [f32; 4], scale: i32) -> Option<Raster> {
        let (rw, rh) = raster_dims(i64::from(win_w), i64::from(win_h), scale)?;
        let (dx, dy) = (win_w as f32 / rw as f32, win_h as f32 / rh as f32);
        let (hw, hh) = (win_w as f32 * 0.5, win_h as f32 * 0.5);
        let mut pixels = vec![0; rw as usize * rh as usize * 4];
        for row in 0..rh {
            for col in 0..rw {
                let d = rounded_rect_sdf((col as f32 + 0.5) * dx - hw,
                    (row as f32 + 0.5) * dy - hh, hw, hh, radius as f32);
                let i = (row as usize * rw as usize + col as usize) * 4;
                premultiplied([color[0], color[1], color[2]], coverage(d, dx.max(dy)) * color[3],
                    &mut pixels[i..i + 4]);
            }
        }
        Some(Raster { pixels, width: rw, height: rh, margin: 0 })
    }

    fn assert_same_raster(actual: Raster, expected: Raster) {
        assert_eq!((actual.width, actual.height, actual.margin),
            (expected.width, expected.height, expected.margin));
        assert_eq!(actual.pixels.len(), expected.pixels.len());
        if let Some(i) = actual.pixels.iter().zip(&expected.pixels).position(|(a, b)| a != b) {
            let x = (i / 4) as i32 % actual.width;
            let y = (i / 4) as i32 / actual.width;
            panic!("pixel ({x},{y}) differs: {:?} vs {:?}", px(&actual, x, y), px(&expected, x, y));
        }
    }

    #[test]
    fn effects_match_full_scans_byte_for_byte() {
        let color = [0.9568, 0.7137, 0.7608, 0.63];
        // Odd and tiny windows, clamped radii, both offset directions, fractional
        // samples at 3x, and independent MAX_EDGE clipping on each axis.
        for (w, h, corner, radius, offset, width, gap, scale) in [
            (1, 1, 99, 1, -3, 1, 0, 4),
            (5, 29, 18, 11, 14, 4, 3, 2),
            (107, 45, 0, 1, -16, 1, 0, 1),
            (151, 83, 2, 37, -11, 3, 5, 3),
            (160, 97, 18, 23, 0, 2, 0, 4),
            (311, 104, 12, 30, 13, 2, 7, 2),
            (4103, 31, 7, 7, -5, 2, 1, 1),
            (51, 2051, 0, 3, 0, 3, 0, 2),
            (125, 65003, 6, 9, -7, 2, 4, 1),
        ] {
            let p = ShadowParams { corner_radius: corner, radius, offset_y: offset, color, ..params() };
            for active in [true, false] {
                assert_same_raster(render_window_shadow_rgba(w, h, &p, scale, active).unwrap(),
                    reference_shadow(w, h, &p, scale, active).unwrap());
                assert_same_raster(
                    render_rounded_focus_ring_rgba(w, h, corner, width, gap, color, scale, active).unwrap(),
                    reference_ring(w, h, corner, width, gap, color, scale, active).unwrap());
            }
            assert_same_raster(render_modal_scrim_rgba(w, h, corner, color, scale).unwrap(),
                reference_scrim(w, h, corner, color, scale).unwrap());
        }
    }

    #[test]
    #[ignore = "release-mode comparison of uncached window effect rasters"]
    fn bench_window_effects_resize() {
        use std::{hint::black_box, time::Instant};

        fn compare(name: &str, reference: impl Fn() -> Raster, optimized: impl Fn() -> Raster) {
            assert_same_raster(optimized(), reference());
            let measure = |render: &dyn Fn() -> Raster| {
                let start = Instant::now();
                black_box(render());
                start.elapsed().as_secs_f64() * 1000.0
            };
            let mut before = [0.0; 7];
            let mut after = [0.0; 7];
            for i in 0..before.len() {
                if i % 2 == 0 {
                    before[i] = measure(&reference);
                    after[i] = measure(&optimized);
                } else {
                    after[i] = measure(&optimized);
                    before[i] = measure(&reference);
                }
            }
            before.sort_unstable_by(f64::total_cmp);
            after.sort_unstable_by(f64::total_cmp);
            eprintln!("{name} median: {:.3} -> {:.3} ms ({:.2}x)", before[3], after[3], before[3] / after[3]);
        }

        let p = params();
        let color = [0.9568, 0.7137, 0.7608, 0.63];
        let (w, h) = (1920, 1200);
        compare("shadow",
            || reference_shadow(w, h, &p, 1, true).unwrap(),
            || render_window_shadow_rgba(w, h, &p, 1, true).unwrap());
        compare("ring",
            || reference_ring(w, h, 16, 2, 0, color, 1, true).unwrap(),
            || render_rounded_focus_ring_rgba(w, h, 16, 2, 0, color, 1, true).unwrap());
        compare("scrim",
            || reference_scrim(w, h, 16, color, 1).unwrap(),
            || render_modal_scrim_rgba(w, h, 16, color, 1).unwrap());
    }

    #[test]
    fn sdf_is_exact() {
        // Centre is inside, straight edge is zero, exterior positive.
        assert!(rounded_rect_sdf(0.0, 0.0, 50.0, 30.0, 10.0) < 0.0);
        assert_eq!(rounded_rect_sdf(0.0, 0.0, 50.0, 30.0, 10.0), -30.0);
        assert!(rounded_rect_sdf(50.0, 0.0, 50.0, 30.0, 10.0).abs() < 1e-6);
        assert!(rounded_rect_sdf(0.0, 30.0, 50.0, 30.0, 10.0).abs() < 1e-6);
        assert!((rounded_rect_sdf(60.0, 0.0, 50.0, 30.0, 10.0) - 10.0).abs() < 1e-6);
        // The square corner is cut away by the radius.
        let corner = rounded_rect_sdf(50.0, 30.0, 50.0, 30.0, 10.0);
        assert!((corner - (200.0f32.sqrt() - 10.0)).abs() < 1e-5);
        assert!(corner > 0.0);
        // The point on the arc at 45 degrees is on the edge.
        let a = 40.0 + 10.0 * std::f32::consts::FRAC_1_SQRT_2;
        let b = 20.0 + 10.0 * std::f32::consts::FRAC_1_SQRT_2;
        assert!(rounded_rect_sdf(a, b, 50.0, 30.0, 10.0).abs() < 1e-4);
        // Radius larger than the box clamps to a stadium/circle.
        assert!(rounded_rect_sdf(0.0, 0.0, 10.0, 10.0, 99.0) < 0.0);
        // Zero radius is a plain box.
        assert!((rounded_rect_sdf(55.0, 35.0, 50.0, 30.0, 0.0) - 5.0f32.hypot(5.0)).abs() < 1e-5);
    }

    #[test]
    fn shadow_fades_to_zero_and_punches_out_interior() {
        let p = params();
        let r = render_window_shadow_rgba(100, 60, &p, 1, true).unwrap();
        let m = r.margin;
        assert_eq!((r.width, r.height), (100 + 2 * m, 60 + 2 * m));
        // Outer ring of the raster is fully transparent.
        for x in 0..r.width {
            assert_eq!(px(&r, x, 0)[3], 0);
            assert_eq!(px(&r, x, r.height - 1)[3], 0);
        }
        for y in 0..r.height {
            assert_eq!(px(&r, 0, y)[3], 0);
            assert_eq!(px(&r, r.width - 1, y)[3], 0);
        }
        // Window interior is transparent (no double darkening).
        assert_eq!(px(&r, r.width / 2, r.height / 2)[3], 0);
        // Alpha decreases monotonically moving away below the window.
        let x = r.width / 2;
        let mut last = 255u8;
        for y in (m + 60)..r.height {
            let a = px(&r, x, y)[3];
            assert!(a <= last, "alpha rose at y={y}");
            last = a;
        }
        assert!(px(&r, x, m + 61)[3] > 0);
        // Premultiplied invariant.
        assert!(r.pixels.chunks_exact(4).all(|q| q[..3].iter().all(|&c| c <= q[3])));
    }

    #[test]
    fn shadow_offset_shifts_downward_and_uses_color() {
        let mut p = params();
        p.offset_y = 12;
        let r = render_window_shadow_rgba(100, 60, &p, 1, true).unwrap();
        let x = r.width / 2;
        let above = px(&r, x, r.margin - 6)[3];
        let below = px(&r, x, r.margin + 60 + 5)[3];
        assert!(below > above, "below {below} should exceed above {above}");
        let q = px(&r, x, r.margin + 60 + 2);
        // Warm espresso-plum: red channel dominates the green channel.
        assert!(q[0] > q[1]);
        let mut flat = p;
        flat.offset_y = 0;
        let r0 = render_window_shadow_rgba(100, 60, &flat, 1, true).unwrap();
        let x0 = r0.width / 2;
        let d = (px(&r0, x0, r0.margin - 6)[3] as i32 - px(&r0, x0, r0.margin + 60 + 5)[3] as i32).abs();
        assert!(d <= 2, "symmetric when offset is zero, diff {d}");
    }

    #[test]
    fn active_shadow_is_stronger_than_inactive() {
        let p = params();
        let peak = |r: &Raster| r.pixels.chunks_exact(4).map(|q| q[3]).max().unwrap();
        let active = render_window_shadow_rgba(120, 80, &p, 1, true).unwrap();
        let inactive = render_window_shadow_rgba(120, 80, &p, 1, false).unwrap();
        assert!(peak(&active) > peak(&inactive));
        assert!(active.margin > inactive.margin);
    }

    #[test]
    fn disabled_shadows_generate_nothing() {
        let mut c = AppearanceConfig::default();
        assert!(ShadowParams::from_config(&c).is_some());
        c.shadow_enabled = false;
        assert!(ShadowParams::from_config(&c).is_none());
        c = AppearanceConfig::default();
        c.shadow_opacity = 0.0;
        assert!(ShadowParams::from_config(&c).is_none());
        c = AppearanceConfig::default();
        c.shadow_radius = 0;
        assert!(ShadowParams::from_config(&c).is_none());
        assert!(render_window_shadow_rgba(0, 10, &params(), 1, true).is_none());
        assert!(render_window_shadow_rgba(10, 0, &params(), 1, true).is_none());
    }

    #[test]
    fn shadow_policy_skips_fullscreen_maximized_and_flush_tiled() {
        let c = AppearanceConfig::default();
        assert!(shadow_applies(&c, false, false, false));
        assert!(!shadow_applies(&c, true, false, false));
        assert!(!shadow_applies(&c, false, true, false));
        assert!(!shadow_applies(&c, false, false, true));
        let gapped = AppearanceConfig { inner_gap: 8, ..Default::default() };
        assert!(shadow_applies(&gapped, false, false, true));
        let gapped = AppearanceConfig { outer_gap: 8, ..Default::default() };
        assert!(shadow_applies(&gapped, false, false, true));
        let off = AppearanceConfig { shadow_enabled: false, ..Default::default() };
        assert!(!shadow_applies(&off, false, false, false));
    }

    const RED: [f32; 4] = [1.0, 0.0, 0.0, 1.0];

    #[test]
    fn rounded_ring_has_transparent_corners_interior_and_exact_edges() {
        let r = render_rounded_focus_ring_rgba(100, 80, 12, 3, 0, RED, 1, true).unwrap();
        assert_eq!(r.margin, 3);
        assert_eq!((r.width, r.height), (106, 86));
        // Outer corner pixel is outside the rounded outline.
        assert_eq!(px(&r, 0, 0)[3], 0);
        assert_eq!(px(&r, r.width - 1, r.height - 1)[3], 0);
        // Interior is fully transparent.
        for (x, y) in [(53, 43), (20, 20), (80, 60), (10, 43)] {
            assert_eq!(px(&r, x, y)[3], 0, "interior ({x},{y})");
        }
        // Straight bottom/left/right borders carry the exact colour.
        assert_eq!(px(&r, 53, r.height - 2), [255, 0, 0, 255]);
        assert_eq!(px(&r, 1, 60), [255, 0, 0, 255]);
        assert_eq!(px(&r, r.width - 2, 60), [255, 0, 0, 255]);
        // The edge of the arc is anti-aliased somewhere.
        assert!(r.pixels.chunks_exact(4).any(|q| q[3] > 0 && q[3] < 255));
        // The window's square corner is covered by the ring (acts as a mask).
        assert!(px(&r, 5, 5)[3] > 0);
    }

    #[test]
    fn rounded_ring_top_edge_has_specular_glint() {
        let color = [0.9568, 0.7137, 0.7608, 1.0];
        let r = render_rounded_focus_ring_rgba(100, 80, 12, 3, 0, color, 1, true).unwrap();
        let top = px(&r, 53, 1);
        let bottom = px(&r, 53, r.height - 2);
        assert!(top[1] > bottom[1] && top[2] > bottom[2], "{top:?} vs {bottom:?}");
        let plain = render_rounded_focus_ring_rgba(100, 80, 12, 3, 0, color, 1, false).unwrap();
        assert_eq!(px(&plain, 53, 1), px(&plain, 53, plain.height - 2));
        assert_eq!(px(&plain, 53, plain.height - 2), bottom);
    }

    #[test]
    fn rounded_ring_rejects_empty_inputs() {
        assert!(render_rounded_focus_ring_rgba(0, 10, 4, 2, 0, RED, 1, false).is_none());
        assert!(render_rounded_focus_ring_rgba(10, 10, 4, 0, 0, RED, 1, false).is_none());
        assert!(render_rounded_focus_ring_rgba(10, 10, 4, 2, 0, [1.0, 0.0, 0.0, 0.0], 1, false).is_none());
    }

    #[test]
    fn rounded_ring_scales_and_gap_moves_hole() {
        let r = render_rounded_focus_ring_rgba(50, 40, 8, 2, 4, RED, 2, false).unwrap();
        assert_eq!(r.margin, 6);
        assert_eq!((r.width, r.height), (124, 104));
        // Gap region between ring and window is transparent.
        assert_eq!(px(&r, 62, 2 * 3), [0, 0, 0, 0]);
        assert_eq!(px(&r, 62, 2), [255, 0, 0, 255]);
    }

    #[test]
    fn content_clip_ignores_the_ring_and_skips_fullscreen_maximized_and_flush_tiled() {
        let mut c = AppearanceConfig::default();
        c.corner_radius = 16;
        c.focus_ring_width = 0;
        assert!(content_clip_applies(&c, false, false, false), "ringless windows still round");
        assert!(!content_clip_applies(&c, true, false, false));
        assert!(!content_clip_applies(&c, false, true, false));
        assert!(!content_clip_applies(&c, false, false, true), "flush tiling stays square");
        c.inner_gap = 6;
        assert!(content_clip_applies(&c, false, false, true), "gapped tiles round");
        c.corner_radius = 0;
        assert!(!content_clip_applies(&c, false, false, false));
    }

    #[test]
    fn ring_policy_depends_on_radius_and_width() {
        let mut c = AppearanceConfig::default();
        assert!(rounded_ring_applies(&c));
        c.corner_radius = 0;
        assert!(!rounded_ring_applies(&c));
        c.corner_radius = 8;
        c.focus_ring_width = 0;
        assert!(!rounded_ring_applies(&c));
    }

    #[test]
    fn active_and_inactive_slot_zero_keep_independent_effects_across_scales() {
        let cache = WindowEffectsCache::default();
        let p = params();
        for _ in 0..3 {
            for scale in [1, 2] {
                for active in [true, false] {
                    cache.with_shadow(0, 180, 90, &p, scale, active, |_, _| ()).unwrap();
                    cache.with_ring(0, 180, 90, 12, 2, 0, [1.0; 4], scale, active, |_, _| ()).unwrap();
                }
            }
            assert_eq!(cache.generated(), 8, "an unchanged frame must reuse all eight effect identities");
        }
    }

    #[test]
    fn cache_hits_do_not_regenerate_and_stay_bounded() {
        let cache = WindowEffectsCache::default();
        let p = params();
        cache.with_shadow(0, 100, 80, &p, 1, true, |_, _| ()).unwrap();
        cache.with_shadow(0, 100, 80, &p, 1, true, |_, _| ()).unwrap();
        assert_eq!(cache.generated(), 1);
        assert_eq!(cache.len(), 1);
        // Changing size replaces the slot's stale entry.
        cache.with_shadow(0, 101, 80, &p, 1, true, |_, _| ()).unwrap();
        assert_eq!(cache.len(), 1);
        assert_eq!(cache.generated(), 2);
        // Different slots coexist, ring and shadow are separate layers.
        cache.with_shadow(1, 101, 80, &p, 1, true, |_, _| ()).unwrap();
        let color = parse_hex_color("#F4B6C2").unwrap();
        cache.with_ring(0, 101, 80, 12, 2, 0, color, 1, true, |_, _| ()).unwrap();
        assert_eq!(cache.len(), 3);
        // Cache never grows past its capacity.
        for slot in 0..(CACHE_CAPACITY * 2) {
            cache.with_ring(slot, 40, 30, 6, 2, 0, color, 1, false, |_, _| ()).unwrap();
            assert!(cache.len() <= CACHE_CAPACITY);
        }
        assert_eq!(cache.len(), CACHE_CAPACITY);
        // Parameter changes regenerate.
        let before = cache.generated();
        let mut q = p;
        q.opacity = 0.5;
        cache.with_shadow(0, 100, 80, &p, 1, true, |_, _| ()).unwrap();
        cache.with_shadow(0, 100, 80, &q, 1, true, |_, _| ()).unwrap();
        assert_eq!(cache.generated(), before + 2);
    }

    #[test]
    fn cache_evicts_lru_by_pixel_bytes_before_count_limit() {
        let cache = WindowEffectsCache::default();
        // Exercise the actual buffer cache without expensive SDF rasterization.
        // Each entry is a legal maximum-size RGBA raster (64 MiB).
        let key = |slot| Key {
            layer: Layer::Ring, slot, width: MAX_EDGE, height: MAX_EDGE,
            corner_radius: 0, scale: 1, active: false, params: 0,
        };
        let raster = || Some(Raster {
            pixels: vec![0; MAX_EDGE as usize * MAX_EDGE as usize * 4],
            width: MAX_EDGE, height: MAX_EDGE, margin: 0,
        });
        for slot in 0..4 {
            cache.get_or_insert(key(slot), raster, |_, _| ()).unwrap();
        }
        // Touch slot 0 so slot 1, not slot 0, is the least recently used.
        cache.get_or_insert(key(0), || panic!("cache hit regenerated"), |_, _| ()).unwrap();
        cache.get_or_insert(key(4), raster, |_, _| ()).unwrap();
        let entries = cache.entries.borrow();
        let bytes: usize = entries.iter().map(|e| e.size.0 as usize * e.size.1 as usize * 4).sum();
        assert!(bytes <= 256 * 1024 * 1024);
        assert_eq!(entries.len(), 4);
        assert!(entries.iter().any(|e| e.key == key(0)));
        assert!(!entries.iter().any(|e| e.key == key(1)));
        assert_eq!(cache.generated(), 5);
    }

    #[test]
    fn cache_reports_placement_and_skips_empty() {
        let cache = WindowEffectsCache::default();
        let p = params();
        let placement = cache.with_shadow(0, 100, 80, &p, 2, true, |_, pl| pl).unwrap();
        assert_eq!(placement.margin, p.margin(true));
        assert_eq!(placement.raster, ((100 + 2 * placement.margin) * 2, (80 + 2 * placement.margin) * 2));
        assert!(cache.with_shadow(0, 0, 80, &p, 1, true, |_, _| ()).is_none());
        assert_eq!(cache.len(), 1);
    }
}
