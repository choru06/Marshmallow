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
/// by SnapZone using the same endpoint on both sides. The first region is for
/// the focused window. In portrait orientation the grid is transposed.
pub fn layout_zones(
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
