// SPDX-License-Identifier: GPL-3.0-or-later
//! Small original fallback cursor images for confined nested pointers.
//!
//! Host cursor placement cannot follow a guest confinement region. Keep one
//! small cache of images and render at the guest position instead. Moving reuses
//! both the memory buffer and render identity, so damage stays local.

use std::{cell::RefCell, collections::VecDeque};

use smithay::{
    backend::{
        allocator::Fourcc,
        renderer::{
            element::{
                memory::{MemoryRenderBuffer, MemoryRenderBufferRenderElement},
                Kind,
            },
            ImportMem, Renderer,
        },
    },
    input::pointer::CursorIcon,
    utils::{Logical, Point, Scale, Transform},
};

/// Default logical cursor size, and the reference design space of all
/// vector geometry below.
#[cfg(test)]
const SIZE: i32 = 32;
const BASE_SIZE: f64 = 32.0;
/// Accepted range for configurable logical cursor sizes.
const MIN_SIZE: i32 = 12;
const MAX_SIZE: i32 = 128;
const CACHE_ENTRIES: usize = 2;
type Segment = ((f64, f64), (f64, f64));

#[derive(Clone, Copy, PartialEq, Eq)]
enum Shape {
    Arrow,
    Cross,
    Text,
    VerticalText,
    Horizontal,
    Vertical,
    NeSw,
    NwSe,
    Move,
}

impl Shape {
    fn for_icon(icon: CursorIcon) -> Self {
        match icon {
            CursorIcon::Crosshair | CursorIcon::Cell => Self::Cross,
            CursorIcon::Text => Self::Text,
            CursorIcon::VerticalText => Self::VerticalText,
            CursorIcon::EResize
            | CursorIcon::WResize
            | CursorIcon::EwResize
            | CursorIcon::ColResize => Self::Horizontal,
            CursorIcon::NResize
            | CursorIcon::SResize
            | CursorIcon::NsResize
            | CursorIcon::RowResize => Self::Vertical,
            CursorIcon::NeResize | CursorIcon::SwResize | CursorIcon::NeswResize => Self::NeSw,
            CursorIcon::NwResize | CursorIcon::SeResize | CursorIcon::NwseResize => Self::NwSe,
            CursorIcon::Move | CursorIcon::AllScroll => Self::Move,
            // Theme-specific hands, progress, help and other icons use the
            // built-in arrow. Normal unconstrained cursors keep the host theme.
            _ => Self::Arrow,
        }
    }

    /// Hotspot in logical pixels for a cursor of `size` (already clamped).
    /// Exactly `(3, 3)` / `(16, 16)` at the reference size of 32.
    fn hotspot_sized(self, size: i32) -> Point<i32, Logical> {
        let design = if self == Self::Arrow { 3.0 } else { 16.0 };
        let v = ((design * f64::from(size) / BASE_SIZE).round() as i32).clamp(0, size - 1);
        (v, v).into()
    }

    fn segments(self) -> &'static [Segment] {
        match self {
            Self::Cross => &[((5.0, 16.0), (27.0, 16.0)), ((16.0, 5.0), (16.0, 27.0))],
            Self::Text => &[
                ((16.0, 5.0), (16.0, 27.0)),
                ((11.0, 5.0), (21.0, 5.0)),
                ((11.0, 27.0), (21.0, 27.0)),
            ],
            Self::VerticalText => &[
                ((5.0, 16.0), (27.0, 16.0)),
                ((5.0, 11.0), (5.0, 21.0)),
                ((27.0, 11.0), (27.0, 21.0)),
            ],
            Self::Horizontal => &[
                ((5.0, 16.0), (27.0, 16.0)),
                ((5.0, 16.0), (10.0, 11.0)),
                ((5.0, 16.0), (10.0, 21.0)),
                ((27.0, 16.0), (22.0, 11.0)),
                ((27.0, 16.0), (22.0, 21.0)),
            ],
            Self::Vertical => &[
                ((16.0, 5.0), (16.0, 27.0)),
                ((16.0, 5.0), (11.0, 10.0)),
                ((16.0, 5.0), (21.0, 10.0)),
                ((16.0, 27.0), (11.0, 22.0)),
                ((16.0, 27.0), (21.0, 22.0)),
            ],
            Self::NeSw => &[
                ((7.0, 25.0), (25.0, 7.0)),
                ((7.0, 25.0), (7.0, 18.0)),
                ((7.0, 25.0), (14.0, 25.0)),
                ((25.0, 7.0), (18.0, 7.0)),
                ((25.0, 7.0), (25.0, 14.0)),
            ],
            Self::NwSe => &[
                ((7.0, 7.0), (25.0, 25.0)),
                ((7.0, 7.0), (7.0, 14.0)),
                ((7.0, 7.0), (14.0, 7.0)),
                ((25.0, 25.0), (18.0, 25.0)),
                ((25.0, 25.0), (25.0, 18.0)),
            ],
            Self::Move => &[
                ((5.0, 16.0), (27.0, 16.0)),
                ((16.0, 5.0), (16.0, 27.0)),
                ((5.0, 16.0), (9.0, 12.0)),
                ((5.0, 16.0), (9.0, 20.0)),
                ((27.0, 16.0), (23.0, 12.0)),
                ((27.0, 16.0), (23.0, 20.0)),
                ((16.0, 5.0), (12.0, 9.0)),
                ((16.0, 5.0), (20.0, 9.0)),
                ((16.0, 27.0), (12.0, 23.0)),
                ((16.0, 27.0), (20.0, 23.0)),
            ],
            Self::Arrow => &[],
        }
    }
}

