// SPDX-License-Identifier: GPL-3.0-or-later
//! Surface-local pointer confinement over ordered Wayland regions.

use std::collections::BTreeSet;

use smithay::{
    utils::{Logical, Point, Rectangle},
    wayland::compositor::{RectangleKind, RegionAttributes},
};

pub(super) fn contains(
    point: Point<f64, Logical>,
    bounds: Rectangle<i32, Logical>,
    input: Option<&RegionAttributes>,
    region: Option<&RegionAttributes>,
) -> bool {
    finite(point)
        && rectangle_contains(point, bounds)
        && [input, region]
            .into_iter()
            .all(|region| region.map_or(true, |region| contains_region(point, region)))
}

pub(super) fn contains_region(point: Point<f64, Logical>, region: &RegionAttributes) -> bool {
    // The last covering operation determines this point's state. Widened
    // endpoints are also safe for the rounded input-region focus check.
    finite(point)
        && region
            .rects
            .iter()
            .rev()
            .find(|(_, rect)| rectangle_contains(point, *rect))
            .is_some_and(|(kind, _)| matches!(kind, RectangleKind::Add))
}

/// Follow the requested segment up to its first exit from the effective region.
/// The segment cannot jump a hole or another disconnected component. Returns
/// `None` for invalid samples or a start outside the current committed region.
pub(super) fn confine_motion(
    start: Point<f64, Logical>,
    end: Point<f64, Logical>,
    bounds: Rectangle<i32, Logical>,
    input: Option<&RegionAttributes>,
    region: Option<&RegionAttributes>,
) -> Option<Point<f64, Logical>> {
    if !contains(start, bounds, input, region) || !finite(end) {
        return None;
    }
    let delta = end - start;
    if !finite(delta) {
        return None;
    }
    if delta == (0.0, 0.0).into() {
        return Some(start);
    }

    // A half-open rectangle is convex. If both endpoints are in the
    // bounds and in the last Add of each ordered region, the entire
    // segment is contained; earlier subtracts cannot affect that Add.
    // This common interior-motion case requires no event allocations.
    if rectangle_contains(end, bounds)
        && segment_in_last_add(start, end, input)
        && segment_in_last_add(start, end, region)
    {
        return Some(end);
    }
    confine_motion_sweep(start, end, delta, bounds, input, region)
}

fn segment_in_last_add(
    start: Point<f64, Logical>,
    end: Point<f64, Logical>,
    region: Option<&RegionAttributes>,
) -> bool {
    region.map_or(true, |region| {
        region.rects.last().is_some_and(|(kind, rect)| {
            matches!(kind, RectangleKind::Add)
                && rectangle_contains(start, *rect)
                && rectangle_contains(end, *rect)
        })
    })
}

// Retain the ordered sweep for exits, holes, disjoint pieces and regions
// whose final operation does not itself prove the complete segment.
fn confine_motion_sweep(
    start: Point<f64, Logical>,
    end: Point<f64, Logical>,
    delta: Point<f64, Logical>,
    bounds: Rectangle<i32, Logical>,
    input: Option<&RegionAttributes>,
    region: Option<&RegionAttributes>,
) -> Option<Point<f64, Logical>> {
    let mut events = Vec::new();
    add_events(&mut events, start, delta, bounds, 0, 0);
    for (group, region) in [input, region].into_iter().enumerate() {
        if let Some(region) = region {
            for (index, (_, rectangle)) in region.rects.iter().enumerate() {
                add_events(&mut events, start, delta, *rectangle, group + 1, index);
            }
        }
    }
    events.sort_unstable_by(|left, right| left.time.total_cmp(&right.time));
    let mut active: [BTreeSet<usize>; 3] = std::array::from_fn(|_| BTreeSet::new());
    let mut offset = 0;
    while offset < events.len() {
        let time = events[offset].time;
        let count = events[offset..]
            .iter()
            .take_while(|event| event.time == time)
            .count();
        let boundary = &events[offset..offset + count];

        // At an exact boundary, remove open ends before adding closed starts.
        // A closed singleton rectangle intersection is observable here too.
        for event in boundary
            .iter()
            .filter(|event| !event.entering && !event.closed)
        {
            active[event.group].remove(&event.index);
        }
        for event in boundary
            .iter()
            .filter(|event| event.entering && event.closed)
        {
            active[event.group].insert(event.index);
        }
        if !active_contains(&active, input, region) {
            return Some(before_exit(
                start, delta, time, false, bounds, input, region,
            ));
        }

        for event in boundary
            .iter()
            .filter(|event| !event.entering && event.closed)
        {
            active[event.group].remove(&event.index);
        }
        for event in boundary
            .iter()
            .filter(|event| event.entering && !event.closed)
        {
            active[event.group].insert(event.index);
        }
        if time < 1.0 && !active_contains(&active, input, region) {
            return Some(before_exit(start, delta, time, true, bounds, input, region));
        }
        offset += count;
    }
    // Keep the caller's exact endpoint when the whole path is available.
    // A numerical disagreement must not move the pointer outside its region.
    Some(if contains(end, bounds, input, region) {
        end
    } else {
        start
    })
}

