// SPDX-License-Identifier: GPL-3.0-or-later
//! Bounded compositor-owned antialiased plates, shared by GLES and Pixman.
//! No client pixels, framebuffer readback, or shader requirement.
use std::cell::RefCell;
use smithay::{
    backend::{allocator::Fourcc, renderer::{element::memory::MemoryRenderBuffer, Color32F}},
    utils::{Logical, Rectangle, Transform},
};

pub const SLOT_COUNT: usize = 32;
const MAX_EDGE: i32 = 512;
const SHADOW_PAD: i32 = 12;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Style {
    fill: [u8; 3],
    rim: [u8; 3],
    radius: i32,
    border: i32,
    shadow: bool,
}

impl Style {
    pub fn new(fill: Color32F, rim: Color32F, radius: i32, border: i32, shadow: bool) -> Self {
        let rgb = |color: Color32F| [color.r(), color.g(), color.b()]
            .map(|v| (v.clamp(0.0, 1.0) * 255.0).round() as u8);
        Self { fill: rgb(fill), rim: rgb(rim), radius: radius.clamp(0, 16),
            border: border.clamp(0, 4), shadow }
    }

    pub fn flat(color: Color32F, radius: i32) -> Self {
        Self::new(color, color, radius, 0, false)
    }

    fn pad(self) -> i32 { if self.shadow { SHADOW_PAD } else { 0 } }

