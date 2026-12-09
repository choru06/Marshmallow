// SPDX-License-Identifier: GPL-3.0-or-later
//! Pure geometry and ranking for explicitly accepted snap suggestions.
use smithay::utils::{Logical, Rectangle};
use super::geometry::{snap_rect, GridCell, SizeLimits, SnapSide, SnapZone, ThirdSpan};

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
        Columns(_) => [ThirdSpan::First, ThirdSpan::Middle, ThirdSpan::Last,
            ThirdSpan::FirstTwo, ThirdSpan::LastTwo].into_iter().map(Columns).collect(),
        Rows(_) => [ThirdSpan::First, ThirdSpan::Middle, ThirdSpan::Last,
            ThirdSpan::FirstTwo, ThirdSpan::LastTwo].into_iter().map(Rows).collect(),
        Grid(cell) => {
            let (columns,rows)=cell.dimensions();
            (0..rows).flat_map(|row| (0..columns).filter_map(move |column|
                GridCell::new(column,columns,row,rows).map(Grid))).collect()
        },
        // Fill has no remaining area; viewport slots are owned by a dynamic
        // paging/scrolling layout, not by manually accepted static suggestions.
        Fill | Viewport(_) => Vec::new(),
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
        // Geometry is independent of client limits: a strict snap either
        // accepts the exact region or fails. Validate once per target,
        // including callers supplying a stale or malformed target.
        if snap_rect(usable, side, SizeLimits::default()) != Some(target) {
            continue;
        }
        for candidate in candidates.iter().take(MAX_CANDIDATES) {
            if candidate.limits.clamp(target.size.w, target.size.h) == target.size {
                result.push(Suggestion { window: candidate.window.clone(), side, target, source: candidate.source });
            }
        }
    }
    result
}

