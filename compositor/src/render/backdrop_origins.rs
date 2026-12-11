// SPDX-License-Identifier: GPL-3.0-or-later
//! Exact surface-tree origins and checked, absolute-edge blur-region mapping.

use smithay::{
    backend::renderer::utils::RendererSurfaceStateUserData,
    reexports::wayland_server::protocol::wl_surface::WlSurface,
    utils::{Logical, Physical, Point, Rectangle, Scale},
    wayland::compositor::{with_surface_tree_downward, TraversalAction},
};

/// Collect mapped surface origins in Smithay's front-to-back tree order.
///
/// Mirrors `render_elements_from_surface_tree`: each node's view offset is
/// added to the inherited physical f64 position, without intermediate rounding.
/// A missing view (or poisoned renderer-state lock) skips that subtree. Popup
/// trees have independent integer start positions and are collected separately.
pub(super) fn surface_origins(
    root: &WlSurface,
    start: Point<i32, Physical>,
    scale: Scale<f64>,
) -> Vec<(WlSurface, Point<f64, Physical>)> {
    let mut origins = Vec::new();
    with_surface_tree_downward(
        root,
        start.to_f64(),
        |_, states, location| {
            let view = states
                .data_map
                .get::<RendererSurfaceStateUserData>()
                .and_then(|data| data.lock().ok()?.view());
            match view {
                Some(view) => {
                    TraversalAction::DoChildren(*location + view.offset.to_f64().to_physical(scale))
                }
                None => TraversalAction::SkipChildren,
            }
        },
        |surface, states, location| {
            let view = states
                .data_map
                .get::<RendererSurfaceStateUserData>()
                .and_then(|data| data.lock().ok()?.view());
            if let Some(view) = view {
                origins.push((
                    surface.clone(),
                    *location + view.offset.to_f64().to_physical(scale),
                ));
            }
        },
        |_, _, _| true,
    );
    origins
}

/// Map a surface-local region to physical pixels, rounding absolute edges once.
///
/// Halfway edges round away from zero, including negative origins. Invalid
/// scales, nonfinite origins, overflowing endpoints/spans and regions that
/// collapse to zero physical area return `None`; output clipping is the caller's.
pub(super) fn region_in_physical(
    rect: Rectangle<i32, Logical>,
    origin: Point<f64, Physical>,
    scale: Scale<f64>,
) -> Option<Rectangle<i32, Physical>> {
    if rect.size.w <= 0
        || rect.size.h <= 0
        || !origin.x.is_finite()
        || !origin.y.is_finite()
        || !scale.x.is_finite()
        || !scale.y.is_finite()
        || scale.x <= 0.0
        || scale.y <= 0.0
    {
        return None;
    }
    let right = rect.loc.x.checked_add(rect.size.w)?;
    let bottom = rect.loc.y.checked_add(rect.size.h)?;
    let edge = |value: i32, origin: f64, factor: f64| -> Option<i32> {
        let rounded = (origin + f64::from(value) * factor).round();
        if !rounded.is_finite() || rounded < f64::from(i32::MIN) || rounded > f64::from(i32::MAX) {
            return None;
        }
        Some(rounded as i32)
    };
    let x = edge(rect.loc.x, origin.x, scale.x)?;
    let y = edge(rect.loc.y, origin.y, scale.y)?;
    let width = edge(right, origin.x, scale.x)?.checked_sub(x)?;
    let height = edge(bottom, origin.y, scale.y)?.checked_sub(y)?;
    if width <= 0 || height <= 0 {
        return None;
    }
    Some(Rectangle::new((x, y).into(), (width, height).into()))
}

