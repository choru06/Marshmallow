// SPDX-License-Identifier: GPL-3.0-or-later
//! Placement and geometry rules for floating windows.
//!
//! All coordinates are logical. "Usable area" is the part of an output left
//! after layer-shell exclusive zones (bar, dock) are subtracted.

use smithay::utils::{Logical, Point, Rectangle, Size};

/// Offset between cascaded windows that would otherwise open on top of each other.
pub const CASCADE_STEP: i32 = 32;

/// How much of a window (in each axis) must stay inside the usable area after
/// a move, so it can always be grabbed again.
pub const REACHABLE_MARGIN: i32 = 48;

/// Edges being dragged during an interactive resize.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Edges {
    pub top: bool,
    pub bottom: bool,
    pub left: bool,
    pub right: bool,
}

impl Edges {
    #[cfg(test)]
    pub const BOTTOM_RIGHT: Edges = Edges {
        top: false,
        bottom: true,
        left: false,
        right: true,
    };

    pub fn is_empty(self) -> bool {
        !(self.top || self.bottom || self.left || self.right)
    }
}

/// Shrinks a requested size so it fits inside the usable area.
pub fn fit_size(size: Size<i32, Logical>, usable: Rectangle<i32, Logical>) -> Size<i32, Logical> {
    Size::from((
        size.w.clamp(1, usable.size.w.max(1)),
        size.h.clamp(1, usable.size.h.max(1)),
    ))
}

/// Position for a newly mapped window: centred in the usable area, cascaded
/// when another window already occupies that origin.
pub fn place_new_window(
    usable: Rectangle<i32, Logical>,
    size: Size<i32, Logical>,
    occupied: &[Point<i32, Logical>],
) -> Point<i32, Logical> {
    let size = fit_size(size, usable);
    let centred = Point::from((
        usable.loc.x + (usable.size.w - size.w) / 2,
        usable.loc.y + (usable.size.h - size.h) / 2,
    ));
    let max: Point<i32, Logical> = Point::from((
        usable.loc.x + usable.size.w - size.w,
        usable.loc.y + usable.size.h - size.h,
    ));

    let mut candidate = centred;
    // Bounded so a crowded desktop cannot loop forever.
    for _ in 0..64 {
        if !occupied.contains(&candidate) {
            return candidate;
        }
        candidate = Point::from((candidate.x + CASCADE_STEP, candidate.y + CASCADE_STEP));
        if candidate.x > max.x || candidate.y > max.y {
            // Wrap to the top-left corner of the usable area and keep cascading.
            candidate = usable.loc + Point::from((CASCADE_STEP / 2, CASCADE_STEP / 2));
        }
    }
    centred
}

/// Clamps a window origin so at least [`REACHABLE_MARGIN`] of the window stays
/// inside `area` horizontally and its top edge stays inside vertically (the
/// title bar must never disappear behind the top of the screen).
pub fn keep_reachable(
    origin: Point<i32, Logical>,
    size: Size<i32, Logical>,
    area: Rectangle<i32, Logical>,
) -> Point<i32, Logical> {
    let margin_x = REACHABLE_MARGIN.min(size.w.max(1));
    let margin_y = REACHABLE_MARGIN.min(size.h.max(1));
    let min_x = area.loc.x - size.w + margin_x;
    let max_x = area.loc.x + area.size.w - margin_x;
    let min_y = area.loc.y;
    let max_y = (area.loc.y + area.size.h - margin_y).max(min_y);
    Point::from((origin.x.clamp(min_x, max_x.max(min_x)), origin.y.clamp(min_y, max_y)))
}

/// Size limits from `xdg_toplevel.set_min_size/set_max_size`; zero means unset.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct SizeLimits {
    pub min: Size<i32, Logical>,
    pub max: Size<i32, Logical>,
}

impl SizeLimits {
    fn clamp_axis(value: i32, min: i32, max: i32) -> i32 {
        let min = min.max(1);
        let max = if max <= 0 { i32::MAX } else { max.max(min) };
        value.clamp(min, max)
    }

