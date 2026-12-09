// SPDX-License-Identifier: GPL-3.0-or-later
//! Explicit, bounded multi-window layout planning.

use smithay::utils::{Logical, Rectangle};

use super::geometry::{snap_rect, SizeLimits, SnapSide, SnapZone};

/// Keep the explicit action bounded; never silently omit a window.
pub const MAX_BATCH_WINDOWS: usize = 8;
const BASIS: usize = 10_000;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BatchLayout {
    Grid,
    Columns,
    Rows,
    MainLeft,
    MainRight,
}

fn edge(index: usize, divisions: usize) -> u16 {
    (index * BASIS / divisions) as u16
}

fn zone(usable: Rectangle<i32, Logical>, bounds: [u16; 4]) -> Option<SnapSide> {
    let side = SnapSide::Zone(SnapZone::new(bounds)?);
    // Reject tiny outputs that round a region to zero logical pixels.
    snap_rect(usable, side, SizeLimits::default()).map(|_| side)
}

fn preferred_grid_bands(count: usize) -> usize {
    let columns = (1..count).find(|&n| n * n >= count).unwrap_or(count);
    count.div_ceil(columns)
}

fn grid_zones(
    usable: Rectangle<i32, Logical>,
    count: usize,
    bands: usize,
    transpose: bool,
) -> Option<Vec<SnapSide>> {
    let mut zones = Vec::with_capacity(count);
    for band in 0..bands {
        // Distribute extra cells across the first bands so each band is filled.
        let cells = count / bands + usize::from(band < count % bands);
        let start = edge(band, bands);
        let end = edge(band + 1, bands);
        for cell in 0..cells {
            let left = edge(cell, cells);
            let right = edge(cell + 1, cells);
            let bounds = if transpose {
                [start, left, end, right]
            } else {
                [left, start, right, end]
            };
            zones.push(zone(usable, bounds)?);
        }
    }
    Some(zones)
}

/// Plan normalized regions with shared rounded boundaries.
fn layout_zones(
    layout: BatchLayout,
    count: usize,
    usable: Rectangle<i32, Logical>,
) -> Option<Vec<SnapSide>> {
    if !(2..=MAX_BATCH_WINDOWS).contains(&count)
        || usable.size.w <= 0 || usable.size.h <= 0
        || usable.loc.x.checked_add(usable.size.w).is_none()
        || usable.loc.y.checked_add(usable.size.h).is_none()
    {
        return None;
    }
    let mut zones = Vec::with_capacity(count);
    let mut push = |bounds| {
        zones.push(zone(usable, bounds)?);
        Some(())
    };
    match layout {
        BatchLayout::Columns | BatchLayout::Rows => {
            for i in 0..count {
                let start = edge(i, count);
                let end = edge(i + 1, count);
                push(if layout == BatchLayout::Columns {
                    [start, 0, end, BASIS as u16]
                } else {
                    [0, start, BASIS as u16, end]
                })?;
            }
        }
        BatchLayout::Grid => {
            return grid_zones(
                usable,
                count,
                preferred_grid_bands(count),
                usable.size.h > usable.size.w,
            );
        }
        BatchLayout::MainLeft | BatchLayout::MainRight => {
            let (main_l, main_r, other_l, other_r) = if layout == BatchLayout::MainLeft {
                (0, 6000, 6000, 10_000)
            } else {
                (4000, 10_000, 0, 4000)
            };
            push([main_l, 0, main_r, BASIS as u16])?;
            for i in 0..count - 1 {
                push([other_l, edge(i, count - 1), other_r, edge(i + 1, count - 1)])?;
            }
        }
    }
    Some(zones)
}

/// Match every window to a unique compatible region before changing any
/// window. The input is focused-first, then top-to-bottom stack order.
/// Preserve the preferred layout whenever every window can be matched to it.
/// The grid can try other band counts and both orientations if matching fails.
pub fn assign_zones(
    layout: BatchLayout,
    usable: Rectangle<i32, Logical>,
    limits: &[SizeLimits],
) -> Option<Vec<SnapSide>> {
    let count = limits.len();
    if !(2..=MAX_BATCH_WINDOWS).contains(&count) {
        return None;
    }
    let main = matches!(layout, BatchLayout::MainLeft | BatchLayout::MainRight);
    let preferred = layout_zones(layout, count, usable)
        .and_then(|zones| match_zones(&zones, usable, limits, main));
    if preferred.is_some() || layout != BatchLayout::Grid {
        return preferred;
    }

    let portrait = usable.size.h > usable.size.w;
    let preferred_bands = preferred_grid_bands(count);
    // One band in the opposite orientation already covers the count-band case.
    let mut band_counts: Vec<_> = (1..count).collect();
    band_counts.sort_unstable_by_key(|&bands| (count.abs_diff(bands * bands), bands));
    for bands in band_counts {
        for transpose in [portrait, !portrait] {
            if bands == preferred_bands && transpose == portrait {
                continue; // Already tried above.
            }
            if let Some(plan) = grid_zones(usable, count, bands, transpose)
                .and_then(|zones| match_zones(&zones, usable, limits, false))
            {
                return Some(plan);
            }
        }
    }
    None
}

