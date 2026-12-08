// SPDX-License-Identifier: GPL-3.0-or-later
//! Geometry for keyboard-only floating window manipulation.

use smithay::utils::{Logical, Rectangle};
use super::geometry::SizeLimits;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Nudge {
    Left,
    Right,
    Up,
    Down,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SizePreset {
    Half,
    ThreeQuarters,
    Large,
    Width,
    Height,
}

// Only operate on positive, representable rectangles. Wider arithmetic is
// used for all intermediate additions, including movement from negative origins.
fn valid(rect: Rectangle<i32, Logical>) -> bool {
    rect.size.w > 0 && rect.size.h > 0
        && rect.loc.x.checked_add(rect.size.w).is_some()
        && rect.loc.y.checked_add(rect.size.h).is_some()
}

fn bounded(value: i64, start: i32, extent: i32, size: i32, horizontal_pan: bool) -> Option<i32> {
    let start = i64::from(start);
    let end = start + i64::from(extent) - i64::from(size);
    let (low, high) = if end >= start {
        (start, end)
    } else if horizontal_pan {
        (end, start)
    } else {
        (start, start)
    };
    let low = low.max(i64::from(i32::MIN));
    let high = high.min(i64::from(i32::MAX) - i64::from(size));
    (low <= high).then(|| value.clamp(low, high) as i32)
}

/// Move only the requested axis. Normal windows stop at the work-area edge;
/// oversized windows may pan sideways but cannot lose their top edge.
pub fn nudge(
    current: Rectangle<i32, Logical>,
    area: Rectangle<i32, Logical>,
    direction: Nudge,
    step: i32,
) -> Option<Rectangle<i32, Logical>> {
    if !valid(current) || !valid(area) || step <= 0 {
        return None;
    }
    let step = i64::from(step);
    let mut target = current;
    match direction {
        Nudge::Left | Nudge::Right => {
            let delta = if direction == Nudge::Left { -step } else { step };
            target.loc.x = bounded(i64::from(current.loc.x) + delta, area.loc.x, area.size.w, current.size.w, true)?;
        }
        Nudge::Up | Nudge::Down => {
            let delta = if direction == Nudge::Up { -step } else { step };
            target.loc.y = bounded(i64::from(current.loc.y) + delta, area.loc.y, area.size.h, current.size.h, false)?;
        }
    }
    Some(target)
}

/// Absolute size requests avoid accumulating unacknowledged resize deltas.
/// Keep the old origin where possible, adjusting it only to fit the new
/// footprint. A client's min/max constraints take priority over the preset.
pub fn preset_geometry(
    current: Rectangle<i32, Logical>,
    area: Rectangle<i32, Logical>,
    preset: SizePreset,
    limits: SizeLimits,
) -> Option<Rectangle<i32, Logical>> {
    if !valid(current) || !valid(area) {
        return None;
    }
    let scale = |extent: i32, percent: i64| ((i64::from(extent) * percent / 100) as i32).max(1);
    let (w, h) = match preset {
        SizePreset::Half => (scale(area.size.w, 50), scale(area.size.h, 50)),
        SizePreset::ThreeQuarters => (scale(area.size.w, 75), scale(area.size.h, 75)),
        SizePreset::Large => (scale(area.size.w, 90), scale(area.size.h, 90)),
        SizePreset::Width => (area.size.w, current.size.h),
        SizePreset::Height => (current.size.w, area.size.h),
    };
    let size = limits.clamp(w, h);
    let x = bounded(i64::from(current.loc.x), area.loc.x, area.size.w, size.w, false)?;
    let y = bounded(i64::from(current.loc.y), area.loc.y, area.size.h, size.h, false)?;
    Some(Rectangle::new((x, y).into(), size))
}

#[cfg(test)]
mod tests {
    use super::*;
    fn rect(x: i32, y: i32, w: i32, h: i32) -> Rectangle<i32, Logical> {
        Rectangle::new((x, y).into(), (w, h).into())
    }
    const MOVE: i32 = 32;
    #[test]
    fn nudge_moves_one_axis_and_preserves_size() {
        let area = rect(-20, 40, 1000, 700);
        let current = rect(100, 100, 300, 200);
        for (direction, expected) in [
            (Nudge::Left, (68, 100)), (Nudge::Right, (132, 100)),
            (Nudge::Up, (100, 68)), (Nudge::Down, (100, 132)),
        ] {
            let target = nudge(current, area, direction, MOVE).unwrap();
            assert_eq!(target.loc, expected.into());
            assert_eq!(target.size, current.size);
        }
        assert_eq!(nudge(current, area, Nudge::Right, 8).unwrap().loc, (108, 100).into());
    }
    #[test]
    fn nudge_stops_at_work_area_edges_without_wrapping() {
        let area = rect(-20, 40, 1000, 700);
        let current = rect(660, 45, 300, 200);
        assert_eq!(nudge(current, area, Nudge::Right, MOVE).unwrap().loc, (680, 45).into());
        assert_eq!(nudge(current, area, Nudge::Up, MOVE).unwrap().loc, (660, 40).into());
        assert_eq!(nudge(rect(680, 45, 300, 200), area, Nudge::Right, MOVE).unwrap().loc, (680, 45).into());
    }
    #[test]
    fn oversized_window_can_pan_horizontally_but_top_remains_reachable() {
        let area = rect(0, 40, 800, 600);
        let window = rect(-150, 40, 1000, 900);
        assert_eq!(nudge(window, area, Nudge::Left, 100).unwrap().loc, (-200, 40).into());
        assert_eq!(nudge(window, area, Nudge::Down, 32).unwrap().loc, (-150, 40).into());
        assert_eq!(nudge(window, area, Nudge::Right, 200).unwrap().loc, (0, 40).into());
    }
    #[test]
    fn presets_use_reserved_area_and_keep_origin_when_possible() {
        let area = rect(20, 40, 1001, 701);
        let current = rect(100, 100, 300, 200);
        for (preset, size) in [
            (SizePreset::Half, (500, 350)), (SizePreset::ThreeQuarters, (750, 525)),
            (SizePreset::Large, (900, 630)),
        ] {
            let target = preset_geometry(current, area, preset, SizeLimits::default()).unwrap();
            assert_eq!(target.size, size.into());
            assert_eq!(target.loc, (100, 100).into());
        }
        let target = preset_geometry(rect(900, 650, 100, 90), area, SizePreset::Half, SizeLimits::default()).unwrap();
        assert_eq!(target.loc, (521, 391).into());
    }
    #[test]
    fn axis_fit_preserves_the_other_dimension() {
        let area = rect(20, 40, 1000, 700);
        let current = rect(100, 100, 300, 200);
        let wide = preset_geometry(current, area, SizePreset::Width, SizeLimits::default()).unwrap();
        let tall = preset_geometry(current, area, SizePreset::Height, SizeLimits::default()).unwrap();
        assert_eq!(wide, rect(20, 100, 1000, 200));
        assert_eq!(tall, rect(100, 40, 300, 700));
    }
    #[test]
    fn presets_respect_client_minimum_and_maximum_even_if_larger_than_area() {
        let area = rect(0, 40, 800, 600);
        let current = rect(100, 100, 300, 200);
        let limits = SizeLimits { min: (900, 100).into(), max: (0, 250).into() };
        let target = preset_geometry(current, area, SizePreset::Large, limits).unwrap();
        assert_eq!(target, rect(0, 100, 900, 250));
        let fixed = SizeLimits { min: (300, 200).into(), max: (300, 200).into() };
        assert_eq!(preset_geometry(current, area, SizePreset::Large, fixed), Some(current));
    }
    #[test]
    fn geometry_rejects_empty_and_unrepresentable_rectangles() {
        let area = rect(0, 0, 800, 600);
        assert!(nudge(rect(0, 0, 0, 20), area, Nudge::Right, MOVE).is_none());
        assert!(nudge(rect(0, 0, 20, 20), area, Nudge::Right, 0).is_none());
        assert!(preset_geometry(rect(0, 0, 20, 20), rect(0, 0, 0, 600), SizePreset::Half, SizeLimits::default()).is_none());
        let extreme = rect(i32::MAX - 10, 0, 20, 20);
        assert!(nudge(rect(0, 0, 20, 20), extreme, Nudge::Right, MOVE).is_none());
    }
}
