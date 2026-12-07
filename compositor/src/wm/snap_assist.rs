// SPDX-License-Identifier: GPL-3.0-or-later
//! Pure geometry and ranking for explicitly accepted snap suggestions.
use smithay::utils::{Logical, Point, Rectangle};
use super::geometry::{snap_rect, SizeLimits, SnapSide, SnapZone};

pub type Rect = Rectangle<i32, Logical>;
pub const MAX_CANDIDATES: usize = 32;
pub const MAX_CARDS: usize = 4;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Suggestion<T> {
    pub window: T,
    pub side: SnapSide,
    pub target: Rect,
    pub source: Rect,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Card<T> {
    pub suggestion: Suggestion<T>,
    pub rect: Rect,
    pub selected: bool,
}

pub fn contains(rect: Rect, point: Point<f64, Logical>) -> bool {
    let x = point.x - f64::from(rect.loc.x);
    let y = point.y - f64::from(rect.loc.y);
    x >= 0.0 && y >= 0.0 && x < f64::from(rect.size.w) && y < f64::from(rect.size.h)
}

/// The same bounded, half-open card geometry is used by rendering and input.
/// Prefer two columns on wide zones; keep a useful touch target, otherwise
/// reduce the page size (or retain the original keyboard-only outline).
pub fn card_grid(target: Rect, count: usize) -> Vec<Rect> {
    let gap = 8;
    if count == 0 || target.size.w < 112 || target.size.h < 88 {
        return Vec::new();
    }
    let max = count.min(MAX_CARDS);
    for n in (1..=max).rev() {
        let cols = if n > 1 && target.size.w >= 240 { 2 } else { 1 };
        let rows = (n as i32 + cols - 1) / cols;
        let w = (target.size.w - gap * (cols + 1)) / cols;
        let h = (target.size.h - gap * (rows + 1)) / rows;
        if w < 96 || h < 72 { continue; }
        return (0..n).filter_map(|i| {
            let x = target.loc.x.checked_add(gap + (i as i32 % cols) * (w + gap))?;
            let y = target.loc.y.checked_add(gap + (i as i32 / cols) * (h + gap))?;
            Some(Rect::new((x, y).into(), (w, h).into()))
        }).collect();
    }
    Vec::new()
}

pub fn page<T: Clone>(choices: &[Suggestion<T>], selected: usize) -> Vec<Card<T>> {
    let Some(current) = choices.get(selected) else { return Vec::new(); };
    let group: Vec<_> = choices.iter().enumerate()
        .filter(|(_, choice)| choice.side == current.side && choice.target == current.target).collect();
    let Some(index) = group.iter().position(|(i, _)| *i == selected) else { return Vec::new(); };
    let capacity = card_grid(current.target, group.len()).len();
    if capacity == 0 { return Vec::new(); }
    let first = index / capacity * capacity;
    let entries = &group[first..group.len().min(first + capacity)];
    entries.iter().zip(card_grid(current.target, entries.len()))
        .map(|((i, suggestion), rect)| Card { suggestion: (*suggestion).clone(), rect, selected: *i == selected })
        .collect()
}

/// Ownership outlives a canceled suggestion, so an intercepted down can
/// never produce an unmatched up in a client. Multi-button/contact input
/// cancels acceptance but stays owned until the last release.
pub struct SelectionGesture<K, T> {
    owned: Vec<K>,
    selection: Option<T>,
}

impl<K, T> Default for SelectionGesture<K, T> {
    fn default() -> Self { Self { owned: Vec::new(), selection: None } }
}

impl<K: PartialEq, T> SelectionGesture<K, T> {
    pub fn active(&self) -> bool { !self.owned.is_empty() }
    pub fn owns(&self, key: &K) -> bool { self.owned.contains(key) }
    pub fn begin(&mut self, key: K, selection: T) {
        if self.active() { self.extra(key); return; }
        self.owned.push(key);
        self.selection = Some(selection);
    }
    pub fn extra(&mut self, key: K) {
        if !self.owns(&key) { self.owned.push(key); }
        self.selection = None;
    }
    pub fn selection(&self) -> Option<&T> { self.selection.as_ref() }
    pub fn cancel(&mut self) { self.selection = None; }
    pub fn reset(&mut self) { self.owned.clear(); self.cancel(); }
    pub fn release(&mut self, key: &K) -> Option<T> {
        let index = self.owned.iter().position(|owned| owned == key)?;
        self.owned.remove(index);
        if self.active() { self.cancel(); return None; }
        self.selection.take()
    }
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
    fn cards_fit_target_without_overlap_and_tiny_regions_fall_back() {
        for target in [r(-20,40,503,701),r(0,0,180,390),r(0,0,120,90)] {
            let cards=card_grid(target,4);
            assert!(!cards.is_empty());
            for (i, card) in cards.iter().enumerate() {
                assert!(contains(target,card.loc.to_f64()));
                assert!(contains(target,(f64::from(card.loc.x+card.size.w)-0.1,f64::from(card.loc.y+card.size.h)-0.1).into()));
                assert!(card.size.w>=96 && card.size.h>=72);
                assert!(!cards[..i].iter().any(|other| overlaps(*card,*other)));
                assert!(!contains(*card,(f64::from(card.loc.x+card.size.w),f64::from(card.loc.y)).into()));
            }
        }
        assert!(card_grid(r(0,0,100,80),4).is_empty());
    }

    #[test]
    fn page_follows_selected_candidate_and_never_mix_targets() {
        let target=r(0,0,500,500);
        let choices=(0..9).map(|window| Suggestion{window,side:SnapSide::Left,target,source:r(0,0,100,100)}).collect::<Vec<_>>();
        let cards=page(&choices,5);
        assert_eq!(cards.iter().map(|card|card.suggestion.window).collect::<Vec<_>>(),vec![4,5,6,7]);
        assert!(cards[1].selected);
        assert_eq!(page(&choices,8).len(),1);
        assert!(page(&choices,9).is_empty());
    }

    #[test]
    fn owned_releases_survive_cancel_and_multiple_contacts() {
        let mut gesture=SelectionGesture::default();
        gesture.begin(1,"first");
        assert!(gesture.owns(&1));
        gesture.cancel();
        assert!(gesture.active());
        assert_eq!(gesture.release(&1),None);
        assert!(!gesture.active());
        gesture.begin(1,"second");
        gesture.extra(2);
        assert_eq!(gesture.release(&1),None);
        assert!(gesture.owns(&2));
        assert_eq!(gesture.release(&2),None);
        gesture.begin(3,"third");
        assert_eq!(gesture.release(&99),None);
        assert_eq!(gesture.release(&3),Some("third"));
        gesture.begin(4,"last");
        gesture.reset();
        assert!(!gesture.active());
        assert_eq!(gesture.release(&4),None);
    }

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