/// Preserve focused-first order when possible. Main/stack layouts reserve
/// region zero for the focused window. Failed subsets bound each candidate
/// search to 2^8 states.
fn match_zones(
    zones: &[SnapSide],
    usable: Rectangle<i32, Logical>,
    limits: &[SizeLimits],
    main: bool,
) -> Option<Vec<SnapSide>> {
    // Compute each strict snap rectangle once per region, not once per
    // window-region pair. Incompatible clients cannot change the region.
    let regions: Vec<_> = zones.iter()
        .map(|&side| snap_rect(usable, side, SizeLimits::default()).map(|rect| rect.size))
        .collect();
    let allowed: Vec<usize> = limits
        .iter()
        .enumerate()
        .map(|(window, limit)| {
            regions
                .iter()
                .enumerate()
                .fold(0usize, |mask, (region, size)| {
                    if (!main || (window == 0) == (region == 0))
                        && size.is_some_and(|size| limit.clamp(size.w, size.h) == size)
                    {
                        mask | (1 << region)
                    } else {
                        mask
                    }
                })
        })
        .collect();

    fn search(
        allowed: &[usize],
        used: usize,
        failed: &mut [bool],
        result: &mut Vec<usize>,
    ) -> bool {
        let window = result.len();
        if window == allowed.len() {
            return true;
        }
        if failed[used] {
            return false;
        }
        let mut choices = allowed[window] & !used;
        while choices != 0 {
            let region = choices.trailing_zeros() as usize;
            let bit = 1usize << region;
            choices &= !bit;
            result.push(region);
            if search(allowed, used | bit, failed, result) {
                return true;
            }
            result.pop();
        }
        failed[used] = true;
        false
    }

    let mut failed = [false; 1 << MAX_BATCH_WINDOWS];
    let mut result = Vec::with_capacity(zones.len());
    search(&allowed, 0, &mut failed, &mut result)
        .then(|| result.into_iter().map(|region| zones[region]).collect())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn area(x: i32, y: i32, w: i32, h: i32) -> Rectangle<i32, Logical> {
        Rectangle::new((x, y).into(), (w, h).into())
    }
    const LAYOUTS: [BatchLayout; 5] = [BatchLayout::Grid, BatchLayout::Columns,
        BatchLayout::Rows, BatchLayout::MainLeft, BatchLayout::MainRight];
    #[test]
    fn every_layout_covers_odd_work_areas_without_overlap_or_gaps() {
        for usable in [area(-20, 40, 1001, 701), area(30, -50, 701, 1001)] {
            for layout in LAYOUTS {
                for count in 2..=MAX_BATCH_WINDOWS {
                    let zones = layout_zones(layout, count, usable).unwrap();
                    assert_eq!(zones.len(), count);
                    let rects: Vec<_> = zones.into_iter().map(|side| snap_rect(usable, side, SizeLimits::default()).unwrap()).collect();
                    let mut total = 0i64;
                    for (index, a) in rects.iter().enumerate() {
                        assert!(a.loc.x >= usable.loc.x && a.loc.y >= usable.loc.y);
                        assert!(a.loc.x + a.size.w <= usable.loc.x + usable.size.w);
                        assert!(a.loc.y + a.size.h <= usable.loc.y + usable.size.h);
                        total += i64::from(a.size.w) * i64::from(a.size.h);
                        for b in &rects[..index] {
                            assert!(a.loc.x + a.size.w <= b.loc.x || b.loc.x + b.size.w <= a.loc.x
                                || a.loc.y + a.size.h <= b.loc.y || b.loc.y + b.size.h <= a.loc.y);
                        }
                    }
                    assert_eq!(total, i64::from(usable.size.w) * i64::from(usable.size.h));
                }
            }
        }
    }
    #[test]
    fn grid_two_windows_adapts_to_orientation() {
        for (usable, size) in [(area(0, 0, 1000, 600), (500, 600)), (area(0, 0, 600, 1000), (600, 500))] {
            let sides = layout_zones(BatchLayout::Grid, 2, usable).unwrap();
            assert_eq!(snap_rect(usable, sides[0], SizeLimits::default()).unwrap().size, size.into());
        }
    }
    #[test]
    fn main_layout_gives_first_window_sixty_percent_and_stacks_other_windows() {
        let usable = area(10, 40, 1000, 600);
        for (layout, main_x, other_x) in [(BatchLayout::MainLeft, 10, 610), (BatchLayout::MainRight, 410, 10)] {
            let sides = layout_zones(layout, 3, usable).unwrap();
            let rects: Vec<_> = sides.into_iter().map(|s| snap_rect(usable, s, SizeLimits::default()).unwrap()).collect();
            assert_eq!(rects, vec![area(main_x, 40, 600, 600), area(other_x, 40, 400, 300), area(other_x, 340, 400, 300)]);
        }
    }
    #[test]
    fn grid_does_not_leave_an_empty_last_cell() {
        let usable = area(0, 0, 800, 600);
        let zones = layout_zones(BatchLayout::Grid, 3, usable).unwrap();
        let rects: Vec<_> = zones.into_iter().map(|s| snap_rect(usable, s, SizeLimits::default()).unwrap()).collect();
        assert_eq!(rects, vec![area(0, 0, 400, 300), area(400, 0, 400, 300), area(0, 300, 800, 300)]);
    }
    #[test]
    fn invalid_counts_or_work_areas_are_rejected() {
        for layout in LAYOUTS {
            assert!(layout_zones(layout, 1, area(0, 0, 800, 600)).is_none());
            assert!(layout_zones(layout, MAX_BATCH_WINDOWS + 1, area(0, 0, 800, 600)).is_none());
            assert!(layout_zones(layout, 2, area(0, 0, 0, 600)).is_none());
            assert!(layout_zones(layout, 2, area(i32::MAX - 2, 0, 800, 600)).is_none());
            assert!(layout_zones(layout, 8, area(0, 0, 1, 1)).is_none());
        }
    }
}

