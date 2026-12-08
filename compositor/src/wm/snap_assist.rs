// SPDX-License-Identifier: GPL-3.0-or-later
//! Pure geometry and ranking for explicitly accepted snap suggestions.
use smithay::utils::{Logical, Rectangle};
use super::geometry::{snap_rect, SizeLimits, SnapSide, SnapZone};

pub type Rect = Rectangle<i32, Logical>;
pub const MAX_CANDIDATES: usize = 32;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Suggestion<T> {
    pub window: T,
    pub side: SnapSide,
    pub target: Rect,
    pub source: Rect,
}

pub struct Candidate<T> {
    pub window: T,
    pub source: Rect,
    pub limits: SizeLimits,
}

/// Strict positive-area intersection. Widen arithmetic for signed origins.
pub fn overlaps(a: Rect, b: Rect) -> bool {
    let intersects = |x: i32, w: i32, y: i32, h: i32| {
        w > 0 && h > 0 && i64::from(x) < i64::from(y) + i64::from(h)
            && i64::from(y) < i64::from(x) + i64::from(w)
    };
    intersects(a.loc.x, a.size.w, b.loc.x, b.size.w)
        && intersects(a.loc.y, a.size.h, b.loc.y, b.size.h)
}

/// Same family as the anchor; custom profiles must not invent new zones.
pub fn family(anchor: SnapSide, custom: impl IntoIterator<Item = SnapZone>) -> Vec<SnapSide> {
    use SnapSide::*;
    match anchor {
        Left | Right => vec![Left, Right],
        Top | Bottom => vec![Top, Bottom],
        TopLeft | TopRight | BottomLeft | BottomRight => vec![TopLeft, TopRight, BottomLeft, BottomRight],
        Zone(_) => custom.into_iter().take(32).map(Zone).collect(),
    }
}

/// A fixed placement reserves its requested geometry even before client ACK.
/// Adjacent edges are not overlaps; duplicate geometry is considered once.
pub fn vacant(usable: Rect, sides: impl IntoIterator<Item = SnapSide>, occupied: &[Rect]) -> Vec<(SnapSide, Rect)> {
    let mut targets = Vec::new();
    for side in sides {
        let Some(rect) = snap_rect(usable, side, SizeLimits::default()) else { continue; };
        if occupied.iter().any(|other| overlaps(rect, *other))
            || targets.iter().any(|(_, other)| *other == rect) {
            continue;
        }
        targets.push((side, rect));
    }
    // Largest available region first; stable sorting retains family order on ties.
    targets.sort_by_key(|(_, rect)| std::cmp::Reverse(i64::from(rect.size.w) * i64::from(rect.size.h)));
    targets
}

/// Candidate order is the caller's top-to-bottom stacking order; target
/// order is stable. No auto-movement and no mutation during ranking.
pub fn suggestions<T: Clone>(usable: Rect, targets: &[(SnapSide, Rect)], candidates: &[Candidate<T>]) -> Vec<Suggestion<T>> {
    let mut result = Vec::new();
    for &(side, target) in targets {
        for candidate in candidates.iter().take(MAX_CANDIDATES) {
            if snap_rect(usable, side, candidate.limits) == Some(target) {
                result.push(Suggestion { window: candidate.window.clone(), side, target, source: candidate.source });
            }
        }
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    fn r(x:i32,y:i32,w:i32,h:i32)->Rect { Rect::new((x,y).into(),(w,h).into()) }
    #[test]
    fn adjacent_regions_do_not_intersect_and_overlap_is_reserved() {
        let usable=r(-20,40,1001,701);
        let left=r(-20,40,500,701);
        assert!(!overlaps(left,r(480,40,501,701)));
        assert!(overlaps(left,r(479,40,501,701)));
        assert_eq!(vacant(usable,family(SnapSide::Left,[]),&[left]),
            vec![(SnapSide::Right,r(480,40,501,701))]);
        assert!(vacant(usable,family(SnapSide::Left,[]),&[left,r(480,40,501,701)]).is_empty());
    }
    #[test]
    fn custom_regions_exclude_overlap_and_deduplicate_and_prefer_largest() {
        let usable=r(0,0,1000,800);
        let z=|b| SnapZone::new(b).unwrap();
        let left=z([0,0,6000,10000]);
        let small=z([6000,0,10000,2500]);
        let large=z([6000,2500,10000,10000]);
        let overlap=z([5000,0,10000,10000]);
        let targets=vacant(usable,family(SnapSide::Zone(left),[small,large,small,overlap]),&[r(0,0,600,800)]);
        assert_eq!(targets,vec![(SnapSide::Zone(large),r(600,200,400,600)),(SnapSide::Zone(small),r(600,0,400,200))]);
    }
    #[test]
    fn ranking_skips_incompatible_candidates_and_keeps_stacking_order() {
        let usable=r(0,0,1000,800);
        let targets=vacant(usable,family(SnapSide::Left,[]),&[r(0,0,500,800)]);
        let candidates=[
            Candidate{window:1,source:r(10,10,100,100),limits:SizeLimits{min:(501,0).into(),max:(0,0).into()}},
            Candidate{window:2,source:r(20,20,100,100),limits:SizeLimits::default()},
            Candidate{window:3,source:r(30,30,100,100),limits:SizeLimits::default()},
        ];
        let ranked=suggestions(usable,&targets,&candidates);
        assert_eq!(ranked.iter().map(|s|s.window).collect::<Vec<_>>(),vec![2,3]);
        assert_eq!(ranked[0].target,r(500,0,500,800));
        assert_eq!(ranked[0].source,r(20,20,100,100));
    }
    #[test]
    fn quadrants_and_bounded_candidate_count() {
        let usable=r(0,0,1000,800);
        let targets=vacant(usable,family(SnapSide::TopLeft,[]),&[r(0,0,500,400),r(500,0,500,400)]);
        assert_eq!(targets.iter().map(|(s,_)|*s).collect::<Vec<_>>(),vec![SnapSide::BottomLeft,SnapSide::BottomRight]);
        let candidates=(0..64).map(|window| Candidate{window,source:r(0,0,100,100),limits:SizeLimits::default()}).collect::<Vec<_>>();
        assert_eq!(suggestions(usable,&targets,&candidates).len(),2*MAX_CANDIDATES);
    }
}
