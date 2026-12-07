// SPDX-License-Identifier: GPL-3.0-or-later
//! A compositor-owned live window overview. The model never changes client
//! geometry, workspace membership, minimization or stacking before selection.

use smithay::{
    desktop::Window,
    utils::{Logical, Point, Rectangle},
    wayland::keyboard_shortcuts_inhibit::KeyboardShortcutsInhibitorSeat,
};
use crate::state::State;

pub const PAGE_SIZE: usize = 6;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Hit {
    Window(usize),
    Previous,
    Next,
    Dismiss,
}

pub struct Overview<T> {
    pub windows: Vec<T>,
    pub workspace: u8,
    pub selected: usize,
}

impl<T> Overview<T> {
    pub fn new(windows: Vec<T>, workspace: u8) -> Option<Self> {
        (windows.len() >= 2).then_some(Self { windows, workspace, selected: 0 })
    }

    pub fn page(&self) -> usize { self.selected / PAGE_SIZE }

    pub fn pages(&self) -> usize { self.windows.len().div_ceil(PAGE_SIZE) }

    pub fn step(&mut self, reverse: bool) {
        let len = self.windows.len();
        self.selected = if reverse {
            if self.selected == 0 { len - 1 } else { self.selected - 1 }
        } else {
            (self.selected + 1) % len
        };
    }

    pub fn step_page(&mut self, reverse: bool) {
        let page = self.page();
        let pages = self.pages();
        let target = if reverse { page.saturating_sub(1) } else { (page + 1).min(pages - 1) };
        if page != target { self.selected = target * PAGE_SIZE; }
    }

    pub fn layout(&self, area: Rectangle<i32, Logical>) -> Option<Layout> {
        let first = self.page() * PAGE_SIZE;
        layout(area, first, (self.windows.len() - first).min(PAGE_SIZE), self.pages() > 1)
    }
}

impl<T: PartialEq> Overview<T> {
    pub fn matches<'a>(&self, workspace: u8, windows: impl Iterator<Item = &'a T>) -> bool
    where T: 'a
    {
        self.workspace == workspace && self.windows.iter().eq(windows)
    }
}

#[derive(Debug)]
pub struct Layout {
    pub cards: Vec<(usize, Rectangle<i32, Logical>)>,
    pub previous: Option<Rectangle<i32, Logical>>,
    pub next: Option<Rectangle<i32, Logical>>,
    pub progress: Option<Rectangle<i32, Logical>>,
}

fn contains(rect: Rectangle<i32, Logical>, p: Point<f64, Logical>) -> bool {
    p.x >= f64::from(rect.loc.x) && p.y >= f64::from(rect.loc.y)
        && p.x < f64::from(rect.loc.x) + f64::from(rect.size.w)
        && p.y < f64::from(rect.loc.y) + f64::from(rect.size.h)
}

impl Layout {
    pub fn hit(&self, point: Point<f64, Logical>) -> Hit {
        if self.previous.is_some_and(|r| contains(r, point)) { return Hit::Previous; }
        if self.next.is_some_and(|r| contains(r, point)) { return Hit::Next; }
        self.cards.iter().find(|(_, rect)| contains(*rect, point))
            .map_or(Hit::Dismiss, |(index, _)| Hit::Window(*index))
    }
}