struct CachedCursor {
    shape: Shape,
    size: i32,
    scale: i32,
    buffer: MemoryRenderBuffer,
}

impl CachedCursor {
    fn new(shape: Shape, size: i32, scale: i32) -> Self {
        let pixels = raster_sized(shape, size, scale);
        Self {
            shape,
            size,
            scale,
            buffer: MemoryRenderBuffer::from_slice(
                &pixels,
                Fourcc::Abgr8888,
                (size * scale, size * scale),
                scale,
                Transform::Normal,
                None,
            ),
        }
    }
}

#[derive(Default)]
pub struct CursorPaint {
    cached: RefCell<VecDeque<CachedCursor>>,
}

impl CursorPaint {
    /// Render at the default logical size of 32.
    #[cfg(test)]
    pub fn element<R: Renderer + ImportMem>(
        &self,
        renderer: &mut R,
        icon: CursorIcon,
        pointer: Point<f64, Logical>,
        scale: Scale<f64>,
    ) -> Result<MemoryRenderBufferRenderElement<R>, R::Error>
    where
        R::TextureId: Send + Clone + 'static,
    {
        self.element_sized(renderer, icon, pointer, scale, SIZE)
    }

    /// Render at `logical_size` (clamped to 12..=128). The cache is keyed by
    /// shape, size and raster scale, so a size change refreshes the buffer.
    pub fn element_sized<R: Renderer + ImportMem>(
        &self,
        renderer: &mut R,
        icon: CursorIcon,
        pointer: Point<f64, Logical>,
        scale: Scale<f64>,
        logical_size: i32,
    ) -> Result<MemoryRenderBufferRenderElement<R>, R::Error>
    where
        R::TextureId: Send + Clone + 'static,
    {
        let shape = Shape::for_icon(icon);
        let size = logical_size.clamp(MIN_SIZE, MAX_SIZE);
        // Two images at most, including large or fractional scales (at the
        // default size 128x128 RGBA each). The second entry avoids
        // re-rasterizing when crossing a text/resize boundary repeatedly.
        // Coordinates remain in logical pixels.
        let raster_scale = (scale.x.max(scale.y).ceil() as i32).clamp(1, 4);
        let mut cached = self.cached.borrow_mut();
        if let Some(index) = cached
            .iter()
            .position(|entry| entry.shape == shape && entry.size == size && entry.scale == raster_scale)
        {
            // Keep the buffer and its renderer-specific texture/commit IDs.
            if index != 0 {
                let entry = cached.remove(index).expect("observed cache index");
                cached.push_front(entry);
            }
        } else {
            if cached.len() == CACHE_ENTRIES {
                let _ = cached.pop_back();
            }
            cached.push_front(CachedCursor::new(shape, size, raster_scale));
        }
        let entry = cached.front().expect("cursor cache populated");
        let location = (pointer - shape.hotspot_sized(size).to_f64()).to_physical(scale);
        MemoryRenderBufferRenderElement::from_buffer(
            renderer,
            location,
            &entry.buffer,
            None,
            None,
            None,
            Kind::Cursor,
        )
    }
}

fn distance(point: (f64, f64), (a, b): Segment) -> f64 {
    let (dx, dy) = (b.0 - a.0, b.1 - a.1);
    let t = (((point.0 - a.0) * dx + (point.1 - a.1) * dy) / (dx * dx + dy * dy)).clamp(0.0, 1.0);
    (point.0 - a.0 - t * dx).hypot(point.1 - a.1 - t * dy)
}