/// Cards fit in a bounded grid; tiny regions retain keyboard-only assist.
pub const MAX_CARDS: usize = 6;
pub fn card_rects(target: Rect, count: usize) -> Vec<Rect> {
    if count == 0 || target.size.w < 96 || target.size.h < 80 {
        return Vec::new();
    }
    let columns = (target.size.w / 96).clamp(1, 3) as usize;
    let rows = (target.size.h / 80).clamp(1, 2) as usize;
    let count = count.min(MAX_CARDS).min(columns * rows);
    let columns = columns.min(count);
    let rows = (count + columns - 1) / columns;
    let mut result = Vec::new();
    for i in 0..count {
        let col = (i % columns) as i64;
        let row = (i / columns) as i64;
        let x = i64::from(target.loc.x);
        let y = i64::from(target.loc.y);
        let w = i64::from(target.size.w);
        let h = i64::from(target.size.h);
        let left = x + w * col / columns as i64 + 4;
        let right = x + w * (col + 1) / columns as i64 - 4;
        let top = y + h * row / rows as i64 + 4;
        let bottom = y + h * (row + 1) / rows as i64 - 4;
        let (Ok(x), Ok(y), Ok(w), Ok(h)) = (i32::try_from(left), i32::try_from(top),
            i32::try_from(right-left), i32::try_from(bottom-top)) else { return Vec::new(); };
        result.push(Rect::new((x,y).into(),(w,h).into()));
    }
    result
}
pub fn contains(rect: Rect, point: smithay::utils::Point<f64, Logical>) -> bool {
    let x=point.x-f64::from(rect.loc.x);
    let y=point.y-f64::from(rect.loc.y);
    x>=0.0 && y>=0.0 && x<f64::from(rect.size.w) && y<f64::from(rect.size.h)
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Card<T> {
    pub choice: Suggestion<T>,
    pub rect: Rect,
    pub selected: bool,
}

/// Page around the selected suggestion, never mixing distinct destinations.
pub fn cards<T: Clone + Eq>(choices: &[Suggestion<T>], selected: &Suggestion<T>) -> Vec<Card<T>> {
    let group: Vec<_> = choices.iter().filter(|c| c.side==selected.side && c.target==selected.target).collect();
    let capacity = card_rects(selected.target, group.len()).len();
    if capacity==0 { return Vec::new(); }
    let Some(index)=group.iter().position(|c| *c==selected) else { return Vec::new(); };
    let start=index/capacity*capacity;
    let page=&group[start..(start+capacity).min(group.len())];
    card_rects(selected.target,page.len()).into_iter().zip(page.iter()).map(|(rect,choice)| Card {
        choice:(**choice).clone(), rect, selected:*choice==selected,
    }).collect()
}

/// A captured press owns all subsequent contacts/buttons until released.
#[derive(Debug)]
pub struct Pick<K, T> {
    held: Vec<K>,
    orphaned: Vec<K>,
    card: Option<Card<T>>,
    last_point: Option<smithay::utils::Point<f64,Logical>>,
}
impl<K: Copy + Eq,T> Default for Pick<K,T> {
    fn default() -> Self { Self { held:Vec::new(), orphaned:Vec::new(), card:None, last_point:None } }
}
impl<K: Copy + Eq,T> Pick<K,T> {
    pub fn active(&self)->bool { !self.held.is_empty() }
    pub fn owns(&self,key:K)->bool { self.held.contains(&key) }
    pub fn begin(&mut self,key:K,card:Card<T>,point:smithay::utils::Point<f64,Logical>) {
        self.held.push(key);
        self.card=Some(card);
        self.last_point=Some(point);
    }
    pub fn last_point(&self)->Option<smithay::utils::Point<f64,Logical>> { self.last_point }
    pub fn extra(&mut self,key:K) {
        if !self.held.contains(&key) { self.held.push(key); self.card=None; }
    }
    pub fn motion(&mut self,point:smithay::utils::Point<f64,Logical>) {
        self.last_point=Some(point);
        if self.card.as_ref().is_some_and(|card| !contains(card.rect,point)) { self.card=None; }
    }
    pub fn release(&mut self,key:K)->Option<Card<T>> {
        let index=self.held.iter().position(|k| *k==key)?;
        self.held.remove(index);
        if self.held.is_empty() { self.last_point=None; self.card.take() } else { None }
    }
    pub fn cancel(&mut self) { self.card=None; }
    /// A host focus loss may omit releases. Drain late releases without
    /// trapping the next legitimate press of the same button/slot.
    pub fn abandon(&mut self) {
        for key in self.held.drain(..) {
            if !self.orphaned.contains(&key) { self.orphaned.push(key); }
        }
        self.card=None;
        self.last_point=None;
    }
    pub fn is_orphaned(&self,key:K)->bool { self.orphaned.contains(&key) }
    pub fn forget_orphan(&mut self,key:K)->bool {
        let Some(index)=self.orphaned.iter().position(|k| *k==key) else { return false; };
        self.orphaned.remove(index);
        true
    }
    pub fn reset(&mut self) { self.held.clear(); self.orphaned.clear(); self.card=None; self.last_point=None; }
}

#[cfg(test)]
mod tests {
    use super::*;
    use super::super::geometry::{GridCell, ThirdSpan, viewport_plan};

    #[test]
    fn thirds_offer_exact_complements_without_crossing_the_anchor() {
        use ThirdSpan::*;
        let usable=r(-30,40,1001,701);
        for (anchor,complement,expected) in [
            (SnapSide::Columns(First),SnapSide::Columns(LastTwo),r(303,40,668,701)),
            (SnapSide::Rows(LastTwo),SnapSide::Rows(First),r(-30,40,1001,233)),
        ] {
            let occupied=snap_rect(usable,anchor,SizeLimits::default()).unwrap();
            let targets=vacant(usable,family(anchor,[]),&[occupied]);
            assert_eq!(targets[0],(complement,expected));
            assert!(targets.iter().all(|(_,target)| !overlaps(*target,occupied)));
        }
    }

    #[test]
    fn grid_family_retains_dimensions_and_uses_every_other_cell() {
        let usable=r(-30,40,1001,701);
        let anchor=SnapSide::Grid(GridCell::new(1,3,0,2).unwrap());
        let occupied=snap_rect(usable,anchor,SizeLimits::default()).unwrap();
        let targets=vacant(usable,family(anchor,[]),&[occupied]);
        assert_eq!(targets.len(),5);
        assert_eq!(targets.iter().map(|(_,rect)| i64::from(rect.size.w)*i64::from(rect.size.h)).sum::<i64>()
            + i64::from(occupied.size.w)*i64::from(occupied.size.h),1001*701);
        for row in 0..2 {
            for column in 0..3 {
                let side=SnapSide::Grid(GridCell::new(column,3,row,2).unwrap());
                if side!=anchor { assert!(targets.iter().any(|(target,_)| *target==side)); }
            }
        }
    }

    #[test]
    fn fill_and_dynamic_viewports_offer_no_unrelated_static_slots() {
        assert!(family(SnapSide::Fill,[]).is_empty());
        let plan=viewport_plan(r(0,0,1000,800),&[SizeLimits::default();3],0,2).unwrap();
        for side in plan { assert!(family(side,[]).is_empty()); }
    }
    fn r(x:i32,y:i32,w:i32,h:i32)->Rect { Rect::new((x,y).into(),(w,h).into()) }
    #[test]
    fn cached_target_geometry_preserves_strict_suggestion_order() {
        let mut seed = 0x8765_4321u32;
        let mut random = |n: u32| {
            seed ^= seed << 13;
            seed ^= seed >> 17;
            seed ^= seed << 5;
            (seed % n) as i32
        };
        let sides = [
            SnapSide::Left, SnapSide::Right, SnapSide::Top, SnapSide::Bottom,
            SnapSide::TopLeft, SnapSide::TopRight, SnapSide::BottomLeft, SnapSide::BottomRight,
            SnapSide::Zone(SnapZone::new([123, 234, 7890, 9876]).unwrap()),
            SnapSide::Fill,
            SnapSide::Columns(ThirdSpan::First),
            SnapSide::Columns(ThirdSpan::LastTwo),
            SnapSide::Rows(ThirdSpan::Middle),
            SnapSide::Rows(ThirdSpan::FirstTwo),
            SnapSide::Grid(GridCell::new(1, 3, 0, 2).unwrap()),
        ];
        for case in 0..1000 {
            let usable = r(random(2000)-1000, random(2000)-1000, random(1600), random(1200));
            let mut targets = vacant(usable, sides, &[]);
            // A mismatched target must still be rejected rather than used
            // merely because the client happens to fit its dimensions.
            targets.push((SnapSide::Left, r(12, 34, 56, 78)));
            let candidates: Vec<_> = (0..40).map(|window| Candidate {
                window, source: r(0, 0, 100, 100),
                limits: SizeLimits {
                    min: (random(1000), random(800)).into(),
                    max: (random(1600), random(1200)).into(),
                },
            }).collect();
            let mut expected = Vec::new();
            for &(side, target) in &targets {
                for candidate in candidates.iter().take(MAX_CANDIDATES) {
                    if snap_rect(usable, side, candidate.limits) == Some(target) {
                        expected.push(Suggestion { window: candidate.window, side, target, source: candidate.source });
                    }
                }
            }
            assert_eq!(suggestions(usable, &targets, &candidates), expected, "case {case}");
        }
    }

    #[test]
    fn cards_are_bounded_nonoverlapping_and_page_around_selection() {
        let target=r(-30,40,601,401);
        let choices=(0..9).map(|window| Suggestion {window,side:SnapSide::Right,target,source:r(0,0,300,200)}).collect::<Vec<_>>();
        let first=cards(&choices,&choices[0]);
        assert_eq!(first.len(),6);
        assert!(first[0].selected);
        for (i,card) in first.iter().enumerate() {
            assert!(contains(target,card.rect.loc.to_f64()));
            assert!(first.iter().skip(i+1).all(|other| !overlaps(card.rect,other.rect)));
        }
        let last=cards(&choices,&choices[8]);
        assert_eq!(last.len(),3);
        assert_eq!(last[0].choice.window,6);
        assert!(last[2].selected);
        assert!(card_rects(r(0,0,95,100),3).is_empty());
        assert_eq!(card_rects(r(0,0,100,90),6).len(),1);
    }

    #[test]
    fn press_ownership_cancels_multi_contact_and_outside_motion() {
        let card=Card { choice:Suggestion { window:1,side:SnapSide::Right,target:r(0,0,100,100),source:r(0,0,100,100) },rect:r(4,4,92,92),selected:true };
        let mut pick=Pick::default();
        pick.begin(1,card.clone(),(5.0,5.0).into());
        pick.motion((96.0,50.0).into());
        assert!(pick.release(1).is_none());
        pick.begin(1,card.clone(),(5.0,5.0).into());
        pick.extra(2);
        assert!(pick.release(1).is_none());
        assert!(pick.active());
        assert!(pick.release(2).is_none());
        pick.begin(1,card.clone(),(5.0,5.0).into());
        pick.cancel();
        assert!(pick.active());
        assert!(pick.release(1).is_none());
        pick.begin(1,card.clone(),(5.0,5.0).into());
        pick.motion((5.0,5.0).into());
        assert_eq!(pick.release(1),Some(card));
        assert!(!pick.active());
        pick.begin(1,Card { choice:Suggestion {window:2,side:SnapSide::Left,target:r(0,0,100,100),source:r(0,0,100,100)},rect:r(0,0,100,100),selected:false },(5.0,5.0).into());
        pick.abandon();
        assert!(!pick.active());
        assert!(pick.is_orphaned(1));
        assert!(pick.forget_orphan(1));
        assert!(!pick.forget_orphan(1));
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
