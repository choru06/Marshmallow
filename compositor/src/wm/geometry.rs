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

/// Fixed placement of an existing floating window without changing its size.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FloatingAnchor {
    TopLeft,
    Top,
    TopRight,
    Left,
    Center,
    Right,
    BottomLeft,
    Bottom,
    BottomRight,
}

/// Position a window inside the usable area. On an oversized axis, anchor
/// to the leading edge so its title bar and left edge remain accessible.
/// No valid position exists for an empty work area or an empty window.
pub fn floating_anchor_origin(
    usable: Rectangle<i32, Logical>,
    size: Size<i32, Logical>,
    anchor: FloatingAnchor,
) -> Option<Point<i32, Logical>> {
    use FloatingAnchor::*;
    if usable.size.w <= 0 || usable.size.h <= 0 || size.w <= 0 || size.h <= 0 {
        return None;
    }
    let spare_x = (usable.size.w - size.w).max(0);
    let spare_y = (usable.size.h - size.h).max(0);
    let x = match anchor {
        TopLeft | Left | BottomLeft => 0,
        Top | Center | Bottom => spare_x / 2,
        TopRight | Right | BottomRight => spare_x,
    };
    let y = match anchor {
        TopLeft | Top | TopRight => 0,
        Left | Center | Right => spare_y / 2,
        BottomLeft | Bottom | BottomRight => spare_y,
    };
    Some(Point::from((
        usable.loc.x.saturating_add(x),
        usable.loc.y.saturating_add(y),
    )))
}

/// Position for a newly mapped window: centred in the usable area, cascaded
/// when another window already occupies that origin.
pub fn place_new_window(
    usable: Rectangle<i32, Logical>,
    size: Size<i32, Logical>,
    occupied: &[Point<i32, Logical>],
) -> Point<i32, Logical> {
    if usable.size.w <= 0 || usable.size.h <= 0 {
        return usable.loc;
    }
    let size = fit_size(size, usable);
    let centred = Point::from((
        usable.loc.x.saturating_add((usable.size.w - size.w) / 2),
        usable.loc.y.saturating_add((usable.size.h - size.h) / 2),
    ));
    let max: Point<i32, Logical> = Point::from((
        usable.loc.x.saturating_add(usable.size.w - size.w),
        usable.loc.y.saturating_add(usable.size.h - size.h),
    ));

    // Keep the usual first launch allocation-free.
    if !occupied.contains(&centred) {
        return centred;
    }
    // Every search below probes distinct legal origins. By pigeonhole, any
    // sequence of `occupied.len() + 1` distinct origins contains a free one,
    // so each phase is bounded by the number of open windows instead of a
    // fixed wrap count and cannot cycle on narrow or crowded work areas.
    let taken: std::collections::HashSet<(i32, i32)> =
        occupied.iter().map(|p| (p.x, p.y)).collect();
    let budget = taken.len().saturating_add(1);
    let free = |p: Point<i32, Logical>| !taken.contains(&(p.x, p.y));

    // Preserve the historic diagonal cascade (from the centre, then from the
    // top-left wrap point) until it reaches the far edge.
    let wrap = Point::from((
        usable.loc.x.saturating_add(CASCADE_STEP / 2).min(max.x),
        usable.loc.y.saturating_add(CASCADE_STEP / 2).min(max.y),
    ));
    for start in [centred, wrap] {
        let mut p = start;
        for _ in 0..budget {
            if free(p) {
                return p;
            }
            let (Some(x), Some(y)) = (p.x.checked_add(CASCADE_STEP), p.y.checked_add(CASCADE_STEP)) else {
                break;
            };
            if x > max.x || y > max.y {
                break;
            }
            p = Point::from((x, y));
        }
    }

    // A single diagonal cannot cover a narrow or crowded work area. Prefer
    // visibly spaced origins, including both edges and the centre lines,
    // before using single-pixel offsets in very tight layouts.
    let axis = |lo: i32, hi: i32, mid: i32| {
        let mut values = vec![lo, hi, mid];
        for step in 0..budget {
            let value = i64::from(lo) + step as i64 * i64::from(CASCADE_STEP);
            if value > i64::from(hi) {
                break;
            }
            values.push(value as i32);
        }
        values.sort_unstable();
        values.dedup();
        values
    };
    let xs = axis(usable.loc.x, max.x, centred.x);
    let ys = axis(usable.loc.y, max.y, centred.y);
    let lattice = ys.iter().flat_map(|&y| xs.iter().map(move |&x| Point::from((x, y))));
    if let Some(found) = lattice.take(budget).find(|&p| free(p)) {
        return found;
    }

    // Single-pixel row-major scan of the whole legal domain. The first
    // `budget` distinct origins contain a free one whenever one exists.
    let span_x = i64::from(max.x) - i64::from(usable.loc.x);
    let span_y = i64::from(max.y) - i64::from(usable.loc.y);
    let columns = span_x + 1;
    let cells = columns.saturating_mul(span_y + 1);
    let limit = i64::try_from(budget).unwrap_or(i64::MAX).min(cells);
    for index in 0..limit {
        let x = i64::from(usable.loc.x) + index % columns;
        let y = i64::from(usable.loc.y) + index / columns;
        let point = Point::from((x as i32, y as i32));
        if free(point) {
            return point;
        }
    }
    // Every representable origin is occupied; overlap is unavoidable.
    centred
}


/// Only the topmost eligible windows participate in launch placement. This
/// bounds the candidate grid independently of the number of client surfaces.
pub const SMART_PLACEMENT_LIMIT: usize = 32;

/// Half-open logical rectangle with widened edges. Avoid overflow when a
/// window is partly offscreen or a client reports a very large geometry.
#[derive(Clone, Copy)]
struct PlacementBounds {
    left: i64,
    top: i64,
    right: i64,
    bottom: i64,
}

impl PlacementBounds {
    fn from_rect(rect: Rectangle<i32, Logical>) -> Option<Self> {
        if rect.size.w <= 0 || rect.size.h <= 0 {
            return None;
        }
        let left = i64::from(rect.loc.x);
        let top = i64::from(rect.loc.y);
        Some(Self {
            left,
            top,
            right: left + i64::from(rect.size.w),
            bottom: top + i64::from(rect.size.h),
        })
    }

    fn intersection(self, other: Self) -> Option<Self> {
        let result = Self {
            left: self.left.max(other.left),
            top: self.top.max(other.top),
            right: self.right.min(other.right),
            bottom: self.bottom.min(other.bottom),
        };
        (result.right > result.left && result.bottom > result.top).then_some(result)
    }

    fn overlap(self, other: Self) -> i128 {
        self.intersection(other).map_or(0, |r| {
            i128::from(r.right - r.left) * i128::from(r.bottom - r.top)
        })
    }

    fn top_strip(self) -> Self {
        Self { bottom: self.bottom.min(self.top + i64::from(REACHABLE_MARGIN)), ..self }
    }
}

/// Work-area and fitted footprint for a new window. Fitting is used only for
/// placement: we never ask an app to resize just to find a position.
fn placement_domain(
    usable: Rectangle<i32, Logical>,
    size: Size<i32, Logical>,
) -> Option<(PlacementBounds, i64, i64)> {
    let area = PlacementBounds::from_rect(usable)?;
    if size.w <= 0 || size.h <= 0 {
        return None;
    }
    let width = i64::from(size.w.min(usable.size.w));
    let height = i64::from(size.h.min(usable.size.h));
    Some((area, width, height))
}

fn clamp_origin(area: PlacementBounds, width: i64, height: i64, x: i64, y: i64) -> (i64, i64) {
    (
        x.clamp(area.left, (area.right - width).min(i64::from(i32::MAX))),
        y.clamp(area.top, (area.bottom - height).min(i64::from(i32::MAX))),
    )
}