fn finite(point: Point<f64, Logical>) -> bool {
    point.x.is_finite() && point.y.is_finite()
}

fn edges(rectangle: Rectangle<i32, Logical>) -> Option<[f64; 4]> {
    if rectangle.size.w <= 0 || rectangle.size.h <= 0 {
        return None;
    }
    // Region rectangles are client-controlled. Widen before adding signed
    // endpoints; every result remains exactly representable as f64.
    Some([
        f64::from(rectangle.loc.x),
        f64::from(rectangle.loc.y),
        (i64::from(rectangle.loc.x) + i64::from(rectangle.size.w)) as f64,
        (i64::from(rectangle.loc.y) + i64::from(rectangle.size.h)) as f64,
    ])
}

fn rectangle_contains(point: Point<f64, Logical>, rectangle: Rectangle<i32, Logical>) -> bool {
    edges(rectangle).is_some_and(|[left, top, right, bottom]| {
        point.x >= left && point.x < right && point.y >= top && point.y < bottom
    })
}

#[derive(Clone, Copy)]
struct Event {
    time: f64,
    group: usize,
    index: usize,
    entering: bool,
    closed: bool,
}

fn add_events(
    events: &mut Vec<Event>,
    start: Point<f64, Logical>,
    delta: Point<f64, Logical>,
    rectangle: Rectangle<i32, Logical>,
    group: usize,
    index: usize,
) {
    let Some([left, top, right, bottom]) = edges(rectangle) else {
        return;
    };
    let (mut first, mut last) = (0.0_f64, 1.0_f64);
    let (mut first_closed, mut last_closed) = (true, true);
    for (origin, movement, low, high) in [
        (start.x, delta.x, left, right),
        (start.y, delta.y, top, bottom),
    ] {
        if movement == 0.0 {
            if origin < low || origin >= high {
                return;
            }
            continue;
        }
        let (enter, leave, enter_closed, leave_closed) = if movement > 0.0 {
            (
                (low - origin) / movement,
                (high - origin) / movement,
                true,
                false,
            )
        } else {
            (
                (high - origin) / movement,
                (low - origin) / movement,
                false,
                true,
            )
        };
        if enter > first {
            first = enter;
            first_closed = enter_closed;
        } else if enter == first {
            first_closed &= enter_closed;
        }
        if leave < last {
            last = leave;
            last_closed = leave_closed;
        } else if leave == last {
            last_closed &= leave_closed;
        }
    }
    if first > last || (first == last && !(first_closed && last_closed)) {
        return;
    }
    events.push(Event {
        time: first,
        group,
        index,
        entering: true,
        closed: first_closed,
    });
    events.push(Event {
        time: last,
        group,
        index,
        entering: false,
        closed: last_closed,
    });
}

fn active_contains(
    active: &[BTreeSet<usize>; 3],
    input: Option<&RegionAttributes>,
    region: Option<&RegionAttributes>,
) -> bool {
    !active[0].is_empty()
        && [input, region]
            .into_iter()
            .enumerate()
            .all(|(group, region)| {
                region.map_or(true, |region| {
                    active[group + 1]
                        .last()
                        .is_some_and(|&index| matches!(region.rects[index].0, RectangleKind::Add))
                })
            })
}

