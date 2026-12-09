// SPDX-License-Identifier: GPL-3.0-or-later
//! Size-preserving magnetic alignment for floating pointer moves.

use smithay::utils::{Logical, Point, Rectangle, Size};

#[derive(Clone, Copy)]
struct Bounds {
    x: i64,
    y: i64,
    w: i64,
    h: i64,
}

impl Bounds {
    fn new(rect: Rectangle<i32, Logical>) -> Option<Self> {
        (rect.size.w > 0 && rect.size.h > 0).then_some(Self {
            x: i64::from(rect.loc.x), y: i64::from(rect.loc.y),
            w: i64::from(rect.size.w), h: i64::from(rect.size.h),
        })
    }

    fn axes(self, vertical: bool) -> (i64, i64, i64, i64) {
        if vertical { (self.y, self.h, self.x, self.w) }
        else { (self.x, self.w, self.y, self.h) }
    }
}

/// Return the nearest legal alignment on each axis. All candidates use the
/// unmodified desired position so X/Y selection is order-independent.
/// Ties prefer work-area edges, then adjoining edges, same edges and centers.
/// A peer must overlap on the orthogonal axis within the usable area.
/// Nothing is latched: moving the raw pointer outside the threshold releases
/// attraction immediately, without accumulating offsets across motion events.
pub fn magnetic_origin(
    wanted: Point<i32, Logical>,
    size: Size<i32, Logical>,
    area: Rectangle<i32, Logical>,
    peers: &[Rectangle<i32, Logical>],
    distance: u8,
) -> Point<i32, Logical> {
    if distance == 0 { return wanted; }
    let Some(moving) = Bounds::new(Rectangle::new(wanted, size)) else { return wanted; };
    let Some(area) = Bounds::new(area) else { return wanted; };
    let axis = |vertical: bool| {
        let (pos, extent, cross, cross_extent) = moving.axes(vertical);
        let (start, length, cross_start, cross_length) = area.axes(vertical);
        let end = start + length;
        // Match the existing reachability policy; never attract to a
        // coordinate that keep_reachable would subsequently undo.
        let margin = extent.min(length).min(i64::from(super::geometry::REACHABLE_MARGIN));
        let low = if vertical { start } else { start - extent + margin };
        let high = (end - margin).max(low);
        let mut best: Option<(i64, u8, i64)> = None;
        let mut offer = |candidate: i64, priority: u8| {
            let delta = (candidate - pos).abs();
            if delta > i64::from(distance) || candidate < low || candidate > high
                || i32::try_from(candidate).is_err() || i32::try_from(candidate + extent).is_err()
            { return false; }
            let score = (delta, priority, candidate);
            if best.map_or(true, |old| score < old) { best = Some(score); }
            // An exact legal alignment cannot be improved: every other
            // zero-distance candidate has the very same origin.
            delta == 0
        };
        if offer(start, 0) || offer(end - extent, 0) {
            return pos as i32;
        }
        for &peer in peers {
            let Some(peer) = Bounds::new(peer) else { continue; };
            let (p, len, q, qlen) = peer.axes(vertical);
            // All five peer origins (including center) lie in this interval.
            // If it misses the attraction band, none can win even before
            // orthogonal overlap or candidate edge validation.
            let reach = i64::from(distance);
            if pos + reach < p - extent || pos - reach > p + len
                || p >= end || p + len <= start
                || cross.max(q).max(cross_start) >= (cross + cross_extent).min(q + qlen).min(cross_start + cross_length)
            { continue; }
            // Ignore an offscreen edge/center instead of inventing a clipped edge.
            for (edge, offset, priority) in [(p, extent, 1), (p + len, 0, 1), (p, 0, 2), (p + len, extent, 2)] {
                if (start..=end).contains(&edge) && offer(edge - offset, priority) {
                    return pos as i32;
                }
            }
            // Align integer centers using the floor convention for odd sizes.
            let center = p + len / 2;
            if (start..=end).contains(&center) && offer(center - extent / 2, 3) {
                return pos as i32;
            }
        }
        best.map_or(pos as i32, |(_, _, value)| value as i32)
    };
    (axis(false), axis(true)).into()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rect(x: i32, y: i32, w: i32, h: i32) -> Rectangle<i32, Logical> {
        Rectangle::new((x, y).into(), (w, h).into())
    }

    fn align(x: i32, y: i32, peers: &[Rectangle<i32, Logical>]) -> Point<i32, Logical> {
        magnetic_origin((x,y).into(), (100,100).into(), rect(0,40,800,560), peers, 12)
    }

    fn reference_magnetic_origin(
        wanted: Point<i32, Logical>,
        size: Size<i32, Logical>,
        area: Rectangle<i32, Logical>,
        peers: &[Rectangle<i32, Logical>],
        distance: u8,
    ) -> Point<i32, Logical> {
        if distance == 0 { return wanted; }
        let Some(moving) = Bounds::new(Rectangle::new(wanted, size)) else { return wanted; };
        let Some(area) = Bounds::new(area) else { return wanted; };
        let axis = |vertical: bool| {
            let (pos, extent, cross, cross_extent) = moving.axes(vertical);
            let (start, length, cross_start, cross_length) = area.axes(vertical);
            let end = start + length;
            // Match the existing reachability policy; never attract to a
            // coordinate that keep_reachable would subsequently undo.
            let margin = extent.min(length).min(i64::from(crate::wm::geometry::REACHABLE_MARGIN));
            let low = if vertical { start } else { start - extent + margin };
            let high = (end - margin).max(low);
            let mut best: Option<(i64, u8, i64)> = None;
            let mut offer = |candidate: i64, priority: u8| {
                let delta = (candidate - pos).abs();
                if delta > i64::from(distance) || candidate < low || candidate > high
                    || i32::try_from(candidate).is_err() || i32::try_from(candidate + extent).is_err()
                { return; }
                let score = (delta, priority, candidate);
                if best.map_or(true, |old| score < old) { best = Some(score); }
            };
            offer(start, 0);
            offer(end - extent, 0);
            for &peer in peers {
                let Some(peer) = Bounds::new(peer) else { continue; };
                let (p, len, q, qlen) = peer.axes(vertical);
                if cross.max(q).max(cross_start) >= (cross + cross_extent).min(q + qlen).min(cross_start + cross_length)
                    || p >= end || p + len <= start
                { continue; }
                // Ignore an offscreen edge/center instead of inventing a clipped edge.
                for (edge, offset, priority) in [(p, extent, 1), (p + len, 0, 1), (p, 0, 2), (p + len, extent, 2)] {
                    if (start..=end).contains(&edge) { offer(edge - offset, priority); }
                }
                // Align integer centers using the floor convention for odd sizes.
                let center = p + len / 2;
                if (start..=end).contains(&center) { offer(center - extent / 2, 3); }
            }
            best.map_or(pos as i32, |(_, _, value)| value as i32)
        };
        (axis(false), axis(true)).into()
    }

    #[test]
    fn pruned_magnet_matches_unpruned_reference() {
        let mut seed = 0x9d7a_211fu32;
        let mut random = |n: u32| {
            seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
            (seed % n) as i32
        };
        for case in 0..4000 {
            let area = rect(random(2000)-1000, random(2000)-1000, 1+random(1800), 1+random(1200));
            let size = (random(1800),random(1200)).into();
            let wanted = (random(3000)-1500,random(3000)-1500).into();
            let peers: Vec<_> = (0..random(50)).map(|_| {
                rect(random(3000)-1500,random(3000)-1500,random(1000),random(1000))
            }).collect();
            let distance = random(256) as u8;
            assert_eq!(magnetic_origin(wanted,size,area,&peers,distance),
                reference_magnetic_origin(wanted,size,area,&peers,distance), "case {case}");
        }
        for origin in [i32::MIN, i32::MIN+100, i32::MAX-100, i32::MAX] {
            let area = rect(origin, -40, 800, 700);
            let peers = [rect(origin, 0, 150, 200), rect(origin.saturating_add(10), 50, 19, 61)];
            let wanted = (origin, 40).into();
            let size = (101, 99).into();
            assert_eq!(magnetic_origin(wanted,size,area,&peers,12),
                reference_magnetic_origin(wanted,size,area,&peers,12));
        }
    }

    #[test]
    fn work_area_edges_respect_panel_and_window_size() {
        assert_eq!(align(8,48,&[]), (0,40).into());
        assert_eq!(align(693,491,&[]), (700,500).into());
        assert_eq!(align(13,53,&[]), (13,53).into());
    }

    #[test]
    fn adjacent_and_matching_peer_edges_are_size_preserving() {
        let peers = [rect(300,200,150,160)];
        assert_eq!(align(194,205,&peers), (200,205).into());
        assert_eq!(align(456,205,&peers), (450,205).into());
        assert_eq!(align(306,205,&peers), (300,200).into());
    }

    #[test]
    fn centers_align_even_for_odd_sizes() {
        let peers = [rect(300,200,151,201)];
        assert_eq!(align(320,251,&peers), (325,250).into());
    }

    #[test]
    fn distant_or_offscreen_peers_do_not_attract() {
        assert_eq!(align(194,70,&[rect(300,400,150,100)]), (194,70).into());
        assert_eq!(align(194,70,&[rect(300,-200,150,100)]), (194,70).into());
    }

    #[test]
    fn raw_pointer_releases_without_accumulating_offsets() {
        let peers = [rect(300,200,150,160)];
        assert_eq!(align(194,205,&peers).x, 200);
        assert_eq!(align(185,205,&peers).x, 185);
        assert_eq!(align(207,205,&peers).x, 200);
    }

    #[test]
    fn candidate_order_does_not_change_ties() {
        let a = rect(300,200,100,100);
        let b = rect(320,200,100,100);
        assert_eq!(align(210,205,&[a,b]), align(210,205,&[b,a]));
        assert_eq!(align(210,205,&[a,b]).x, 200);
    }

    #[test]
    fn tiny_work_areas_use_the_same_reachable_margin_as_floating_moves() {
        use super::super::geometry::keep_reachable;
        // A large floating window can still align both horizontal edges of
        // a tiny usable strip; its top edge remains inside vertically.
        for width in [1, 12, 20, 47, 48, 49] {
            for height in [1, 12, 47, 48, 49] {
                let area = rect(-20, 40, width, height);
                let size = (100, 100).into();
                let left = (-20, 40).into();
                let right = (-20 + width - 100, 40).into();
                for (wanted, target) in [
                    ((-21, 41).into(), left),
                    ((-20 + width - 99, 41).into(), right),
                ] {
                    let aligned = magnetic_origin(wanted, size, area, &[], 12);
                    assert_eq!(aligned, target);
                    assert_eq!(keep_reachable(aligned, size, area), aligned);
                }
            }
        }
    }

    #[test]
    fn zero_distance_empty_rectangles_and_large_coordinates_are_safe() {
        let area = rect(-20,40,800,560);
        assert_eq!(magnetic_origin((-13,45).into(), (100,100).into(), area, &[], 0), (-13,45).into());
        assert_eq!(magnetic_origin((-13,45).into(), (0,100).into(), area, &[], 12), (-13,45).into());
        let extreme = rect(i32::MAX - 10,0,100,100);
        assert_eq!(magnetic_origin((i32::MAX - 15,0).into(), (1,1).into(), extreme, &[], 12).x, i32::MAX - 10);
    }
}
