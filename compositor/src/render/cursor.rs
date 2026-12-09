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

const SIZE: i32 = 32;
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

    fn hotspot(self) -> Point<i32, Logical> {
        if self == Self::Arrow {
            (3, 3).into()
        } else {
            (16, 16).into()
        }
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
    scale: i32,
    buffer: MemoryRenderBuffer,
}

impl CachedCursor {
    fn new(shape: Shape, scale: i32) -> Self {
        let pixels = raster(shape, scale);
        Self {
            shape,
            scale,
            buffer: MemoryRenderBuffer::from_slice(
                &pixels,
                Fourcc::Abgr8888,
                (SIZE * scale, SIZE * scale),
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
        let shape = Shape::for_icon(icon);
        // Two 128x128 RGBA images at most (128 KiB of pixel data),
        // including large or fractional scales. The second entry avoids
        // re-rasterizing when crossing a text/resize boundary repeatedly.
        // Coordinates remain in logical pixels.
        let raster_scale = (scale.x.max(scale.y).ceil() as i32).clamp(1, 4);
        let mut cached = self.cached.borrow_mut();
        if let Some(index) = cached.iter().position(|entry| entry.shape == shape && entry.scale == raster_scale) {
            // Keep the buffer and its renderer-specific texture/commit IDs.
            if index != 0 {
                let entry = cached.remove(index).expect("observed cache index");
                cached.push_front(entry);
            }
        } else {
            if cached.len() == CACHE_ENTRIES {
                let _ = cached.pop_back();
            }
            cached.push_front(CachedCursor::new(shape, raster_scale));
        }
        let entry = cached.front().expect("cursor cache populated");
        let location = (pointer - shape.hotspot().to_f64()).to_physical(scale);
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

fn sample(shape: Shape, point: (f64, f64)) -> Option<u16> {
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

fn raster(shape: Shape, scale: i32) -> Vec<u8> {
    let side = SIZE * scale;
    let mut pixels = vec![0; (side * side * 4) as usize];
    for y in 0..side {
        for x in 0..side {
            let (mut shade, mut count) = (0u16, 0u16);
            for sy in [0.25, 0.75] {
                for sx in [0.25, 0.75] {
                    if let Some(value) = sample(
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
}
