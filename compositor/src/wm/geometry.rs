// SPDX-License-Identifier: GPL-3.0-or-later
//! Placement and geometry rules for floating windows.
//!
//! All coordinates are logical. "Usable area" is the part of an output left
//! after layer-shell exclusive zones (bar, dock) are subtracted.

use smithay::utils::{Logical, Point, Rectangle, Size};

pub use super::focus::FocusDirection;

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

/// Lower scores are better: prefer overlapping (or touching) projections on
/// the perpendicular axis, then Manhattan center distance, then lateral
/// distance. Only centers strictly in the requested half-plane qualify.
/// Doubled centers and edges use i64 so odd sizes and negative output
/// coordinates are exact and even extreme i32 geometries cannot overflow.
/// The caller supplies candidates in topmost-first order to break exact ties.
pub fn directional_score(
    origin: Rectangle<i32, Logical>,
    candidate: Rectangle<i32, Logical>,
    direction: FocusDirection,
) -> Option<(bool, i64, i64)> {
    if origin.size.w <= 0 || origin.size.h <= 0 || candidate.size.w <= 0 || candidate.size.h <= 0 {
        return None;
    }
    let axes = |rect: Rectangle<i32, Logical>| {
        let (x, y) = (i64::from(rect.loc.x), i64::from(rect.loc.y));
        let (w, h) = (i64::from(rect.size.w), i64::from(rect.size.h));
        (x, y, w, h)
    };
    let (x, y, w, h) = axes(origin);
    let (cx, cy, cw, ch) = axes(candidate);
    let dx = 2 * (cx - x) + cw - w;
    let dy = 2 * (cy - y) + ch - h;
    let (forward, lateral, gap) = match direction {
        FocusDirection::Left | FocusDirection::Right => (
            if direction == FocusDirection::Left { -dx } else { dx },
            dy.abs(),
            (cy - (y + h)).max(y - (cy + ch)),
        ),
        FocusDirection::Up | FocusDirection::Down => (
            if direction == FocusDirection::Up { -dy } else { dy },
            dx.abs(),
            (cx - (x + w)).max(x - (cx + cw)),
        ),
    };
    if forward <= 0 {
        return None;
    }
    Some((gap > 0, forward + lateral, lateral))
}

/// Contiguous spans of three equal (up to one logical pixel) partitions.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ThirdSpan {
    First,
    Middle,
    Last,
    FirstTwo,
    LastTwo,
}

impl ThirdSpan {
    fn bounds(self) -> (i64, i64) {
        match self {
            Self::First => (0, 1),
            Self::Middle => (1, 2),
            Self::Last => (2, 3),
            Self::FirstTwo => (0, 2),
            Self::LastTwo => (1, 3),
        }
    }
}

/// Bound layout work and the number of configured clients per reflow.
pub const MAX_AUTO_WINDOWS: usize = 16;

/// Relative grid placement, retained across output/usable-area changes.
/// Indices are zero-based internally, one-based in public action names.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct GridCell {
    column: u8,
    columns: u8,
    row: u8,
    rows: u8,
}

impl GridCell {
    pub fn new(column: u8, columns: u8, row: u8, rows: u8) -> Option<Self> {
        (column < columns && row < rows
            && usize::from(columns) <= MAX_AUTO_WINDOWS
            && usize::from(rows) <= MAX_AUTO_WINDOWS)
            .then_some(Self { column, columns, row, rows })
    }

    pub fn action_name(self) -> String {
        format!("snap-grid-{}-{}-{}-{}", self.column + 1, self.columns, self.row + 1, self.rows)
    }

    pub fn dimensions(self) -> (u8, u8) {
        (self.columns, self.rows)
    }

    pub fn parse(name: &str) -> Option<Self> {
        let mut parts = name.strip_prefix("snap-grid-")?.split('-');
        let mut next = || parts.next()?.parse::<u8>().ok();
        let column = next()?.checked_sub(1)?;
        let columns = next()?;
        let row = next()?.checked_sub(1)?;
        let rows = next()?;
        let cell = Self::new(column, columns, row, rows)?;
        // Require canonical decimal spelling and reject additional components.
        (cell.action_name() == name).then_some(cell)
    }
}

/// A viewport cell is internal: page zero is the displayed page and all
/// others are parked outside it, independent of the client's buffer bounds.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ViewportCell {
    page_delta: i8,
    cell: GridCell,
    // A normalized relative interval within this page. Unlike pixel
    // widths, it survives output resize and page translation.
    weighted: Option<WeightedSpan>,
    strip: Option<StripCell>,
}

/// Pixel geometry relative to the usable area's left edge. Recomputed
/// from width preferences on output, membership or focus changes.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct StripCell {
    x: i32,
    width: i32,
    hidden: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct WeightedSpan {
    start: u32,
    end: u32,
    total: u32,
}

// Fixed point: a keyboard step contains 65,536 internal units.
pub const VIEWPORT_WEIGHT_STEP: u32 = 65_536;
pub const DEFAULT_VIEWPORT_WEIGHT: u32 = 4 * VIEWPORT_WEIGHT_STEP;
pub const MAX_VIEWPORT_WEIGHT: u32 = 8 * VIEWPORT_WEIGHT_STEP;
const MIN_VIEWPORT_WEIGHT: u32 = VIEWPORT_WEIGHT_STEP;

/// Named relative-width presets. Continuous edits keep their full fixed-point
/// precision; selecting a preset explicitly replaces the client's preference.
#[derive(Debug, Default, Clone, Copy, PartialEq, Eq)]
pub enum ViewportWidth {
    Narrow,
    #[default]
    Normal,
    Wide,
}

impl ViewportWidth {
    pub const fn weight(self) -> u32 {
        match self {
            Self::Narrow => 2 * VIEWPORT_WEIGHT_STEP,
            Self::Normal => DEFAULT_VIEWPORT_WEIGHT,
            Self::Wide => MAX_VIEWPORT_WEIGHT,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ViewportWidthChange {
    Grow,
    Shrink,
    Reset,
}

impl ViewportCell {
    pub fn offscreen(self) -> bool { self.strip.map_or(self.page_delta != 0, |cell| cell.hidden) }
    pub fn is_strip(self) -> bool { self.strip.is_some() }
    pub fn columns(self) -> u8 { self.cell.columns }
    pub fn same_slot(self, other: Self) -> bool {
        match (self.strip, other.strip) {
            (Some(a), Some(b)) => a.width == b.width,
            (None, None) => {
                let span = |cell: Self| cell.weighted.unwrap_or(WeightedSpan {
                    start: u32::from(cell.cell.column),
                    end: u32::from(cell.cell.column) + 1,
                    total: u32::from(cell.cell.columns),
                });
                let a = span(self);
                let b = span(other);
                self.cell == other.cell
                    && u64::from(a.start) * u64::from(b.total) == u64::from(b.start) * u64::from(a.total)
                    && u64::from(a.end) * u64::from(b.total) == u64::from(b.end) * u64::from(a.total)
            },
            _ => false,
        }
    }
}

/// Half-, quarter-, third-screen or grid placements within the usable area.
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
    Columns(ThirdSpan),
    Rows(ThirdSpan),
    Fill,
    Grid(GridCell),
    Viewport(ViewportCell),
}

impl SnapSide {
    fn horizontal_half(self) -> Option<bool> {
        match self {
            Self::Top | Self::Bottom | Self::Columns(_) | Self::Rows(_) | Self::Fill | Self::Grid(_) | Self::Viewport(_) | Self::Zone(_) => None,
            Self::Left | Self::TopLeft | Self::BottomLeft => Some(true),
            Self::Right | Self::TopRight | Self::BottomRight => Some(false),
        }
    }

    fn vertical_half(self) -> Option<bool> {
        match self {
            Self::Left | Self::Right | Self::Columns(_) | Self::Rows(_) | Self::Fill | Self::Grid(_) | Self::Viewport(_) | Self::Zone(_) => None,
            Self::Top | Self::TopLeft | Self::TopRight => Some(true),
            Self::Bottom | Self::BottomLeft | Self::BottomRight => Some(false),
        }
    }
}

/// Authoritative clipping and hit-testing policy for a viewport tile. Normal
/// floating and grid windows keep their existing unconstrained surface trees.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ViewportClip {
    Unrestricted,
    Hidden,
    Cell(Rectangle<i32, Logical>),
}

impl ViewportClip {
    #[cfg(test)]
    pub fn for_side(usable: Rectangle<i32, Logical>, side: Option<SnapSide>) -> Self {
        Self::for_side_at_offset(usable, side, 0)
    }

    /// Intersect the translated assigned cell with the usable viewport.
    /// A parked tile may become partially visible during a transition.
    pub fn for_side_at_offset(usable: Rectangle<i32, Logical>, side: Option<SnapSide>, offset: i32) -> Self {
        let Some(SnapSide::Viewport(cell)) = side else { return Self::Unrestricted; };
        let Some(rect) = snap_rect(usable, SnapSide::Viewport(cell), SizeLimits::default()) else { return Self::Hidden; };
        let start = i64::from(rect.loc.x) + i64::from(offset);
        let end = start + i64::from(rect.size.w);
        let left = start.max(i64::from(usable.loc.x));
        let right = end.min(i64::from(usable.loc.x) + i64::from(usable.size.w));
        if right <= left { return Self::Hidden; }
        let Ok(x) = i32::try_from(left) else { return Self::Hidden; };
        let Ok(width) = i32::try_from(right - left) else { return Self::Hidden; };
        Self::Cell(Rectangle::new((x, rect.loc.y).into(), (width, rect.size.h).into()))
    }