/// Centre a transient dialog over its parent's visible portion. A parent
/// entirely outside the work area is not a useful anchor.
pub fn smart_dialog_origin(
    usable: Rectangle<i32, Logical>,
    size: Size<i32, Logical>,
    parent: Rectangle<i32, Logical>,
) -> Option<Point<i32, Logical>> {
    let (area, width, height) = placement_domain(usable, size)?;
    let parent = PlacementBounds::from_rect(parent)?.intersection(area)?;
    let (x, y) = clamp_origin(
        area, width, height,
        parent.left + (parent.right - parent.left - width).div_euclid(2),
        parent.top + (parent.bottom - parent.top - height).div_euclid(2),
    );
    Some(Point::from((x as i32, y as i32)))
}

/// Launch without needlessly obscuring existing windows. Candidate origins
/// are the work-area bounds, centre, and every edge-aligned position where
/// the overlap cost changes slope. Between these edges the total overlap is
/// bilinear, so a minimum exists at a candidate grid vertex. We minimize the
/// sum of per-window covered area (not the union), then avoid covering top
/// strips and stacking at identical origins. Ties prefer the work-area
/// centre, then top/left, for stable results without random placement.
///
/// Occupied rectangles are ordered topmost first by the caller.
pub fn smart_place_new_window(
    usable: Rectangle<i32, Logical>,
    size: Size<i32, Logical>,
    occupied: &[Rectangle<i32, Logical>],
) -> Point<i32, Logical> {
    let Some((area, width, height)) = placement_domain(usable, size) else {
        return usable.loc;
    };
    let (center_x, center_y) = clamp_origin(
        area, width, height,
        area.left + (area.right - area.left - width) / 2,
        area.top + (area.bottom - area.top - height) / 2,
    );
    let obstacles: Vec<_> = occupied.iter().take(SMART_PLACEMENT_LIMIT)
        .filter_map(|rect| {
            let bounds = PlacementBounds::from_rect(*rect)?;
            Some((bounds.intersection(area)?, bounds.top_strip().intersection(area), bounds.left, bounds.top))
        })
        .collect();
    let footprint = |x: i64, y: i64| PlacementBounds {
        left: x, top: y, right: x + width, bottom: y + height,
    };
    let center = footprint(center_x, center_y);
    if obstacles.iter().all(|(bounds, _, _, _)| center.overlap(*bounds) == 0) {
        return Point::from((center_x as i32, center_y as i32));
    }

    let max_x = (area.right - width).min(i64::from(i32::MAX));
    let max_y = (area.bottom - height).min(i64::from(i32::MAX));
    let mut xs = vec![area.left, center_x, max_x];
    let mut ys = vec![area.top, center_y, max_y];
    for (bounds, strip, _, _) in &obstacles {
        for edge in [bounds.left, bounds.right] {
            xs.extend([edge.clamp(area.left, max_x), (edge - width).clamp(area.left, max_x)]);
        }
        for edge in [bounds.top, bounds.bottom] {
            ys.extend([edge.clamp(area.top, max_y), (edge - height).clamp(area.top, max_y)]);
        }
        // A top strip's lower edge is a secondary-cost breakpoint.
        if let Some(strip) = strip {
            ys.extend([strip.bottom.clamp(area.top, max_y), (strip.bottom - height).clamp(area.top, max_y)]);
        }
    }
    xs.sort_unstable();
    xs.dedup();
    ys.sort_unstable();
    ys.dedup();

    // Intersection area is separable. Compute each horizontal span once
    // per candidate column, and each vertical span once per row. A clipped
    // top strip has exactly the same horizontal bounds as its window.
    // The fixed-size cache is bounded by SMART_PLACEMENT_LIMIT; the common
    // free-center path above does not allocate it.
    let span = |start: i64, length: i64, low: i64, high: i64| {
        ((start + length).min(high) - start.max(low)).max(0)
    };
    let horizontal: Vec<_> = xs.iter().map(|&x| {
        let mut spans = [0i64; SMART_PLACEMENT_LIMIT];
        for (value, (bounds, _, _, _)) in spans.iter_mut().zip(&obstacles) {
            *value = span(x, width, bounds.left, bounds.right);
        }
        spans
    }).collect();
    let mut best: Option<(i128, i128, usize, i128, i64, i64)> = None;
    for y in ys {
        let mut vertical = [(0i64, 0i64); SMART_PLACEMENT_LIMIT];
        for (value, (bounds, strip, _, _)) in vertical.iter_mut().zip(&obstacles) {
            *value = (span(y, height, bounds.top, bounds.bottom),
                strip.map_or(0, |strip| span(y, height, strip.top, strip.bottom)));
        }
        'candidate: for (&x, horizontal) in xs.iter().zip(&horizontal) {
            let ceiling = best.map(|(area, top, origin, _, _, _)| (area, top, origin));
            let mut overlap = 0i128;
            let mut top_overlap = 0i128;
            let mut same_origin = 0usize;
            for ((&dx, &(dy, top_dy)), (_, _, old_x, old_y)) in horizontal.iter()
                .zip(&vertical).zip(&obstacles)
            {
                overlap += i128::from(dx) * i128::from(dy);
                top_overlap += i128::from(dx) * i128::from(top_dy);
                same_origin += usize::from(x == *old_x && y == *old_y);
                // All three prefix costs only increase. A strictly worse
                // prefix cannot win; equal prefixes still need tie-breaking.
                if ceiling.is_some_and(|limit| (overlap, top_overlap, same_origin) > limit) {
                    continue 'candidate;
                }
            }
            let distance = i128::from(x - center_x).pow(2) + i128::from(y - center_y).pow(2);
            let score = (overlap, top_overlap, same_origin, distance, y, x);
            if best.map_or(true, |previous| score < previous) {
                best = Some(score);
            }
        }
    }
    let (_, _, _, _, y, x) = best.unwrap_or((0, 0, 0, 0, center_y, center_x));
    Point::from((x as i32, y as i32))
}

/// Clamps a window origin so at least [`REACHABLE_MARGIN`] of the window stays
/// inside `area` horizontally and its top edge stays inside vertically (the
/// title bar must never disappear behind the top of the screen).
pub fn keep_reachable(
    origin: Point<i32, Logical>,
    size: Size<i32, Logical>,
    area: Rectangle<i32, Logical>,
) -> Point<i32, Logical> {
    // Tiny work areas can be smaller than the usual grab margin. Use the
    // available extent instead of clamping the entire window out of view.
    let w = i64::from(size.w.max(1));
    let h = i64::from(size.h.max(1));
    let aw = i64::from(area.size.w.max(1));
    let ah = i64::from(area.size.h.max(1));
    let margin_x = i64::from(REACHABLE_MARGIN).min(w).min(aw);
    let margin_y = i64::from(REACHABLE_MARGIN).min(h).min(ah);
    let x = i64::from(area.loc.x);
    let y = i64::from(area.loc.y);
    let min_x = x - w + margin_x;
    let max_x = x + aw - margin_x;
    let min_y = y;
    let max_y = y + ah - margin_y;
    let clamp = |value: i32, low: i64, high: i64| {
        i64::from(value).clamp(low, high)
            .clamp(i64::from(i32::MIN), i64::from(i32::MAX)) as i32
    };
    Point::from((clamp(origin.x, min_x, max_x), clamp(origin.y, min_y, max_y)))
}