    /// Takes raw integers because intermediate sizes can be negative, which
    /// Smithay's `Size` does not allow.
    pub fn clamp(&self, width: i32, height: i32) -> Size<i32, Logical> {
        Size::from((
            Self::clamp_axis(width, self.min.w, self.max.w),
            Self::clamp_axis(height, self.min.h, self.max.h),
        ))
    }
}

/// Two complementary halves of the current usable area.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SnapSide {
    Left,
    Right,
}

/// Keep the first floating geometry through any sequence of fixed placements.
#[derive(Debug, Default)]
pub struct PlacementMemory {
    original: Option<Rectangle<i32, Logical>>,
    side: Option<SnapSide>,
}

impl PlacementMemory {
    pub fn side(&self) -> Option<SnapSide> {
        self.side
    }

    pub fn enter(&mut self, current: Option<Rectangle<i32, Logical>>, side: Option<SnapSide>) {
        if self.original.is_none() {
            self.original = current;
        }
        self.side = side;
    }

    pub fn restore(&mut self) -> Option<Rectangle<i32, Logical>> {
        self.side = None;
        self.original.take()
    }
}

/// A strict split: do not overlap the other half or violate client size hints.
/// The right half gets the spare pixel when the width is odd.
pub fn snap_rect(
    usable: Rectangle<i32, Logical>,
    side: SnapSide,
    limits: SizeLimits,
) -> Option<Rectangle<i32, Logical>> {
    if usable.size.w < 2 || usable.size.h < 1 {
        return None;
    }
    let left = usable.size.w / 2;
    let (x, width) = match side {
        SnapSide::Left => (usable.loc.x, left),
        SnapSide::Right => (usable.loc.x + left, usable.size.w - left),
    };
    let size = limits.clamp(width, usable.size.h);
    if size.w != width || size.h != usable.size.h {
        return None;
    }
    Some(Rectangle::new((x, usable.loc.y).into(), size))
}

/// Rectangle produced by dragging `edges` of `initial` by `delta`, keeping the
/// opposite edges fixed and honouring the client's size limits.
pub fn resize_rect(
    initial: Rectangle<i32, Logical>,
    edges: Edges,
    delta: Point<f64, Logical>,
    limits: SizeLimits,
) -> Rectangle<i32, Logical> {
    let dx = delta.x.round() as i32;
    let dy = delta.y.round() as i32;
    let mut width = initial.size.w;
    let mut height = initial.size.h;
    if edges.left {
        width -= dx;
    } else if edges.right {
        width += dx;
    }
    if edges.top {
        height -= dy;
    } else if edges.bottom {
        height += dy;
    }
    let size = limits.clamp(width, height);

    let mut loc = initial.loc;
    if edges.left {
        loc.x = initial.loc.x + initial.size.w - size.w;
    }
    if edges.top {
        loc.y = initial.loc.y + initial.size.h - size.h;
    }
    Rectangle::new(loc, size)
}

/// Origin of a window after its size changed while resizing from the top or
/// left: the opposite edges stay where they were in `initial`.
pub fn anchored_origin(
    initial: Rectangle<i32, Logical>,
    edges: Edges,
    current: Point<i32, Logical>,
    new_size: Size<i32, Logical>,
) -> Point<i32, Logical> {
    let mut loc = current;
    if edges.left {
        loc.x = initial.loc.x + initial.size.w - new_size.w;
    }
    if edges.top {
        loc.y = initial.loc.y + initial.size.h - new_size.h;
    }
    loc
}