// A segment is contained in its endpoint AABB. A point more than two
// logical pixels outside that box cannot reach any of our stroke thresholds
// (maximum 1.75). The extra margin also avoids threshold rounding changes.
fn near_segment((x, y): (f64, f64), (a, b): Segment) -> bool {
    x >= a.0.min(b.0) - 2.0 && x <= a.0.max(b.0) + 2.0
        && y >= a.1.min(b.1) - 2.0 && y <= a.1.max(b.1) + 2.0
}

fn sample(shape: Shape, point: (f64, f64)) -> Option<u16> {
    if shape != Shape::Arrow {
        let mut outline = false;
        for &segment in shape.segments() {
            if !near_segment(point, segment) { continue; }
            let d = distance(point, segment);
            // No later segment can change the dark stroke's priority.
            if d <= 0.75 { return Some(20); }
            outline |= d <= 1.75;
        }
        return outline.then_some(245);
    }
    const OUTLINE: [(f64, f64); 7] = [
        (3.0, 3.0),
        (3.0, 25.0),
        (9.0, 19.0),
        (14.0, 29.0),
        (18.0, 27.0),
        (13.0, 17.0),
        (22.0, 17.0),
    ];
    let mut inside = false;
    for index in 0..OUTLINE.len() {
        let (a, b) = (OUTLINE[index], OUTLINE[(index + 1) % OUTLINE.len()]);
        if near_segment(point, (a, b)) && distance(point, (a, b)) <= 1.0 {
            return Some(20);
        }
        if (a.1 > point.1) != (b.1 > point.1)
            && point.0 < (b.0 - a.0) * (point.1 - a.1) / (b.1 - a.1) + a.0
        {
            inside = !inside;
        }
    }
    inside.then_some(245)
}

#[cfg(test)]
fn raster(shape: Shape, scale: i32) -> Vec<u8> {
    raster_sized(shape, SIZE, scale)
}

/// Rasterize at `size` logical pixels. Geometry is defined in the 32x32
/// design space, so sample points are mapped back into it (factor 1.0 at
/// the default size, which keeps the output bit-identical).
fn raster_sized(shape: Shape, size: i32, scale: i32) -> Vec<u8> {
    let side = size * scale;
    let design = BASE_SIZE / f64::from(size);
    let mut pixels = vec![0; (side * side * 4) as usize];
    for y in 0..side {
        for x in 0..side {
            let (mut shade, mut count) = (0u16, 0u16);
            for sy in [0.25, 0.75] {
                for sx in [0.25, 0.75] {
                    if let Some(value) = sample(
                        shape,
                        (
                            (f64::from(x) + sx) / f64::from(scale) * design,
                            (f64::from(y) + sy) / f64::from(scale) * design,
                        ),
                    ) {
                        shade += value;
                        count += 1;
                    }
                }
            }
            let offset = ((y * side + x) * 4) as usize;
            // Premultiplied RGBA: transparent samples contribute zero color.
            pixels[offset..offset + 3].fill((shade / 4) as u8);
            pixels[offset + 3] = (count * 255 / 4) as u8;
        }
    }
    pixels
}

#[cfg(test)]
mod tests {
    use super::*;
    use smithay::backend::renderer::{element::Element, pixman::PixmanRenderer};

    #[test]
    fn alternating_shapes_and_scales_reuse_two_entries_and_evict_only_the_oldest() {
        let paint = CursorPaint::default();
        let mut renderer = PixmanRenderer::new().unwrap();
        let point = (100.0, 50.0).into();
        let arrow = paint.element(&mut renderer, CursorIcon::Default, point, 1.0.into()).unwrap();
        let text = paint.element(&mut renderer, CursorIcon::Text, point, 1.0.into()).unwrap();
        assert_ne!(arrow.id(), text.id());
        for _ in 0..128 {
            let a = paint.element(&mut renderer, CursorIcon::Default, point, 1.0.into()).unwrap();
            let b = paint.element(&mut renderer, CursorIcon::Text, point, 1.0.into()).unwrap();
            assert_eq!(a.id(), arrow.id());
            assert_eq!(b.id(), text.id());
            assert_eq!(a.current_commit(), arrow.current_commit());
            assert_eq!(b.current_commit(), text.current_commit());
        }
        assert_eq!(paint.cached.borrow().len(), CACHE_ENTRIES);
        let scaled = paint.element(&mut renderer, CursorIcon::Text, point, 1.5.into()).unwrap();
        assert_ne!(scaled.id(), text.id());
        assert_eq!(paint.cached.borrow().len(), CACHE_ENTRIES);
        let restored = paint.element(&mut renderer, CursorIcon::Text, point, 1.0.into()).unwrap();
        assert_eq!(restored.id(), text.id());
        let evicted = paint.element(&mut renderer, CursorIcon::Default, point, 1.0.into()).unwrap();
        assert_ne!(evicted.id(), arrow.id());
        assert_eq!(paint.cached.borrow().len(), CACHE_ENTRIES);
    }

