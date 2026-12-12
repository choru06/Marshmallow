// SPDX-License-Identifier: GPL-3.0-or-later
//! Theme cursors and original vector fallbacks for software pointers.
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
    utils::{Logical, Point, Rectangle, Scale, Size, Transform},
};

use crate::xcursor::XCursorImage;

/// Default logical cursor size, and the reference design space of all
/// vector geometry below.
#[cfg(test)]
const SIZE: i32 = 32;
const BASE_SIZE: f64 = 32.0;
/// Accepted range for configurable logical cursor sizes.
const MIN_SIZE: i32 = 12;
const MAX_SIZE: i32 = 128;
const CACHE_ENTRIES: usize = 24;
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
    Pointer,
    Grab,
    Grabbing,
    NotAllowed,
    Wait,
    Progress,
}

impl Shape {
    fn for_icon(icon: CursorIcon) -> Self {
        match icon {
            CursorIcon::Pointer => Self::Pointer,
            CursorIcon::Grab => Self::Grab,
            CursorIcon::Grabbing => Self::Grabbing,
            CursorIcon::NotAllowed | CursorIcon::NoDrop => Self::NotAllowed,
            CursorIcon::Wait => Self::Wait,
            CursorIcon::Progress => Self::Progress,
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
            _ => Self::Arrow,
        }
    }

    /// Hotspot in logical pixels for a cursor of `size` (already clamped).
    /// Exactly `(3, 3)` / `(16, 16)` at the reference size of 32.
    fn hotspot_sized(self, size: i32) -> Point<i32, Logical> {
        let (x, y) = match self {
            Self::Arrow | Self::Progress => (3.0, 3.0),
            Self::Pointer => (12.0, 4.0),
            _ => (16.0, 16.0),
        };
        let scaled = |v: f64| ((v * f64::from(size) / BASE_SIZE).round() as i32).clamp(0, size - 1);
        (scaled(x), scaled(y)).into()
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
            Self::Arrow | Self::Pointer | Self::Grab | Self::Grabbing
            | Self::NotAllowed | Self::Wait | Self::Progress => &[],
        }
    }
}

struct CachedCursor {
    icon: CursorIcon,
    // A failed theme lookup depends on both the requested pixels and the
    // fallback raster scale. A successful lookup only needs the former.
    theme: Option<(String, u32)>,
    size: i32,
    raster_scale: Option<i32>,
    hotspot: Point<f64, Logical>,
    source: Option<Rectangle<f64, Logical>>,
    destination: Option<Size<i32, Logical>>,
    buffer: MemoryRenderBuffer,
}