/// Shared logical coordinates for rendering and input. Use i64 intermediate
/// arithmetic; reject unrepresentable output coordinates rather than wrap.
fn layout(area: Rectangle<i32, Logical>, first: usize, count: usize, paged: bool) -> Option<Layout> {
    let (w, h) = (i64::from(area.size.w), i64::from(area.size.h));
    if w < 120 || h < 120 || count == 0 || count > PAGE_SIZE { return None; }
    let origin_x = i64::from(area.loc.x);
    let origin_y = i64::from(area.loc.y);
    i32::try_from(origin_x + w).ok()?;
    i32::try_from(origin_y + h).ok()?;
    let rect = |x: i64, y: i64, width: i64, height: i64| -> Option<Rectangle<i32, Logical>> {
        Some(Rectangle::new(
            (i32::try_from(origin_x + x).ok()?, i32::try_from(origin_y + y).ok()?).into(),
            (i32::try_from(width).ok()?, i32::try_from(height).ok()?).into(),
        ))
    };
    let gap = (w.min(h) / 32).clamp(4, 24);
    let margin = 2 * gap;
    let footer = if paged { (h / 9).clamp(24, 52) + gap } else { 0 };
    let cols = (if w >= h { 3 } else { 2 }).min(count) as i64;
    let rows = (count as i64 + cols - 1) / cols;
    let grid_w = w - 2 * margin;
    let grid_h = h - 2 * margin - footer;
    let cell_w = (grid_w - (cols - 1) * gap) / cols;
    let cell_h = (grid_h - (rows - 1) * gap) / rows;
    if cell_w < 12 || cell_h < 12 { return None; }
    let mut cards = Vec::with_capacity(count);
    for i in 0..count {
        let row = i as i64 / cols;
        let col = i as i64 % cols;
        let in_row = (count as i64 - row * cols).min(cols);
        let row_w = in_row * cell_w + (in_row - 1) * gap;
        let x = (w - row_w) / 2 + col * (cell_w + gap);
        let y = margin + row * (cell_h + gap);
        cards.push((first + i, rect(x, y, cell_w, cell_h)?));
    }
    let (previous, next, progress) = if paged {
        let button = (w / 7).clamp(24, 64);
        let y = h - margin - footer + gap;
        let height = footer - gap;
        let track_w = (w - 2 * margin - 2 * button - 2 * gap).max(1);
        (Some(rect(margin, y, button, height)?),
         Some(rect(w - margin - button, y, button, height)?),
         Some(rect(margin + button + gap, y + (height - 4) / 2, track_w, 4)?))
    } else { (None, None, None) };
    Some(Layout { cards, previous, next, progress })
}

impl State {
    fn overview_allowed(&self) -> bool {
        self.can_toggle_desktop()
            && !self.seat.keyboard_shortcuts_inhibited()
            && !self.seat.get_touch().is_some_and(|touch| touch.is_grabbed())
            && self.focused_window().is_some()
    }

    pub fn validate_overview(&mut self) {
        if self.overview.as_ref().is_some_and(|view| {
            !self.overview_allowed()
                || !view.matches(self.stack.active_workspace(), self.stack.visible_bottom_to_top().rev())
                || view.layout(self.output_geometry()).is_none()
        }) {
            self.close_overview();
        }
    }

    pub fn can_open_overview(&self) -> bool {
        self.overview_allowed()
            && self.overview_buttons.is_empty()
            && self.overview_touches.is_empty()
            && self.stack.visible_bottom_to_top().take(2).count() == 2
            && self.output_geometry().size.w >= 120
            && self.output_geometry().size.h >= 120
    }

    pub fn toggle_overview(&mut self) {
        if self.overview.is_some() {
            self.close_overview();
        } else if self.can_open_overview() {
            let windows = self.stack.visible_bottom_to_top().rev().cloned().collect::<Vec<Window>>();
            self.overview = Overview::new(windows, self.stack.active_workspace())
                .filter(|view| view.layout(self.output_geometry()).is_some());
            if self.overview.is_some() {
                self.clear_drag_snap();
                self.needs_redraw = true;
                self.refresh_workspace_pointer();
            }
        }
    }

    pub fn close_overview(&mut self) {
        if self.overview.take().is_some() {
            self.overview_pointer_press = None;
            self.overview_touch_press = None;
            self.needs_redraw = true;
            self.refresh_workspace_pointer();
        }
    }

    pub fn overview_hit(&self, point: Point<f64, Logical>) -> Hit {
        self.overview.as_ref().and_then(|view| view.layout(self.output_geometry()))
            .map_or(Hit::Dismiss, |layout| layout.hit(point))
    }

    pub fn step_overview(&mut self, reverse: bool, page: bool) {
        self.validate_overview();
        if let Some(view) = &mut self.overview {
            // A keyboard/page action must not commit a pointer/touch press
            // captured on an earlier page. Still consume its matching release.
            self.overview_pointer_press = None;
            self.overview_touch_press = None;
            if page { view.step_page(reverse); } else { view.step(reverse); }
            self.needs_redraw = true;
        }
    }