    #[test]
    fn moving_cursor_reuses_render_identity_and_scale_change_invalidates_it() {
        let paint = CursorPaint::default();
        let mut renderer = PixmanRenderer::new().unwrap();
        let first = paint
            .element(
                &mut renderer,
                CursorIcon::Crosshair,
                (100.0, 50.0).into(),
                1.0.into(),
            )
            .unwrap();
        let moved = paint
            .element(
                &mut renderer,
                CursorIcon::Crosshair,
                (101.0, 52.0).into(),
                1.0.into(),
            )
            .unwrap();
        assert_eq!(first.id(), moved.id());
        assert_eq!(first.current_commit(), moved.current_commit());
        assert_eq!(
            moved.geometry(1.0.into()).loc - first.geometry(1.0.into()).loc,
            (1, 2).into()
        );
        let scaled = paint
            .element(
                &mut renderer,
                CursorIcon::Crosshair,
                (101.0, 52.0).into(),
                1.5.into(),
            )
            .unwrap();
        assert_ne!(first.id(), scaled.id());
        assert_eq!(scaled.geometry(1.5.into()).size, (48, 48).into());
        assert_eq!(scaled.src().size, (64.0, 64.0).into());
    }

    fn reference_sample(shape: Shape, point: (f64, f64)) -> Option<u16> {
        if shape != Shape::Arrow {
            let distance = shape
                .segments()
                .iter()
                .map(|segment| distance(point, *segment))
                .fold(f64::INFINITY, f64::min);
            return if distance <= 0.75 {
                Some(20)
            } else if distance <= 1.75 {
                Some(245)
            } else {
                None
            };
        }
        const OUTLINE: [(f64, f64); 7] = [
            (3.0, 3.0),
            (3.0, 25.0),
            (9.0, 19.0),
            (14.0, 29.0),
            (18.0, 27.0),
            (13.0, 17.0),
            (22.0, 17.0),
        ];
        let mut inside = false;
        let mut edge = f64::INFINITY;
        for index in 0..OUTLINE.len() {
            let (a, b) = (OUTLINE[index], OUTLINE[(index + 1) % OUTLINE.len()]);
            edge = edge.min(distance(point, (a, b)));
            if (a.1 > point.1) != (b.1 > point.1)
                && point.0 < (b.0 - a.0) * (point.1 - a.1) / (b.1 - a.1) + a.0
            {
                inside = !inside;
            }
        }
        if edge <= 1.0 {
            Some(20)
        } else if inside {
            Some(245)
        } else {
            None
        }
    }
    
    fn reference_raster(shape: Shape, scale: i32) -> Vec<u8> {
        let side = SIZE * scale;
        let mut pixels = vec![0; (side * side * 4) as usize];
        for y in 0..side {
            for x in 0..side {
                let (mut shade, mut count) = (0u16, 0u16);
                for sy in [0.25, 0.75] {
                    for sx in [0.25, 0.75] {
                        if let Some(value) = reference_sample(
                            shape,
                            (
                                (f64::from(x) + sx) / f64::from(scale),
                                (f64::from(y) + sy) / f64::from(scale),
                            ),
                        ) {
                            shade += value;
                            count += 1;
                        }
                    }
                }
                let offset = ((y * side + x) * 4) as usize;
                // Premultiplied RGBA: transparent samples contribute zero color.
                pixels[offset..offset + 3].fill((shade / 4) as u8);
                pixels[offset + 3] = (count * 255 / 4) as u8;
            }
        }
        pixels
    }

    const SHAPES: [Shape; 9] = [Shape::Arrow, Shape::Cross, Shape::Text, Shape::VerticalText,
        Shape::Horizontal, Shape::Vertical, Shape::NeSw, Shape::NwSe, Shape::Move];