/// Edges for a compositor-initiated (Super + right drag) resize: the corner of
/// the window closest to the pointer.
pub fn nearest_corner(rect: Rectangle<i32, Logical>, point: Point<f64, Logical>) -> Edges {
    let centre_x = f64::from(rect.loc.x) + f64::from(rect.size.w) / 2.0;
    let centre_y = f64::from(rect.loc.y) + f64::from(rect.size.h) / 2.0;
    let left = point.x < centre_x;
    let top = point.y < centre_y;
    Edges {
        top,
        bottom: !top,
        left,
        right: !left,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rect(x: i32, y: i32, w: i32, h: i32) -> Rectangle<i32, Logical> {
        Rectangle::new((x, y).into(), (w, h).into())
    }

    #[test]
    fn placement_memory_preserves_original_across_snap_and_maximize() {
        let mut memory = PlacementMemory::default();
        let original = rect(12, 64, 410, 300);
        let left = rect(0, 40, 500, 600);
        let right = rect(500, 40, 500, 600);
        memory.enter(Some(original), Some(SnapSide::Left));
        assert_eq!(memory.side(), Some(SnapSide::Left));
        memory.enter(Some(left), Some(SnapSide::Right));
        assert_eq!(memory.side(), Some(SnapSide::Right));
        memory.enter(Some(right), None);
        assert_eq!(memory.side(), None);
        memory.enter(Some(rect(0, 40, 1000, 600)), Some(SnapSide::Left));
        assert_eq!(memory.restore(), Some(original));
        assert_eq!(memory.side(), None);
        assert_eq!(memory.restore(), None);
    }

    #[test]
    fn placement_memory_starts_a_new_session_after_restore() {
        let mut memory = PlacementMemory::default();
        let first = rect(12, 64, 410, 300);
        let second = rect(100, 200, 520, 310);
        memory.enter(Some(first), Some(SnapSide::Right));
        assert_eq!(memory.restore(), Some(first));
        memory.enter(Some(second), None);
        assert_eq!(memory.restore(), Some(second));
    }

    #[test]
    fn snap_halves_cover_odd_width_and_respect_exclusive_zones() {
        let area = rect(24, 40, 1001, 700);
        let limits = SizeLimits::default();
        assert_eq!(snap_rect(area, SnapSide::Left, limits), Some(rect(24, 40, 500, 700)));
        assert_eq!(snap_rect(area, SnapSide::Right, limits), Some(rect(524, 40, 501, 700)));
    }

    #[test]
    fn snap_rejects_invalid_area_or_incompatible_client_limits() {
        assert_eq!(snap_rect(rect(0, 0, 1, 600), SnapSide::Left, SizeLimits::default()), None);
        assert_eq!(snap_rect(rect(0, 0, 1000, 0), SnapSide::Right, SizeLimits::default()), None);
        let limits = SizeLimits { min: (501, 200).into(), max: (0, 0).into() };
        assert_eq!(snap_rect(rect(0, 0, 1000, 600), SnapSide::Left, limits), None);
        let limits = SizeLimits { min: (100, 100).into(), max: (0, 500).into() };
        assert_eq!(snap_rect(rect(0, 0, 1000, 600), SnapSide::Right, limits), None);
    }

    #[test]
    fn snap_recomputes_after_output_resize() {
        let limits = SizeLimits::default();
        assert_eq!(snap_rect(rect(-20, 30, 800, 500), SnapSide::Right, limits), Some(rect(380, 30, 400, 500)));
        assert_eq!(snap_rect(rect(-20, 60, 1200, 900), SnapSide::Right, limits), Some(rect(580, 60, 600, 900)));
    }

    #[test]
    fn new_window_is_centred_in_usable_area() {
        let usable = rect(0, 40, 1000, 600);
        assert_eq!(
            place_new_window(usable, (400, 200).into(), &[]),
            Point::from((300, 240))
        );
    }

    #[test]
    fn new_window_cascades_when_origin_is_taken() {
        let usable = rect(0, 0, 1000, 600);
        let first = place_new_window(usable, (400, 200).into(), &[]);
        let second = place_new_window(usable, (400, 200).into(), &[first]);
        assert_eq!(second, first + Point::from((CASCADE_STEP, CASCADE_STEP)));
    }

    #[test]
    fn cascade_wraps_inside_usable_area() {
        let usable = rect(0, 0, 500, 300);
        let size = (400, 200).into();
        let mut occupied = Vec::new();
        for _ in 0..10 {
            let next = place_new_window(usable, size, &occupied);
            occupied.push(next);
        }
        assert!(occupied
            .iter()
            .all(|p| p.x >= 0 && p.y >= 0 && p.x + 400 <= 500 && p.y + 200 <= 300));
    }

    #[test]
    fn oversized_window_is_placed_at_usable_origin() {
        let usable = rect(10, 40, 800, 500);
        assert_eq!(
            place_new_window(usable, (2000, 2000).into(), &[]),
            Point::from((10, 40))
        );
    }

    #[test]
    fn fit_size_shrinks_to_usable_area() {
        assert_eq!(
            fit_size((2000, 100).into(), rect(0, 0, 800, 600)),
            Size::from((800, 100))
        );
    }

    #[test]
    fn keep_reachable_prevents_title_bar_above_usable_area() {
        let area = rect(0, 40, 1000, 600);
        assert_eq!(
            keep_reachable((100, -300).into(), (400, 300).into(), area).y,
            40
        );
    }

    #[test]
    fn keep_reachable_leaves_margin_on_the_right() {
        let area = rect(0, 0, 1000, 600);
        let origin = keep_reachable((5000, 10).into(), (400, 300).into(), area);
        assert_eq!(origin.x, 1000 - REACHABLE_MARGIN);
    }

    #[test]
    fn keep_reachable_allows_partial_offscreen_on_the_left() {
        let area = rect(0, 0, 1000, 600);
        let origin = keep_reachable((-5000, 10).into(), (400, 300).into(), area);
        assert_eq!(origin.x, -400 + REACHABLE_MARGIN);
    }

    #[test]
    fn resize_from_bottom_right_grows_size_only() {
        let result = resize_rect(
            rect(100, 100, 300, 200),
            Edges::BOTTOM_RIGHT,
            (50.0, 20.0).into(),
            SizeLimits::default(),
        );
        assert_eq!(result, rect(100, 100, 350, 220));
    }

    #[test]
    fn resize_from_top_left_keeps_bottom_right_fixed() {
        let edges = Edges {
            top: true,
            left: true,
            ..Edges::default()
        };
        let result = resize_rect(
            rect(100, 100, 300, 200),
            edges,
            (-50.0, -20.0).into(),
            SizeLimits::default(),
        );
        assert_eq!(result, rect(50, 80, 350, 220));
    }

    #[test]
    fn resize_respects_min_size_and_keeps_anchor() {
        let edges = Edges {
            left: true,
            ..Edges::default()
        };
        let limits = SizeLimits {
            min: (250, 0).into(),
            max: (0, 0).into(),
        };
        let result = resize_rect(rect(100, 100, 300, 200), edges, (200.0, 0.0).into(), limits);
        assert_eq!(result, rect(150, 100, 250, 200));
    }

    #[test]
    fn resize_respects_max_size() {
        let limits = SizeLimits {
            min: (0, 0).into(),
            max: (320, 210).into(),
        };
        let result = resize_rect(
            rect(0, 0, 300, 200),
            Edges::BOTTOM_RIGHT,
            (500.0, 500.0).into(),
            limits,
        );
        assert_eq!(result.size, Size::from((320, 210)));
    }

    #[test]
    fn size_never_collapses_below_one_pixel() {
        let result = resize_rect(
            rect(0, 0, 30, 20),
            Edges::BOTTOM_RIGHT,
            (-500.0, -500.0).into(),
            SizeLimits::default(),
        );
        assert_eq!(result.size, Size::from((1, 1)));
    }

    #[test]
    fn anchored_origin_moves_left_edge_with_final_size() {
        let edges = Edges {
            left: true,
            ..Edges::default()
        };
        let initial = rect(100, 100, 300, 200);
        assert_eq!(
            anchored_origin(initial, edges, (100, 100).into(), (280, 200).into()),
            Point::from((120, 100))
        );
    }

    #[test]
    fn nearest_corner_picks_quadrant() {
        let edges = nearest_corner(rect(0, 0, 100, 100), (10.0, 90.0).into());
        assert_eq!(
            edges,
            Edges {
                top: false,
                bottom: true,
                left: true,
                right: false
            }
        );
    }
}