    pub fn confirm_overview(&mut self) {
        self.validate_overview();
        if let Some(index) = self.overview.as_ref().map(|view| view.selected) {
            self.apply_overview_hit(Hit::Window(index));
        }
    }

    pub fn apply_overview_hit(&mut self, hit: Hit) {
        self.validate_overview();
        match hit {
            Hit::Previous => self.step_overview(true, true),
            Hit::Next => self.step_overview(false, true),
            Hit::Dismiss => self.close_overview(),
            Hit::Window(index) => {
                let window = self.overview.as_ref().and_then(|view| view.windows.get(index)).cloned();
                self.close_overview();
                if let Some(window) = window {
                    if self.stack.is_visible(&window) {
                        self.activate_window(&window);
                        self.refresh_workspace_pointer();
                    }
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stable_order_selection_and_pages() {
        let mut view = Overview::new((0..17).collect::<Vec<_>>(), 2).unwrap();
        view.step(true);
        assert_eq!((view.selected, view.page()), (16, 2));
        view.step(false);
        assert_eq!((view.selected, view.page()), (0, 0));
        view.step_page(false);
        assert_eq!(view.selected, 6);
        view.step_page(false);
        assert_eq!(view.selected, 12);
        view.step_page(false);
        assert_eq!(view.selected, 12);
        view.step_page(true);
        assert_eq!(view.selected, 6);
        assert_eq!(view.windows, (0..17).collect::<Vec<_>>());
    }

    #[test]
    fn rejects_stale_workspace_or_stack() {
        let view = Overview::new(vec![3, 2, 1], 1).unwrap();
        assert!(view.matches(1, [3, 2, 1].iter()));
        assert!(!view.matches(2, [3, 2, 1].iter()));
        assert!(!view.matches(1, [2, 3, 1].iter()));
        assert!(!view.matches(1, [3, 1].iter()));
        assert!(Overview::new(vec![1], 1).is_none());
    }

    #[test]
    fn cards_stay_inside_and_hit_exactly_across_sizes() {
        for (w, h) in [(120, 120), (320, 640), (640, 320), (1920, 1080), (3840, 2160)] {
            let area = Rectangle::new((19, -23).into(), (w, h).into());
            for count in 1..=PAGE_SIZE {
                for paged in [false, true] {
                    let Some(layout) = layout(area, 6, count, paged) else {
                        // A too-small paged layout must fail rather than overlap.
                        assert_eq!((w, h), (120, 120));
                        continue;
                    };
                    assert_eq!(layout.cards.len(), count);
                    for (i, (index, rect)) in layout.cards.iter().enumerate() {
                        assert_eq!(*index, 6 + i);
                        assert!(rect.loc.x >= area.loc.x && rect.loc.y >= area.loc.y);
                        assert!(rect.loc.x + rect.size.w <= area.loc.x + w);
                        assert!(rect.loc.y + rect.size.h <= area.loc.y + h);
                        let center = (rect.loc.x as f64 + rect.size.w as f64 / 2.0,
                                      rect.loc.y as f64 + rect.size.h as f64 / 2.0).into();
                        assert_eq!(layout.hit(center), Hit::Window(*index));
                        for (_, other) in &layout.cards[i+1..] {
                            assert!(rect.loc.x + rect.size.w <= other.loc.x
                                || other.loc.x + other.size.w <= rect.loc.x
                                || rect.loc.y + rect.size.h <= other.loc.y
                                || other.loc.y + other.size.h <= rect.loc.y);
                        }
                    }
                    for (rect, hit) in [(layout.previous, Hit::Previous), (layout.next, Hit::Next)] {
                        if let Some(rect) = rect {
                            assert_eq!(layout.hit(rect.loc.to_f64()), hit);
                        }
                    }
                    assert_eq!(layout.hit(area.loc.to_f64()), Hit::Dismiss);
                }
            }
        }
        assert!(layout(Rectangle::new((i32::MAX - 5, 0).into(), (200, 200).into()), 0, 2, false).is_none());
    }
}