/// Apply the opening element's physical pivot and scale before rounding edges.
pub(super) fn rescaled_region_in_physical(
    rect: Rectangle<i32, Logical>,
    origin: Point<f64, Physical>,
    scale: Scale<f64>,
    center: Point<i32, Physical>,
    factor: f64,
) -> Option<Rectangle<i32, Physical>> {
    let center = center.to_f64();
    region_in_physical(
        rect,
        center + (origin - center).upscale(factor),
        Scale::from((scale.x * factor, scale.y * factor)),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn opening_region_scales_around_window_center_including_fractional_origins() {
        for (origin, scale, center, factor, rect, expected) in [
            ((80.0, 60.0), (1.0, 1.0), (160, 120), 0.94,
                (0, 30, 160, 30), (85, 92, 150, 28)),
            ((-7.25, 3.75), (1.25, 1.5), (-10, 10), 0.5,
                (-1, 2, 5, 3), (-9, 8, 3, 3)),
            ((80.0, 60.0), (1.0, 1.0), (160, 120), 1.0,
                (0, 30, 160, 30), (80, 90, 160, 30)),
        ] {
            assert_eq!(
                rescaled_region_in_physical(
                    Rectangle::new((rect.0, rect.1).into(), (rect.2, rect.3).into()),
                    origin.into(), Scale::from(scale), center.into(), factor,
                ),
                Some(Rectangle::new((expected.0, expected.1).into(), (expected.2, expected.3).into())),
            );
        }
    }

    #[test]
    fn invalid_opening_scales_cannot_create_blur_regions() {
        for factor in [0.0, -1.0, f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            assert!(rescaled_region_in_physical(
                Rectangle::from_size((160, 60).into()), (80.0, 60.0).into(),
                Scale::from(1.0), (160, 120).into(), factor,
            ).is_none());
        }
    }

    #[test]
    fn fractional_origin_and_scale_round_absolute_edges_once() {
        for (origin, factor, rect, expected) in [
            ((1.25, -1.25), 1.25, (1, 1, 1, 1), (3, 0, 1, 1)),
            ((-1.25, -1.25), 1.25, (-1, -1, 1, 1), (-3, -3, 2, 2)),
            ((0.25, -0.25), 0.5, (-1, 1, 5, 3), (0, 0, 2, 2)),
            ((0.5, 0.5), 1.0, (0, 0, 1, 1), (1, 1, 1, 1)),
            ((-0.5, -0.5), 1.0, (0, 0, 1, 1), (-1, -1, 2, 2)),
            ((0.5, -0.5), 0.5, (0, 0, 2, 2), (1, -1, 1, 2)),
        ] {
            let rect = Rectangle::new((rect.0, rect.1).into(), (rect.2, rect.3).into());
            let expected = Rectangle::new(
                (expected.0, expected.1).into(),
                (expected.2, expected.3).into(),
            );
            assert_eq!(
                region_in_physical(rect, origin.into(), Scale::from(factor)),
                Some(expected),
                "origin={origin:?}, scale={factor}",
            );
        }
    }

    #[test]
    fn adjacent_regions_share_the_same_rounded_edge() {
        let origin = (-0.5, 0.5).into();
        let scale = Scale::from(1.25);
        assert_eq!(
            region_in_physical(Rectangle::new((0, 0).into(), (1, 2).into()), origin, scale),
            Some(Rectangle::new((-1, 1).into(), (2, 2).into())),
        );
        assert_eq!(
            region_in_physical(Rectangle::new((1, 0).into(), (1, 2).into()), origin, scale),
            Some(Rectangle::new((1, 1).into(), (1, 2).into())),
        );
    }

    #[test]
    fn anisotropic_scale_is_applied_to_each_axis() {
        assert_eq!(
            region_in_physical(
                Rectangle::new((1, 1).into(), (2, 2).into()),
                (0.25, -0.25).into(),
                Scale::from((0.5, 1.25)),
            ),
            Some(Rectangle::new((1, 1).into(), (1, 3).into())),
        );
    }

    #[test]
    fn invalid_origins_and_scales_are_rejected() {
        let rect = Rectangle::from_size((2, 2).into());
        for bad in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            for origin in [(bad, 0.0), (0.0, bad)] {
                assert!(region_in_physical(rect, origin.into(), Scale::from(1.0)).is_none());
            }
        }
        for bad in [0.0, -1.0, f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            for scale in [(bad, 1.0), (1.0, bad)] {
                assert!(region_in_physical(rect, (0.0, 0.0).into(), Scale::from(scale)).is_none());
            }
        }
    }

    #[test]
    fn empty_negative_and_subpixel_collapsed_regions_are_rejected() {
        for size in [(0, 1), (1, 0), (-1, 1), (1, -1)] {
            let mut rect = Rectangle::from_size((1, 1).into());
            rect.size.w = size.0;
            rect.size.h = size.1;
            assert!(region_in_physical(rect, (0.0, 0.0).into(), Scale::from(1.0),).is_none());
        }
        assert!(region_in_physical(
            Rectangle::from_size((1, 1).into()),
            (0.0, 0.0).into(),
            Scale::from(0.25),
        )
        .is_none());
    }

    #[test]
    fn logical_endpoints_physical_endpoints_and_spans_cannot_overflow() {
        for rect in [
            Rectangle::new((i32::MAX, 0).into(), (1, 1).into()),
            Rectangle::new((0, i32::MAX).into(), (1, 1).into()),
        ] {
            assert!(region_in_physical(rect, (0.0, 0.0).into(), Scale::from(1.0)).is_none());
        }
        let unit = Rectangle::from_size((1, 1).into());
        for origin in [
            (f64::from(i32::MAX), 0.0),
            (0.0, f64::from(i32::MAX)),
            (f64::from(i32::MIN) - 1.0, 0.0),
            (0.0, f64::from(i32::MIN) - 1.0),
            (f64::MAX, 0.0),
        ] {
            assert!(region_in_physical(unit, origin.into(), Scale::from(1.0)).is_none());
        }
        for (rect, scale) in [
            (
                Rectangle::new((-1, 0).into(), (2, 1).into()),
                (f64::from(i32::MAX), 1.0),
            ),
            (
                Rectangle::new((0, -1).into(), (1, 2).into()),
                (1.0, f64::from(i32::MAX)),
            ),
            (Rectangle::from_size((2, 1).into()), (f64::MAX, 1.0)),
        ] {
            assert!(region_in_physical(rect, (0.0, 0.0).into(), Scale::from(scale)).is_none());
        }
    }

    #[test]
    fn representable_integer_boundaries_remain_valid() {
        assert_eq!(
            region_in_physical(
                Rectangle::from_size((1, 1).into()),
                (f64::from(i32::MAX - 1), f64::from(i32::MIN)).into(),
                Scale::from(1.0),
            ),
            Some(Rectangle::new(
                (i32::MAX - 1, i32::MIN).into(),
                (1, 1).into()
            )),
        );
    }
}