/// Restore a fixed window underneath the actual pointer grip instead of
/// jumping to its horizontal center and the work area's top. Use rendered
/// geometry, not a requested size the client may not have committed yet.
/// For an interior Super-drag, keep the restored top close to the pointer.
pub fn restore_drag_origin(
    rendered: Rectangle<i32, Logical>,
    restored_size: Size<i32, Logical>,
    pointer: Point<f64, Logical>,
    usable: Rectangle<i32, Logical>,
) -> Point<i32, Logical> {
    let width = f64::from(rendered.size.w.max(1));
    let restored_width = f64::from(restored_size.w.max(1));
    let fraction = ((pointer.x - f64::from(rendered.loc.x)) / width).clamp(0.0, 1.0);
    let dx = (fraction * restored_width).round().clamp(0.0, restored_width - 1.0);
    let dy = (pointer.y - f64::from(rendered.loc.y))
        .clamp(0.0, f64::from(REACHABLE_MARGIN.min(restored_size.h.saturating_sub(1).max(0))));
    let wanted = Point::from(((pointer.x - dx).round() as i32, (pointer.y - dy).round() as i32));
    keep_reachable(wanted, restored_size, usable)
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

/// An arbitrary rectangle expressed in ten-thousandths of the usable area.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct SnapZone {
    // Endpoints instead of widths make adjacent zones share the exact same
    // rounded pixel boundary, even for odd output sizes.
    x1: u16,
    y1: u16,
    x2: u16,
    y2: u16,
}

impl SnapZone {
    /// Coordinates are [left, top, right, bottom] in 0..=10_000.
    pub fn new(bounds: [u16; 4]) -> Option<Self> {
        let [x1, y1, x2, y2] = bounds;
        (x1 < x2 && y1 < y2 && x2 <= 10_000 && y2 <= 10_000)
            .then_some(Self { x1, y1, x2, y2 })
    }

    /// Return the exact normalized endpoints for profile serialization.
    pub fn bounds(self) -> [u16; 4] {
        [self.x1, self.y1, self.x2, self.y2]
    }

    fn rect(self, usable: Rectangle<i32, Logical>, limits: SizeLimits) -> Option<Rectangle<i32, Logical>> {
        // i64 avoids intermediate overflow for large logical dimensions.
        let scale = |length: i32, edge: u16| (i64::from(length) * i64::from(edge) / 10_000) as i32;
        let left = scale(usable.size.w, self.x1);
        let right = scale(usable.size.w, self.x2);
        let top = scale(usable.size.h, self.y1);
        let bottom = scale(usable.size.h, self.y2);
        let width = right - left;
        let height = bottom - top;
        if width < 1 || height < 1 {
            return None;
        }
        let size = limits.clamp(width, height);
        if size.w != width || size.h != height {
            return None;
        }
        let x = usable.loc.x.checked_add(left)?;
        let y = usable.loc.y.checked_add(top)?;
        // Reject rectangles whose far edge cannot be represented either.
        x.checked_add(width)?;
        y.checked_add(height)?;
        Some(Rectangle::new((x, y).into(), size))
    }
}

/// Half-, quarter-screen or user-defined placements within the usable area.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SnapSide {
    Left,
    Right,
    Top,
    Bottom,
    TopLeft,
    TopRight,
    BottomLeft,
    BottomRight,
    Zone(SnapZone),
}

impl SnapSide {
    fn horizontal_half(self) -> Option<bool> {
        match self {
            Self::Top | Self::Bottom | Self::Zone(_) => None,
            Self::Left | Self::TopLeft | Self::BottomLeft => Some(true),
            Self::Right | Self::TopRight | Self::BottomRight => Some(false),
        }
    }

    fn vertical_half(self) -> Option<bool> {
        match self {
            Self::Left | Self::Right | Self::Zone(_) => None,
            Self::Top | Self::TopLeft | Self::TopRight => Some(true),
            Self::Bottom | Self::BottomLeft | Self::BottomRight => Some(false),
        }
    }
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