#[cfg(test)]
mod assignment_tests {
    use super::*;

    fn area() -> Rectangle<i32, Logical> {
        Rectangle::new((0, 0).into(), (800, 600).into())
    }
    fn min_width(w: i32) -> SizeLimits {
        SizeLimits {
            min: (w, 0).into(),
            ..SizeLimits::default()
        }
    }

    #[test]
    fn cached_region_matching_preserves_first_compatible_permutation() {
        fn reference(zones: &[SnapSide], usable: Rectangle<i32, Logical>,
            limits: &[SizeLimits], main: bool, result: &mut Vec<usize>) -> bool {
            let window = result.len();
            if window == limits.len() { return true; }
            for (region, &side) in zones.iter().enumerate() {
                if result.contains(&region) || (main && (window == 0) != (region == 0))
                    || snap_rect(usable, side, limits[window]).is_none() { continue; }
                result.push(region);
                if reference(zones, usable, limits, main, result) { return true; }
                result.pop();
            }
            false
        }
        let mut seed = 0x7f41_42b1u32;
        let mut random = |n: u32| {
            seed ^= seed << 13;
            seed ^= seed >> 17;
            seed ^= seed << 5;
            (seed % n) as i32
        };
        for case in 0..1000 {
            let usable = Rectangle::new((-50, 40).into(), (1+random(1600), 1+random(1200)).into());
            let count = 2 + random(7) as usize;
            let limits: Vec<_> = (0..count).map(|_| SizeLimits {
                min: (random(1000), random(800)).into(),
                max: (random(1600), random(1200)).into(),
            }).collect();
            for layout in [BatchLayout::Grid, BatchLayout::MainLeft, BatchLayout::MainRight,
                BatchLayout::Columns, BatchLayout::Rows] {
                let Some(zones) = layout_zones(layout, count, usable) else { continue; };
                let main = matches!(layout, BatchLayout::MainLeft | BatchLayout::MainRight);
                let mut indices = Vec::new();
                let expected = reference(&zones, usable, &limits, main, &mut indices)
                    .then(|| indices.into_iter().map(|i| zones[i]).collect::<Vec<_>>());
                assert_eq!(match_zones(&zones, usable, &limits, main), expected, "case {case}");
            }
        }
    }

    #[test]
    fn grid_assigns_the_wide_cell_to_the_window_that_needs_it() {
        let limits = [SizeLimits::default(), min_width(700), SizeLimits::default()];
        let zones = assign_zones(BatchLayout::Grid, area(), &limits).unwrap();
        let rects: Vec<_> = zones
            .iter()
            .zip(limits.iter())
            .map(|(&side, &limit)| snap_rect(area(), side, limit).unwrap())
            .collect();
        assert_eq!(rects[0].loc, (0, 0).into());
        assert_eq!(rects[1].size, (800, 300).into());
        assert_eq!(rects[2].loc, (400, 0).into());
    }

