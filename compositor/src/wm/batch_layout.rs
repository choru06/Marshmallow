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

/// Plan normalized regions, not client sizes. Shared boundaries are rounded
/// by SnapZone using the same endpoint on both sides. In portrait orientation
/// the grid is transposed.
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
    let edge = |index: usize, divisions: usize| (index * BASIS / divisions) as u16;
    let mut zones = Vec::with_capacity(count);
    let mut push = |bounds| {
        let side = SnapSide::Zone(SnapZone::new(bounds)?);
        // Reject tiny outputs that round a region to zero logical pixels.
        snap_rect(usable, side, SizeLimits::default())?;
        zones.push(side);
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
            let cols = (1..=count).find(|&n| n * n >= count)?;
            let rows = (count + cols - 1) / cols;
            // Balance rows so the last row is filled, not an empty cell.
            for row in 0..rows {
                let cells = count / rows + usize::from(row < count % rows);
                for col in 0..cells {
                    let x1 = edge(col, cells);
                    let x2 = edge(col + 1, cells);
                    let y1 = edge(row, rows);
                    let y2 = edge(row + 1, rows);
                    push(if usable.size.w >= usable.size.h {
                        [x1, y1, x2, y2]
                    } else {
                        [y1, x1, y2, x2]
                    })?;
                }
            }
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
/// Preserve that order whenever possible. For main/stack layouts region zero
/// belongs exclusively to the focused window; other layouts can relocate it
/// if necessary. Memoizing failed subsets bounds the search to 2^8 states.
pub fn assign_zones(
    layout: BatchLayout,
    usable: Rectangle<i32, Logical>,
    limits: &[SizeLimits],
) -> Option<Vec<SnapSide>> {
    let zones = layout_zones(layout, limits.len(), usable)?;
    let main = matches!(layout, BatchLayout::MainLeft | BatchLayout::MainRight);
    let allowed: Vec<usize> = limits
        .iter()
        .enumerate()
        .map(|(window, limit)| {
            zones
                .iter()
                .enumerate()
                .fold(0usize, |mask, (region, &side)| {
                    if (!main || (window == 0) == (region == 0))
                        && snap_rect(usable, side, *limit).is_some()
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
    fn impossible_matching_is_rejected_without_reusing_a_region() {
        let limits = [min_width(700), min_width(700), SizeLimits::default()];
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