    pub fn original(&self) -> Option<Rectangle<i32, Logical>> {
        self.original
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

/// A strict split: do not overlap adjacent regions or violate client size hints.
/// Right and bottom get the spare pixel when dimensions are odd.
pub fn snap_rect(
    usable: Rectangle<i32, Logical>,
    side: SnapSide,
    limits: SizeLimits,
) -> Option<Rectangle<i32, Logical>> {
    if usable.size.w < 1 || usable.size.h < 1
        || usable.loc.x.checked_add(usable.size.w).is_none()
        || usable.loc.y.checked_add(usable.size.h).is_none()
    {
        return None;
    }
    if let SnapSide::Zone(zone) = side {
        return zone.rect(usable, limits);
    }
    let left = usable.size.w / 2;
    let (x, width) = match side.horizontal_half() {
        None => (usable.loc.x, usable.size.w),
        Some(_) if usable.size.w < 2 => return None,
        Some(true) => (usable.loc.x, left),
        Some(false) => (usable.loc.x + left, usable.size.w - left),
    };
    let (y, height) = match side.vertical_half() {
        None => (usable.loc.y, usable.size.h),
        Some(_) if usable.size.h < 2 => return None,
        Some(true) => (usable.loc.y, usable.size.h / 2),
        Some(false) => (usable.loc.y + usable.size.h / 2, usable.size.h - usable.size.h / 2),
    };
    let size = limits.clamp(width, height);
    if size.w != width || size.h != height {
        return None;
    }
    Some(Rectangle::new((x, y).into(), size))
}

/// Physical output edges trigger a drop; the usable rectangle determines
/// the eventual window geometry. No snap for a click or a short accidental
/// drag or an off-output pointer. On portrait outputs only, the top/bottom
/// edge centres offer full-width halves; landscape and square outputs keep
/// their existing free movement there.
pub fn drag_snap_side(
    output: Rectangle<i32, Logical>,
    start: Point<f64, Logical>,
    end: Point<f64, Logical>,
) -> Option<SnapSide> {
    let dx = end.x - start.x;
    let dy = end.y - start.y;
    if !dx.is_finite() || !dy.is_finite() || dx * dx + dy * dy < 24.0 * 24.0 {
        return None;
    }
    let w = f64::from(output.size.w);
    let h = f64::from(output.size.h);
    if w < 2.0 || h < 2.0 {
        return None;
    }
    let x = end.x - f64::from(output.loc.x);
    let y = end.y - f64::from(output.loc.y);
    if x < 0.0 || y < 0.0 || x > w || y > h {
        return None;
    }
    let edge = 24.0_f64.min(w / 4.0).min(h / 4.0);
    let corner = 64.0_f64.min(w / 4.0).min(h / 4.0);
    let left = x <= edge;
    let right = w - x <= edge;
    let top = y <= edge;
    let bottom = h - y <= edge;
    if (left && y <= corner) || (top && x <= corner) {
        Some(SnapSide::TopLeft)
    } else if (right && y <= corner) || (top && w - x <= corner) {
        Some(SnapSide::TopRight)
    } else if (left && h - y <= corner) || (bottom && x <= corner) {
        Some(SnapSide::BottomLeft)
    } else if (right && h - y <= corner) || (bottom && w - x <= corner) {
        Some(SnapSide::BottomRight)
    } else if left {
        Some(SnapSide::Left)
    } else if right {
        Some(SnapSide::Right)
    } else if h > w && top {
        Some(SnapSide::Top)
    } else if h > w && bottom {
        Some(SnapSide::Bottom)
    } else {
        None
    }
}

/// A custom zone under the pointer. Boundaries are half-open (right and
/// bottom excluded), so touching zones never both own the shared edge.
/// Smaller rendered rectangles win overlaps; equal sizes retain iteration
/// order (the caller's BTreeMap provides lexical name order).
/// If the chosen zone cannot fit the client, reject it rather than silently
/// dropping into a different zone or the ordinary edge snap.
pub fn drag_zone_target(
    usable: Rectangle<i32, Logical>,
    start: Point<f64, Logical>,
    end: Point<f64, Logical>,
    zones: impl IntoIterator<Item = SnapZone>,
    limits: SizeLimits,
) -> Option<(SnapSide, Rectangle<i32, Logical>)> {
    let dx = end.x - start.x;
    let dy = end.y - start.y;
    if !dx.is_finite() || !dy.is_finite() || dx * dx + dy * dy < 24.0 * 24.0 {
        return None;
    }
    let mut chosen = None;
    let mut smallest = i64::MAX;
    for zone in zones {
        let side = SnapSide::Zone(zone);
        let Some(rect) = snap_rect(usable, side, SizeLimits::default()) else { continue; };
        let x = end.x - f64::from(rect.loc.x);
        let y = end.y - f64::from(rect.loc.y);
        if x < 0.0 || y < 0.0 || x >= f64::from(rect.size.w) || y >= f64::from(rect.size.h) {
            continue;
        }
        let area = i64::from(rect.size.w) * i64::from(rect.size.h);
        if area < smallest {
            smallest = area;
            chosen = Some(side);
        }
    }
    let side = chosen?;
    Some((side, snap_rect(usable, side, limits)?))
}

/// The single candidate contract used both for preview and final drop.
pub fn drag_snap_target(
    output: Rectangle<i32, Logical>,
    usable: Rectangle<i32, Logical>,
    start: Point<f64, Logical>,
    end: Point<f64, Logical>,
    limits: SizeLimits,
) -> Option<(SnapSide, Rectangle<i32, Logical>)> {
    let side = drag_snap_side(output, start, end)?;
    Some((side, snap_rect(usable, side, limits)?))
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
        width = width.saturating_sub(dx);
    } else if edges.right {
        width = width.saturating_add(dx);
    }
    if edges.top {
        height = height.saturating_sub(dy);
    } else if edges.bottom {
        height = height.saturating_add(dy);
    }
    let size = limits.clamp(width, height);

    Rectangle::new(anchored_origin(initial, edges, initial.loc, size), size)
}

/// Origin of a window after its size changed while resizing from the top or
/// left: the opposite edges stay where they were in `initial`.
pub fn anchored_origin(
    initial: Rectangle<i32, Logical>,
    edges: Edges,
    current: Point<i32, Logical>,
    new_size: Size<i32, Logical>,
) -> Point<i32, Logical> {
    let anchored = |origin: i32, before: i32, after: i32| {
        (i64::from(origin) + i64::from(before) - i64::from(after))
            .clamp(i64::from(i32::MIN), i64::from(i32::MAX)) as i32
    };
    let mut loc = current;
    if edges.left {
        loc.x = anchored(initial.loc.x, initial.size.w, new_size.w);
    }
    if edges.top {
        loc.y = anchored(initial.loc.y, initial.size.h, new_size.h);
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

    #[test]
    fn floating_anchors_respect_odd_work_area_and_panel_offsets() {
        use FloatingAnchor::*;
        let area = rect(-20, 36, 1001, 701);
        let size = Size::from((400, 300));
        for (anchor, expected) in [
            (TopLeft, (-20, 36)),
            (Top, (280, 36)),
            (TopRight, (581, 36)),
            (Left, (-20, 236)),
            (Center, (280, 236)),
            (Right, (581, 236)),
            (BottomLeft, (-20, 437)),
            (Bottom, (280, 437)),
            (BottomRight, (581, 437)),
        ] {
            assert_eq!(floating_anchor_origin(area, size, anchor), Some(expected.into()));
        }
    }

    #[test]
    fn floating_anchor_keeps_oversized_window_reachable_without_resizing() {
        use FloatingAnchor::*;
        let area = rect(20, 40, 300, 500);
        assert_eq!(
            floating_anchor_origin(area, (500, 100).into(), BottomRight),
            Some((20, 440).into())
        );
        assert_eq!(
            floating_anchor_origin(area, (100, 600).into(), Center),
            Some((120, 40).into())
        );
        assert_eq!(
            floating_anchor_origin(area, (500, 600).into(), BottomRight),
            Some(area.loc)
        );
        assert_eq!(
            floating_anchor_origin(area, area.size, Center),
            Some(area.loc)
        );
    }

    #[test]
    fn floating_anchor_rejects_empty_geometry() {
        assert_eq!(
            floating_anchor_origin(rect(0, 0, 0, 500), (100, 100).into(), FloatingAnchor::Center),
            None
        );
        assert_eq!(
            floating_anchor_origin(rect(0, 0, 500, 500), (0, 100).into(), FloatingAnchor::Center),
            None
        );
    }

    #[test]
    fn drag_zones_use_half_open_pixel_boundaries_and_exclude_panel() {
        let usable = rect(-30, 40, 1001, 701);
        let left = SnapZone::new([0, 0, 7000, 10000]).unwrap();
        let right = SnapZone::new([7000, 0, 10000, 10000]).unwrap();
        let start = (100.0, 100.0).into();
        let limits = SizeLimits::default();
        assert_eq!(drag_zone_target(usable, start, (669.99, 100.0).into(), [left, right], limits),
            Some((SnapSide::Zone(left), rect(-30, 40, 700, 701))));
        assert_eq!(drag_zone_target(usable, start, (670.0, 100.0).into(), [left, right], limits),
            Some((SnapSide::Zone(right), rect(670, 40, 301, 701))));
        for end in [(100.0, 39.0), (971.0, 100.0), (100.0, 741.0), (-31.0, 100.0)] {
            assert_eq!(drag_zone_target(usable, start, end.into(), [left, right], limits), None);
        }
    }

    #[test]
    fn drag_zone_overlap_prefers_smallest_then_input_order_without_fallback() {
        let usable = rect(0, 0, 1000, 800);
        let whole = SnapZone::new([0, 0, 10000, 10000]).unwrap();
        let left = SnapZone::new([0, 0, 6000, 10000]).unwrap();
        let right = SnapZone::new([4000, 0, 10000, 10000]).unwrap();
        let start = (100.0, 100.0).into();
        let end = (500.0, 400.0).into();
        let limits = SizeLimits::default();
        assert_eq!(drag_zone_target(usable, start, end, [whole, left, right], limits),
            Some((SnapSide::Zone(left), rect(0, 0, 600, 800))));
        assert_eq!(drag_zone_target(usable, start, end, [right, left, whole], limits),
            Some((SnapSide::Zone(right), rect(400, 0, 600, 800))));
        let min = SizeLimits { min: (700, 0).into(), max: (0, 0).into() };
        assert_eq!(drag_zone_target(usable, start, end, [whole, left], min), None);
    }

    #[test]
    fn drag_zone_rejects_short_nonfinite_empty_or_uncovered_drops() {
        let usable = rect(0, 0, 1000, 800);
        let zone = SnapZone::new([0, 0, 5000, 5000]).unwrap();
        let start = (100.0, 100.0).into();
        let limits = SizeLimits::default();
        for end in [(123.0, 100.0), (f64::NAN, 100.0), (100.0, f64::INFINITY), (700.0, 700.0)] {
            assert_eq!(drag_zone_target(usable, start, end.into(), [zone], limits), None);
        }
        assert_eq!(drag_zone_target(usable, start, (200.0, 200.0).into(), [], limits), None);
        assert_eq!(drag_zone_target(usable, start, (124.0, 100.0).into(), [zone], limits),
            Some((SnapSide::Zone(zone), rect(0, 0, 500, 400))));
    }

    #[test]
    fn custom_zones_share_rounded_boundaries_and_respect_usable_offset() {
        let area = rect(-30, 40, 1001, 701);
        let main = SnapSide::Zone(SnapZone::new([0, 0, 7000, 10000]).unwrap());
        let tools = SnapSide::Zone(SnapZone::new([7000, 0, 10000, 5000]).unwrap());
        let reference = SnapSide::Zone(SnapZone::new([7000, 5000, 10000, 10000]).unwrap());
        assert_eq!(snap_rect(area, main, SizeLimits::default()), Some(rect(-30, 40, 700, 701)));
        assert_eq!(snap_rect(area, tools, SizeLimits::default()), Some(rect(670, 40, 301, 350)));
        assert_eq!(snap_rect(area, reference, SizeLimits::default()), Some(rect(670, 390, 301, 351)));
        let resized = rect(10, 20, 2000, 900);
        assert_eq!(snap_rect(resized, tools, SizeLimits::default()), Some(rect(1410, 20, 600, 450)));
    }

    #[test]
    fn custom_zone_rejects_invalid_bounds_empty_pixels_and_size_hints() {
        for bounds in [[0, 0, 0, 10000], [9000, 0, 8000, 10000],
                       [0, 0, 10001, 10000], [0, 9000, 10000, 9000],
                       [0, 0, 10000, 10001]] {
            assert!(SnapZone::new(bounds).is_none());
        }
        let tiny = SnapSide::Zone(SnapZone::new([0, 0, 1, 10000]).unwrap());
        assert_eq!(snap_rect(rect(0, 0, 100, 500), tiny, SizeLimits::default()), None);
        let zone = SnapSide::Zone(SnapZone::new([5000, 0, 10000, 10000]).unwrap());
        let min = SizeLimits { min: (501, 1).into(), max: (0, 0).into() };
        let max = SizeLimits { min: (0, 0).into(), max: (499, 0).into() };
        assert_eq!(snap_rect(rect(0, 0, 1000, 500), zone, min), None);
        assert_eq!(snap_rect(rect(0, 0, 1000, 500), zone, max), None);
        assert_eq!(snap_rect(rect(0, 0, 0, 500), zone, SizeLimits::default()), None);
        assert_eq!(snap_rect(rect(i32::MAX - 5, 0, 20, 20), zone, SizeLimits::default()), None);
    }

    #[test]
    fn custom_zones_preserve_original_floating_geometry_across_fixed_placements() {
        let original = rect(20, 80, 400, 300);
        let mut memory = PlacementMemory::default();
        let zone = SnapSide::Zone(SnapZone::new([1000, 2000, 9000, 8000]).unwrap());
        memory.enter(Some(original), Some(zone));
        assert_eq!(memory.side(), Some(zone));
        memory.enter(snap_rect(rect(0, 0, 1000, 600), zone, SizeLimits::default()), Some(SnapSide::Right));
        memory.enter(Some(rect(500, 0, 500, 600)), Some(zone));
        assert_eq!(memory.restore(), Some(original));
        assert_eq!(memory.side(), None);
    }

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
    fn placement_memory_preserves_floating_rect_through_all_quarters() {
        let mut memory = PlacementMemory::default();
        let original = rect(90, 70, 360, 240);
        let area = rect(0, 40, 1001, 701);
        let mut current = original;
        for side in [SnapSide::Left, SnapSide::TopLeft, SnapSide::BottomRight,
                     SnapSide::TopRight, SnapSide::BottomLeft, SnapSide::Right] {
            memory.enter(Some(current), Some(side));
            assert_eq!(memory.original(), Some(original));
            current = snap_rect(area, side, SizeLimits::default()).unwrap();
        }
        assert_eq!(memory.restore(), Some(original));
        assert_eq!(memory.original(), None);
    }

    #[test]
    fn snap_quarters_cover_odd_dimensions_and_exclusive_zones() {
        let area = rect(-30, 40, 1001, 701);
        let limits = SizeLimits::default();
        for (side, expected) in [
            (SnapSide::TopLeft, rect(-30, 40, 500, 350)),
            (SnapSide::TopRight, rect(470, 40, 501, 350)),
            (SnapSide::BottomLeft, rect(-30, 390, 500, 351)),
            (SnapSide::BottomRight, rect(470, 390, 501, 351)),
        ] {
            assert_eq!(snap_rect(area, side, limits), Some(expected));
        }
        assert_eq!(snap_rect(rect(0, 0, 800, 1), SnapSide::BottomRight, limits), None);
    }

    #[test]
    fn snap_quarters_honor_client_height_limits() {
        let area = rect(0, 0, 1000, 700);
        let limits = SizeLimits { min: (200, 351).into(), max: (0, 0).into() };
        assert_eq!(snap_rect(area, SnapSide::TopLeft, limits), None);
        assert!(snap_rect(area, SnapSide::Left, limits).is_some());
        let limits = SizeLimits { min: (0, 0).into(), max: (0, 349).into() };
        assert_eq!(snap_rect(area, SnapSide::BottomRight, limits), None);
    }

    #[test]
    fn drag_snap_edges_and_corners_use_output_coordinates() {
        let output = rect(-100, 50, 1000, 800);
        let start = (400.0, 450.0).into();
        for (end, side) in [
            ((-99.0, 450.0), SnapSide::Left),
            ((899.0, 450.0), SnapSide::Right),
            ((-95.0, 100.0), SnapSide::TopLeft),
            ((850.0, 51.0), SnapSide::TopRight),
            ((-50.0, 849.0), SnapSide::BottomLeft),
            ((899.0, 800.0), SnapSide::BottomRight),
        ] {
            assert_eq!(drag_snap_side(output, start, end.into()), Some(side));
        }
    }

    #[test]
    fn drag_snap_ignores_click_short_drag_outside_and_non_edge_drop() {
        let output = rect(0, 0, 1000, 800);
        let start = (500.0, 400.0).into();
        for end in [(500.0, 5.0), (500.0, 799.0), (500.0, 400.0), (-1.0, 400.0),
                    (1001.0, 400.0), (f64::NAN, 400.0), (25.0, 400.0)] {
            assert_eq!(drag_snap_side(output, start, end.into()), None);
        }
        assert_eq!(drag_snap_side(output, (10.0, 400.0).into(), (1.0, 400.0).into()), None);
        assert_eq!(drag_snap_side(output, (10.0, 400.0).into(), (10.0, 400.0).into()), None);
    }

    #[test]
    fn drag_candidate_matches_usable_rect_and_rejects_impossible_drop() {
        let output = rect(0, 0, 1001, 801);
        let usable = rect(20, 40, 981, 701);
        let start = (500.0, 400.0).into();
        let end = (1000.0, 800.0).into();
        assert_eq!(
            drag_snap_target(output, usable, start, end, SizeLimits::default()),
            Some((SnapSide::BottomRight, rect(510, 390, 491, 351)))
        );
        let limits = SizeLimits { min: (492, 0).into(), max: (0, 0).into() };
        assert_eq!(drag_snap_target(output, usable, start, end, limits), None);
        assert_eq!(drag_snap_target(output, usable, start, start, SizeLimits::default()), None);
    }

    #[test]
    fn drag_candidate_recomputes_from_current_usable_zone() {
        let output = rect(0, 0, 1280, 800);
        let start = (640.0, 400.0).into();
        let end = (0.0, 400.0).into();
        let limits = SizeLimits::default();
        assert_eq!(drag_snap_target(output, rect(0, 40, 1280, 760), start, end, limits),
                   Some((SnapSide::Left, rect(0, 40, 640, 760))));
        assert_eq!(drag_snap_target(output, rect(32, 60, 1248, 700), start, end, limits),
                   Some((SnapSide::Left, rect(32, 60, 624, 700))));
        assert_eq!(drag_snap_target(rect(0, 0, 1280, 300), rect(0, 40, 1280, 260), start, end, limits), None);
    }

    #[test]
    fn drag_snap_small_output_has_nonoverlapping_zones() {
        let output = rect(0, 0, 80, 80);
        let start = (40.0, 40.0).into();
        assert_eq!(drag_snap_side(output, start, (0.0, 40.0).into()), Some(SnapSide::Left));
        assert_eq!(drag_snap_side(output, start, (80.0, 80.0).into()), Some(SnapSide::BottomRight));
        assert_eq!(drag_snap_side(output, start, (40.0, 0.0).into()), None);
    }

    #[test]
    fn vertical_halves_cover_portrait_usable_area_without_overlap() {
        let area = rect(-20, 48, 801, 1201);
        let limits = SizeLimits::default();
        assert_eq!(snap_rect(area, SnapSide::Top, limits), Some(rect(-20, 48, 801, 600)));
        assert_eq!(snap_rect(area, SnapSide::Bottom, limits), Some(rect(-20, 648, 801, 601)));
        assert_eq!(snap_rect(rect(0, 0, 1, 2), SnapSide::Top, limits), Some(rect(0, 0, 1, 1)));
        assert_eq!(snap_rect(rect(0, 0, 800, 1), SnapSide::Bottom, limits), None);
        assert_eq!(snap_rect(rect(0, 0, 0, 800), SnapSide::Top, limits), None);
    }

    #[test]
    fn vertical_halves_respect_width_and_height_hints_and_resize() {
        let area = rect(0, 48, 800, 1201);
        let min_height = SizeLimits { min: (0, 601).into(), max: (0, 0).into() };
        assert_eq!(snap_rect(area, SnapSide::Top, min_height), None);
        assert_eq!(snap_rect(area, SnapSide::Bottom, min_height), Some(rect(0, 648, 800, 601)));
        let max_width = SizeLimits { min: (0, 0).into(), max: (799, 0).into() };
        assert_eq!(snap_rect(area, SnapSide::Bottom, max_width), None);
        assert_eq!(snap_rect(rect(10, 32, 900, 1400), SnapSide::Bottom, SizeLimits::default()),
                   Some(rect(10, 732, 900, 700)));
    }

    #[test]
    fn portrait_edge_drop_previews_vertical_halves_but_preserves_corners() {
        let output = rect(-100, 20, 800, 1200);
        let usable = rect(-100, 68, 800, 1101);
        let start = (300.0, 620.0).into();
        let limits = SizeLimits::default();
        assert_eq!(drag_snap_target(output, usable, start, (300.0, 20.0).into(), limits),
                   Some((SnapSide::Top, rect(-100, 68, 800, 550))));
        assert_eq!(drag_snap_target(output, usable, start, (300.0, 1220.0).into(), limits),
                   Some((SnapSide::Bottom, rect(-100, 618, 800, 551))));
        assert_eq!(drag_snap_side(output, start, (-95.0, 25.0).into()), Some(SnapSide::TopLeft));
        assert_eq!(drag_snap_side(output, start, (695.0, 1215.0).into()), Some(SnapSide::BottomRight));
        assert_eq!(drag_snap_side(output, start, (-95.0, 620.0).into()), Some(SnapSide::Left));
        assert_eq!(drag_snap_side(output, start, (300.0, 45.0).into()), None);
        assert_eq!(drag_snap_side(output, (300.0, 22.0).into(), (300.0, 20.0).into()), None);
        assert_eq!(drag_snap_side(rect(0, 0, 800, 800), (400.0, 400.0).into(), (400.0, 0.0).into()), None);
        let incompatible = SizeLimits { min: (0, 551).into(), max: (0, 0).into() };
        assert_eq!(drag_snap_target(output, usable, start, (300.0, 20.0).into(), incompatible), None);
    }

    #[test]
    fn vertical_snap_keeps_original_geometry_through_other_placements() {
        let original = rect(100, 120, 300, 400);
        let area = rect(0, 48, 800, 1200);
        let mut memory = PlacementMemory::default();
        let mut current = original;
        for side in [SnapSide::Top, SnapSide::Bottom, SnapSide::Left, SnapSide::BottomRight] {
            memory.enter(Some(current), Some(side));
            current = snap_rect(area, side, SizeLimits::default()).unwrap();
            assert_eq!(memory.original(), Some(original));
        }
        assert_eq!(memory.restore(), Some(original));
        assert_eq!(memory.side(), None);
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
    fn standard_snap_rejects_unrepresentable_far_edges() {
        for side in [SnapSide::Left, SnapSide::Right, SnapSide::Top,
            SnapSide::Bottom, SnapSide::TopLeft, SnapSide::TopRight,
            SnapSide::BottomLeft, SnapSide::BottomRight] {
            assert!(snap_rect(rect(i32::MAX - 5, 0, 100, 100), side, SizeLimits::default()).is_none());
            assert!(snap_rect(rect(0, i32::MAX - 5, 100, 100), side, SizeLimits::default()).is_none());
            let valid = rect(i32::MAX - 100, i32::MIN, 100, 100);
            assert!(snap_rect(valid, side, SizeLimits::default()).is_some());
        }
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
    fn cascade_finds_free_origins_when_one_axis_cannot_move() {
        for (area, size) in [
            (rect(-250, 40, 800, 600), Size::from((500, 600))),
            (rect(-250, 40, 800, 600), Size::from((800, 300))),
        ] {
            let mut occupied = Vec::new();
            for _ in 0..12 {
                let next = place_new_window(area, size, &occupied);
                assert!(!occupied.contains(&next), "repeated origin: {next:?}");
                assert!(next.x >= area.loc.x && next.y >= area.loc.y);
                assert!(next.x + size.w <= area.loc.x + area.size.w);
                assert!(next.y + size.h <= area.loc.y + area.size.h);
                occupied.push(next);
            }
        }
    }

    #[test]
    fn cascade_exhausts_tiny_domains_before_reusing_an_origin() {
        for spare_x in 0..=4 {
            for spare_y in 0..=4 {
                let area = rect(-8, 11, 10 + spare_x, 10 + spare_y);
                let size = Size::from((10, 10));
                let capacity = (spare_x + 1) * (spare_y + 1);
                let mut occupied = Vec::new();
                for _ in 0..capacity {
                    let next = place_new_window(area, size, &occupied);
                    assert!(!occupied.contains(&next));
                    assert!((area.loc.x..=area.loc.x + spare_x).contains(&next.x));
                    assert!((area.loc.y..=area.loc.y + spare_y).contains(&next.y));
                    occupied.push(next);
                }
                let next = place_new_window(area, size, &occupied);
                assert!(occupied.contains(&next));
            }
        }
    }

    #[test]
    fn cascade_still_finds_unused_origins_after_sixty_four_distinct_placements() {
        let area = rect(-400, 40, 800, 600);
        let size = Size::from((300, 200));
        let mut occupied = Vec::new();
        for _ in 0..160 {
            let next = place_new_window(area, size, &occupied);
            assert!(!occupied.contains(&next), "reused origin {next:?}");
            assert!(next.x >= area.loc.x && next.x + size.w <= area.loc.x + area.size.w);
            assert!(next.y >= area.loc.y && next.y + size.h <= area.loc.y + area.size.h);
            occupied.push(next);
        }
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
    fn smart_placement_finds_empty_space_even_with_different_origins() {
        let area = rect(0, 40, 1200, 800);
        let occupied = [rect(100, 100, 700, 700)];
        let location = smart_place_new_window(area, (350, 400).into(), &occupied);
        assert!(location.x >= 800);
        assert!(location.x + 350 <= 1200);
        assert!(location.y >= 40 && location.y + 400 <= 840);
    }

    #[test]
    fn smart_placement_keeps_center_when_it_is_free() {
        let area = rect(-200, 40, 1000, 600);
        assert_eq!(smart_place_new_window(area, (400, 200).into(), &[rect(-200, 40, 100, 100)]),
            Point::from((100, 240)));
    }

    #[test]
    fn smart_placement_protects_top_strip_when_overlap_is_unavoidable() {
        let area = rect(0, 0, 800, 600);
        assert_eq!(smart_place_new_window(area, (800, 580).into(), &[area]),
            Point::from((0, 20)));
    }

    #[test]
    fn smart_placement_is_stable_on_ties_and_ignores_offscreen_windows() {
        let area = rect(0, 0, 800, 600);
        let existing = rect(250, 200, 300, 200);
        let offscreen = rect(-900, -900, 100, 100);
        let expected = Point::from((250, 0));
        assert_eq!(smart_place_new_window(area, (300, 200).into(), &[existing]), expected);
        assert_eq!(smart_place_new_window(area, (300, 200).into(), &[offscreen, existing]), expected);
    }

    #[test]
    fn smart_placement_handles_oversized_axes_tiny_and_empty_work_areas() {
        assert_eq!(smart_place_new_window(rect(-30, 40, 80, 60), (100, 100).into(), &[]),
            Point::from((-30, 40)));
        let tiny = rect(10, 20, 1, 1);
        assert_eq!(smart_place_new_window(tiny, (100, 100).into(), &[tiny]), tiny.loc);
        let empty = rect(10, 20, 0, 0);
        assert_eq!(smart_place_new_window(empty, (100, 100).into(), &[]), empty.loc);
        assert_eq!(smart_place_new_window(rect(-30, 40, 80, 60), (100, 20).into(), &[]),
            Point::from((-30, 60)));
    }

    #[test]
    fn smart_placement_caps_the_number_of_considered_windows() {
        let area = rect(0, 0, 800, 600);
        let mut occupied = vec![rect(0, 0, 100, 100); SMART_PLACEMENT_LIMIT];
        let expected = smart_place_new_window(area, (300, 200).into(), &occupied);
        occupied.extend([area; 100]);
        assert_eq!(smart_place_new_window(area, (300, 200).into(), &occupied), expected);
    }

    #[test]
    fn smart_placement_matches_exhaustive_minimum_overlap_on_small_areas() {
        let area = rect(-4, 7, 8, 7);
        for seed in 0..30 {
            let occupied = [
                rect(-5 + seed % 5, 6 + seed % 4, 4, 4),
                rect(-3 + seed % 4, 9, 3, 3),
                rect(0, 7 + seed % 5, 4, 2),
            ];
            let w = 1 + seed % 7;
            let h = 1 + seed % 6;
            // Independent pixel counting: a pixel covered by two old windows
            // counts twice, matching the per-window occlusion objective.
            let cost = |x: i32, y: i32| -> usize {
                let mut total = 0;
                for px in x..x+w {
                    for py in y..y+h {
                        total += occupied.iter().filter(|r| {
                            px >= r.loc.x && px < r.loc.x + r.size.w
                                && py >= r.loc.y && py < r.loc.y + r.size.h
                        }).count();
                    }
                }
                total
            };
            let mut minimum = usize::MAX;
            for x in area.loc.x..=area.loc.x + area.size.w - w {
                for y in area.loc.y..=area.loc.y + area.size.h - h {
                    minimum = minimum.min(cost(x, y));
                }
            }
            let result = smart_place_new_window(area, (w, h).into(), &occupied);
            assert_eq!(cost(result.x, result.y), minimum, "seed {seed}");
            assert!(result.x >= area.loc.x && result.x + w <= area.loc.x + area.size.w);
            assert!(result.y >= area.loc.y && result.y + h <= area.loc.y + area.size.h);
        }
    }


    // Previous exact scoring algorithm retained as a regression oracle.
    fn reference_smart_placement(
        usable: Rectangle<i32, Logical>,
        size: Size<i32, Logical>,
        occupied: &[Rectangle<i32, Logical>],
    ) -> Point<i32, Logical> {
        let Some((area, width, height)) = placement_domain(usable, size) else {
            return usable.loc;
        };
        let (center_x, center_y) = clamp_origin(
            area, width, height,
            area.left + (area.right - area.left - width) / 2,
            area.top + (area.bottom - area.top - height) / 2,
        );
        let obstacles: Vec<_> = occupied.iter().take(SMART_PLACEMENT_LIMIT)
            .filter_map(|rect| {
                let bounds = PlacementBounds::from_rect(*rect)?;
                Some((bounds.intersection(area)?, bounds.top_strip().intersection(area), bounds.left, bounds.top))
            })
            .collect();
        let footprint = |x: i64, y: i64| PlacementBounds {
            left: x, top: y, right: x + width, bottom: y + height,
        };
        let center = footprint(center_x, center_y);
        if obstacles.iter().all(|(bounds, _, _, _)| center.overlap(*bounds) == 0) {
            return Point::from((center_x as i32, center_y as i32));
        }

        let max_x = (area.right - width).min(i64::from(i32::MAX));
        let max_y = (area.bottom - height).min(i64::from(i32::MAX));
        let mut xs = vec![area.left, center_x, max_x];
        let mut ys = vec![area.top, center_y, max_y];
        for (bounds, strip, _, _) in &obstacles {
            for edge in [bounds.left, bounds.right] {
                xs.extend([edge.clamp(area.left, max_x), (edge - width).clamp(area.left, max_x)]);
            }
            for edge in [bounds.top, bounds.bottom] {
                ys.extend([edge.clamp(area.top, max_y), (edge - height).clamp(area.top, max_y)]);
            }
            // A top strip's lower edge is a secondary-cost breakpoint.
            if let Some(strip) = strip {
                ys.extend([strip.bottom.clamp(area.top, max_y), (strip.bottom - height).clamp(area.top, max_y)]);
            }
        }
        xs.sort_unstable();
        xs.dedup();
        ys.sort_unstable();
        ys.dedup();

        let mut best = None;
        for y in ys {
            for &x in &xs {
                let candidate = footprint(x, y);
                let mut overlap = 0i128;
                let mut top_overlap = 0i128;
                let mut same_origin = 0usize;
                for (bounds, strip, old_x, old_y) in &obstacles {
                    overlap += candidate.overlap(*bounds);
                    top_overlap += strip.map_or(0, |strip| candidate.overlap(strip));
                    same_origin += usize::from(x == *old_x && y == *old_y);
                }
                let distance = i128::from(x - center_x).pow(2) + i128::from(y - center_y).pow(2);
                let score = (overlap, top_overlap, same_origin, distance, y, x);
                if best.map_or(true, |previous| score < previous) {
                    best = Some(score);
                }
            }
        }
        let (_, _, _, _, y, x) = best.unwrap_or((0, 0, 0, 0, center_y, center_x));
        Point::from((x as i32, y as i32))
    }

    #[test]
    fn cached_placement_matches_previous_full_score_and_ties() {
        let mut seed = 0x19ea_2345u32;
        let mut random = |n: u32| {
            seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
            (seed % n) as i32
        };
        for case in 0..400 {
            let area = rect(random(500) - 250, random(500) - 250,
                1 + random(1200), 1 + random(900));
            let size = (1 + random(1500), 1 + random(1200)).into();
            let count = random(40);
            let mut occupied = Vec::new();
            for _ in 0..count {
                occupied.push(rect(area.loc.x + random(1800) - 300,
                    area.loc.y + random(1500) - 300, random(1200), random(900)));
            }
            assert_eq!(smart_place_new_window(area, size, &occupied),
                reference_smart_placement(area, size, &occupied), "case {case}");
        }
        // Large coordinates and a top strip fully clipped off the work area.
        let area = rect(-1_000_000_000, -500_000_000, 2_000_000_000, 1_000_000_000);
        let occupied = [rect(-1_500_000_000, -600_000_000, 1_700_000_000, 800_000_000),
            rect(-100_000_000, -100_000_000, 900_000_000, 500_000_000)];
        let size = (1_100_000_000, 600_000_000).into();
        assert_eq!(smart_place_new_window(area, size, &occupied),
            reference_smart_placement(area, size, &occupied));
    }

    #[test]
    fn dialog_placement_centers_over_visible_parent_and_clamps_to_work_area() {
        let area = rect(-200, 40, 1000, 600);
        assert_eq!(smart_dialog_origin(area, (200, 100).into(), rect(100, 100, 400, 300)),
            Some(Point::from((200, 200))));
        assert_eq!(smart_dialog_origin(area, (400, 300).into(), rect(-300, 30, 150, 70)),
            Some(Point::from((-200, 40))));
        assert_eq!(smart_dialog_origin(area, (200, 100).into(), rect(-900, 30, 150, 70)), None);
        assert_eq!(smart_dialog_origin(area, (2000, 2000).into(), rect(100, 100, 400, 300)),
            Some(area.loc));
    }

    #[test]
    fn legacy_cascade_cannot_wrap_outside_a_narrow_work_area() {
        let area = rect(10, 40, 400, 300);
        let size = (400, 290).into();
        let first = place_new_window(area, size, &[]);
        let second = place_new_window(area, size, &[first]);
        assert_eq!(second.x, 10);
        assert!((40..=50).contains(&second.y));
    }

    #[test]
    fn cascade_uses_distinct_origins_on_narrow_and_crowded_outputs() {
        for (area, dimensions, count) in [
            (rect(0, 0, 500, 300), (400, 200), 16),
            (rect(-30, 40, 400, 300), (400, 290), 11),
            (rect(0, 0, 800, 600), (790, 590), 20),
            (rect(0, 0, 800, 600), (300, 200), 40),
        ] {
            let size: Size<i32, Logical> = dimensions.into();
            let mut occupied = Vec::new();
            for _ in 0..count {
                let next = place_new_window(area, size, &occupied);
                assert!(!occupied.contains(&next), "reused origin {next:?}");
                assert!(next.x >= area.loc.x && next.y >= area.loc.y);
                assert!(next.x <= area.loc.x + area.size.w - size.w);
                assert!(next.y <= area.loc.y + area.size.h - size.h);
                occupied.push(next);
            }
        }
    }

    #[test]
    fn cascade_falls_back_to_center_when_every_origin_is_occupied() {
        let area = rect(-4, 20, 12, 12);
        let size = (10, 10).into();
        let occupied: Vec<_> = (20..=22)
            .flat_map(|y| (-4..=-2).map(move |x| Point::from((x, y))))
            .collect();
        assert_eq!(place_new_window(area, size, &occupied), (-3, 21).into());
    }

    #[test]
    fn cascade_handles_saturated_coordinates_without_looping() {
        let area = rect(i32::MAX - 10, i32::MAX - 10, 20, 20);
        let size = (1, 1).into();
        let first = place_new_window(area, size, &[]);
        let next = place_new_window(area, size, &[first]);
        assert_ne!(first, next);
        assert!(next.x >= area.loc.x && next.y >= area.loc.y);
    }

    #[test]
    fn pruned_placement_preserves_full_score_on_crowded_desktop() {
        let area = rect(0, 0, 1920, 1080);
        let occupied: Vec<_> = (0..32)
            .map(|i| rect((i * 137) % 1500, (i * 83) % 800, 500 + i * 9, 350 + i * 5))
            .collect();
        let size = (850, 600).into();
        assert_eq!(smart_place_new_window(area, size, &occupied),
            reference_smart_placement(area, size, &occupied));
    }

    #[test]
    fn fit_size_shrinks_to_usable_area() {
        assert_eq!(
            fit_size((2000, 100).into(), rect(0, 0, 800, 600)),
            Size::from((800, 100))
        );
    }

    #[test]
    fn restored_drag_keeps_relative_horizontal_grip_and_title_offset() {
        let area = rect(0, 40, 1000, 760);
        let fixed = rect(0, 40, 1000, 760);
        for (pointer, expected) in [
            ((100.0, 60.0), (60, 40)),
            ((500.0, 60.0), (300, 40)),
            ((900.0, 60.0), (540, 40)),
            ((500.0, 350.0), (300, 302)),
        ] {
            assert_eq!(restore_drag_origin(fixed, (400, 300).into(), pointer.into(), area), expected.into());
        }
    }

    #[test]
    fn restored_drag_uses_rendered_rectangle_and_negative_origins() {
        let area = rect(-800, 30, 800, 600);
        let fixed = rect(-400, 30, 400, 600);
        assert_eq!(restore_drag_origin(fixed, (200, 160).into(), (-100.0, 50.0).into(), area), (-250,30).into());
        let stale = rect(-400, 30, 200, 160);
        assert_eq!(restore_drag_origin(stale, (200, 160).into(), (-300.0, 50.0).into(), area), (-400,30).into());
    }

    #[test]
    fn restored_drag_keeps_grip_reachable_with_tiny_windows() {
        let area = rect(0, 40, 800, 600);
        let fixed = rect(0, 40, 800, 600);
        assert_eq!(restore_drag_origin(fixed, (30, 12).into(), (400.0, 300.0).into(), area), (385,289).into());
        assert_eq!(restore_drag_origin(fixed, (400, 300).into(), (0.0, 0.0).into(), area), (0,40).into());
    }

    #[test]
    fn keep_reachable_handles_work_areas_smaller_than_the_margin() {
        let area = rect(10,20,16,12);
        assert_eq!(keep_reachable((-500,-500).into(), (300,200).into(), area), (-274,20).into());
        assert_eq!(keep_reachable((500,500).into(), (300,200).into(), area), (10,20).into());
        assert_eq!(keep_reachable((500,500).into(), (4,3).into(), area), (22,29).into());
    }

    #[test]
    fn keep_reachable_wide_arithmetic_avoids_overflow() {
        let area = rect(i32::MIN + 5, 0, 100, 100);
        let origin = keep_reachable((i32::MIN, 0).into(), (300,200).into(), area);
        assert_eq!(origin.x, i32::MIN);
        let area = rect(i32::MAX - 5, i32::MAX - 5, 100, 100);
        let origin = keep_reachable((i32::MAX,i32::MAX).into(), (100,100).into(), area);
        assert_eq!(origin, (i32::MAX,i32::MAX).into());
    }

    #[test]
    fn resize_large_deltas_clamp_without_overflow() {
        let initial = rect(100,100,300,200);
        let limits = SizeLimits { min: (30,30).into(), max: (600,500).into() };
        assert_eq!(resize_rect(initial, Edges::BOTTOM_RIGHT, (f64::MAX, f64::MAX).into(), limits), rect(100,100,600,500));
        let edges = Edges { left: true, top: true, ..Edges::default() };
        assert_eq!(resize_rect(initial, edges, (f64::MIN, f64::MIN).into(), limits), rect(-200,-200,600,500));
        assert_eq!(resize_rect(initial, edges, (f64::MAX, f64::MAX).into(), limits), rect(370,270,30,30));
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

    #[test]
    fn custom_zone_bounds_preserve_exact_endpoints() {
        for bounds in [[0, 0, 10_000, 10_000], [1, 2, 9_999, 10_000]] {
            assert_eq!(SnapZone::new(bounds).unwrap().bounds(), bounds);
        }
    }

}