    pub fn bounds(self, rect: Rectangle<i32, Logical>) -> Option<Rectangle<i32, Logical>> {
        if rect.size.w <= 0 || rect.size.h <= 0 { return None; }
        let pad = self.pad();
        let x = rect.loc.x.checked_sub(pad)?;
        let y = rect.loc.y.checked_sub(pad)?;
        let w = rect.size.w.checked_add(2 * pad)?;
        let h = rect.size.h.checked_add(2 * pad)?;
        x.checked_add(w)?;
        y.checked_add(h)?;
        Some(Rectangle::new((x, y).into(), (w, h).into()))
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Key {
    width: i32,
    height: i32,
    scale: i32,
    style: Style,
}

impl Key {
    fn raster_size(self) -> Option<(i32, i32)> {
        if self.width <= 0 || self.height <= 0 { return None; }
        let pad = 2 * self.style.pad();
        let w = (i64::from(self.width) + i64::from(pad)) * i64::from(self.scale);
        let h = (i64::from(self.height) + i64::from(pad)) * i64::from(self.scale);
        Some((w.clamp(1, i64::from(MAX_EDGE)) as i32,
            h.clamp(1, i64::from(MAX_EDGE)) as i32))
    }
}

/// Signed distance in logical coordinates; negative values are inside.
fn distance(x: f64, y: f64, w: f64, h: f64, radius: f64) -> f64 {
    let r = radius.min(w * 0.5).min(h * 0.5);
    let qx = (x - w * 0.5).abs() - (w * 0.5 - r);
    let qy = (y - h * 0.5).abs() - (h * 0.5 - r);
    // Most texels lie along a straight edge or in the interior.
    if qx <= 0.0 || qy <= 0.0 { qx.max(qy) - r }
    else { qx.hypot(qy) - r }
}

fn raster(key: Key) -> Option<(Vec<u8>, i32, i32)> {
    let (rw, rh) = key.raster_size()?;
    let style = key.style;
    let pad = f64::from(style.pad());
    let (w, h) = (f64::from(key.width), f64::from(key.height));
    let (dx, dy) = ((w + 2.0 * pad) / f64::from(rw), (h + 2.0 * pad) / f64::from(rh));
    let aa = dx.max(dy);
    let radius = f64::from(style.radius);
    let border = f64::from(style.border).min(w * 0.5).min(h * 0.5);
    let coverage = |d: f64| (0.5 - d / aa).clamp(0.0, 1.0);
    let mut pixels = vec![0u8; (rw * rh * 4) as usize];
    for row in 0..rh {
        let y = (f64::from(row) + 0.5) * dy - pad;
        for col in 0..rw {
            let x = (f64::from(col) + 0.5) * dx - pad;
            let d = distance(x, y, w, h, radius);
            let outer = coverage(d);
            let inner = coverage(d + border).min(outer);
            let i = ((row * rw + col) * 4) as usize;
            // Fully covered fill has exactly the original premultiplied
            // RGBA value. Most large card texels need no shadow or blend.
            if inner == 1.0 && outer == 1.0 {
                pixels[i..i + 3].copy_from_slice(&style.fill);
                pixels[i + 3] = 255;
                continue;
            }
            // The allocation is already transparent; no blend or write is
            // necessary outside a plate without a shadow.
            if outer == 0.0 && !style.shadow {
                continue;
            }
            // Compact smooth shadow falloff; not a live backdrop blur.
            let shadow = if style.shadow && outer < 1.0 {
                let t = (distance(x, y - 3.0, w, h, radius).max(0.0) / 9.0).clamp(0.0, 1.0);
                0.42 * (1.0 - t * t * (3.0 - 2.0 * t)) * (1.0 - outer)
            } else { 0.0 };
            let alpha = ((outer + shadow) * 255.0).round() as u8;
            for channel in 0..3 {
                let value = f64::from(style.fill[channel]) * inner
                    + f64::from(style.rim[channel]) * (outer - inner);
                pixels[i + channel] = (value.round() as u8).min(alpha);
            }
            pixels[i + 3] = alpha;
        }
    }
    Some((pixels, rw, rh))
}

struct Plate {
    key: Key,
    raster_size: (i32, i32),
    buffer: MemoryRenderBuffer,
}

/// Six cards, nine tabs, search, drag, pager, empty, twelve management
/// buttons. Position is absent from the cache key.
pub struct Skins {
    // Two variants per slot: normal/selected or normal/armed. LRU is
    // bounded, so rapid keyboard focus changes reuse both textures.
    slots: RefCell<[[Option<Plate>; 2]; SLOT_COUNT]>,
}

impl Default for Skins {
    fn default() -> Self {
        Self { slots: RefCell::new(std::array::from_fn(|_| [None, None])) }
    }
}

impl Skins {
    pub fn with_buffer<T>(&self, slot: usize, rect: Rectangle<i32, Logical>, style: Style, scale: i32,
        f: impl FnOnce(&MemoryRenderBuffer, (i32, i32)) -> T) -> Option<T> {
        let key = Key { width: rect.size.w, height: rect.size.h, scale: scale.clamp(1, 4), style };
        let mut slots = self.slots.borrow_mut();
        let entries = slots.get_mut(slot)?;
        if let Some(index) = entries.iter().position(|entry| entry.as_ref().is_some_and(|plate| plate.key == key)) {
            entries.swap(0, index);
        } else {
            let (pixels, w, h) = raster(key)?;
            let buffer = MemoryRenderBuffer::from_slice(&pixels, Fourcc::Abgr8888,
                (w, h), 1, Transform::Normal, None);
            entries[1] = entries[0].take();
            entries[0] = Some(Plate { key, raster_size: (w, h), buffer });
        }
        entries[0].as_ref().map(|plate| f(&plate.buffer, plate.raster_size))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rounded_plate_has_transparent_corners_opaque_center_and_premultiplied_edges() {
        let style = Style::new(Color32F::BLACK, Color32F::new(1.0, 0.5, 0.2, 1.0), 12, 2, true);
        let key = Key { width: 100, height: 70, scale: 2, style };
        let (pixels, w, h) = raster(key).unwrap();
        let at = |x: i32, y: i32| &pixels[((y * w + x) * 4) as usize..((y * w + x) * 4 + 4) as usize];
        assert_eq!(at(0, 0), &[0, 0, 0, 0]);
        assert_eq!(at(w / 2, h / 2), &[0, 0, 0, 255]);
        assert!(at(w / 2, h - 10)[3] > 0);
        assert!(pixels.chunks_exact(4).any(|p| p[3] > 0 && p[3] < 255));
        assert!(pixels.chunks_exact(4).all(|p| p[..3].iter().all(|&c| c <= p[3])));
    }

    #[test]
    fn bounds_and_raster_are_bounded_even_on_extreme_outputs() {
        let style = Style::new(Color32F::BLACK, Color32F::BLACK, 16, 4, true);
        let key = Key { width: i32::MAX, height: i32::MAX, scale: 4, style };
        assert_eq!(key.raster_size(), Some((MAX_EDGE, MAX_EDGE)));
        assert!(style.bounds(Rectangle::new((i32::MIN, 0).into(), (10, 10).into())).is_none());
        assert!(style.bounds(Rectangle::new((0, 0).into(), (i32::MAX, 10).into())).is_none());
        let rect = Rectangle::new((20, 30).into(), (100, 50).into());
        assert_eq!(style.bounds(rect), Some(Rectangle::new((8, 18).into(), (124, 74).into())));
    }

    #[test]
    fn cache_is_position_independent_and_fixed_size() {
        let skins = Skins::default();
        let style = Style::flat(Color32F::BLACK, 6);
        let rect = Rectangle::new((0, 0).into(), (50, 30).into());
        let moved = Rectangle::new((100, 200).into(), rect.size);
        skins.with_buffer(0, rect, style, 2, |_, _| ()).unwrap();
        let other = Style::flat(Color32F::new(1.0, 1.0, 1.0, 1.0), 6);
        skins.with_buffer(0, rect, other, 2, |_, _| ()).unwrap();
        skins.with_buffer(0, moved, style, 2, |_, _| ()).unwrap();
        let slots = skins.slots.borrow();
        assert_eq!(slots[0][0].as_ref().unwrap().key.style, style);
        assert_eq!(slots[0][1].as_ref().unwrap().key.style, other);
        drop(slots);
        assert!(skins.with_buffer(SLOT_COUNT, rect, style, 2, |_, _| ()).is_none());
        assert!(skins.with_buffer(0, Rectangle::new((0, 0).into(), (0, 30).into()), style, 2, |_, _| ()).is_none());
    }

    // Original blend, independent of the candidate's uniform-pixel paths.
    fn reference_raster(key: Key) -> Option<(Vec<u8>, i32, i32)> {
        let (rw, rh) = key.raster_size()?;
        let style = key.style;
        let pad = f64::from(style.pad());
        let (w, h) = (f64::from(key.width), f64::from(key.height));
        let (dx, dy) = ((w + 2.0 * pad) / f64::from(rw), (h + 2.0 * pad) / f64::from(rh));
        let aa = dx.max(dy);
        let radius = f64::from(style.radius);
        let border = f64::from(style.border).min(w * 0.5).min(h * 0.5);
        let coverage = |d: f64| (0.5 - d / aa).clamp(0.0, 1.0);
        let mut pixels = vec![0u8; (rw * rh * 4) as usize];
        for row in 0..rh {
            let y = (f64::from(row) + 0.5) * dy - pad;
            for col in 0..rw {
                let x = (f64::from(col) + 0.5) * dx - pad;
                let d = distance(x, y, w, h, radius);
                let outer = coverage(d);
                let inner = coverage(d + border).min(outer);
                // Compact smooth shadow falloff; not a live backdrop blur.
                let shadow = if style.shadow && outer < 1.0 {
                    let t = (distance(x, y - 3.0, w, h, radius).max(0.0) / 9.0).clamp(0.0, 1.0);
                    0.42 * (1.0 - t * t * (3.0 - 2.0 * t)) * (1.0 - outer)
                } else { 0.0 };
                let i = ((row * rw + col) * 4) as usize;
                let alpha = ((outer + shadow) * 255.0).round() as u8;
                for channel in 0..3 {
                    let value = f64::from(style.fill[channel]) * inner
                        + f64::from(style.rim[channel]) * (outer - inner);
                    pixels[i + channel] = (value.round() as u8).min(alpha);
                }
                pixels[i + 3] = alpha;
            }
        }
        Some((pixels, rw, rh))
    }
    
    #[test]
    fn uniform_pixels_preserve_every_rgba_byte() {
        for (w,h) in [(1,1),(2,3),(7,2),(20,31),(128,72),(320,180),(1000,4),(513,700),(i32::MAX,i32::MAX)] {
            for scale in 1..=4 {
                for (radius,border,shadow) in [(0,0,false),(6,0,false),(16,4,false),(0,2,true),(12,2,true),(16,4,true)] {
                    let style=Style::new(Color32F::new(0.123,0.67,0.91,1.0),Color32F::new(0.9,0.2,0.01,1.0),radius,border,shadow);
                    let key=Key{width:w,height:h,scale,style};
                    assert_eq!(raster(key),reference_raster(key),"{key:?}");
                }
            }
        }
    }

    #[test]
    #[ignore = "manual release-mode raster benchmark"]
    fn benchmark_uniform_pixels() {
        use std::{hint::black_box,time::Instant};
        let keys:Vec<_>=[(320,180),(480,260),(120,50),(48,48)].into_iter().flat_map(|(width,height)|
            [1,2,4].into_iter().map(move |scale| Key{width,height,scale,style:Style::new(
                Color32F::new(0.1,0.2,0.3,1.0),Color32F::new(0.8,0.5,0.2,1.0),12,2,true)})).collect();
        let run=|reference:bool| {
            let start=Instant::now();
            for key in &keys {
                let _ = black_box(if reference {reference_raster(*key)} else {raster(*key)});
            }
            start.elapsed()
        };
        for _ in 0..3 {black_box(run(true));black_box(run(false));}
        let mut old=Vec::new();let mut new=Vec::new();
        for i in 0..15 {
            if i%2==0 {old.push(run(true));new.push(run(false));}
            else {new.push(run(false));old.push(run(true));}
        }
        old.sort_unstable();new.sort_unstable();
        eprintln!("12 plates per sample: old p50={:?} p95={:?}, new p50={:?} p95={:?}",old[7],old[14],new[7],new[14]);
    }
}