    #[test]
    fn segment_rejection_preserves_all_supported_cursor_samples() {
        for shape in SHAPES {
            for scale in 1..=4 {
                for y in 0..SIZE*scale {
                    for x in 0..SIZE*scale {
                        for sy in [0.25,0.75] {
                            for sx in [0.25,0.75] {
                                let p=((f64::from(x)+sx)/f64::from(scale),
                                    (f64::from(y)+sy)/f64::from(scale));
                                assert_eq!(sample(shape,p),reference_sample(shape,p));
                            }
                        }
                    }
                }
                assert_eq!(raster(shape,scale),reference_raster(shape,scale));
            }
        }
    }

    #[test]
    fn default_size_hotspots_are_unchanged() {
        assert_eq!(Shape::Arrow.hotspot_sized(32), (3, 3).into());
        for shape in SHAPES.into_iter().skip(1) {
            assert_eq!(shape.hotspot_sized(32), (16, 16).into());
        }
    }

    #[test]
    fn sized_hotspots_scale_and_stay_in_bounds() {
        for size in [MIN_SIZE, 24, 48, MAX_SIZE] {
            for shape in SHAPES {
                let h = shape.hotspot_sized(size);
                assert!((0..size).contains(&h.x) && (0..size).contains(&h.y), "{size}: {h:?}");
            }
        }
        assert_eq!(Shape::Cross.hotspot_sized(24), (12, 12).into());
        assert_eq!(Shape::Cross.hotspot_sized(48), (24, 24).into());
        assert_eq!(Shape::Arrow.hotspot_sized(48), (5, 5).into());
    }

    #[test]
    fn sized_raster_has_scaled_dimensions_and_content() {
        for size in [MIN_SIZE, 24, 48, MAX_SIZE] {
            for shape in SHAPES {
                let pixels = raster_sized(shape, size, 1);
                assert_eq!(pixels.len(), (size * size * 4) as usize);
                assert!(pixels.chunks_exact(4).any(|p| p[3] != 0), "{size} empty");
            }
        }
        assert_eq!(raster_sized(Shape::Arrow, 32, 2), raster(Shape::Arrow, 2));
    }

    #[test]
    fn size_change_refreshes_cache_and_clamps() {
        let paint = CursorPaint::default();
        let mut renderer = PixmanRenderer::new().unwrap();
        let point = (100.0, 50.0).into();
        let at = |paint: &CursorPaint, renderer: &mut PixmanRenderer, size| {
            paint.element_sized(renderer, CursorIcon::Crosshair, point, 1.0.into(), size).unwrap()
        };
        let a = at(&paint, &mut renderer, 24);
        let again = at(&paint, &mut renderer, 24);
        assert_eq!(a.id(), again.id());
        assert_eq!(a.current_commit(), again.current_commit());
        let big = at(&paint, &mut renderer, 48);
        assert_ne!(a.id(), big.id());
        assert_eq!(big.geometry(1.0.into()).size, (48, 48).into());
        assert_eq!(a.geometry(1.0.into()).size, (24, 24).into());
        assert_eq!(at(&paint, &mut renderer, 1).geometry(1.0.into()).size, (12, 12).into());
        assert_eq!(at(&paint, &mut renderer, 1000).geometry(1.0.into()).size, (128, 128).into());
        assert_eq!(paint.cached.borrow().len(), CACHE_ENTRIES);
        let default = paint.element(&mut renderer, CursorIcon::Crosshair, point, 1.0.into()).unwrap();
        assert_eq!(default.geometry(1.0.into()).size, (32, 32).into());
    }

    #[test]
    #[ignore = "manual release-mode cursor raster benchmark"]
    fn benchmark_bounded_segments() {
        use std::{hint::black_box,time::Instant};
        let run=|reference:bool| {
            let begin=Instant::now();
            for shape in SHAPES {
                for scale in [1,2,4] {
                    let _ = black_box(if reference {reference_raster(shape,scale)} else {raster(shape,scale)});
                }
            }
            begin.elapsed()
        };
        for _ in 0..3 {black_box(run(true));black_box(run(false));}
        let mut old=Vec::new();let mut new=Vec::new();
        for i in 0..15 {
            if i%2==0 {old.push(run(true));new.push(run(false));}
            else {new.push(run(false));old.push(run(true));}
        }
        old.sort_unstable();new.sort_unstable();
        eprintln!("27 cursor rasters: old p50={:?} p95={:?}, new p50={:?} p95={:?}",old[7],old[14],new[7],new[14]);
    }
}