    pub fn allows_point(self, point: Point<f64, Logical>) -> bool {
        match self {
            Self::Unrestricted => true,
            Self::Hidden => false,
            Self::Cell(rect) => {
                let x = f64::from(rect.loc.x);
                let y = f64::from(rect.loc.y);
                point.x >= x && point.x < x + f64::from(rect.size.w)
                    && point.y >= y && point.y < y + f64::from(rect.size.h)
            }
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

    /// Move the remembered floating geometry along with its window.
    pub fn shift_original(&mut self, by: Point<i32, Logical>) {
        if let Some(original) = &mut self.original {
            original.loc += by;
        }
    }
}

/// Shared boundaries guarantee that adjacent thirds cover the entire axis.
/// Use a wider integer for multiplication and reject unrepresentable origins.
fn third_axis(origin: i32, length: i32, span: ThirdSpan) -> Option<(i32, i32)> {
    if length < 3 {
        return None;
    }
    let (start, end) = span.bounds();
    let start = i64::from(length) * start / 3;
    let end = i64::from(length) * end / 3;
    Some((i32::try_from(i64::from(origin) + start).ok()?, i32::try_from(end - start).ok()?))
}

/// Partition an axis with shared integer boundaries. Reject impossible cells
/// and endpoints outside the logical coordinate domain rather than overflow.
fn grid_axis(origin: i32, length: i32, index: u8, divisions: u8) -> Option<(i32, i32)> {
    if index >= divisions || length < i32::from(divisions) {
        return None;
    }
    let start = i64::from(length) * i64::from(index) / i64::from(divisions);
    let end = i64::from(length) * (i64::from(index) + 1) / i64::from(divisions);
    let location = i32::try_from(i64::from(origin) + start).ok()?;
    i32::try_from(i64::from(origin) + end).ok()?;
    Some((location, i32::try_from(end - start).ok()?))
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
    if let SnapSide::Viewport(view) = side {
        if let Some(strip) = view.strip {
            let x = i64::from(usable.loc.x) + i64::from(strip.x);
            let location = i32::try_from(x).ok()?;
            i32::try_from(x + i64::from(strip.width)).ok()?;
            let (y, height) = grid_axis(usable.loc.y, usable.size.h, 0, 1)?;
            let size = limits.clamp(strip.width, height);
            return (size.w == strip.width && size.h == height)
                .then(|| Rectangle::new((location, y).into(), size));
        }
        let x = i64::from(usable.loc.x) + i64::from(view.page_delta) * i64::from(usable.size.w);
        let area = Rectangle::new((i32::try_from(x).ok()?, usable.loc.y).into(), usable.size);
        if let Some(span) = view.weighted {
            let length = i64::from(area.size.w);
            let total = i64::from(span.total);
            let start = length * i64::from(span.start) / total;
            let end = length * i64::from(span.end) / total;
            let width = i32::try_from(end - start).ok()?;
            if width <= 0 { return None; }
            let x = i32::try_from(x + start).ok()?;
            i32::try_from(i64::from(x) + i64::from(width)).ok()?;
            let (y, height) = grid_axis(area.loc.y, area.size.h, 0, 1)?;
            let size = limits.clamp(width, height);
            return (size.w == width && size.h == height)
                .then(|| Rectangle::new((x, y).into(), size));
        }
        return snap_rect(area, SnapSide::Grid(view.cell), limits);
    }
    if let SnapSide::Grid(cell) = side {
        let (x, width) = grid_axis(usable.loc.x, usable.size.w, cell.column, cell.columns)?;
        let (y, height) = grid_axis(usable.loc.y, usable.size.h, cell.row, cell.rows)?;
        let size = limits.clamp(width, height);
        return (size.w == width && size.h == height)
            .then(|| Rectangle::new((x, y).into(), size));
    }
    if let SnapSide::Columns(span) | SnapSide::Rows(span) = side {
        let (x, width, y, height) = match side {
            SnapSide::Columns(_) => {
                let (x, width) = third_axis(usable.loc.x, usable.size.w, span)?;
                (x, width, usable.loc.y, usable.size.h)
            }
            SnapSide::Rows(_) => {
                let (y, height) = third_axis(usable.loc.y, usable.size.h, span)?;
                (usable.loc.x, usable.size.w, y, height)
            }
            _ => return None,
        };
        let size = limits.clamp(width, height);
        return (size.w == width && size.h == height)
            .then(|| Rectangle::new((x, y).into(), size));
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

/// Inset tiles without changing their normalized layout identities. Zero gaps
/// delegate directly to the historic geometry, including all size-hint rules.
/// If space is tight, reduce the requested margins before violating a minimum.
pub fn snap_rect_with_gaps(
    usable: Rectangle<i32, Logical>, side: SnapSide, limits: SizeLimits,
    inner: i32, outer: i32,
) -> Option<Rectangle<i32, Logical>> {
    if inner == 0 && outer == 0 { return snap_rect(usable, side, limits); }
    let original = snap_rect(usable, side, SizeLimits::default())?;
    let axis = |origin: i32, length: i32, start: i32, extent: i32, minimum: i32, maximum: i32| {
        let minimum = minimum.max(64);
        if length < minimum { return None; }
        let outer = i64::from(outer.clamp(0, 64)).min(i64::from((extent - 64).max(0) / 2));
        // Keep parked viewport pages one full output apart, just as before.
        let offset = (i64::from(origin) - i64::from(start)).rem_euclid(i64::from(extent));
        let end = offset + i64::from(length);
        // Transform shared edges identically, including odd output widths.
        let inset_extent = i64::from(extent) - 2 * outer;
        let leading = outer + offset * inset_extent / i64::from(extent) - offset
            + if offset > 0 { i64::from(inner.clamp(0, 32) / 2) } else { 0 };
        let trailing = end - outer - end * inset_extent / i64::from(extent)
            + if end < i64::from(extent) { i64::from((inner.clamp(0, 32) + 1) / 2) } else { 0 };
        let wanted = (leading + trailing).max(0);
        let shrink = wanted.min(i64::from(length - minimum));
        let before = if wanted == 0 { 0 } else { leading * shrink / wanted };
        let available = length - shrink as i32;
        let final_size = if maximum > 0 { available.min(maximum.max(minimum)) } else { available };
        let location = i64::from(origin) + before + i64::from((available - final_size) / 2);
        Some((i32::try_from(location).ok()?, final_size))
    };
    let (x, width) = axis(original.loc.x, original.size.w, usable.loc.x, usable.size.w, limits.min.w, limits.max.w)?;
    let (y, height) = axis(original.loc.y, original.size.h, usable.loc.y, usable.size.h, limits.min.h, limits.max.h)?;
    x.checked_add(width)?;
    y.checked_add(height)?;
    Some(Rectangle::new((x, y).into(), (width, height).into()))
}

/// An explicit one-shot arrangement of the visible workspace, not a persistent
/// tiling tree. The first item is the topmost/focused window.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TileMode {
    Balanced,
    MainStack,
}

/// Plan the entire layout before any window state is modified. Every client
/// must accept its allocated rectangle; otherwise the whole request is a no-op.
pub fn tile_plan(
    usable: Rectangle<i32, Logical>,
    limits: &[SizeLimits],
    mode: TileMode,
) -> Option<Vec<SnapSide>> {
    use SnapSide::*;
    let portrait = usable.size.h > usable.size.w;
    let sides: &[SnapSide] = match (limits.len(), mode, portrait) {
        (2, _, false) => &[Left, Right],
        (2, _, true) => &[Top, Bottom],
        (3, TileMode::Balanced, false) => &[Columns(ThirdSpan::First), Columns(ThirdSpan::Middle), Columns(ThirdSpan::Last)],
        (3, TileMode::Balanced, true) => &[Rows(ThirdSpan::First), Rows(ThirdSpan::Middle), Rows(ThirdSpan::Last)],
        (3, TileMode::MainStack, false) => &[Left, TopRight, BottomRight],
        (3, TileMode::MainStack, true) => &[Top, BottomLeft, BottomRight],
        (4, TileMode::Balanced, _) => &[TopLeft, TopRight, BottomLeft, BottomRight],
        _ => return None,
    };
    sides.iter().zip(limits)
        .all(|(&side, &limit)| snap_rect(usable, side, limit).is_some())
        .then(|| sides.to_vec())
}

/// Distribute windows among equally sized bands, with one extra cell in the
/// first remainder bands. Every band spans the full perpendicular axis;
/// incomplete final rows never leave unused holes. Transpose for portrait.
fn grid_plan(count: usize, bands: usize, transpose: bool) -> Option<Vec<SnapSide>> {
    let mut sides = Vec::with_capacity(count);
    for band in 0..bands {
        let cells = count / bands + usize::from(band < count % bands);
        for cell in 0..cells {
            let (column, columns, row, rows) = if transpose {
                (band, bands, cell, cells)
            } else {
                (cell, cells, band, bands)
            };
            sides.push(SnapSide::Grid(GridCell::new(
                column as u8, columns as u8, row as u8, rows as u8,
            )?));
        }
    }
    Some(sides)
}

/// Persistent balanced layout. Preserve successful legacy 1–4 placements.
/// Otherwise try near-square bands first, then other band counts and the
/// opposite orientation. A candidate is accepted only if every size hint
/// fits. Never permute the user's stable window order. At most 32 candidates
/// of at most 16 cells are examined, only on an explicit reflow.
pub fn auto_tile_plan(usable: Rectangle<i32, Logical>, limits: &[SizeLimits]) -> Option<Vec<SnapSide>> {
    let count = limits.len();
    match count {
        0 => return Some(Vec::new()),
        1 => return snap_rect(usable, SnapSide::Fill, limits[0]).map(|_| vec![SnapSide::Fill]),
        2..=MAX_AUTO_WINDOWS => {},
        _ => return None,
    }
    if let Some(plan) = tile_plan(usable, limits, TileMode::Balanced) {
        return Some(plan);
    }
    let portrait = usable.size.h > usable.size.w;
    let mut bands: Vec<_> = (1..=count).collect();
    bands.sort_by_key(|&n| (count.abs_diff(n * n), n));
    for bands in bands {
        for transpose in [portrait, !portrait] {
            let plan = grid_plan(count, bands, transpose)?;
            if plan.iter().zip(limits).all(|(&side, &limit)| snap_rect(usable, side, limit).is_some()) {
                return Some(plan);
            }
        }
    }
    None
}

/// Paged horizontal viewport: pack two columns per page where possible,
/// otherwise use one full usable area per window. Keep stable order and
/// anchor the selected window's page at zero. Validate ALL cells, including
/// parked cells, before committing any placement.
pub const MAX_VIEWPORT_COLUMNS: u8 = 3;
pub const DEFAULT_VIEWPORT_COLUMNS: u8 = 2;

#[cfg(test)]
pub fn viewport_plan(usable: Rectangle<i32, Logical>, limits: &[SizeLimits], focus: usize, preferred_columns: u8) -> Option<Vec<SnapSide>> {
    viewport_weighted_plan(usable, limits, &vec![DEFAULT_VIEWPORT_WEIGHT; limits.len()], focus, preferred_columns)
}

/// Prefer requested relative widths; if incompatible with current hints,
/// try equal widths at that density before reducing columns. Never discard
/// the preferences merely because an output or hint temporarily changed.
pub fn viewport_weighted_plan(usable: Rectangle<i32, Logical>, limits: &[SizeLimits], weights: &[u32], focus: usize, preferred_columns: u8) -> Option<Vec<SnapSide>> {
    if !(1..=MAX_VIEWPORT_COLUMNS).contains(&preferred_columns)
        || limits.len() != weights.len() || limits.len() > MAX_AUTO_WINDOWS
        || weights.iter().any(|weight| !(MIN_VIEWPORT_WEIGHT..=MAX_VIEWPORT_WEIGHT).contains(weight))
    { return None; }
    if limits.is_empty() { return Some(Vec::new()); }
    if focus >= limits.len() { return None; }
    for columns in (1..=preferred_columns).rev() {
        if let Some(plan) = viewport_page_plan(usable, limits, weights, focus, columns, None) {
            return Some(plan);
        }
    }
    None
}

/// Strict fixed-density weighted plan. Unlike automatic reflow this never
/// substitutes equal widths or repacks pages to accommodate a user edit.
pub fn viewport_exact_plan(usable: Rectangle<i32, Logical>, limits: &[SizeLimits], weights: &[u32], focus: usize, columns: u8) -> Option<Vec<SnapSide>> {
    if limits.len() != weights.len() || limits.len() > MAX_AUTO_WINDOWS
        || !(1..=MAX_VIEWPORT_COLUMNS).contains(&columns)
        || weights.iter().any(|weight| !(MIN_VIEWPORT_WEIGHT..=MAX_VIEWPORT_WEIGHT).contains(weight))
    { return None; }
    if limits.is_empty() { return Some(Vec::new()); }
    if focus >= limits.len() { return None; }
    let per_page = usize::from(columns);
    let mut plan = Vec::with_capacity(limits.len());
    for (page, group) in weights.chunks(per_page).enumerate() {
        let delta = page as i8 - (focus / per_page) as i8;
        let start = page * per_page;
        plan.extend(viewport_page_cells(usable, &limits[start..start + group.len()], group, delta)?);
    }
    Some(plan)
}

fn viewport_page_plan(usable: Rectangle<i32, Logical>, limits: &[SizeLimits], weights: &[u32], focus: usize, columns: u8, strict_page: Option<usize>) -> Option<Vec<SnapSide>> {
    if limits.len() != weights.len() || limits.len() > MAX_AUTO_WINDOWS
        || !(1..=MAX_VIEWPORT_COLUMNS).contains(&columns)
        || focus >= limits.len()
        || weights.iter().any(|weight| !(MIN_VIEWPORT_WEIGHT..=MAX_VIEWPORT_WEIGHT).contains(weight))
    { return None; }
    let per_page = usize::from(columns);
    let mut plan = Vec::with_capacity(limits.len());
    for (page, group) in weights.chunks(per_page).enumerate() {
        let delta = page as i8 - (focus / per_page) as i8;
        let page_limits = &limits[page * per_page..page * per_page + group.len()];
        let fallback = [DEFAULT_VIEWPORT_WEIGHT; MAX_VIEWPORT_COLUMNS as usize];
        let cells = viewport_page_cells(usable, page_limits, group, delta)
            .or_else(|| {
                if strict_page == Some(page) { None }
                else { viewport_page_cells(usable, page_limits, &fallback[..group.len()], delta) }
            })?;
        plan.extend(cells);
    }
    Some(plan)
}

fn viewport_page_cells(usable: Rectangle<i32, Logical>, limits: &[SizeLimits], weights: &[u32], delta: i8) -> Option<Vec<SnapSide>> {
    let equal = weights.iter().all(|weight| *weight == weights[0]);
    let total: u32 = weights.iter().sum();
    let mut prefix = 0;
    let mut cells = Vec::with_capacity(weights.len());
    for (column, (&weight, &limit)) in weights.iter().zip(limits).enumerate() {
        let view = ViewportCell {
            page_delta: delta,
            cell: GridCell::new(column as u8, weights.len() as u8, 0, 1)?,
            weighted: (!equal).then_some(WeightedSpan { start: prefix, end: prefix + weight, total }),
            strip: None,
        };
        prefix += weight;
        let side = SnapSide::Viewport(view);
        snap_rect(usable, side, limit)?;
        cells.push(side);
    }
    Some(cells)
}

/// Validate a manual width adjustment against every client's size hints at
/// the currently displayed density. Do not silently reduce columns or
/// apply an equal-width fallback to a request to grow or shrink.
pub fn viewport_width_change(
    usable: Rectangle<i32, Logical>, limits: &[SizeLimits], weights: &[u32],
    sides: &[SnapSide], source: usize, change: ViewportWidthChange,
) -> Option<(u32, Vec<SnapSide>)> {
    if limits.len() != weights.len() || sides.len() != weights.len() || sides.len() > MAX_AUTO_WINDOWS {
        return None;
    }
    let SnapSide::Viewport(current) = *sides.get(source)? else { return None; };
    if current.offscreen() { return None; }
    let columns = sides.iter().try_fold(0, |max, side| {
        let SnapSide::Viewport(cell) = side else { return None; };
        Some(max.max(cell.cell.columns))
    })?;
    if viewport_weighted_plan(usable, limits, weights, source, columns)?.as_slice() != sides { return None; }
    let previous = *weights.get(source)?;
    let next = match change {
        ViewportWidthChange::Grow => previous.saturating_add(VIEWPORT_WEIGHT_STEP).min(MAX_VIEWPORT_WEIGHT),
        ViewportWidthChange::Shrink => previous.saturating_sub(VIEWPORT_WEIGHT_STEP).max(MIN_VIEWPORT_WEIGHT),
        ViewportWidthChange::Reset => DEFAULT_VIEWPORT_WEIGHT,
    };
    if next == previous || !(MIN_VIEWPORT_WEIGHT..=MAX_VIEWPORT_WEIGHT).contains(&next) { return None; }
    let mut proposed = weights.to_vec();
    proposed[source] = next;
    let plan = if change == ViewportWidthChange::Reset {
        viewport_weighted_plan(usable, limits, &proposed, source, columns)?
    } else {
        viewport_page_plan(usable, limits, &proposed, source, columns, Some(source / usize::from(columns)))?
    };
    // A reset may restore a remembered preference even for a solo tile,
    // but a grow/shrink must actually change its allocated width.
    let old_width = snap_rect(usable, sides[source], limits[source])?.size.w;
    let new_width = snap_rect(usable, plan[source], limits[source])?.size.w;
    match change {
        ViewportWidthChange::Grow if new_width <= old_width => return None,
        ViewportWidthChange::Shrink if new_width >= old_width => return None,
        _ => {}
    }
    // Reject any change that would repack or move other windows to another page.
    if !sides.iter().zip(&plan).all(|(&a, &b)| {
        matches!((a, b), (SnapSide::Viewport(a), SnapSide::Viewport(b))
            if a.page_delta == b.page_delta && a.cell == b.cell)
    }) { return None; }
    Some((next, plan))
}

/// An internal boundary between two adjacent visible viewport cells.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ViewportBoundary {
    pub left: usize,
    pub right: usize,
    pub x: i32,
}

/// Select a boundary belonging to the hit window, never an exterior edge.
/// The caller must first respect layer and surface hit-testing.
pub fn viewport_boundary(usable: Rectangle<i32, Logical>, sides: &[SnapSide], hit: usize, point: Point<f64, Logical>) -> Option<ViewportBoundary> {
    let SnapSide::Viewport(cell) = *sides.get(hit)? else { return None; };
    if cell.offscreen() || !ViewportClip::for_side_at_offset(usable, Some(sides[hit]), 0).allows_point(point) {
        return None;
    }
    let mut nearest = None;
    for left in [hit.checked_sub(1), Some(hit)].into_iter().flatten() {
        let right = left.checked_add(1)?;
        let Some(&SnapSide::Viewport(a)) = sides.get(left) else { continue; };
        let Some(&SnapSide::Viewport(b)) = sides.get(right) else { continue; };
        if a.offscreen() || b.offscreen() || a.cell.columns != b.cell.columns
            || a.cell.column.checked_add(1) != Some(b.cell.column) { continue; }
        let rect = snap_rect(usable, sides[right], SizeLimits::default())?;
        let distance = (point.x - f64::from(rect.loc.x)).abs();
        if distance <= 24.0 && nearest.as_ref().map_or(true, |(_, best)| distance < *best) {
            nearest = Some((ViewportBoundary { left, right, x: rect.loc.x }, distance));
        }
    }
    nearest.map(|(boundary, _)| boundary)
}

#[derive(Debug, Clone)]
pub struct ViewportBoundaryChoice {
    pub x: i32,
    pub weights: [u32; 2],
    pub sides: Vec<SnapSide>,
}

/// Bounded resize domain computed once per grab. No per-pixel table.
#[derive(Debug)]
pub struct ViewportBoundaryPlan {
    area: Rectangle<i32, Logical>,
    limits: Vec<SizeLimits>,
    weights: Vec<u32>,
    columns: u8,
    boundary: ViewportBoundary,
    prefix: i64,
    total: i64,
    sum: u32,
    low: u32,
    high: u32,
}

impl ViewportBoundaryPlan {
    fn x_at(&self, weight: u32) -> i32 {
        let x = i64::from(self.area.loc.x)
            + i64::from(self.area.size.w) * (self.prefix + i64::from(weight)) / self.total;
        // The constructor validates the page's coordinates.
        x as i32
    }

    fn lower_bound(&self, x: i64) -> u32 {
        let (mut lo, mut hi) = (self.low, self.high + 1);
        while lo < hi {
            let mid = lo + (hi - lo) / 2;
            if i64::from(self.x_at(mid)) < x { lo = mid + 1; } else { hi = mid; }
        }
        lo
    }

    pub fn choice(&self, wanted: f64, current: i32) -> Option<ViewportBoundaryChoice> {
        if !wanted.is_finite() { return None; }
        let wanted = wanted.clamp(f64::from(self.x_at(self.low)), f64::from(self.x_at(self.high)));
        let crossing = self.lower_bound(wanted.ceil() as i64);
        let original = self.weights[self.boundary.left];
        let a = [crossing.clamp(self.low, self.high), crossing.saturating_sub(1).clamp(self.low, self.high), original]
            .into_iter().min_by(|a, b| {
                let xa = self.x_at(*a);
                let xb = self.x_at(*b);
                (f64::from(xa) - wanted).abs().total_cmp(&(f64::from(xb) - wanted).abs())
                    .then_with(|| (xa != current).cmp(&(xb != current)))
                    .then_with(|| (*a != original).cmp(&(*b != original)))
            })?;
        let mut proposed = self.weights.clone();
        proposed[self.boundary.left] = a;
        proposed[self.boundary.right] = self.sum - a;
        let sides = viewport_page_plan(self.area, &self.limits, &proposed, self.boundary.left,
            self.columns, Some(self.boundary.left / usize::from(self.columns)))?;
        Some(ViewportBoundaryChoice { x: self.x_at(a), weights: [a, self.sum - a], sides })
    }
}

pub fn viewport_boundary_plan(usable: Rectangle<i32, Logical>, limits: &[SizeLimits], weights: &[u32], sides: &[SnapSide], boundary: ViewportBoundary) -> Option<ViewportBoundaryPlan> {
    if sides.len() != limits.len() || sides.len() != weights.len() || sides.len() > MAX_AUTO_WINDOWS
        || boundary.left.checked_add(1) != Some(boundary.right) { return None; }
    let SnapSide::Viewport(left) = *sides.get(boundary.left)? else { return None; };
    let SnapSide::Viewport(right) = *sides.get(boundary.right)? else { return None; };
    if left.offscreen() || right.offscreen() || left.cell.column.checked_add(1) != Some(right.cell.column) { return None; }
    let columns = sides.iter().try_fold(0u8, |max, side| {
        let SnapSide::Viewport(cell) = side else { return None; };
        Some(max.max(cell.cell.columns))
    })?;
    if columns == 0 || viewport_page_plan(usable, limits, weights, boundary.left, columns, Some(boundary.left / usize::from(columns)))?.as_slice() != sides { return None; }
    let l = snap_rect(usable, sides[boundary.left], limits[boundary.left])?;
    let r = snap_rect(usable, sides[boundary.right], limits[boundary.right])?;
    if r.loc.x != boundary.x { return None; }
    let start = boundary.left / usize::from(columns) * usize::from(columns);
    let end = (start + usize::from(columns)).min(weights.len());
    let prefix = weights[start..boundary.left].iter().map(|&w| i64::from(w)).sum();
    let total = weights[start..end].iter().map(|&w| i64::from(w)).sum();
    let sum = weights[boundary.left].checked_add(weights[boundary.right])?;
    let low = MIN_VIEWPORT_WEIGHT.max(sum.saturating_sub(MAX_VIEWPORT_WEIGHT));
    let high = MAX_VIEWPORT_WEIGHT.min(sum.checked_sub(MIN_VIEWPORT_WEIGHT)?);
    let mut plan = ViewportBoundaryPlan { area: usable, limits: limits.to_vec(), weights: weights.to_vec(),
        columns, boundary, prefix, total, sum, low, high };
    // Fixed external edges reduce both clients' constraints to one interval.
    let l_min = i64::from(limits[boundary.left].min.w.max(1));
    let r_min = i64::from(limits[boundary.right].min.w.max(1));
    let l_max = i64::from(SizeLimits::clamp_axis(i32::MAX, limits[boundary.left].min.w, limits[boundary.left].max.w));
    let r_max = i64::from(SizeLimits::clamp_axis(i32::MAX, limits[boundary.right].min.w, limits[boundary.right].max.w));
    let left_edge = i64::from(l.loc.x);
    let right_edge = i64::from(r.loc.x) + i64::from(r.size.w);
    let min_x = (left_edge + l_min).max(right_edge - r_max);
    let max_x = (left_edge + l_max).min(right_edge - r_min);
    let lo = plan.lower_bound(min_x);
    let hi = plan.lower_bound(max_x + 1).checked_sub(1)?;
    if lo > hi || hi > high || lo < low { return None; }
    plan.low = lo;
    plan.high = hi;
    (plan.x_at(lo) < plan.x_at(hi)).then_some(plan)
}

/// Recover the last scroll position from the first surviving tile. A
/// newly exposed first window starts at the left edge rather than leaving
/// an empty margin. No global coordinate is used.
pub fn strip_scroll_origin(first: Option<SnapSide>) -> i32 {
    match first {
        Some(SnapSide::Viewport(cell)) => cell.strip.map_or(0, |strip| strip.x.saturating_neg().max(0)),
        _ => 0,
    }
}

/// Return the exact number of pixels available in each direction. Validate
/// the entire strip before accepting a gesture; never scroll through gaps.
pub fn strip_scroll_bounds(sides: &[SnapSide], width: i32) -> Option<(i32, i32)> {
    if width <= 0 || sides.is_empty() || sides.len() > MAX_AUTO_WINDOWS { return None; }
    let SnapSide::Viewport(first) = sides[0] else { return None; };
    let start = i64::from(first.strip?.x);
    if start > 0 { return None; }
    let mut edge = start;
    for &side in sides {
        let SnapSide::Viewport(cell) = side else { return None; };
        let cell = cell.strip?;
        if i64::from(cell.x) != edge || cell.width <= 0 || cell.width > width { return None; }
        edge += i64::from(cell.width);
    }
    let total = edge - start;
    let maximum = (total - i64::from(width)).max(0);
    let scroll = -start;
    if scroll > maximum { return None; }
    Some((i32::try_from(scroll).ok()?, i32::try_from(maximum - scroll).ok()?))
}

/// Settle a projected scroll onto a window in the direction of travel.
/// Retain the projected position when that window is fully visible, else
/// move only enough to expose it. Doubled centers avoid floating rounding.
pub fn strip_swipe_target(sides: &[SnapSide], width: i32, source: usize, displacement: i32) -> Option<(usize, i32)> {
    let (before, after) = strip_scroll_bounds(sides, width)?;
    if source >= sides.len() || displacement == 0 { return None; }
    let maximum = i64::from(before) + i64::from(after);
    let projected = (i64::from(before) - i64::from(displacement)).clamp(0, maximum);
    if displacement > 0 && projected == 0 { return Some((0, 0)); }
    if displacement < 0 && projected == maximum { return Some((sides.len() - 1, i32::try_from(maximum).ok()?)); }
    let center = 2 * projected + i64::from(width);
    let (target, start, end, _) = sides.iter().enumerate().filter_map(|(index, side)| {
        if (displacement < 0 && index < source) || (displacement > 0 && index > source) { return None; }
        let SnapSide::Viewport(cell) = side else { return None; };
        let strip = cell.strip?;
        let start = i64::from(strip.x) + i64::from(before);
        let end = start + i64::from(strip.width);
        let distance = (start + end - center).abs();
        Some((index, start, end, distance))
    }).min_by_key(|(index, _, _, distance)| (*distance, *index != source, index.abs_diff(source)))?;
    let scroll = projected.clamp((end - i64::from(width)).max(0), start.min(maximum));
    Some((target, i32::try_from(scroll).ok()?))
}

/// Build an unbroken horizontal strip. Each window's width is independent
/// of its neighbors, with a default of viewport width / preferred columns.
/// Honor client width limits without repacking; all tiles use usable height.
pub fn viewport_strip_plan(usable: Rectangle<i32, Logical>, limits: &[SizeLimits], weights: &[u32], focus: usize, columns: u8, previous_scroll: i32) -> Option<Vec<SnapSide>> {
    if limits.len() != weights.len() || limits.len() > MAX_AUTO_WINDOWS
        || !(1..=MAX_VIEWPORT_COLUMNS).contains(&columns)
        || usable.size.w < 1 || usable.size.h < 1
        || weights.iter().any(|weight| !(MIN_VIEWPORT_WEIGHT..=MAX_VIEWPORT_WEIGHT).contains(weight))
    { return None; }
    if limits.is_empty() { return Some(Vec::new()); }
    if focus >= limits.len() { return None; }
    let viewport = i64::from(usable.size.w);
    let denominator = i64::from(DEFAULT_VIEWPORT_WEIGHT) * i64::from(columns);
    let mut spans = Vec::with_capacity(limits.len());
    let mut total = 0i64;
    for (&limit, &weight) in limits.iter().zip(weights) {
        let desired = (viewport * i64::from(weight) / denominator).clamp(1, viewport) as i32;
        let size = limit.clamp(desired, usable.size.h);
        if size.w > usable.size.w || size.h != usable.size.h { return None; }
        let end = total + i64::from(size.w);
        // Keep the strip coordinate range bounded before applying any plan.
        i32::try_from(end).ok()?;
        spans.push((total, end));
        total = end;
    }
    let (focus_start, focus_end) = spans[focus];
    let max_scroll = (total - viewport).max(0);
    let mut scroll = i64::from(previous_scroll).clamp(0, max_scroll);
    // Move the viewport only as far as needed to expose the whole target.
    if focus_start < scroll { scroll = focus_start; }
    if focus_end > scroll + viewport { scroll = focus_end - viewport; }
    scroll = scroll.clamp(0, max_scroll);
    spans.into_iter().zip(limits).map(|((start, end), &limit)| {
        let x = i32::try_from(start - scroll).ok()?;
        let width = i32::try_from(end - start).ok()?;
        let side = SnapSide::Viewport(ViewportCell {
            page_delta: 0,
            cell: GridCell::new(0, 1, 0, 1)?,
            weighted: None,
            strip: Some(StripCell { x, width, hidden: end <= scroll || start >= scroll + viewport }),
        });
        snap_rect(usable, side, limit)?;
        Some(side)
    }).collect()
}

/// Independent width change; never change another tile's width or
/// silently move the preference beyond an app's accepted range.
pub fn viewport_strip_width_change(usable: Rectangle<i32, Logical>, limits: &[SizeLimits], weights: &[u32], sides: &[SnapSide], focus: usize, columns: u8, change: ViewportWidthChange) -> Option<(u32, Vec<SnapSide>)> {
    let scroll = strip_scroll_origin(sides.first().copied());
    if viewport_strip_plan(usable, limits, weights, focus, columns, scroll)?.as_slice() != sides { return None; }
    let old = *weights.get(focus)?;
    let next = match change {
        ViewportWidthChange::Grow => old.saturating_add(VIEWPORT_WEIGHT_STEP).min(MAX_VIEWPORT_WEIGHT),
        ViewportWidthChange::Shrink => old.saturating_sub(VIEWPORT_WEIGHT_STEP).max(MIN_VIEWPORT_WEIGHT),
        ViewportWidthChange::Reset => DEFAULT_VIEWPORT_WEIGHT,
    };
    if old == next { return None; }
    let mut proposed = weights.to_vec();
    proposed[focus] = next;
    let plan = viewport_strip_plan(usable, limits, &proposed, focus, columns, scroll)?;
    let before = snap_rect(usable, sides[focus], limits[focus])?.size.w;
    let after = snap_rect(usable, plan[focus], limits[focus])?.size.w;
    if (change == ViewportWidthChange::Grow && after <= before)
        || (change == ViewportWidthChange::Shrink && after >= before) { return None; }
    Some((next, plan))
}

/// Resize only the focused strip tile, holding the opposite edge fixed
/// and retaining every other tile's width. A left-edge drag may shift the
/// scroll origin to keep the opposite edge and following tiles stationary.
#[derive(Debug)]
pub struct StripResizePlan {
    area: Rectangle<i32, Logical>,
    limits: Vec<SizeLimits>,
    weights: Vec<u32>,
    source: usize,
    columns: u8,
    scroll: i32,
    fixed_edge: i32,
    left_edge: bool,
    original_width: i32,
    low: u32,
    high: u32,
}

impl StripResizePlan {
    fn width_at(&self, weight: u32) -> i32 {
        let width = i64::from(self.area.size.w);
        let desired = (width * i64::from(weight)
            / (i64::from(DEFAULT_VIEWPORT_WEIGHT) * i64::from(self.columns))).clamp(1, width) as i32;
        self.limits[self.source].clamp(desired, self.area.size.h).w
    }

    fn lower_bound(&self, width: i64) -> u32 {
        let (mut lo, mut hi) = (self.low, self.high + 1);
        while lo < hi {
            let mid = lo + (hi - lo) / 2;
            if i64::from(self.width_at(mid)) < width { lo = mid + 1; } else { hi = mid; }
        }
        lo
    }

    fn edge_at(&self, weight: u32) -> i64 {
        let width = i64::from(self.width_at(weight));
        i64::from(self.fixed_edge) + if self.left_edge { -width } else { width }
    }

    pub fn choice(&self, wanted: f64, current: i32) -> Option<(i32, u32, Vec<SnapSide>)> {
        if !wanted.is_finite() { return None; }
        let wanted = (if self.left_edge { f64::from(self.fixed_edge) - wanted } else { wanted - f64::from(self.fixed_edge) })
            .clamp(f64::from(self.width_at(self.low)), f64::from(self.width_at(self.high)));
        let crossing = self.lower_bound(wanted.ceil() as i64);
        let original = self.weights[self.source];
        let weight = [crossing.clamp(self.low, self.high), crossing.saturating_sub(1).clamp(self.low, self.high), original]
            .into_iter().min_by(|a, b| {
                let wa = self.width_at(*a);
                let wb = self.width_at(*b);
                (f64::from(wa) - wanted).abs().total_cmp(&(f64::from(wb) - wanted).abs())
                    .then_with(|| (self.edge_at(*a) != i64::from(current))
                        .cmp(&(self.edge_at(*b) != i64::from(current))))
                    .then_with(|| (*a != original).cmp(&(*b != original)))
            })?;
        let mut proposed = self.weights.clone();
        proposed[self.source] = weight;
        let scroll = if self.left_edge {
            i32::try_from(i64::from(self.scroll) + i64::from(self.width_at(weight)) - i64::from(self.original_width)).ok()?
        } else { self.scroll };
        let plan = viewport_strip_plan(self.area, &self.limits, &proposed, self.source, self.columns, scroll)?;
        if strip_scroll_origin(plan.first().copied()) != scroll { return None; }
        let x = i32::try_from(self.edge_at(weight)).ok()?;
        Some((x, weight, plan))
    }
}

pub fn strip_resize_plan(area: Rectangle<i32, Logical>, limits: &[SizeLimits], weights: &[u32], sides: &[SnapSide], source: usize, columns: u8, point: Point<f64, Logical>) -> Option<(i32, StripResizePlan)> {
    let (scroll, remaining) = strip_scroll_bounds(sides, area.size.w)?;
    if viewport_strip_plan(area, limits, weights, source, columns, scroll)?.as_slice() != sides { return None; }
    let side = *sides.get(source)?;
    if !ViewportClip::for_side_at_offset(area, Some(side), 0).allows_point(point) { return None; }
    let rect = snap_rect(area, side, *limits.get(source)?)?;
    let right = rect.loc.x.checked_add(rect.size.w)?;
    let left_distance = (point.x - f64::from(rect.loc.x)).abs();
    let right_distance = (point.x - f64::from(right)).abs();
    if left_distance.min(right_distance) > 24.0 { return None; }
    let left_edge = left_distance < right_distance;
    let (edge, fixed_edge) = if left_edge { (rect.loc.x, right) } else { (right, rect.loc.x) };
    let mut plan = StripResizePlan { area, limits: limits.to_vec(), weights: weights.to_vec(),
        source, columns, scroll, fixed_edge, left_edge, original_width: rect.size.w,
        low: MIN_VIEWPORT_WEIGHT, high: MAX_VIEWPORT_WEIGHT };
    let total = sides.iter().try_fold(0i64, |sum, side| {
        let SnapSide::Viewport(cell) = side else { return None; };
        Some(sum + i64::from(cell.strip?.width))
    })?;
    let other = total - i64::from(rect.size.w);
    let (min_width, max_width) = if left_edge {
        // A strip shorter than the output has no scroll freedom, so its
        // opposite edge cannot remain fixed during a left-edge resize.
        if total < i64::from(area.size.w) { return None; }
        let min = (i64::from(rect.size.w) - i64::from(scroll)).max(1);
        let max = (i64::from(right) - i64::from(area.loc.x))
            .min(i64::from(area.loc.x) - i64::from(i32::MIN) - i64::from(scroll) + i64::from(rect.size.w));
        (min, max)
    } else {
        let min = if scroll > 0 { (i64::from(rect.size.w) - i64::from(remaining)).max(1) } else { 1 };
        let max = (i64::from(area.loc.x) + i64::from(area.size.w) - i64::from(rect.loc.x))
            .min(i64::from(i32::MAX) - i64::from(area.loc.x) + i64::from(scroll) - other);
        (min, max)
    };
    let max_width = max_width.min(i64::from(i32::MAX) - other);
    let lo = plan.lower_bound(min_width);
    let hi = plan.lower_bound(max_width + 1).checked_sub(1)?;
    if lo > hi || hi > plan.high || lo < plan.low || !(lo..=hi).contains(&weights[source]) { return None; }
    plan.low = lo;
    plan.high = hi;
    (plan.width_at(lo) < plan.width_at(hi)).then_some((edge, plan))
}

/// Move one item to a final index without permuting the other items.
pub fn move_strip_item<T>(items: &mut [T], source: usize, target: usize) -> bool {
    if source >= items.len() || target >= items.len() || source == target { return false; }
    if source < target { items[source..=target].rotate_left(1); }
    else { items[target..=source].rotate_right(1); }
    true
}

/// Insertion index from the dragged center in the original strip coordinate
/// system. The other tile centers are stable throughout the preview.
pub fn strip_drop_target(sides: &[SnapSide], width: i32, source: usize, center: f64) -> Option<usize> {
    strip_scroll_bounds(sides, width)?;
    if source >= sides.len() || !center.is_finite() { return None; }
    let mut target = 0;
    for (index, side) in sides.iter().enumerate() {
        if index == source { continue; }
        let SnapSide::Viewport(cell) = side else { return None; };
        let strip = cell.strip?;
        let midpoint = f64::from(strip.x) + f64::from(strip.width) / 2.0;
        if midpoint < center || (midpoint == center && index < source) { target += 1; }
    }
    Some(target)
}

/// Compositor-only feedback for a validated insertion. The ghost is an
/// outline of the dragged cell, not a copy of its client surface.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct StripDragPreview {
    pub ghost: Rectangle<i32, Logical>,
    pub ghost_origin: Point<i32, Logical>,
    pub marker: Option<Rectangle<i32, Logical>>,
}

pub fn strip_drag_preview(area: Rectangle<i32, Logical>, sides: &[SnapSide], source: usize, target: usize, offset: i32, center: f64) -> Option<StripDragPreview> {
    let (before, after) = strip_scroll_bounds(sides, area.size.w)?;
    if source >= sides.len() || target >= sides.len() || !center.is_finite()
        || offset > before || offset < -after || area.size.h <= 0 { return None; }
    let tile = snap_rect(area, sides[source], SizeLimits::default())?;
    let left = i64::from(area.loc.x);
    let right = left + i64::from(area.size.w);
    i32::try_from(right).ok()?;
    i32::try_from(i64::from(area.loc.y) + i64::from(area.size.h)).ok()?;
    // The dragged center is output-local in visual (pointer) coordinates.
    let ghost_left = (center - f64::from(tile.size.w) / 2.0).round();
    let ghost_right = ghost_left + f64::from(tile.size.w);
    let x = (ghost_left + left as f64).max(left as f64).min(right as f64) as i64;
    let end = (ghost_right + left as f64).max(left as f64).min(right as f64) as i64;
    if end <= x { return None; }
    let ghost = Rectangle::new((i32::try_from(x).ok()?, area.loc.y).into(),
        (i32::try_from(end - x).ok()?, area.size.h).into());
    let marker = if source == target { None } else {
        // An insertion to the right lands after the target's old cell;
        // to the left, before it. Use the same rounded scroll as rendering.
        let target_rect = snap_rect(area, sides[target], SizeLimits::default())?;
        let edge = i64::from(target_rect.loc.x) + i64::from(offset)
            + if target > source { i64::from(target_rect.size.w) } else { 0 };
        let thickness = i64::from(area.size.w.min(6));
        let x = (edge - thickness / 2).clamp(left, right - thickness);
        let inset = (area.size.h / 4).min(12);
        Some(Rectangle::new((i32::try_from(x).ok()?, area.loc.y.checked_add(inset)?).into(),
            (i32::try_from(thickness).ok()?, area.size.h - 2 * inset).into()))
    };
    let origin_x = i32::try_from((ghost_left + left as f64) as i64).ok()?;
    origin_x.checked_add(tile.size.w)?;
    let ghost_origin = (origin_x, area.loc.y).into();
    Some(StripDragPreview { ghost, ghost_origin, marker })
}

/// Per-original-index visual translations for the insertion preview. Keep
/// the current autoscroll origin: the final drop may independently reveal
/// the focused tile. Widths stay attached to each original client.
pub fn strip_reorder_offsets(area: Rectangle<i32, Logical>, sides: &[SnapSide], source: usize, target: usize) -> Option<Vec<i32>> {
    strip_scroll_bounds(sides, area.size.w)?;
    let width = snap_rect(area, *sides.get(source)?, SizeLimits::default())?.size.w;
    if target >= sides.len() { return None; }
    let mut offsets = vec![0; sides.len()];
    if target > source {
        offsets[source + 1..=target].fill(-width);
    } else if target < source {
        offsets[target..source].fill(width);
    }
    Some(offsets)
}

/// Preserve each client's visual position across a committed reorder or
/// cancellation. The supplied origins must already be in destination order.
pub fn strip_settle_offsets(area: Rectangle<i32, Logical>, sides: &[SnapSide], visual_origins: &[i32]) -> Option<Vec<i32>> {
    strip_scroll_bounds(sides, area.size.w)?;
    if sides.len() != visual_origins.len() { return None; }
    sides.iter().zip(visual_origins).map(|(&side, &origin)| {
        let rect = snap_rect(area, side, SizeLimits::default())?;
        origin.checked_add(rect.size.w)?;
        origin.checked_sub(rect.loc.x)
    }).collect()
}

pub fn strip_insert_plan(area: Rectangle<i32, Logical>, limits: &[SizeLimits], weights: &[u32], sides: &[SnapSide], source: usize, target: usize, columns: u8, scroll: i32) -> Option<Vec<SnapSide>> {
    let old_scroll = strip_scroll_origin(sides.first().copied());
    if viewport_strip_plan(area, limits, weights, source, columns, old_scroll)?.as_slice() != sides
        || target >= sides.len() { return None; }
    let mut limits = limits.to_vec();
    let mut weights = weights.to_vec();
    if source != target {
        move_strip_item(&mut limits, source, target);
        move_strip_item(&mut weights, source, target);
    }
    viewport_strip_plan(area, &limits, &weights, target, columns, scroll)
}

/// Reorder adjacent strip windows while carrying each client's own width
/// preference and constraints. The focused client remains the focus.
pub fn strip_swap_plan(area: Rectangle<i32, Logical>, limits: &[SizeLimits], weights: &[u32], sides: &[SnapSide], source: usize, columns: u8, direction: FocusDirection) -> Option<(usize, Vec<SnapSide>)> {
    let target = match direction {
        FocusDirection::Left => source.checked_sub(1)?,
        FocusDirection::Right => source.checked_add(1)?,
        _ => return None,
    };
    if target >= sides.len() { return None; }
    let scroll = strip_scroll_origin(sides.first().copied());
    if viewport_strip_plan(area, limits, weights, source, columns, scroll)?.as_slice() != sides { return None; }
    let mut new_limits = limits.to_vec();
    let mut new_weights = weights.to_vec();
    new_limits.swap(source, target);
    new_weights.swap(source, target);
    let plan = viewport_strip_plan(area, &new_limits, &new_weights, target, columns, scroll)?;
    Some((target, plan))
}

/// Largest actual density in a paged viewport. Continuous strips have no pages.
pub fn viewport_density(sides: &[SnapSide]) -> Option<u8> {
    if sides.is_empty() || sides.len() > MAX_AUTO_WINDOWS { return None; }
    sides.iter().try_fold(0, |density, side| match side {
        SnapSide::Viewport(cell) if !cell.is_strip() => Some(density.max(cell.columns())),
        _ => None,
    })
}

/// Preflight a neighboring reorder, including a page-boundary crossing. Carry
/// each client's hints and relative weight with it, retain the actual density,
/// and reveal the moved client. Unrelated pages retain their local fallbacks;
/// affected pages must honor their weights without introducing new fallbacks.
pub fn viewport_swap_plan(
    usable: Rectangle<i32, Logical>, limits: &[SizeLimits], weights: &[u32],
    sides: &[SnapSide], source: usize, direction: FocusDirection, preferred: u8,
) -> Option<(usize, Vec<SnapSide>)> {
    if limits.len() != weights.len() || limits.len() != sides.len() { return None; }
    let density = viewport_density(sides)?;
    let SnapSide::Viewport(current) = *sides.get(source)? else { return None; };
    if current.offscreen() { return None; }
    let target = match direction {
        FocusDirection::Left => source.checked_sub(1)?,
        FocusDirection::Right => source.checked_add(1)?,
        _ => return None,
    };
    if target >= limits.len()
        || viewport_weighted_plan(usable, limits, weights, source, preferred)?.as_slice() != sides
    { return None; }
    let mut limits = limits.to_vec();
    let mut weights = weights.to_vec();
    limits.swap(source, target);
    weights.swap(source, target);
    let per_page = usize::from(density);
    let source_page = source / per_page;
    let target_page = target / per_page;
    let plan = viewport_page_plan(usable, &limits, &weights, target, density, Some(source_page))?;
    if target_page != source_page {
        let start = target_page * per_page;
        let end = (start + per_page).min(weights.len());
        let target_cells = viewport_page_cells(usable, &limits[start..end], &weights[start..end], 0)?;
        if plan[start..end] != target_cells { return None; }
    }
    (viewport_weighted_plan(usable, &limits, &weights, target, preferred)? == plan)
        .then_some((target, plan))
}

/// Index-only variant for callers that reflow after exchanging stable slots.
#[cfg(test)]
pub fn viewport_swap_index(
    usable: Rectangle<i32, Logical>, limits: &[SizeLimits], weights: &[u32],
    sides: &[SnapSide], source: usize, direction: FocusDirection, preferred: u8,
) -> Option<usize> {
    viewport_swap_plan(usable, limits, weights, sides, source, direction, preferred)
        .map(|(target, _)| target)
}

/// Verify a uniform page or strip translation without any change to cell sizes or
/// membership. Return old minus new origin, the visual offset needed to
/// keep every window in the same apparent position at the start of a slide.
pub fn viewport_translation(old: &[SnapSide], new: &[SnapSide], width: i32) -> Option<i32> {
    if old.is_empty() || old.len() != new.len() || width <= 0 { return None; }
    let mut delta = None;
    for (&old, &new) in old.iter().zip(new) {
        let (SnapSide::Viewport(a), SnapSide::Viewport(b)) = (old, new) else { return None; };
        if !a.same_slot(b) { return None; }
        let shift = match (a.strip, b.strip) {
            (Some(a), Some(b)) => a.x.checked_sub(b.x)?,
            (None, None) => {
                let pages = i32::from(a.page_delta) - i32::from(b.page_delta);
                if pages.abs() >= MAX_AUTO_WINDOWS as i32 { return None; }
                width.checked_mul(pages)?
            }
            _ => return None,
        };
        if shift == 0 || delta.is_some_and(|previous| previous != shift) { return None; }
        delta = Some(shift);
    }
    delta
}

/// Available pages on either side of the current page. Reject inconsistent
/// plans rather than allowing a gesture into an empty page.
pub fn viewport_page_range(sides: &[SnapSide]) -> Option<(u8, u8)> {
    if sides.is_empty() || sides.len() > MAX_AUTO_WINDOWS { return None; }
    let mut pages = [false; MAX_AUTO_WINDOWS * 2 - 1];
    let center = MAX_AUTO_WINDOWS as i32 - 1;
    let (mut first, mut last) = (0i32, 0i32);
    for &side in sides {
        let SnapSide::Viewport(cell) = side else { return None; };
        if cell.is_strip() { return None; }
        let page = i32::from(cell.page_delta);
        let index = usize::try_from(center + page).ok()?;
        *pages.get_mut(index)? = true;
        first = first.min(page);
        last = last.max(page);
    }
    if last - first >= MAX_AUTO_WINDOWS as i32 { return None; }
    if (first..=last).any(|page| !pages[(center + page) as usize]) { return None; }
    Some(((-first) as u8, last as u8))
}

/// Jump to the adjacent page, preserving the column index when possible.
#[cfg(test)]
pub fn viewport_page_target(sides: &[SnapSide], source: usize, next: bool) -> Option<usize> {
    viewport_page_target_at(sides, source, if next { 1 } else { -1 })
}

/// The actual plan (including fallback density) determines page membership.
pub fn viewport_page_target_at(sides: &[SnapSide], source: usize, wanted: i8) -> Option<usize> {
    let SnapSide::Viewport(current) = *sides.get(source)? else { return None; };
    if current.is_strip() || current.offscreen() || wanted == 0 { return None; }
    sides.iter().enumerate().filter_map(|(index, &side)| {
        let SnapSide::Viewport(cell) = side else { return None; };
        (cell.page_delta == wanted).then_some((index, current.cell.column.abs_diff(cell.cell.column)))
    }).min_by_key(|&(_, distance)| distance).map(|(index, _)| index)
}

/// Find the nearest tile by its allocated geometry, not its client's
/// asynchronously committed buffer size. Refuse stale or incompatible plans,
/// and require the same plan after swapping hints so later reflows preserve
/// the requested exchange rather than unexpectedly rearrange the grid.
pub fn tile_swap_target(
    usable: Rectangle<i32, Logical>,
    limits: &[SizeLimits],
    sides: &[SnapSide],
    source: usize,
    direction: FocusDirection,
) -> Option<usize> {
    if auto_tile_plan(usable, limits)?.as_slice() != sides {
        return None;
    }
    let origin = snap_rect(usable, *sides.get(source)?, *limits.get(source)?)?;
    let target = sides.iter().zip(limits).enumerate()
        .filter(|(index, _)| *index != source)
        .filter_map(|(index, (&side, &limit))| {
            let rect = snap_rect(usable, side, limit)?;
            Some((index, directional_score(origin, rect, direction)?))
        })
        .min_by_key(|(_, score)| *score)?.0;
    let mut swapped = limits.to_vec();
    swapped.swap(source, target);
    (auto_tile_plan(usable, &swapped)?.as_slice() == sides).then_some(target)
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
    fn dynamic_layout_fills_one_window_and_reuses_balanced_partitions() {
        let area = rect(-30, 40, 1001, 701);
        let limits = [SizeLimits::default(); 5];
        assert_eq!(auto_tile_plan(area, &[]), Some(Vec::new()));
        assert_eq!(auto_tile_plan(area, &limits[..1]), Some(vec![SnapSide::Fill]));
        assert_eq!(snap_rect(area, SnapSide::Fill, limits[0]), Some(area));
        for count in 2..=4 {
            assert_eq!(auto_tile_plan(area, &limits[..count]), tile_plan(area, &limits[..count], TileMode::Balanced));
        }
        assert_eq!(auto_tile_plan(area, &limits).unwrap().len(), 5);
        assert_eq!(tile_plan(area, &limits[..1], TileMode::Balanced), None);
    }

    #[test]
    fn strip_insertion_preserves_other_order_and_widths() {
        let area = rect(-40, 20, 1000, 600);
        let limits = [SizeLimits::default(); 5];
        let weights = [4, 6, 2, 8, 3].map(|w| w * VIEWPORT_WEIGHT_STEP);
        let sides = viewport_strip_plan(area, &limits, &weights, 0, 2, 0).unwrap();
        assert_eq!(strip_drop_target(&sides, 1000, 0, 250.0), Some(0));
        assert_eq!(strip_drop_target(&sides, 1000, 0, 875.0), Some(0));
        assert_eq!(strip_drop_target(&sides, 1000, 0, 876.0), Some(1));
        assert_eq!(strip_drop_target(&sides, 1000, 0, 10000.0), Some(4));
        assert_eq!(strip_drop_target(&sides, 1000, 0, f64::NAN), None);
        let plan = strip_insert_plan(area, &limits, &weights, &sides, 0, 4, 2, 1000).unwrap();
        let mut order = [0, 1, 2, 3, 4];
        assert!(move_strip_item(&mut order, 0, 4));
        assert_eq!(order, [1, 2, 3, 4, 0]);
        for (new, old) in order.into_iter().enumerate() {
            assert_eq!(snap_rect(area, plan[new], limits[old]).unwrap().size,
                snap_rect(area, sides[old], limits[old]).unwrap().size);
        }
        let focus = snap_rect(area, plan[4], limits[0]).unwrap();
        assert!(focus.loc.x >= area.loc.x && focus.loc.x + focus.size.w <= area.loc.x + area.size.w);
        assert!(move_strip_item(&mut order, 4, 0));
        assert_eq!(order, [0, 1, 2, 3, 4]);
        assert!(!move_strip_item(&mut order, 0, 5));
    }

    #[test]
    fn strip_resize_reaches_every_pixel_without_changing_neighbor_widths() {
        let area = rect(-40, 20, 1000, 600);
        let limits = [SizeLimits::default(); 4];
        let weights = [DEFAULT_VIEWPORT_WEIGHT; 4];
        let sides = viewport_strip_plan(area, &limits, &weights, 0, 2, 0).unwrap();
        let (edge, resize) = strip_resize_plan(area, &limits, &weights, &sides, 0, 2, (459.0, 100.0).into()).unwrap();
        assert_eq!(edge, 460);
        for x in 85..=960 {
            let (actual, weight, plan) = resize.choice(f64::from(x), edge).unwrap();
            assert_eq!(actual, x);
            assert_eq!(strip_scroll_origin(plan.first().copied()), 0);
            assert_eq!(snap_rect(area, plan[0], limits[0]).unwrap().size.w, x + 40);
            for index in 1..4 {
                assert_eq!(snap_rect(area, plan[index], limits[index]).unwrap().size.w, 500);
            }
            if x == edge { assert_eq!(weight, DEFAULT_VIEWPORT_WEIGHT); }
        }
        assert!(resize.choice(f64::NAN, edge).is_none());
        assert!(strip_resize_plan(area, &limits, &weights, &sides, 0, 2, (100.0, 100.0).into()).is_none());
    }

    #[test]
    fn strip_drag_preview_marks_exact_insertion_side_and_clips_to_usable_area() {
        let area = rect(-40, 20, 1000, 600);
        let limits = [SizeLimits::default(); 4];
        let weights = [DEFAULT_VIEWPORT_WEIGHT; 4];
        let sides = viewport_strip_plan(area, &limits, &weights, 1, 2, 200).unwrap();
        let target = strip_drop_target(&sides, 1000, 1, 950.0 + 300.0).unwrap();
        assert_eq!(target, 2);
        let right = strip_drag_preview(area, &sides, 1, target, -300, 950.0).unwrap();
        assert_eq!(right.ghost, rect(660, 20, 300, 600));
        assert_eq!(right.ghost_origin, (660, 20).into());
        assert_eq!(right.marker, Some(rect(954, 32, 6, 576)));
        let left = strip_drag_preview(area, &sides, 1, 0, 200, 100.0).unwrap();
        assert_eq!(left.ghost, rect(-40, 20, 350, 600));
        assert_eq!(left.ghost_origin, (-190, 20).into());
        assert_eq!(left.marker, Some(rect(-40, 32, 6, 576)));
        let no_op = strip_drag_preview(area, &sides, 1, 1, 0, 500.0).unwrap();
        assert_eq!(no_op.marker, None);
        assert!(strip_drag_preview(area, &sides, 1, 4, 0, 500.0).is_none());
        assert!(strip_drag_preview(area, &sides, 1, 0, 201, 500.0).is_none());
        assert!(strip_drag_preview(area, &sides, 1, 0, 0, f64::NAN).is_none());
    }

    #[test]
    fn strip_settle_preserves_each_visual_origin_after_reorder_and_scroll() {
        let area = rect(-40, 20, 1001, 600);
        let weights = [1, 8, 3, 7, 2].map(|w| w * VIEWPORT_WEIGHT_STEP);
        let limits = [SizeLimits::default(); 5];
        for source in 0..weights.len() {
            let old = viewport_strip_plan(area, &limits, &weights, source, 2, 0).unwrap();
            let (before, after) = strip_scroll_bounds(&old, area.size.w).unwrap();
            for target in 0..weights.len() {
                let offsets = strip_reorder_offsets(area, &old, source, target).unwrap();
                for scroll in [0, before, before + after] {
                    let delta = before - scroll;
                    // Mid-animation neighbors and a separately positioned ghost.
                    let mut origins: Vec<_> = old.iter().zip(&offsets).map(|(&side, &offset)| {
                        snap_rect(area, side, SizeLimits::default()).unwrap().loc.x + delta + offset / 2
                    }).collect();
                    origins[source] = area.loc.x + 17;
                    let cancel = strip_settle_offsets(area, &old, &origins).unwrap();
                    for (i, &offset) in cancel.iter().enumerate() {
                        assert_eq!(snap_rect(area, old[i], limits[i]).unwrap().loc.x + offset, origins[i]);
                    }
                    let new = strip_insert_plan(area, &limits, &weights, &old, source, target, 2, scroll).unwrap();
                    move_strip_item(&mut origins, source, target);
                    let settle = strip_settle_offsets(area, &new, &origins).unwrap();
                    for (i, &offset) in settle.iter().enumerate() {
                        assert_eq!(snap_rect(area, new[i], limits[i]).unwrap().loc.x + offset, origins[i]);
                    }
                }
            }
        }
        let plan = viewport_strip_plan(area, &limits, &weights, 0, 2, 0).unwrap();
        assert!(strip_settle_offsets(area, &plan, &[0]).is_none());
        assert!(strip_settle_offsets(area, &plan, &[i32::MAX; 5]).is_none());
    }

    #[test]
    fn strip_preview_offsets_open_exact_gap_without_repacking_or_changing_widths() {
        let area = rect(-40, 20, 1001, 600);
        let limits = [SizeLimits::default(); 5];
        let weights = [1, 8, 3, 7, 2].map(|w| w * VIEWPORT_WEIGHT_STEP);
        for source in 0..weights.len() {
            let sides = viewport_strip_plan(area, &limits, &weights, source, 2, 0).unwrap();
            let original_scroll = strip_scroll_origin(sides.first().copied());
            for target in 0..weights.len() {
                let offsets = strip_reorder_offsets(area, &sides, source, target).unwrap();
                let plan = strip_insert_plan(area, &limits, &weights, &sides, source, target, 2, original_scroll).unwrap();
                let new_scroll = strip_scroll_origin(plan.first().copied());
                let mut order: Vec<_> = (0..weights.len()).collect();
                move_strip_item(&mut order, source, target);
                for (slot, old) in order.into_iter().enumerate() {
                    let before = snap_rect(area, sides[old], limits[old]).unwrap();
                    let after = snap_rect(area, plan[slot], limits[old]).unwrap();
                    assert_eq!(before.size, after.size);
                    if old != source {
                        assert_eq!(before.loc.x + offsets[old], after.loc.x + new_scroll - original_scroll);
                    }
                }
                assert_eq!(offsets[source], 0);
            }
        }
    }

    #[test]
    fn strip_drag_preview_tracks_scrolled_boundary_instead_of_final_layout() {
        let area = rect(0, 0, 1000, 600);
        let limits = [SizeLimits::default(); 4];
        let weights = [DEFAULT_VIEWPORT_WEIGHT; 4];
        let sides = viewport_strip_plan(area, &limits, &weights, 0, 2, 0).unwrap();
        for offset in [-200, -300, -400, -500] {
            let target = strip_drop_target(&sides, 1000, 0, 800.0 - f64::from(offset)).unwrap();
            assert_eq!(target, 1 + usize::from(offset <= -500));
            let preview = strip_drag_preview(area, &sides, 0, target, offset, 800.0).unwrap();
            let gap = (target as i32 + 1) * 500 + offset;
            assert_eq!(preview.marker.unwrap().loc.x, (gap - 3).clamp(0, 994));
            assert_eq!(preview.ghost, rect(550, 0, 450, 600));
        }
    }

    #[test]
    fn strip_left_resize_keeps_right_edge_and_following_tiles_fixed() {
        let area = rect(-40, 20, 1000, 600);
        let limits = [SizeLimits::default(); 4];
        let weights = [DEFAULT_VIEWPORT_WEIGHT; 4];
        let sides = viewport_strip_plan(area, &limits, &weights, 1, 2, 200).unwrap();
        let (edge, resize) = strip_resize_plan(area, &limits, &weights, &sides, 1, 2, (260.0, 100.0).into()).unwrap();
        assert_eq!(edge, 260);
        let fixed = snap_rect(area, sides[1], limits[1]).unwrap();
        for wanted in -40..=460 {
            let (x, _, plan) = resize.choice(f64::from(wanted), edge).unwrap();
            assert_eq!(x, wanted);
            let tile = snap_rect(area, plan[1], limits[1]).unwrap();
            assert_eq!(tile.loc.x, wanted);
            assert_eq!(tile.loc.x + tile.size.w, fixed.loc.x + fixed.size.w);
            for index in [2, 3] {
                assert_eq!(snap_rect(area, plan[index], limits[index]), snap_rect(area, sides[index], limits[index]));
            }
            assert_eq!(snap_rect(area, plan[0], limits[0]).unwrap().size.w, 500);
        }
        assert_eq!(resize.choice(-10000.0, edge).unwrap().0, -40);
        assert_eq!(resize.choice(10000.0, edge).unwrap().0, 460);
        let short = viewport_strip_plan(area, &limits[..1], &weights[..1], 0, 2, 0).unwrap();
        assert!(strip_resize_plan(area, &limits[..1], &weights[..1], &short, 0, 2, (-39.0, 100.0).into()).is_none());
    }

    #[test]
    fn strip_resize_keeps_scrolled_focus_visible_and_honors_width_limits() {
        let area = rect(0, 0, 1000, 600);
        let normal = SizeLimits::default();
        let limits = [normal, SizeLimits { min: (400, 0).into(), max: (650, 0).into() }, normal, normal];
        let weights = [DEFAULT_VIEWPORT_WEIGHT; 4];
        let sides = viewport_strip_plan(area, &limits, &weights, 1, 2, 200).unwrap();
        let (edge, resize) = strip_resize_plan(area, &limits, &weights, &sides, 1, 2, (799.0, 100.0).into()).unwrap();
        assert_eq!(edge, 800);
        assert_eq!(resize.choice(-10000.0, edge).unwrap().0, 700);
        let (x, _, plan) = resize.choice(10000.0, edge).unwrap();
        assert_eq!(x, 950);
        assert_eq!(strip_scroll_origin(plan.first().copied()), 200);
        let last = viewport_strip_plan(area, &limits, &weights, 3, 2, 1000).unwrap();
        assert!(strip_resize_plan(area, &limits, &weights, &last, 3, 2, (999.0, 100.0).into()).is_none());
    }

    #[test]
    fn strip_swap_carries_width_and_hints_with_clients_and_preserves_focus() {
        let area = rect(0, 0, 1000, 600);
        let limits = [SizeLimits::default(), SizeLimits { min: (700, 0).into(), max: (800, 0).into() }, SizeLimits::default()];
        let weights = [4, 6, 2].map(|w| w * VIEWPORT_WEIGHT_STEP);
        let sides = viewport_strip_plan(area, &limits, &weights, 0, 2, 0).unwrap();
        let (target, plan) = strip_swap_plan(area, &limits, &weights, &sides, 0, 2, FocusDirection::Right).unwrap();
        assert_eq!(target, 1);
        for (new, old) in [(0, 1), (1, 0), (2, 2)] {
            assert_eq!(snap_rect(area, plan[new], limits[old]).unwrap().size, snap_rect(area, sides[old], limits[old]).unwrap().size);
        }
        let focused = snap_rect(area, plan[target], limits[0]).unwrap();
        assert!(focused.loc.x >= 0 && focused.loc.x + focused.size.w <= 1000);
        assert!(strip_swap_plan(area, &limits, &weights, &sides, 0, 2, FocusDirection::Left).is_none());
        assert!(strip_swap_plan(area, &limits, &weights, &sides, 0, 2, FocusDirection::Up).is_none());
    }

    #[test]
    fn strip_swipe_settles_variable_widths_without_page_rounding() {
        let area = rect(-40, 20, 1000, 600);
        let limits = [SizeLimits::default(); 4];
        let weights = [4, 6, 2, 4].map(|w| w * VIEWPORT_WEIGHT_STEP);
        let plan = viewport_strip_plan(area, &limits, &weights, 0, 2, 0).unwrap();
        assert_eq!(strip_scroll_bounds(&plan, 1000), Some((0, 1000)));
        assert_eq!(strip_swipe_target(&plan, 1000, 0, -300), Some((1, 300)));
        // The first tile would be clipped at scroll 50, so settle back.
        assert_eq!(strip_swipe_target(&plan, 1000, 0, -50), Some((0, 0)));
        assert_eq!(strip_swipe_target(&plan, 1000, 0, -10_000), Some((3, 1000)));
        assert_eq!(strip_swipe_target(&plan, 1000, 0, 0), None);
        let settled = viewport_strip_plan(area, &limits, &weights, 1, 2, 300).unwrap();
        assert_eq!(strip_scroll_bounds(&settled, 1000), Some((300, 700)));
        assert_eq!(strip_swipe_target(&settled, 1000, 1, 300), Some((0, 0)));
        assert_eq!(viewport_translation(&plan, &settled, 1000), Some(300));
        // The same focused tile can settle at a different pixel origin.
        assert_eq!(strip_swipe_target(&settled, 1000, 1, -100), Some((1, 400)));
        assert_eq!(strip_scroll_bounds(&[plan[0], plan[2]], 1000), None);
        assert_eq!(strip_scroll_bounds(&[SnapSide::Fill], 1000), None);
        assert_eq!(strip_scroll_bounds(&[], 1000), None);
    }

    #[test]
    fn strip_swipe_targets_are_visible_and_translation_is_continuous() {
        let area = rect(-23, 0, 997, 600);
        let limits = [SizeLimits::default(); 6];
        let weights = [1, 8, 3, 7, 2, 5].map(|w| w * VIEWPORT_WEIGHT_STEP);
        for source in 0..weights.len() {
            let plan = viewport_strip_plan(area, &limits, &weights, source, 2, 0).unwrap();
            let (before, after) = strip_scroll_bounds(&plan, area.size.w).unwrap();
            for displacement in (-after..=before).step_by(7) {
                if displacement == 0 { continue; }
                let (target, scroll) = strip_swipe_target(&plan, area.size.w, source, displacement).unwrap();
                let settled = viewport_strip_plan(area, &limits, &weights, target, 2, scroll).unwrap();
                assert_eq!(strip_scroll_origin(settled.first().copied()), scroll);
                let tile = snap_rect(area, settled[target], limits[target]).unwrap();
                assert!(tile.loc.x >= area.loc.x && tile.loc.x + tile.size.w <= area.loc.x + area.size.w);
                for (&old, &new) in plan.iter().zip(&settled) {
                    let a = snap_rect(area, old, SizeLimits::default()).unwrap();
                    let b = snap_rect(area, new, SizeLimits::default()).unwrap();
                    assert_eq!(a.size, b.size);
                    assert_eq!(a.loc.x - b.loc.x, scroll - before);
                }
            }
        }
    }

    #[test]
    fn continuous_strip_keeps_independent_widths_and_reveals_focus_minimally() {
        let area = rect(-40, 20, 1000, 600);
        let limits = [SizeLimits::default(); 4];
        let weights = [4, 6, 2, 4].map(|w| w * VIEWPORT_WEIGHT_STEP);
        let first = viewport_strip_plan(area, &limits, &weights, 0, 2, 0).unwrap();
        let second = viewport_strip_plan(area, &limits, &weights, 1, 2, 0).unwrap();
        let fourth = viewport_strip_plan(area, &limits, &weights, 3, 2, 250).unwrap();
        assert_eq!(strip_scroll_origin(first.first().copied()), 0);
        assert_eq!(strip_scroll_origin(second.first().copied()), 250);
        assert_eq!(strip_scroll_origin(fourth.first().copied()), 1000);
        assert_eq!(viewport_translation(&first, &second, area.size.w), Some(250));
        assert_eq!(viewport_translation(&second, &fourth, area.size.w), Some(750));
        let widths = [500, 750, 250, 500];
        for plan in [&first, &second, &fourth] {
            let mut last = None;
            for (index, &side) in plan.iter().enumerate() {
                let tile = snap_rect(area, side, limits[index]).unwrap();
                assert_eq!(tile.size.w, widths[index]);
                if let Some(edge) = last { assert_eq!(tile.loc.x, edge); }
                last = Some(tile.loc.x + tile.size.w);
            }
        }
        assert_eq!(ViewportClip::for_side(area, Some(second[0])), ViewportClip::Cell(rect(-40, 20, 250, 600)));
        assert_eq!(viewport_page_range(&second), None);
        assert_eq!(viewport_page_target_at(&second, 1, 1), None);
        assert_eq!(viewport_strip_plan(area, &limits, &weights, 1, 2, 250), Some(second.clone()));
        assert_eq!(viewport_strip_plan(area, &limits, &weights, 0, 2, 1000), Some(first));
    }

    #[test]
    fn continuous_strip_width_change_and_size_limits_do_not_repack_neighbors() {
        let area = rect(0, 0, 1001, 600);
        let normal = SizeLimits::default();
        let limits = [normal, SizeLimits { min: (700, 0).into(), max: (800, 0).into() }, normal];
        let weights = [DEFAULT_VIEWPORT_WEIGHT; 3];
        let plan = viewport_strip_plan(area, &limits, &weights, 0, 2, 0).unwrap();
        assert_eq!(snap_rect(area, plan[1], limits[1]).unwrap().size.w, 700);
        let (weight, grown) = viewport_strip_width_change(area, &limits, &weights, &plan, 0, 2, ViewportWidthChange::Grow).unwrap();
        assert_eq!(weight, 5 * VIEWPORT_WEIGHT_STEP);
        assert_eq!(snap_rect(area, grown[0], normal).unwrap().size.w, 625);
        for index in [1, 2] {
            assert_eq!(snap_rect(area, grown[index], limits[index]).unwrap().size, snap_rect(area, plan[index], limits[index]).unwrap().size);
        }
        let too_wide = [SizeLimits { min: (1002, 0).into(), max: (0, 0).into() }];
        assert!(viewport_strip_plan(area, &too_wide, &[DEFAULT_VIEWPORT_WEIGHT], 0, 2, 0).is_none());
        let too_tall = [SizeLimits { min: (0, 601).into(), max: (0, 0).into() }];
        assert!(viewport_strip_plan(area, &too_tall, &[DEFAULT_VIEWPORT_WEIGHT], 0, 2, 0).is_none());
        let solo = viewport_strip_plan(area, &[normal], &[DEFAULT_VIEWPORT_WEIGHT], 0, 2, 999).unwrap();
        assert_eq!(snap_rect(area, solo[0], normal), Some(rect(0, 0, 500, 600)));
    }

    #[test]
    fn precision_drag_reaches_each_valid_pixel_and_preserves_other_tiles() {
        let area = rect(-40, 20, 1201, 701);
        let normal = SizeLimits::default();
        let limits = [normal, SizeLimits { min: (300, 0).into(), max: (0, 0).into() }, normal, normal];
        let weights = [DEFAULT_VIEWPORT_WEIGHT; 4];
        let sides = viewport_weighted_plan(area, &limits, &weights, 0, 3).unwrap();
        let x = snap_rect(area, sides[1], limits[1]).unwrap().loc.x;
        let boundary = viewport_boundary(area, &sides, 0, (f64::from(x)-1.0, 30.0).into()).unwrap();
        let drag = viewport_boundary_plan(area, &limits, &weights, &sides, boundary).unwrap();
        let lo = drag.x_at(drag.low);
        let hi = drag.x_at(drag.high);
        assert_eq!(hi, 460);
        for wanted in lo..=hi {
            let choice = drag.choice(f64::from(wanted), x).unwrap();
            assert_eq!(choice.x, wanted);
            assert_eq!(choice.weights[0] + choice.weights[1], 8 * VIEWPORT_WEIGHT_STEP);
            assert_eq!(snap_rect(area, choice.sides[1], limits[1]).unwrap().loc.x, wanted);
            for index in [2, 3] {
                assert_eq!(snap_rect(area, choice.sides[index], limits[index]), snap_rect(area, sides[index], limits[index]));
            }
        }
        assert_eq!(drag.choice(10000.0, x).unwrap().x, hi);
        assert_eq!(drag.choice(f64::from(x), hi).unwrap().weights, [DEFAULT_VIEWPORT_WEIGHT; 2]);
        assert!(drag.choice(f64::NAN, x).is_none());
        assert!(viewport_boundary(area, &sides, 0, (-39.0, 30.0).into()).is_none());
        assert!(viewport_boundary(area, &sides, 0, (f64::from(x)-25.0, 30.0).into()).is_none());
        assert!(viewport_boundary(area, &sides, 3, (f64::from(x), 30.0).into()).is_none());
    }

    #[test]
    fn precision_drag_second_divider_retains_ratio_on_output_resize() {
        let area = rect(-13, 30, 997, 700);
        let limits = [SizeLimits::default(); 6];
        let weights = [2, 5, 3, 8, 4, 2].map(|w| w * VIEWPORT_WEIGHT_STEP);
        let sides = viewport_weighted_plan(area, &limits, &weights, 1, 3).unwrap();
        let x = snap_rect(area, sides[2], limits[2]).unwrap().loc.x;
        let boundary = viewport_boundary(area, &sides, 2, (f64::from(x), 100.0).into()).unwrap();
        let drag = viewport_boundary_plan(area, &limits, &weights, &sides, boundary).unwrap();
        let choice = drag.choice(f64::from(x + 7), x).unwrap();
        assert_eq!(choice.x, x + 7);
        assert_eq!(snap_rect(area, choice.sides[0], limits[0]), snap_rect(area, sides[0], limits[0]));
        assert_eq!(&choice.sides[3..], &sides[3..]);
        let mut proposed = weights;
        proposed[1] = choice.weights[0];
        proposed[2] = choice.weights[1];
        let resized = rect(-13, 30, 1994, 700);
        let plan = viewport_weighted_plan(resized, &limits, &proposed, 1, 3).unwrap();
        let boundary2 = snap_rect(resized, plan[2], limits[2]).unwrap().loc.x;
        assert!((boundary2 + 13 - 2 * (choice.x + 13)).abs() <= 1);
        assert_eq!(plan, choice.sides);
    }

    #[test]
    fn precision_drag_enforces_both_maximum_widths_and_preserves_keyboard_steps() {
        let area = rect(0, 0, 1000, 600);
        let limits = [
            SizeLimits { min: (0, 0).into(), max: (600, 0).into() },
            SizeLimits { min: (0, 0).into(), max: (550, 0).into() },
        ];
        let weights = [DEFAULT_VIEWPORT_WEIGHT; 2];
        let sides = viewport_weighted_plan(area, &limits, &weights, 0, 2).unwrap();
        let boundary = viewport_boundary(area, &sides, 0, (499.0, 100.0).into()).unwrap();
        let drag = viewport_boundary_plan(area, &limits, &weights, &sides, boundary).unwrap();
        assert_eq!(drag.choice(-1e9, 500).unwrap().x, 450);
        assert_eq!(drag.choice(1e9, 500).unwrap().x, 600);
        let choice = drag.choice(503.0, 500).unwrap();
        let (weight, grown) = viewport_width_change(area, &limits, &choice.weights, &choice.sides, 0, ViewportWidthChange::Grow).unwrap();
        assert_eq!(weight, choice.weights[0] + VIEWPORT_WEIGHT_STEP);
        assert!(snap_rect(area, grown[0], limits[0]).unwrap().size.w > 503);
    }

    #[test]
    fn precision_drag_nearest_representable_boundary_on_extreme_outputs() {
        let area = rect(0, 0, 2_000_000_000, 600);
        let limits = [SizeLimits::default(); 2];
        let weights = [DEFAULT_VIEWPORT_WEIGHT; 2];
        let sides = viewport_weighted_plan(area, &limits, &weights, 0, 2).unwrap();
        let boundary = viewport_boundary(area, &sides, 1, (1_000_000_000.0, 100.0).into()).unwrap();
        let drag = viewport_boundary_plan(area, &limits, &weights, &sides, boundary).unwrap();
        let choice = drag.choice(1_000_001_900.0, boundary.x).unwrap();
        assert!((i64::from(choice.x) - 1_000_001_900).abs() <= 3815);
        assert_eq!(snap_rect(area, choice.sides[1], limits[1]).unwrap().loc.x, choice.x);
        let first = snap_rect(area, choice.sides[0], limits[0]).unwrap();
        let second = snap_rect(area, choice.sides[1], limits[1]).unwrap();
        assert_eq!(i64::from(first.size.w) + i64::from(second.size.w), 2_000_000_000);
    }

    #[test]
    fn precision_drag_fixed_pairs_and_half_pixel_ties() {
        let area = rect(0, 0, 1000, 600);
        let limits = [SizeLimits::default(); 2];
        let fixed = [MAX_VIEWPORT_WEIGHT; 2];
        let sides = viewport_weighted_plan(area, &limits, &fixed, 0, 2).unwrap();
        let boundary = viewport_boundary(area, &sides, 1, (500.0, 100.0).into()).unwrap();
        assert!(viewport_boundary_plan(area, &limits, &fixed, &sides, boundary).is_none());
        let weights = [DEFAULT_VIEWPORT_WEIGHT; 2];
        let sides = viewport_weighted_plan(area, &limits, &weights, 0, 2).unwrap();
        let drag = viewport_boundary_plan(area, &limits, &weights, &sides, boundary).unwrap();
        assert_eq!(drag.choice(499.5, 500).unwrap().x, 500);
        assert_eq!(drag.choice(499.5, 499).unwrap().x, 499);
        assert_eq!(drag.choice(501.0, 500).unwrap().x, 501);
    }

    #[test]
    fn viewport_reorder_crosses_page_boundary_with_client_weights() {
        let area = rect(-40, 20, 1001, 701);
        let limits = [SizeLimits::default(); 3];
        let weights = [4, 8, 2].map(|w| w * VIEWPORT_WEIGHT_STEP);
        let sides = viewport_weighted_plan(area, &limits, &weights, 1, 2).unwrap();
        let (target, plan) = viewport_swap_plan(area, &limits, &weights, &sides, 1, FocusDirection::Right, 2).unwrap();
        assert_eq!(target, 2);
        assert_eq!(viewport_swap_index(area, &limits, &weights, &sides, 1, FocusDirection::Right, 2), Some(2));
        let reordered = [weights[0], weights[2], weights[1]];
        assert_eq!(viewport_weighted_plan(area, &limits, &reordered, target, 2), Some(plan.clone()));
        assert_eq!(viewport_density(&plan), Some(2));
        assert_eq!(snap_rect(area, plan[0], limits[0]).unwrap().size.w, 667);
        assert_eq!(snap_rect(area, plan[1], limits[2]).unwrap().size.w, 334);
        assert!(!matches!(plan[target], SnapSide::Viewport(cell) if cell.offscreen()));
        assert!(viewport_swap_plan(area, &limits, &weights, &sides, 0, FocusDirection::Left, 2).is_none());
        assert!(viewport_swap_plan(area, &limits, &weights, &sides, 1, FocusDirection::Down, 2).is_none());
    }

    #[test]
    fn viewport_reorder_rejects_hint_fallback_repacking_and_stale_plans() {
        let area = rect(0, 0, 1000, 600);
        let normal = SizeLimits::default();
        let limits = [normal, normal, SizeLimits { min: (600, 0).into(), max: (0, 0).into() }];
        let weights = [4, 8, 2].map(|w| w * VIEWPORT_WEIGHT_STEP);
        let sides = viewport_weighted_plan(area, &limits, &weights, 1, 2).unwrap();
        assert!(viewport_swap_plan(area, &limits, &weights, &sides, 1, FocusDirection::Right, 2).is_none());
        // The same cells at a newly requested density are a stale plan.
        assert!(viewport_swap_plan(area, &[normal; 3], &weights, &sides, 1, FocusDirection::Right, 3).is_none());
        assert!(viewport_swap_plan(area, &limits, &weights[..2], &sides, 1, FocusDirection::Right, 2).is_none());
        assert!(viewport_swap_plan(area, &limits, &weights, &sides, 2, FocusDirection::Left, 2).is_none());
        assert!(viewport_swap_plan(area, &limits, &weights, &sides, usize::MAX, FocusDirection::Right, 2).is_none());
    }

    #[test]
    fn viewport_reorder_preserves_unrelated_page_fallback() {
        let area = rect(0, 0, 1000, 600);
        let normal = SizeLimits::default();
        let minimum = SizeLimits { min: (490, 0).into(), max: (0, 0).into() };
        let limits = [normal, minimum, normal, normal, normal];
        let weights = [5, 4, 8, 4, 2].map(|w| w * VIEWPORT_WEIGHT_STEP);
        let sides = viewport_weighted_plan(area, &limits, &weights, 3, 2).unwrap();
        let (target, plan) = viewport_swap_plan(area, &limits, &weights, &sides, 3, FocusDirection::Right, 2).unwrap();
        assert_eq!(target, 4);
        assert_eq!(snap_rect(area, plan[0], limits[0]).unwrap().size.w, 500);
        assert_eq!(snap_rect(area, plan[1], limits[1]).unwrap().size.w, 500);
        assert_eq!(snap_rect(area, plan[2], limits[2]).unwrap().size.w, 800);
    }

    #[test]
    fn proportional_viewport_weights_preserve_translation_slots() {
        let area = rect(0, 0, 1001, 600);
        let limits = [SizeLimits::default(); 4];
        let first = viewport_weighted_plan(area, &limits, &[1, 2, 1, 2].map(|w| w * VIEWPORT_WEIGHT_STEP), 0, 2).unwrap();
        let next = viewport_weighted_plan(area, &limits, &[2, 4, 2, 4].map(|w| w * VIEWPORT_WEIGHT_STEP), 2, 2).unwrap();
        assert_eq!(viewport_translation(&first, &next, 1001), Some(1001));
    }

    #[test]
    fn weighted_viewport_cells_partition_odd_width_and_preserve_page_translation() {
        let area = rect(-40, 20, 1001, 701);
        let limits = [SizeLimits::default(); 5];
        let weights = [8, 4, 2, 4, 4].map(|w| w * VIEWPORT_WEIGHT_STEP);
        let first = viewport_weighted_plan(area, &limits, &weights, 0, 3).unwrap();
        let mut cursor = area.loc.x;
        for (index, side) in first[..3].iter().enumerate() {
            let cell = snap_rect(area, *side, limits[index]).unwrap();
            assert_eq!(cell.loc.x, cursor);
            cursor += cell.size.w;
        }
        assert_eq!(cursor, area.loc.x + area.size.w);
        assert_eq!(snap_rect(area, first[0], limits[0]).unwrap().size.w, 572);
        assert_eq!(snap_rect(area, first[1], limits[1]).unwrap().size.w, 286);
        assert_eq!(snap_rect(area, first[2], limits[2]).unwrap().size.w, 143);
        let next = viewport_weighted_plan(area, &limits, &weights, 4, 3).unwrap();
        assert_eq!(viewport_translation(&first, &next, area.size.w), Some(1001));
        for offset in 0..=1001 {
            let mut x = area.loc.x;
            for side in &next {
                if let ViewportClip::Cell(cell) = ViewportClip::for_side_at_offset(area, Some(*side), offset) {
                    assert_eq!(cell.loc.x, x);
                    x += cell.size.w;
                }
            }
            assert_eq!(x, area.loc.x + area.size.w);
        }
    }

    #[test]
    fn weighted_fallback_is_local_to_the_constrained_page() {
        let area = rect(0, 0, 1000, 600);
        let normal = SizeLimits::default();
        let minimum = SizeLimits { min: (490, 0).into(), max: (0, 0).into() };
        let limits = [normal, minimum, normal, normal];
        let weights = [5, 4, 8, 4].map(|w| w * VIEWPORT_WEIGHT_STEP);
        let plan = viewport_weighted_plan(area, &limits, &weights, 2, 2).unwrap();
        assert_eq!(snap_rect(area, plan[0], normal).unwrap().size.w, 500);
        assert_eq!(snap_rect(area, plan[1], minimum).unwrap().size.w, 500);
        assert_eq!(snap_rect(area, plan[2], normal).unwrap().size.w, 666);
        let (weight, adjusted) = viewport_width_change(area, &limits, &weights, &plan, 2, ViewportWidthChange::Shrink).unwrap();
        assert_eq!(weight, 7 * VIEWPORT_WEIGHT_STEP);
        assert_eq!(&adjusted[..2], &plan[..2]);
        assert_eq!(snap_rect(area, adjusted[2], normal).unwrap().size.w, 636);
        let relaxed = viewport_weighted_plan(area, &[normal; 4], &weights, 2, 2).unwrap();
        assert_eq!(snap_rect(area, relaxed[0], normal).unwrap().size.w, 555);
        assert_eq!(&relaxed[2..], &plan[2..]);
    }

    #[test]
    fn manual_width_changes_are_transactional_and_respect_hints_and_solo_tiles() {
        let area = rect(0, 0, 1000, 600);
        let normal = SizeLimits::default();
        let limits = [normal; 3];
        let weights = [DEFAULT_VIEWPORT_WEIGHT; 3];
        let sides = viewport_weighted_plan(area, &limits, &weights, 0, 2).unwrap();
        let (weight, grown) = viewport_width_change(area, &limits, &weights, &sides, 0, ViewportWidthChange::Grow).unwrap();
        assert_eq!(weight, 5 * VIEWPORT_WEIGHT_STEP);
        assert_eq!(snap_rect(area, grown[0], normal).unwrap().size.w, 555);
        assert_eq!(snap_rect(area, grown[1], normal).unwrap().size.w, 445);
        let (_, reset) = viewport_width_change(area, &limits, &[5, 4, 4].map(|w| w * VIEWPORT_WEIGHT_STEP), &grown, 0, ViewportWidthChange::Reset).unwrap();
        assert_eq!(reset, sides);
        let minimum = SizeLimits { min: (490, 0).into(), max: (0, 0).into() };
        let constrained = [normal, minimum, normal];
        assert_eq!(viewport_weighted_plan(area, &constrained, &[5, 4, 4].map(|w| w * VIEWPORT_WEIGHT_STEP), 0, 2), Some(sides.clone()));
        assert!(viewport_width_change(area, &constrained, &weights, &sides, 0, ViewportWidthChange::Grow).is_none());
        let solo = viewport_weighted_plan(area, &limits, &weights, 2, 2).unwrap();
        assert!(viewport_width_change(area, &limits, &weights, &solo, 2, ViewportWidthChange::Shrink).is_none());
        assert!(viewport_weighted_plan(area, &limits, &[0, DEFAULT_VIEWPORT_WEIGHT, DEFAULT_VIEWPORT_WEIGHT], 0, 2).is_none());
    }

    #[test]
    fn multipage_translation_and_target_use_real_page_range() {
        let area = rect(-40, 20, 1001, 701);
        let limits = [SizeLimits::default(); 10];
        for density in 1..=3 {
            let k = usize::from(density);
            let pages = (limits.len() + k - 1) / k;
            for focus in 0..limits.len() {
                let plan = viewport_plan(area, &limits, focus, density).unwrap();
                let page = focus / k;
                assert_eq!(viewport_page_range(&plan), Some((page as u8, (pages - 1 - page) as u8)));
                for target_page in 0..pages {
                    let delta = target_page as i8 - page as i8;
                    if delta == 0 { continue; }
                    let target = viewport_page_target_at(&plan, focus, delta).unwrap();
                    assert_eq!(target, (target_page * k + focus % k).min(limits.len() - 1));
                    let next = viewport_plan(area, &limits, target, density).unwrap();
                    assert_eq!(viewport_translation(&plan, &next, area.size.w), Some(i32::from(delta) * area.size.w));
                    for step in 0..=10 {
                        let offset = i32::from(delta) * area.size.w * step / 10;
                        let mut cursor = area.loc.x;
                        for side in &next {
                            if let ViewportClip::Cell(cell) = ViewportClip::for_side_at_offset(area, Some(*side), offset) {
                                assert_eq!(cell.loc.x, cursor);
                                cursor += cell.size.w;
                            }
                        }
                        assert_eq!(cursor, area.loc.x + area.size.w);
                    }
                }
                assert_eq!(viewport_page_target_at(&plan, focus, 0), None);
                assert_eq!(viewport_page_target_at(&plan, focus, 15), None);
            }
        }
        assert_eq!(viewport_page_range(&[]), None);
        assert_eq!(viewport_page_range(&[SnapSide::Left]), None);
        let plan = viewport_plan(area, &limits, 0, 1).unwrap();
        assert_eq!(viewport_page_range(&[plan[0], plan[2]]), None);
    }

    #[test]
    fn rapid_page_retarget_preserves_apparent_geometry_before_resuming() {
        let area = rect(-40, 20, 1001, 701);
        let limits = [SizeLimits::default(); 6];
        let first = viewport_plan(area, &limits, 0, 2).unwrap();
        let second = viewport_plan(area, &limits, 2, 2).unwrap();
        let third = viewport_plan(area, &limits, 4, 2).unwrap();
        for offset in [0, 1, 137, 500, 1001] {
            for new in [&first, &third] {
                let delta = viewport_translation(&second, new, area.size.w).unwrap();
                for (&old_side, &new_side) in second.iter().zip(new) {
                    let before = ViewportClip::for_side_at_offset(area, Some(old_side), offset);
                    let after = ViewportClip::for_side_at_offset(area, Some(new_side), offset + delta);
                    assert_eq!(before, after);
                }
            }
        }
    }

    #[test]
    fn slide_clips_both_pages_and_never_leaks_beyond_usable_area() {
        let area = rect(-40, 20, 1001, 701);
        let limits = [SizeLimits::default(); 4];
        let old = viewport_plan(area, &limits, 0, 2).unwrap();
        let new = viewport_plan(area, &limits, 2, 2).unwrap();
        assert_eq!(viewport_translation(&old, &new, area.size.w), Some(1001));
        assert_eq!(viewport_translation(&new, &old, area.size.w), Some(-1001));
        assert_eq!(viewport_translation(&old, &old, area.size.w), None);
        assert_eq!(viewport_translation(&old, &new[..3], area.size.w), None);
        let changed = viewport_plan(area, &limits, 2, 1).unwrap();
        assert_eq!(viewport_translation(&old, &changed, area.size.w), None);
        for offset in 0..=1001 {
            let mut cursor = area.loc.x;
            for side in &new {
                if let ViewportClip::Cell(cell) = ViewportClip::for_side_at_offset(area, Some(*side), offset) {
                    assert_eq!(cell.loc.x, cursor);
                    assert_eq!(cell.loc.y, area.loc.y);
                    assert_eq!(cell.size.h, area.size.h);
                    assert!(cell.size.w > 0);
                    cursor += cell.size.w;
                }
            }
            assert_eq!(cursor, area.loc.x + area.size.w);
        }
        assert_eq!(ViewportClip::for_side_at_offset(area, Some(SnapSide::Left), 500), ViewportClip::Unrestricted);
    }

    #[test]
    fn viewport_clip_is_half_open_and_uses_assigned_cells_not_buffers() {
        let area = rect(-40, 20, 1001, 701);
        let limits = [SizeLimits::default(); 3];
        let sides = viewport_plan(area, &limits, 0, 2).unwrap();
        let left = ViewportClip::for_side(area, Some(sides[0]));
        let right = ViewportClip::for_side(area, Some(sides[1]));
        let hidden = ViewportClip::for_side(area, Some(sides[2]));
        assert_eq!(left, ViewportClip::Cell(rect(-40, 20, 500, 701)));
        assert_eq!(right, ViewportClip::Cell(rect(460, 20, 501, 701)));
        assert_eq!(hidden, ViewportClip::Hidden);
        for (point, l, r) in [
            ((-40.0, 20.0), true, false),
            ((459.999, 720.999), true, false),
            ((460.0, 20.0), false, true),
            ((961.0, 20.0), false, false),
            ((0.0, 721.0), false, false),
            ((0.0, 19.99), false, false),
            ((f64::NAN, 30.0), false, false),
        ] {
            assert_eq!(left.allows_point(point.into()), l);
            assert_eq!(right.allows_point(point.into()), r);
            assert!(!hidden.allows_point(point.into()));
        }
        assert_eq!(ViewportClip::for_side(area, Some(SnapSide::Left)), ViewportClip::Unrestricted);
        assert_eq!(ViewportClip::for_side(area, None), ViewportClip::Unrestricted);
        assert_eq!(ViewportClip::for_side(rect(0, 0, 1, 1), Some(sides[0])), ViewportClip::Hidden);
    }

    #[test]
    fn viewport_density_and_page_navigation_follow_actual_columns() {
        let area = rect(-40, 20, 1001, 701);
        let limits = [SizeLimits::default(); 7];
        for columns in 1..=3 {
            let per_page = usize::from(columns);
            for focus in 0..limits.len() {
                let sides = viewport_plan(area, &limits, focus, columns).unwrap();
                let mut width = 0;
                for (index, side) in sides.iter().copied().enumerate() {
                    let SnapSide::Viewport(cell) = side else { panic!("viewport cell"); };
                    assert_eq!(cell.offscreen(), index / per_page != focus / per_page);
                    if !cell.offscreen() { width += snap_rect(area, side, limits[index]).unwrap().size.w; }
                }
                assert_eq!(width, area.size.w);
                let base = focus / per_page * per_page;
                let col = focus % per_page;
                let previous = if base >= per_page { Some(base - per_page + col) } else { None };
                let next = if base + per_page < limits.len() { Some((base + per_page + col).min(limits.len() - 1)) } else { None };
                assert_eq!(viewport_page_target(&sides, focus, false), previous);
                assert_eq!(viewport_page_target(&sides, focus, true), next);
            }
        }
        let wide = SizeLimits { min: (450, 0).into(), max: (0, 0).into() };
        let sides = viewport_plan(area, &[wide; 7], 1, 3).unwrap();
        assert_eq!(viewport_page_target(&sides, 1, true), Some(3));
        assert_eq!(viewport_page_target(&sides, 2, true), None);
        assert_eq!(viewport_plan(area, &limits, 0, 0), None);
        assert_eq!(viewport_plan(area, &limits, 0, 4), None);
    }

    #[test]
    fn viewport_follows_focus_and_covers_each_page_without_holes() {
        let area = rect(-40, 20, 1001, 701);
        for count in 1..=MAX_AUTO_WINDOWS {
            let limits = vec![SizeLimits::default(); count];
            for focus in 0..count {
                let plan = viewport_plan(area, &limits, focus, 2).unwrap();
                let mut width = 0;
                for (index, side) in plan.into_iter().enumerate() {
                    let SnapSide::Viewport(cell) = side else { panic!("viewport cell"); };
                    let geometry = snap_rect(area, side, limits[index]).unwrap();
                    assert_eq!(cell.offscreen(), index / 2 != focus / 2);
                    assert_eq!(geometry.size.h, area.size.h);
                    if !cell.offscreen() {
                        assert_eq!(geometry.loc.x, area.loc.x + width);
                        width += geometry.size.w;
                    }
                }
                assert_eq!(width, area.size.w);
            }
        }
    }

    #[test]
    fn viewport_falls_back_to_single_column_and_rejects_impossible_constraints() {
        let area = rect(0, 0, 1000, 600);
        let normal = SizeLimits::default();
        let wide = SizeLimits { min: (700, 0).into(), max: (0, 0).into() };
        let plan = viewport_plan(area, &[normal, wide, normal], 1, 2).unwrap();
        assert_eq!(snap_rect(area, plan[0], normal), Some(rect(-1000, 0, 1000, 600)));
        assert_eq!(snap_rect(area, plan[1], wide), Some(area));
        assert_eq!(snap_rect(area, plan[2], normal), Some(rect(1000, 0, 1000, 600)));
        let impossible = SizeLimits { min: (1001, 0).into(), max: (0, 0).into() };
        assert_eq!(viewport_plan(area, &[normal, impossible], 0, 2), None);
        assert_eq!(viewport_plan(area, &[normal; 17], 0, 2), None);
        assert_eq!(viewport_plan(area, &[normal], 1, 2), None);
        assert_eq!(viewport_plan(area, &[], 0, 2), Some(Vec::new()));
    }

    #[test]
    fn tile_swap_follows_spatial_neighbors_in_all_four_directions() {
        let area = rect(-40, 20, 1001, 701);
        let limits = [SizeLimits::default(); 4];
        let plan = auto_tile_plan(area, &limits).unwrap();
        for (source, direction, expected) in [
            (0, FocusDirection::Right, Some(1)),
            (0, FocusDirection::Down, Some(2)),
            (3, FocusDirection::Left, Some(2)),
            (3, FocusDirection::Up, Some(1)),
            (0, FocusDirection::Left, None),
            (3, FocusDirection::Down, None),
        ] {
            assert_eq!(tile_swap_target(area, &limits, &plan, source, direction), expected);
        }
        assert_eq!(tile_swap_target(area, &limits, &plan, 4, FocusDirection::Right), None);
    }

    #[test]
    fn tile_swap_preserves_cell_shapes_and_rejects_incompatible_hints() {
        let area = rect(0, 0, 1000, 600);
        let normal = SizeLimits::default();
        let wide = SizeLimits { min: (450, 0).into(), max: (0, 0).into() };
        let limits = [normal, normal, normal, wide, normal];
        let plan = auto_tile_plan(area, &limits).unwrap();
        assert_eq!(tile_swap_target(area, &limits, &plan, 0, FocusDirection::Down), None);
        assert_eq!(tile_swap_target(area, &limits, &plan, 3, FocusDirection::Right), Some(4));
        // A stale layout must not be used as the basis of a transaction.
        assert_eq!(tile_swap_target(area, &limits, &plan[..4], 0, FocusDirection::Right), None);
        let mut stale = plan.clone();
        stale.swap(0, 1);
        assert_eq!(tile_swap_target(area, &limits, &stale, 0, FocusDirection::Right), None);
    }

    #[test]
    fn grid_covers_odd_outputs_for_every_supported_window_count() {
        for area in [rect(-50, 40, 1001, 701), rect(40, -50, 701, 1001)] {
            for count in 1..=MAX_AUTO_WINDOWS {
                let limits = vec![SizeLimits::default(); count];
                let plan = auto_tile_plan(area, &limits).unwrap();
                assert_eq!(plan.len(), count);
                let rects: Vec<_> = plan.into_iter()
                    .map(|side| snap_rect(area, side, SizeLimits::default()).unwrap()).collect();
                let mut total = 0;
                for (i, cell) in rects.iter().enumerate() {
                    assert!(cell.size.w > 0 && cell.size.h > 0);
                    assert!(cell.loc.x >= area.loc.x && cell.loc.y >= area.loc.y);
                    assert!(cell.loc.x + cell.size.w <= area.loc.x + area.size.w);
                    assert!(cell.loc.y + cell.size.h <= area.loc.y + area.size.h);
                    total += cell.size.w * cell.size.h;
                    for other in &rects[..i] {
                        assert!(cell.loc.x + cell.size.w <= other.loc.x
                            || other.loc.x + other.size.w <= cell.loc.x
                            || cell.loc.y + cell.size.h <= other.loc.y
                            || other.loc.y + other.size.h <= cell.loc.y);
                    }
                }
                assert_eq!(total, area.size.w * area.size.h);
            }
        }
        assert_eq!(auto_tile_plan(rect(0, 0, 1200, 800),
            &vec![SizeLimits::default(); MAX_AUTO_WINDOWS + 1]), None);
    }

    #[test]
    fn grid_tries_alternative_partitions_without_reordering_windows() {
        let area = rect(0, 40, 1000, 700);
        let wide = SizeLimits { min: (700, 0).into(), max: (0, 0).into() };
        let normal = SizeLimits::default();
        let limits = [wide, normal];
        let plan = auto_tile_plan(area, &limits).unwrap();
        assert_eq!(snap_rect(area, plan[0], wide), Some(rect(0, 40, 1000, 350)));
        assert_eq!(snap_rect(area, plan[1], normal), Some(rect(0, 390, 1000, 350)));
        let too_large = SizeLimits { min: (1001, 0).into(), max: (0, 0).into() };
        assert_eq!(auto_tile_plan(area, &[too_large, normal]), None);
        assert_eq!(auto_tile_plan(rect(0, 0, 1, 1), &[normal; 5]), None);
    }

    #[test]
    fn grid_cells_reject_invalid_indices_and_unrepresentable_coordinates() {
        assert!(GridCell::new(0, 0, 0, 1).is_none());
        assert!(GridCell::new(2, 2, 0, 1).is_none());
        assert!(GridCell::new(0, 1, 0, 17).is_none());
        let cell = GridCell::new(2, 3, 1, 2).unwrap();
        assert_eq!(GridCell::parse(&cell.action_name()), Some(cell));
        assert_eq!(GridCell::parse("snap-grid-01-3-2-2"), None);
        assert_eq!(GridCell::parse("snap-grid-1-3-0-2"), None);
        assert_eq!(snap_rect(rect(0, 0, 2, 10), SnapSide::Grid(cell), SizeLimits::default()), None);
        assert_eq!(snap_rect(rect(i32::MAX - 1, 0, 10, 10), SnapSide::Grid(cell), SizeLimits::default()), None);
        assert_eq!(snap_rect(rect(-30, 40, 1001, 701), SnapSide::Grid(cell), SizeLimits::default()),
                   Some(rect(637, 390, 334, 351)));
    }

    #[test]
    fn grid_five_windows_have_no_empty_cells_and_resize_from_relative_placement() {
        let area = rect(0, 0, 1000, 600);
        let plan = auto_tile_plan(area, &[SizeLimits::default(); 5]).unwrap();
        assert_eq!(snap_rect(area, plan[0], SizeLimits::default()), Some(rect(0, 0, 333, 300)));
        assert_eq!(snap_rect(area, plan[4], SizeLimits::default()), Some(rect(500, 300, 500, 300)));
        assert_eq!(snap_rect(rect(0, 40, 1200, 800), plan[4], SizeLimits::default()),
                   Some(rect(600, 440, 600, 400)));
        let mut memory = PlacementMemory::default();
        let original = rect(30, 40, 400, 300);
        memory.enter(Some(original), Some(plan[4]));
        memory.enter(Some(area), Some(SnapSide::Fill));
        assert_eq!(memory.restore(), Some(original));
    }

    #[test]
    fn dynamic_single_window_respects_limits_and_retains_restore_geometry() {
        let area = rect(0, 40, 1000, 600);
        let max = SizeLimits { min: (0, 0).into(), max: (500, 0).into() };
        assert_eq!(auto_tile_plan(area, &[max]), None);
        let original = rect(100, 100, 300, 200);
        let mut memory = PlacementMemory::default();
        memory.enter(Some(original), Some(SnapSide::Fill));
        memory.enter(Some(area), Some(SnapSide::Left));
        assert_eq!(memory.restore(), Some(original));
    }

    #[test]
    fn balanced_layout_adapts_to_count_and_output_orientation() {
        use SnapSide::*;
        let wide = rect(-50, 40, 1001, 701);
        let tall = rect(0, 40, 701, 1001);
        let limits = [SizeLimits::default(); 4];
        assert_eq!(tile_plan(wide, &limits[..2], TileMode::Balanced), Some(vec![Left, Right]));
        assert_eq!(tile_plan(tall, &limits[..2], TileMode::Balanced), Some(vec![Top, Bottom]));
        assert_eq!(tile_plan(wide, &limits[..3], TileMode::Balanced),
                   Some(vec![Columns(ThirdSpan::First), Columns(ThirdSpan::Middle), Columns(ThirdSpan::Last)]));
        assert_eq!(tile_plan(tall, &limits[..3], TileMode::Balanced),
                   Some(vec![Rows(ThirdSpan::First), Rows(ThirdSpan::Middle), Rows(ThirdSpan::Last)]));
        assert_eq!(tile_plan(wide, &limits, TileMode::Balanced), Some(vec![TopLeft, TopRight, BottomLeft, BottomRight]));
        assert_eq!(tile_plan(tall, &limits, TileMode::Balanced), Some(vec![TopLeft, TopRight, BottomLeft, BottomRight]));
    }

    #[test]
    fn main_stack_prioritizes_first_window_and_respects_orientation() {
        use SnapSide::*;
        let limits = [SizeLimits::default(); 3];
        assert_eq!(tile_plan(rect(0, 0, 1000, 700), &limits, TileMode::MainStack),
                   Some(vec![Left, TopRight, BottomRight]));
        assert_eq!(tile_plan(rect(0, 0, 700, 1000), &limits, TileMode::MainStack),
                   Some(vec![Top, BottomLeft, BottomRight]));
        assert_eq!(tile_plan(rect(0, 0, 700, 1000), &limits[..2], TileMode::MainStack),
                   Some(vec![Top, Bottom]));
    }

    #[test]
    fn layout_plan_is_all_or_nothing_and_rejects_unsupported_counts() {
        let area = rect(0, 0, 900, 600);
        let default = SizeLimits::default();
        let limits = [default; 5];
        assert_eq!(tile_plan(area, &[], TileMode::Balanced), None);
        assert_eq!(tile_plan(area, &limits[..1], TileMode::Balanced), None);
        assert_eq!(tile_plan(area, &limits, TileMode::Balanced), None);
        assert_eq!(tile_plan(area, &limits[..4], TileMode::MainStack), None);
        let restricted = SizeLimits { min: (400, 0).into(), max: (0, 0).into() };
        assert_eq!(tile_plan(area, &[default, default, restricted], TileMode::Balanced), None);
        assert!(tile_plan(area, &[restricted, default, default], TileMode::MainStack).is_some());
        assert_eq!(tile_plan(rect(0, 0, 1, 100), &limits[..4], TileMode::Balanced), None);
    }

    #[test]
    fn all_layout_rectangles_cover_usable_area_without_overlap() {
        for area in [rect(-100, 40, 1001, 701), rect(30, -50, 701, 1001)] {
            for (mode, count) in [
                (TileMode::Balanced, 2), (TileMode::Balanced, 3),
                (TileMode::Balanced, 4), (TileMode::MainStack, 3),
            ] {
                let limits = vec![SizeLimits::default(); count];
                let plan = tile_plan(area, &limits, mode).unwrap();
                let rects: Vec<_> = plan.into_iter().map(|side| snap_rect(area, side, SizeLimits::default()).unwrap()).collect();
                let mut sum = 0;
                for (index, r) in rects.iter().enumerate() {
                    assert!(r.loc.x >= area.loc.x && r.loc.y >= area.loc.y);
                    assert!(r.loc.x + r.size.w <= area.loc.x + area.size.w);
                    assert!(r.loc.y + r.size.h <= area.loc.y + area.size.h);
                    sum += r.size.w * r.size.h;
                    for other in &rects[..index] {
                        assert!(r.loc.x + r.size.w <= other.loc.x || other.loc.x + other.size.w <= r.loc.x
                             || r.loc.y + r.size.h <= other.loc.y || other.loc.y + other.size.h <= r.loc.y);
                    }
                }
                assert_eq!(sum, area.size.w * area.size.h);
            }
        }
    }

    #[test]
    fn thirds_partition_both_axes_without_gaps_and_preserve_origin() {
        use ThirdSpan::*;
        let area = rect(-30, 40, 1001, 701);
        let limits = SizeLimits::default();
        for (span, column, row) in [
            (First, rect(-30, 40, 333, 701), rect(-30, 40, 1001, 233)),
            (Middle, rect(303, 40, 334, 701), rect(-30, 273, 1001, 234)),
            (Last, rect(637, 40, 334, 701), rect(-30, 507, 1001, 234)),
            (FirstTwo, rect(-30, 40, 667, 701), rect(-30, 40, 1001, 467)),
            (LastTwo, rect(303, 40, 668, 701), rect(-30, 273, 1001, 468)),
        ] {
            assert_eq!(snap_rect(area, SnapSide::Columns(span), limits), Some(column));
            assert_eq!(snap_rect(area, SnapSide::Rows(span), limits), Some(row));
        }
    }

    #[test]
    fn thirds_reject_tiny_outputs_and_incompatible_client_limits() {
        use ThirdSpan::*;
        let limits = SizeLimits::default();
        assert_eq!(snap_rect(rect(0, 0, 2, 600), SnapSide::Columns(FirstTwo), limits), None);
        assert_eq!(snap_rect(rect(0, 0, 600, 2), SnapSide::Rows(Last), limits), None);
        let limits = SizeLimits { min: (400, 400).into(), max: (0, 0).into() };
        let area = rect(0, 0, 900, 900);
        assert_eq!(snap_rect(area, SnapSide::Columns(First), limits), None);
        assert_eq!(snap_rect(area, SnapSide::Rows(Middle), limits), None);
        assert!(snap_rect(area, SnapSide::Columns(LastTwo), limits).is_some());
        assert!(snap_rect(area, SnapSide::Rows(FirstTwo), limits).is_some());
        let max = SizeLimits { min: (0, 0).into(), max: (500, 0).into() };
        assert_eq!(snap_rect(area, SnapSide::Columns(FirstTwo), max), None);
    }

    #[test]
    fn thirds_preserve_original_floating_geometry_across_placements() {
        let original = rect(30, 60, 300, 200);
        let area = rect(-10, 40, 900, 600);
        let mut memory = PlacementMemory::default();
        let mut current = original;
        for side in [
            SnapSide::Left,
            SnapSide::Columns(ThirdSpan::FirstTwo),
            SnapSide::Rows(ThirdSpan::Middle),
            SnapSide::BottomRight,
        ] {
            memory.enter(Some(current), Some(side));
            current = snap_rect(area, side, SizeLimits::default()).unwrap();
        }
        assert_eq!(memory.restore(), Some(original));
    }

    #[test]
    fn cascade_never_leaves_a_tight_usable_area() {
        let usable = rect(-20, 40, 500, 300);
        for size in [(500, 300), (495, 290), (500, 200), (400, 300)] {
            let mut occupied = Vec::new();
            for _ in 0..10 {
                let next = place_new_window(usable, size.into(), &occupied);
                assert!(next.x >= -20 && next.y >= 40);
                assert!(next.x + size.0 <= 480 && next.y + size.1 <= 340);
                occupied.push(next);
            }
        }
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

#[cfg(test)]
mod gap_tests {
    use super::*;
    fn rect(x: i32, y: i32, w: i32, h: i32) -> Rectangle<i32, Logical> {
        Rectangle::new((x, y).into(), (w, h).into())
    }

    #[test]
    fn gaps_inset_outer_edges_and_split_odd_inner_gaps_exactly() {
        let area = rect(-100, 40, 800, 600);
        let limits = SizeLimits::default();
        assert_eq!(snap_rect_with_gaps(area, SnapSide::Left, limits, 13, 20), Some(rect(-80, 60, 373, 560)));
        assert_eq!(snap_rect_with_gaps(area, SnapSide::Right, limits, 13, 20), Some(rect(306, 60, 374, 560)));
        let odd = rect(0, 0, 801, 601);
        assert_eq!(snap_rect_with_gaps(odd, SnapSide::Left, limits, 12, 20), Some(rect(20, 20, 374, 561)));
        assert_eq!(snap_rect_with_gaps(odd, SnapSide::Right, limits, 12, 20), Some(rect(406, 20, 375, 561)));
        for side in [SnapSide::Left, SnapSide::Right, SnapSide::TopLeft, SnapSide::BottomRight] {
            assert_eq!(snap_rect_with_gaps(area, side, limits, 0, 0), snap_rect(area, side, limits));
        }
    }

    #[test]
    fn margins_shrink_before_client_minimum_or_sixty_four_pixels() {
        let area = rect(0, 0, 180, 100);
        let normal = snap_rect_with_gaps(area, SnapSide::Left, SizeLimits::default(), 32, 64).unwrap();
        assert!(normal.size.w >= 64 && normal.size.h >= 64);
        let limits = SizeLimits { min: (85, 95).into(), ..Default::default() };
        let tile = snap_rect_with_gaps(area, SnapSide::Left, limits, 32, 64).unwrap();
        assert_eq!(tile.size, (85, 95).into());
        assert!(snap_rect_with_gaps(rect(0, 0, 100, 100), SnapSide::Left, limits, 32, 64).is_none());
        assert!(snap_rect_with_gaps(rect(i32::MAX - 5, 0, 100, 100), SnapSide::Left, limits, 32, 64).is_none());
    }
}