fn before_exit(
    start: Point<f64, Logical>,
    delta: Point<f64, Logical>,
    exit: f64,
    inclusive: bool,
    bounds: Rectangle<i32, Logical>,
    input: Option<&RegionAttributes>,
    region: Option<&RegionAttributes>,
) -> Point<f64, Logical> {
    let at = |time: f64| Point::from((start.x + delta.x * time, start.y + delta.y * time));
    if inclusive {
        let point = at(exit);
        if contains(point, bounds, input, region) {
            return point;
        }
    }
    if exit == 0.0 {
        return start;
    }

    // f64::next_down is newer than our MSRV. Here exit is finite and positive.
    let previous = f64::from_bits(exit.to_bits() - 1);
    let candidate = at(previous);
    if contains(candidate, bounds, input, region) {
        return candidate;
    }

    // Multiplication may round the preceding parameter back onto an excluded
    // edge. Search only the already-proven first connected segment, never a
    // later island, and keep a known-valid point throughout the refinement.
    let (mut low, mut high) = (0.0, exit);
    let mut result = start;
    for _ in 0..64 {
        let middle = (low + high) / 2.0;
        if middle == low || middle == high {
            break;
        }
        let point = at(middle);
        if contains(point, bounds, input, region) {
            low = middle;
            result = point;
        } else {
            high = middle;
        }
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rect(x: i32, y: i32, w: i32, h: i32) -> Rectangle<i32, Logical> {
        Rectangle::new((x, y).into(), (w, h).into())
    }

    fn region(ops: &[(RectangleKind, Rectangle<i32, Logical>)]) -> RegionAttributes {
        RegionAttributes {
            rects: ops.to_vec(),
        }
    }

    #[test]
    fn containment_uses_fractional_half_open_bounds_and_empty_regions() {
        let bounds = rect(-20, -10, 20, 20);
        for (point, expected) in [
            ((-20.0, -10.0), true),
            ((-0.25, 9.75), true),
            ((0.0, 0.0), false),
            ((-1.0, 10.0), false),
            ((-20.25, 0.0), false),
            ((f64::NAN, 0.0), false),
            ((-1.0, f64::INFINITY), false),
        ] {
            assert_eq!(
                contains(point.into(), bounds, None, None),
                expected,
                "{point:?}"
            );
        }
        assert!(!contains(
            (-1.0, 0.0).into(),
            bounds,
            Some(&RegionAttributes::default()),
            None
        ));
        assert!(!contains((0.0, 0.0).into(), rect(0, 0, 0, 10), None, None));
        let mut invalid = rect(0, 0, 10, 10);
        invalid.size.w = -10;
        assert!(!contains((0.0, 0.0).into(), invalid, None, None));
    }

    #[test]
    fn later_adds_restore_only_their_piece_of_a_subtracted_region() {
        let bounds = rect(0, 0, 100, 100);
        let region = region(&[
            (RectangleKind::Add, bounds),
            (RectangleKind::Subtract, rect(40, 0, 20, 100)),
            (RectangleKind::Add, rect(40, 45, 20, 10)),
        ]);
        assert!(!contains((50.0, 20.0).into(), bounds, None, Some(&region)));
        assert!(contains((50.0, 50.0).into(), bounds, None, Some(&region)));
        assert_eq!(
            confine_motion(
                (10.0, 50.0).into(),
                (90.0, 50.0).into(),
                bounds,
                None,
                Some(&region)
            ),
            Some((90.0, 50.0).into())
        );
    }

    #[test]
    fn diagonal_motion_stops_at_first_edge_with_its_path_intersection() {
        let point = confine_motion(
            (10.0, 10.0).into(),
            (150.0, 80.0).into(),
            rect(0, 0, 100, 100),
            None,
            None,
        )
        .unwrap();
        assert!(point.x < 100.0 && point.x > 99.999_999, "{point:?}");
        assert!((point.y - 55.0).abs() < 0.000_001, "{point:?}");
    }

    #[test]
    fn a_large_motion_cannot_cross_a_hole_even_when_its_endpoint_is_inside() {
        let bounds = rect(0, 0, 100, 100);
        let region = region(&[
            (RectangleKind::Add, bounds),
            (RectangleKind::Subtract, rect(40, 0, 20, 100)),
        ]);
        for (input, constraint) in [(None, Some(&region)), (Some(&region), None)] {
            let point = confine_motion(
                (10.0, 50.0).into(),
                (90.0, 50.0).into(),
                bounds,
                input,
                constraint,
            )
            .unwrap();
            assert!(point.x < 40.0 && point.x > 39.999_999, "{point:?}");
            assert_eq!(point.y, 50.0);
        }
    }

    #[test]
    fn disjoint_islands_block_motion_but_touching_rectangles_share_a_seam() {
        let bounds = rect(0, 0, 100, 100);
        for (second_x, expected_x) in [(70, 30.0), (30, 90.0)] {
            let region = region(&[
                (RectangleKind::Add, rect(0, 0, 30, 100)),
                (RectangleKind::Add, rect(second_x, 0, 70, 100)),
            ]);
            let point = confine_motion(
                (10.0, 50.0).into(),
                (90.0, 50.0).into(),
                bounds,
                None,
                Some(&region),
            )
            .unwrap();
            assert!((point.x - expected_x).abs() < 0.000_001, "{point:?}");
            if second_x == 70 {
                assert!(point.x < 30.0);
            }
        }
    }

    #[test]
    fn input_and_constraint_regions_both_limit_the_motion() {
        let bounds = rect(0, 0, 100, 100);
        let input = region(&[(RectangleKind::Add, rect(0, 0, 70, 100))]);
        let constraint = region(&[(RectangleKind::Add, rect(0, 0, 100, 40))]);
        let point = confine_motion(
            (10.0, 10.0).into(),
            (90.0, 90.0).into(),
            bounds,
            Some(&input),
            Some(&constraint),
        )
        .unwrap();
        assert!(point.y < 40.0 && point.y > 39.999_999, "{point:?}");
        assert!((point.x - 40.0).abs() < 0.000_001, "{point:?}");
        assert!(!contains(
            (80.0, 20.0).into(),
            bounds,
            Some(&input),
            Some(&constraint)
        ));
        assert!(!contains(
            (20.0, 50.0).into(),
            bounds,
            Some(&input),
            Some(&constraint)
        ));
    }

    #[test]
    fn inclusive_edges_allow_exact_arrival_and_motion_along_the_edge() {
        let bounds = rect(0, 0, 100, 100);
        assert_eq!(
            confine_motion(
                (10.0, 50.0).into(),
                (-10.0, 50.0).into(),
                bounds,
                None,
                None
            ),
            Some((0.0, 50.0).into())
        );
        assert_eq!(
            confine_motion((0.0, 50.0).into(), (0.0, 75.5).into(), bounds, None, None),
            Some((0.0, 75.5).into())
        );
        assert_eq!(
            confine_motion((0.0, 50.0).into(), (-10.0, 50.0).into(), bounds, None, None),
            Some((0.0, 50.0).into())
        );
    }

    #[test]
    fn touching_a_subtracted_corner_cannot_teleport_past_it() {
        let bounds = rect(0, 0, 20, 20);
        let region = region(&[
            (RectangleKind::Add, bounds),
            (RectangleKind::Subtract, rect(5, 5, 1, 1)),
        ]);
        let point = confine_motion(
            (0.0, 10.0).into(),
            (10.0, 0.0).into(),
            bounds,
            None,
            Some(&region),
        )
        .unwrap();
        assert!(point.x < 5.0 && point.x > 4.999_999, "{point:?}");
        assert!(point.y >= 5.0 && point.y < 5.000_001, "{point:?}");
    }

    #[test]
    fn invalid_samples_and_starts_outside_the_region_do_not_create_motion() {
        let bounds = rect(0, 0, 100, 100);
        assert_eq!(
            confine_motion((-1.0, 10.0).into(), (50.0, 50.0).into(), bounds, None, None),
            None
        );
        assert_eq!(
            confine_motion(
                (10.0, 10.0).into(),
                (f64::INFINITY, 50.0).into(),
                bounds,
                None,
                None
            ),
            None
        );
        assert_eq!(
            confine_motion(
                (10.0, 10.0).into(),
                (50.0, f64::NAN).into(),
                bounds,
                None,
                None
            ),
            None
        );
        assert_eq!(
            confine_motion(
                (10.0, 10.0).into(),
                (50.0, 50.0).into(),
                bounds,
                None,
                Some(&RegionAttributes::default())
            ),
            None
        );
        assert_eq!(
            confine_motion(
                (10.25, 10.5).into(),
                (10.25, 10.5).into(),
                bounds,
                None,
                None
            ),
            Some((10.25, 10.5).into())
        );
    }

    #[test]
    fn rectangle_endpoints_do_not_overflow_i32() {
        let x = i32::MAX - 10;
        let bounds = rect(x, 0, 100, 100);
        let start: Point<f64, Logical> = (f64::from(x) + 5.0, 50.0).into();
        let end: Point<f64, Logical> = (f64::from(x) + 200.0, 50.0).into();
        let point = confine_motion(start, end, bounds, None, None).unwrap();
        assert!(contains(start, bounds, None, None));
        assert!(
            point.x < f64::from(x) + 100.0 && point.x > f64::from(x) + 99.999,
            "{point:?}"
        );
    }

    #[test]
    fn extreme_finite_deltas_and_subpixel_moves_stay_inside() {
        let bounds = rect(-100, -100, 200, 200);
        for end in [
            (f64::MAX, 0.0),
            (-f64::MAX, 0.0),
            (0.0, f64::MAX),
            (0.0, -f64::MAX),
        ] {
            let point = confine_motion((0.0, 0.0).into(), end.into(), bounds, None, None).unwrap();
            assert!(contains(point, bounds, None, None), "{point:?}");
            assert!(point.x.abs().max(point.y.abs()) > 99.999, "{point:?}");
        }
        let start = (f64::from_bits(100.0_f64.to_bits() - 1), 0.0).into();
        let point = confine_motion(start, (f64::MAX, 0.0).into(), bounds, None, None).unwrap();
        assert_eq!(point, start);
        let end = (f64::from_bits(1), 0.0).into();
        assert_eq!(
            confine_motion((0.0, 0.0).into(), end, bounds, None, None),
            Some(end)
        );
    }

    #[test]
    fn convex_interior_fast_path_matches_ordered_sweep() {
        let bounds = rect(-100, -100, 200, 200);
        let full = region(&[(RectangleKind::Add, bounds)]);
        let narrow = region(&[(RectangleKind::Add, rect(-50, -60, 100, 120))]);
        let restored = region(&[
            (RectangleKind::Add, bounds),
            (RectangleKind::Subtract, rect(-20, -100, 40, 200)),
            (RectangleKind::Add, rect(-80, -10, 160, 20)),
        ]);
        let hole = region(&[
            (RectangleKind::Add, bounds),
            (RectangleKind::Subtract, rect(-20, -100, 40, 200)),
        ]);
        let empty = region(&[]);
        let options = [None, Some(&full), Some(&narrow), Some(&restored), Some(&hole), Some(&empty)];
        let mut seed = 0x95a3_24b1_u32;
        let mut coordinate = || {
            seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            f64::from((seed >> 8) % 481) / 2.0 - 120.0
        };
        for input in options {
            for constraint in options {
                for _ in 0..512 {
                    let start: Point<f64, Logical> = (coordinate(), coordinate()).into();
                    let end: Point<f64, Logical> = (coordinate(), coordinate()).into();
                    let expected = if !contains(start, bounds, input, constraint) {
                        None
                    } else if start == end {
                        Some(start)
                    } else {
                        confine_motion_sweep(start, end, end-start, bounds, input, constraint)
                    };
                    assert_eq!(confine_motion(start,end,bounds,input,constraint), expected);
                }
            }
        }
        assert!(segment_in_last_add((-80.0,0.0).into(),(70.0,0.0).into(),Some(&restored)));
        assert!(!segment_in_last_add((-80.0,0.0).into(),(70.0,0.0).into(),Some(&hole)));
        assert!(!segment_in_last_add((0.0,0.0).into(),(0.0,0.0).into(),Some(&empty)));
        assert!(!segment_in_last_add((-80.0,0.0).into(),(80.0,0.0).into(),Some(&restored)));
    }

    #[test]
    #[ignore = "manual release-mode microbenchmark"]
    fn benchmark_convex_interior_motion() {
        use std::{hint::black_box, time::Instant};
        let bounds = rect(0, 0, 1920, 1080);
        let input = region(&[(RectangleKind::Add, bounds)]);
        let constraint = region(&[(RectangleKind::Add, rect(10, 10, 1900, 1060))]);
        let run = |sweep: bool| {
            let begin = Instant::now();
            for i in 0..100_000 {
                let start: Point<f64, Logical> = (f64::from(20 + i % 1800), 100.25).into();
                let end: Point<f64, Logical> = (start.x + 0.25, start.y + 0.5).into();
                let result = if sweep {
                    // The same validity/zero-delta checks as production.
                    if contains(start, bounds, Some(&input), Some(&constraint)) && finite(end) {
                        let delta = end-start;
                        if !finite(delta) { None }
                        else if delta == (0.0,0.0).into() { Some(start) }
                        else { confine_motion_sweep(start,end,delta,bounds,Some(&input),Some(&constraint)) }
                    } else { None }
                } else {
                    confine_motion(start,end,bounds,Some(&input),Some(&constraint))
                };
                assert_eq!(black_box(result), Some(end));
            }
            begin.elapsed()
        };
        for _ in 0..2 { black_box(run(true)); black_box(run(false)); }
        let mut baseline=Vec::new();
        let mut candidate=Vec::new();
        for i in 0..15 {
            if i%2==0 { baseline.push(run(true)); candidate.push(run(false)); }
            else { candidate.push(run(false)); baseline.push(run(true)); }
        }
        baseline.sort_unstable();
        candidate.sort_unstable();
        eprintln!("100k motions: baseline p50={:?} p95={:?}; candidate p50={:?} p95={:?}",
            baseline[7],baseline[14],candidate[7],candidate[14]);
    }
}