impl CachedCursor {
    fn builtin(icon: CursorIcon, size: i32, scale: i32, theme: Option<(&str, u32)>) -> Self {
        let shape = Shape::for_icon(icon);
        let pixels = raster_sized(shape, size, scale);
        Self {
            icon,
            theme: theme.map(|(name, target)| (name.to_owned(), target)),
            size,
            raster_scale: Some(scale),
            hotspot: shape.hotspot_sized(size).to_f64(),
            source: None,
            destination: None,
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

    fn themed(icon: CursorIcon, size: i32, physical_size: u32, theme: &str, image: XCursorImage) -> Self {
        // Keep every source texel, including larger nominal sizes selected for
        // fractional output scales. Destination geometry converts the nominal
        // physical design size back to the requested logical size; the ink
        // bounds need not be a square or fill the nominal design canvas.
        let ratio = f64::from(size) / f64::from(image.nominal_size.max(1));
        let logical_extent = |physical: u32| (f64::from(physical) * ratio).round().max(1.0) as i32;
        Self {
            icon,
            theme: Some((theme.to_owned(), physical_size)),
            size,
            raster_scale: None,
            hotspot: (f64::from(image.xhot) * ratio, f64::from(image.yhot) * ratio).into(),
            // Smithay otherwise defaults the source rectangle to destination
            // size, which crops the original instead of scaling the full image.
            source: Some(Rectangle::from_size((f64::from(image.width), f64::from(image.height)).into())),
            destination: Some((logical_extent(image.width), logical_extent(image.height)).into()),
            buffer: MemoryRenderBuffer::from_slice(
                &image.pixels,
                Fourcc::Argb8888,
                (image.width as i32, image.height as i32),
                1,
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
    /// Refresh even an unchanged theme name when its files change on reload.
    pub fn clear_cache(&self) {
        self.cached.borrow_mut().clear();
    }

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

    /// Render deterministic built-in geometry independently of host themes.
    #[cfg(test)]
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
        self.element_themed(renderer, icon, pointer, scale, logical_size, None)
    }

    /// Render a configured theme first, with vector fallback on lookup failure.
    /// `None` explicitly selects built-in geometry, including in tests.
    pub fn element_themed<R: Renderer + ImportMem>(
        &self,
        renderer: &mut R,
        icon: CursorIcon,
        pointer: Point<f64, Logical>,
        scale: Scale<f64>,
        logical_size: i32,
        theme: Option<&str>,
    ) -> Result<MemoryRenderBufferRenderElement<R>, R::Error>
    where
        R::TextureId: Send + Clone + 'static,
    {
        self.element_with_loader(renderer, icon, pointer, scale, logical_size, theme,
            crate::xcursor::load_cursor_for_icon)
    }

    fn element_with_loader<R: Renderer + ImportMem>(
        &self,
        renderer: &mut R,
        icon: CursorIcon,
        pointer: Point<f64, Logical>,
        scale: Scale<f64>,
        logical_size: i32,
        theme: Option<&str>,
        load: impl FnOnce(Option<&str>, CursorIcon, u32) -> Option<XCursorImage>,
    ) -> Result<MemoryRenderBufferRenderElement<R>, R::Error>
    where
        R::TextureId: Send + Clone + 'static,
    {
        let size = logical_size.clamp(MIN_SIZE, MAX_SIZE);
        let factor = scale.x.max(scale.y).clamp(1.0, 4.0);
        let raster_scale = (factor.ceil() as i32).clamp(1, 4);
        let request = theme.map(|name| (name, (f64::from(size) * factor).round() as u32));
        let mut cached = self.cached.borrow_mut();
        if let Some(index) = cached.iter().position(|entry| {
            entry.icon == icon
                && entry.size == size
                && entry.raster_scale.map_or(true, |s| s == raster_scale)
                && entry.theme.as_ref().map(|(name, target)| (name.as_str(), *target)) == request
        }) {
            // Keep the buffer and its renderer-specific texture/commit IDs.
            if index != 0 {
                let entry = cached.remove(index).expect("observed cache index");
                cached.push_front(entry);
            }
        } else {
            if cached.len() == CACHE_ENTRIES {
                let _ = cached.pop_back();
            }
            let entry = request.and_then(|(name, target)| {
                load(Some(name), icon, target)
                    .map(|image| CachedCursor::themed(icon, size, target, name, image))
            }).unwrap_or_else(|| CachedCursor::builtin(icon, size, raster_scale, request));
            cached.push_front(entry);
        }
        let entry = cached.front().expect("cursor cache populated");
        let location = (pointer - entry.hotspot).to_physical(scale);
        MemoryRenderBufferRenderElement::from_buffer(
            renderer,
            location,
            &entry.buffer,
            None,
            entry.source,
            entry.destination,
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

fn polygon_sample(points: &[(f64, f64)], point: (f64, f64)) -> Option<u16> {
    let mut inside = false;
    for index in 0..points.len() {
        let (a, b) = (points[index], points[(index + 1) % points.len()]);
        if near_segment(point, (a, b)) && distance(point, (a, b)) <= 1.35 {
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

fn outlined_stroke(distance: f64) -> Option<u16> {
    if distance <= 1.25 {
        Some(245)
    } else if distance <= 3.0 {
        Some(20)
    } else {
        None
    }
}

fn sample(shape: Shape, point: (f64, f64)) -> Option<u16> {
    match shape {
        Shape::Pointer => return polygon_sample(&[
            (10.0, 17.0), (10.0, 5.0), (12.0, 3.0), (14.0, 5.0),
            (14.0, 13.0), (17.0, 12.0), (20.0, 14.0), (23.0, 14.0),
            (26.0, 17.0), (25.0, 24.0), (22.0, 29.0), (13.0, 29.0),
            (9.0, 24.0), (5.0, 19.0), (5.0, 16.0), (7.0, 15.0),
        ], point),
        Shape::Grab => return polygon_sample(&[
            (9.0, 17.0), (6.0, 11.0), (7.0, 8.0), (9.0, 9.0),
            (12.0, 14.0), (10.0, 5.0), (12.0, 3.0), (14.0, 5.0),
            (16.0, 13.0), (16.0, 4.0), (18.0, 3.0), (20.0, 5.0),
            (20.0, 14.0), (23.0, 7.0), (25.0, 7.0), (26.0, 10.0),
            (24.0, 20.0), (23.0, 26.0), (20.0, 29.0), (12.0, 29.0),
            (7.0, 24.0), (4.0, 19.0), (4.0, 16.0), (6.0, 15.0),
        ], point),
        Shape::Grabbing => {
            let fill = polygon_sample(&[
                (7.0, 15.0), (8.0, 10.0), (11.0, 8.0), (14.0, 9.0),
                (17.0, 7.0), (20.0, 9.0), (23.0, 9.0), (26.0, 12.0),
                (26.0, 22.0), (23.0, 28.0), (12.0, 28.0), (7.0, 23.0),
                (5.0, 19.0), (5.0, 16.0),
            ], point);
            if fill.is_some() && [
                ((12.0, 10.0), (12.0, 15.0)),
                ((17.0, 10.0), (17.0, 15.0)),
                ((22.0, 11.0), (22.0, 15.0)),
                ((8.0, 17.0), (17.0, 20.0)),
            ].iter().any(|&segment| near_segment(point, segment) && distance(point, segment) <= 0.7) {
                return Some(20);
            }
            return fill;
        }
        Shape::NotAllowed => {
            let ring = ((point.0 - 16.0).hypot(point.1 - 16.0) - 10.0).abs();
            let bar = distance(point, ((9.0, 9.0), (23.0, 23.0)));
            return outlined_stroke(ring.min(bar));
        }
        Shape::Wait => return polygon_sample(&[
            (8.0, 5.0), (24.0, 5.0), (24.0, 8.0), (18.0, 16.0),
            (24.0, 24.0), (24.0, 27.0), (8.0, 27.0), (8.0, 24.0),
            (14.0, 16.0), (8.0, 8.0),
        ], point),
        Shape::Progress => return sample(Shape::Arrow, point).or_else(|| {
            outlined_stroke(((point.0 - 23.0).hypot(point.1 - 23.0) - 5.8).abs())
        }),
        _ => {},
    }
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
    fn alternating_shapes_and_scales_keep_existing_buffers() {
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
        assert_eq!(paint.cached.borrow().len(), 2);
        let scaled = paint.element(&mut renderer, CursorIcon::Text, point, 1.5.into()).unwrap();
        assert_ne!(scaled.id(), text.id());
        assert_eq!(paint.cached.borrow().len(), 3);
        let restored = paint.element(&mut renderer, CursorIcon::Text, point, 1.0.into()).unwrap();
        assert_eq!(restored.id(), text.id());
        let retained = paint.element(&mut renderer, CursorIcon::Default, point, 1.0.into()).unwrap();
        assert_eq!(retained.id(), arrow.id());
        assert_eq!(paint.cached.borrow().len(), 3);
    }

    #[test]
    fn cache_retains_twenty_four_actual_icons_and_evicts_least_recently_used() {
        let paint = CursorPaint::default();
        let mut renderer = PixmanRenderer::new().unwrap();
        let point = (100.0, 50.0).into();
        // Directional aliases must keep separate entries: themes can give them
        // different pixels even when their built-in fallback geometry agrees.
        let icons = [
            CursorIcon::Default, CursorIcon::Crosshair, CursorIcon::Text,
            CursorIcon::VerticalText, CursorIcon::EResize, CursorIcon::WResize,
            CursorIcon::EwResize, CursorIcon::ColResize, CursorIcon::NResize,
            CursorIcon::SResize, CursorIcon::NsResize, CursorIcon::RowResize,
            CursorIcon::NeResize, CursorIcon::SwResize, CursorIcon::NeswResize,
            CursorIcon::NwResize, CursorIcon::SeResize, CursorIcon::NwseResize,
            CursorIcon::Move, CursorIcon::AllScroll, CursorIcon::Pointer,
            CursorIcon::Grab, CursorIcon::Grabbing, CursorIcon::NotAllowed,
        ];
        let mut originals = Vec::new();
        for icon in icons {
            let element = paint.element(&mut renderer, icon, point, 1.0.into()).unwrap();
            assert!(originals.iter().all(|id| id != element.id()), "shared identity for {icon:?}");
            originals.push(element.id().clone());
        }
        assert_eq!(paint.cached.borrow().len(), 24);
        for (icon, original) in icons.into_iter().zip(&originals) {
            let element = paint.element(&mut renderer, icon, point, 1.0.into()).unwrap();
            assert_eq!(element.id(), original, "evicted {icon:?} before capacity");
        }
        let recent = paint.element(&mut renderer, CursorIcon::Default, point, 1.0.into()).unwrap();
        assert_eq!(recent.id(), &originals[0]);
        paint.element(&mut renderer, CursorIcon::Wait, point, 1.0.into()).unwrap();
        let retained = paint.element(&mut renderer, CursorIcon::Default, point, 1.0.into()).unwrap();
        assert_eq!(retained.id(), &originals[0]);
        let evicted = paint.element(&mut renderer, CursorIcon::Crosshair, point, 1.0.into()).unwrap();
        assert_ne!(evicted.id(), &originals[1]);
        assert_eq!(paint.cached.borrow().len(), 24);
    }

    #[test]
    fn hand_prohibition_and_busy_fallbacks_have_distinct_outlined_pixels() {
        let mut previous = vec![raster(Shape::Arrow, 1)];
        for icon in [
            CursorIcon::Pointer, CursorIcon::Grab, CursorIcon::Grabbing,
            CursorIcon::NotAllowed, CursorIcon::Wait, CursorIcon::Progress,
        ] {
            let shape = Shape::for_icon(icon);
            for size in [MIN_SIZE, 32, MAX_SIZE] {
                let hotspot = shape.hotspot_sized(size);
                assert!((0..size).contains(&hotspot.x) && (0..size).contains(&hotspot.y), "{icon:?}");
                let pixels = raster_sized(shape, size, 1);
                assert!(pixels.chunks_exact(4).any(|p| p[3] != 0), "empty {icon:?}");
                assert!(pixels.chunks_exact(4).any(|p| p[3] == 255 && p[0] < 40), "no dark outline: {icon:?}");
                assert!(pixels.chunks_exact(4).any(|p| p[3] == 255 && p[0] > 200), "no bright fill: {icon:?}");
            }
            let pixels = raster(shape, 1);
            assert!(previous.iter().all(|old| old != &pixels), "duplicate fallback: {icon:?}");
            previous.push(pixels);
        }
    }

    fn theme_image() -> XCursorImage {
        XCursorImage {
            width: 48,
            height: 24,
            xhot: 12,
            yhot: 6,
            nominal_size: 48,
            pixels: 0xff20_8040u32.to_ne_bytes().repeat(48 * 24),
        }
    }

    #[test]
    fn fractional_scales_reuse_builtin_raster_and_update_pointer_geometry() {
        let paint = CursorPaint::default();
        let mut renderer = PixmanRenderer::new().unwrap();
        let first = paint
            .element(&mut renderer, CursorIcon::Progress, (99.0, 51.0).into(), 1.25.into())
            .unwrap();
        let moved = paint
            .element(&mut renderer, CursorIcon::Progress, (103.0, 55.0).into(), 1.5.into())
            .unwrap();

        assert_eq!(moved.id(), first.id());
        assert_eq!(moved.current_commit(), first.current_commit());
        assert_eq!(moved.src().size, (64.0, 64.0).into());
        assert_eq!(moved.geometry(1.5.into()).loc, (150, 78).into());
        assert_eq!(moved.geometry(1.5.into()).size, (48, 48).into());
    }

    #[test]
    fn fractional_scales_reuse_themed_frame_at_same_pixel_target() {
        let paint = CursorPaint::default();
        let mut renderer = PixmanRenderer::new().unwrap();
        let point = (100.0, 50.0).into();
        let first = paint.element_with_loader(
            &mut renderer, CursorIcon::Wait, point, 2.0.into(), 24, Some("Fixture"),
            |_, _, target| { assert_eq!(target, 48); Some(theme_image()) },
        ).unwrap();
        // One fractional-scale step changes the fallback raster from 2x to 3x,
        // but the theme still receives the same 48 px request.
        let moved = paint.element_with_loader(
            &mut renderer, CursorIcon::Wait, point, (241.0 / 120.0).into(), 24, Some("Fixture"),
            |_, _, _| panic!("unchanged theme target should not reload the frame"),
        ).unwrap();

        assert_eq!(moved.id(), first.id());
        assert_eq!(moved.current_commit(), first.current_commit());
    }

    #[test]
    fn missing_theme_retries_new_pixel_target_within_same_raster_scale() {
        let paint = CursorPaint::default();
        let mut renderer = PixmanRenderer::new().unwrap();
        let point = (100.0, 50.0).into();
        let missing = paint.element_with_loader(
            &mut renderer, CursorIcon::Pointer, point, 1.25.into(), 24, Some("Fixture"),
            |_, _, _| None,
        ).unwrap();
        let found = paint.element_with_loader(
            &mut renderer, CursorIcon::Pointer, point, 1.5.into(), 24, Some("Fixture"),
            |_, _, target| { assert_eq!(target, 36); Some(theme_image()) },
        ).unwrap();
        assert_eq!(missing.src().size, (48.0, 48.0).into());
        assert_eq!(found.src().size, (48.0, 24.0).into());
    }

    #[test]
    fn theme_loader_preserves_source_resolution_nominal_geometry_and_hotspot() {
        let paint = CursorPaint::default();
        let mut renderer = PixmanRenderer::new().unwrap();
        let element = paint.element_with_loader(
            &mut renderer, CursorIcon::Pointer, (100.0, 50.0).into(), 1.5.into(),
            24, Some("Fixture"), |theme, icon, physical_size| {
                assert_eq!(theme, Some("Fixture"));
                assert_eq!(icon, CursorIcon::Pointer);
                assert_eq!(physical_size, 36);
                Some(theme_image())
            },
        ).unwrap();
        assert_eq!(element.src().size, (48.0, 24.0).into());
        assert_eq!(element.geometry(1.5.into()).size, (36, 18).into());
        assert_eq!(element.geometry(1.0.into()).size, (24, 12).into());
        assert_eq!(element.geometry(1.0.into()).loc, (141, 71).into());
        assert_eq!(paint.cached.borrow()[0].hotspot, (6.0, 3.0).into());
    }

    #[test]
    fn theme_changes_fractional_target_changes_and_reload_refresh_cached_images() {
        let paint = CursorPaint::default();
        let mut renderer = PixmanRenderer::new().unwrap();
        let point = (100.0, 50.0).into();
        let first = paint.element_with_loader(
            &mut renderer, CursorIcon::Pointer, point, 1.25.into(), 24, Some("First"),
            |_, _, physical_size| { assert_eq!(physical_size, 30); Some(theme_image()) },
        ).unwrap();
        let reused = paint.element_with_loader(
            &mut renderer, CursorIcon::Pointer, point, 1.25.into(), 24, Some("First"),
            |_, _, _| panic!("cache hit must not read theme files"),
        ).unwrap();
        assert_eq!(first.id(), reused.id());
        let second = paint.element_with_loader(
            &mut renderer, CursorIcon::Pointer, point, 1.25.into(), 24, Some("Second"),
            |_, _, _| Some(theme_image()),
        ).unwrap();
        assert_ne!(first.id(), second.id());
        let scaled = paint.element_with_loader(
            &mut renderer, CursorIcon::Pointer, point, 1.5.into(), 24, Some("First"),
            |_, _, physical_size| { assert_eq!(physical_size, 36); Some(theme_image()) },
        ).unwrap();
        assert_ne!(first.id(), scaled.id());
        paint.clear_cache();
        let refreshed = paint.element_with_loader(
            &mut renderer, CursorIcon::Pointer, point, 1.25.into(), 24, Some("First"),
            |_, _, _| Some(theme_image()),
        ).unwrap();
        assert_ne!(first.id(), refreshed.id());
    }

    #[test]
    fn disabled_or_missing_theme_keeps_builtin_pixels_and_geometry() {
        let paint = CursorPaint::default();
        let mut renderer = PixmanRenderer::new().unwrap();
        let point = (100.0, 50.0).into();
        let disabled = paint.element_with_loader(
            &mut renderer, CursorIcon::Default, point, 1.0.into(), 32, None,
            |_, _, _| panic!("None must not inspect host themes or environment"),
        ).unwrap();
        assert_eq!(disabled.geometry(1.0.into()).loc, (97, 47).into());
        let missing = paint.element_with_loader(
            &mut renderer, CursorIcon::Default, point, 1.0.into(), 32, Some("Missing"),
            |_, _, _| None,
        ).unwrap();
        assert_eq!(missing.geometry(1.0.into()), disabled.geometry(1.0.into()));
        assert_ne!(missing.id(), disabled.id());
        let builtin = paint.element_sized(&mut renderer, CursorIcon::Default, point, 1.0.into(), 32).unwrap();
        assert_eq!(builtin.id(), disabled.id());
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
        assert_eq!(paint.cached.borrow().len(), 4);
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