    #[test]
    fn grid_can_move_the_focused_window_if_its_preferred_cell_is_impossible() {
        let limits = [min_width(700), SizeLimits::default(), SizeLimits::default()];
        let zones = assign_zones(BatchLayout::Grid, area(), &limits).unwrap();
        assert_eq!(
            snap_rect(area(), zones[0], limits[0]).unwrap().size,
            (800, 300).into()
        );
    }

    #[test]
    fn grid_reassigns_a_region_that_exceeds_the_clients_maximum() {
        let limits = [
            SizeLimits::default(),
            SizeLimits::default(),
            SizeLimits {
                max: (400, 0).into(),
                ..SizeLimits::default()
            },
        ];
        let zones = assign_zones(BatchLayout::Grid, area(), &limits).unwrap();
        let rects: Vec<_> = zones
            .into_iter()
            .zip(limits)
            .map(|(side, limit)| snap_rect(area(), side, limit).unwrap())
            .collect();
        assert_eq!(rects[0].loc, (0, 0).into());
        assert_eq!(rects[1].size, (800, 300).into());
        assert_eq!(rects[2].loc, (400, 0).into());
    }

    #[test]
    fn main_layout_reserves_main_region_for_focus_and_can_reorder_peers() {
        let a = Rectangle::new((0, 0).into(), (1001, 601).into());
        let limits = [
            SizeLimits::default(),
            SizeLimits {
                min: (0, 301).into(),
                ..SizeLimits::default()
            },
            SizeLimits::default(),
        ];
        let zones = assign_zones(BatchLayout::MainLeft, a, &limits).unwrap();
        assert_eq!(
            snap_rect(a, zones[0], limits[0]).unwrap().size,
            (600, 601).into()
        );
        assert_eq!(
            snap_rect(a, zones[1], limits[1]).unwrap().size,
            (401, 301).into()
        );
        let incompatible = [min_width(700), SizeLimits::default()];
        assert!(assign_zones(BatchLayout::MainLeft, a, &incompatible).is_none());
    }

    #[test]
    fn grid_falls_back_to_transposed_bands_on_odd_outputs() {
        for (usable, min, first_size) in [
            (
                Rectangle::new((-20, 40).into(), (1001, 701).into()),
                (450, 200),
                (500, 233),
            ),
            (
                Rectangle::new((40, -20).into(), (701, 1001).into()),
                (200, 450),
                (233, 500),
            ),
            (
                Rectangle::new((-20, 40).into(), (1001, 701).into()),
                (700, 130),
                (1001, 140),
            ),
        ] {
            let limits = SizeLimits {
                min: min.into(),
                ..SizeLimits::default()
            };
            let zones = assign_zones(BatchLayout::Grid, usable, &[limits; 5])
                .expect("an alternative grid fits all five clients");
            let rects: Vec<_> = zones
                .into_iter()
                .map(|side| snap_rect(usable, side, limits).unwrap())
                .collect();
            let mut covered = 0;
            for (index, rect) in rects.iter().enumerate() {
                assert!(rect.loc.x >= usable.loc.x && rect.loc.y >= usable.loc.y);
                assert!(rect.loc.x + rect.size.w <= usable.loc.x + usable.size.w);
                assert!(rect.loc.y + rect.size.h <= usable.loc.y + usable.size.h);
                for other in &rects[..index] {
                    assert!(
                        rect.loc.x + rect.size.w <= other.loc.x
                            || other.loc.x + other.size.w <= rect.loc.x
                            || rect.loc.y + rect.size.h <= other.loc.y
                            || other.loc.y + other.size.h <= rect.loc.y
                    );
                }
                covered += rect.size.w * rect.size.h;
            }
            assert_eq!(rects.len(), 5);
            assert_eq!(rects[0].size, first_size.into());
            assert_eq!(covered, usable.size.w * usable.size.h);
        }
    }

    #[test]
    fn impossible_matching_is_rejected_without_reusing_a_region() {
        let large = SizeLimits {
            min: (700, 250).into(),
            ..SizeLimits::default()
        };
        let limits = [large, large, SizeLimits::default()];
        assert!(assign_zones(BatchLayout::Grid, area(), &limits).is_none());
        let limits = [SizeLimits::default(); MAX_BATCH_WINDOWS + 1];
        assert!(assign_zones(BatchLayout::Grid, area(), &limits).is_none());
    }

    #[test]
    fn matching_keeps_existing_order_when_every_region_fits() {
        for layout in [
            BatchLayout::Grid,
            BatchLayout::Rows,
            BatchLayout::Columns,
            BatchLayout::MainLeft,
            BatchLayout::MainRight,
        ] {
            for count in 2..=MAX_BATCH_WINDOWS {
                let limits = vec![SizeLimits::default(); count];
                assert_eq!(
                    assign_zones(layout, area(), &limits),
                    layout_zones(layout, count, area())
                );
            }
        }
    }
}
