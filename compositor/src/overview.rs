// SPDX-License-Identifier: GPL-3.0-or-later
//! A compositor-owned live window overview. The model never changes client
//! geometry, workspace membership, minimization or stacking before selection.

use std::time::{Duration, Instant};

use smithay::{
    desktop::Window,
    utils::{Logical, Point, Rectangle, SERIAL_COUNTER},
    wayland::keyboard_shortcuts_inhibit::KeyboardShortcutsInhibitorSeat,
};
use crate::{state::State, wm::{focus::FocusTarget, stack::WORKSPACE_COUNT}};

pub const PAGE_SIZE: usize = 6;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Hit {
    Window(usize),
    Previous,
    Next,
    Dismiss,
    Workspace(u8),
    EnterWorkspace,
}

// Movement is measured in logical pixels, independently of output scale.
const DRAG_THRESHOLD: f64 = 12.0;
const REVEAL_DURATION: Duration = Duration::from_millis(180);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Release {
    Activate(Hit),
    Move { index: usize, workspace: u8 },
}

/// The same single-contact transaction is used for mouse and touch. Once
/// dragging starts, returning to the origin can never turn it into a click.
#[derive(Clone, Copy, Debug)]
pub struct Press {
    origin: Hit,
    start: Point<f64, Logical>,
    current: Hit,
    location: Point<f64, Logical>,
    dragged: bool,
    cancelled: bool,
}

impl Press {
    pub fn new(hit: Hit, location: Point<f64, Logical>) -> Self {
        Self {
            origin: hit, start: location, current: hit, location, dragged: false,
            cancelled: !location.x.is_finite() || !location.y.is_finite(),
        }
    }

    pub fn advance(&mut self, location: Point<f64, Logical>, hit: Hit) {
        if self.cancelled { return; }
        if !location.x.is_finite() || !location.y.is_finite() {
            self.cancelled = true;
            return;
        }
        self.current = hit;
        self.location = location;
        let dx = location.x - self.start.x;
        let dy = location.y - self.start.y;
        if dx.hypot(dy) >= DRAG_THRESHOLD {
            if matches!(self.origin, Hit::Window(_)) { self.dragged = true; }
            else { self.cancelled = true; }
        }
        // A non-card button is a click only if the contact stays on it.
        if !matches!(self.origin, Hit::Window(_)) && hit != self.origin {
            self.cancelled = true;
        }
    }

    pub fn visual(self, source_workspace: u8) -> Option<DragVisual> {
        if self.cancelled || !self.dragged { return None; }
        let Hit::Window(index) = self.origin else { return None; };
        let target = match self.current {
            Hit::Workspace(workspace) if valid_destination(source_workspace, workspace) => Some(workspace),
            _ => None,
        };
        Some(DragVisual { index, target, position: (self.location.x.round() as i32, self.location.y.round() as i32) })
    }

    pub fn release(self, source_workspace: u8) -> Option<Release> {
        if self.cancelled { return None; }
        if self.dragged {
            let DragVisual { index, target, .. } = self.visual(source_workspace)?;
            Some(Release::Move { index, workspace: target? })
        } else if self.current == self.origin {
            Some(Release::Activate(self.origin))
        } else { None }
    }
}

fn valid_destination(source: u8, destination: u8) -> bool {
    (1..=WORKSPACE_COUNT).contains(&source)
        && (1..=WORKSPACE_COUNT).contains(&destination) && source != destination
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct DragVisual {
    pub index: usize,
    pub target: Option<u8>,
    pub position: (i32, i32),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Direction { Left, Right, Up, Down }

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Entry<T> {
    pub window: T,
    pub workspace: u8,
    pub minimized: bool,
}

pub struct Overview<T> {
    entries: Vec<Entry<T>>,
    // Authoritative active workspace at entry; browsing never mutates it.
    pub active_workspace: u8,
    pub workspace: u8,
    indices: Vec<usize>,
    pub selected: usize,
    pub drag: Option<DragVisual>,
    reveal_started: Option<Instant>,
    pub reveal: f64,
}

impl<T> Overview<T> {
    pub fn new(entries: Vec<Entry<T>>, workspace: u8) -> Option<Self> {
        if entries.is_empty() || !(1..=WORKSPACE_COUNT).contains(&workspace) { return None; }
        let mut view = Self { entries, active_workspace: workspace, workspace, indices: Vec::new(), selected: 0, drag: None, reveal_started: None, reveal: 1.0 };
        view.rebuild_indices();
        Some(view)
    }

    /// A bounded, elapsed-time animation. Card hit rectangles do not move:
    /// only their contents scale inside the frames. Input is never delayed.
    pub fn start_reveal(&mut self, enabled: bool, now: Instant) {
        self.reveal_started = enabled.then_some(now);
        self.reveal = if enabled { 0.0 } else { 1.0 };
    }

    /// Return true only while another frame is needed. Sampling is done by
    /// the renderer, not by input events, so frame rate cannot change duration.
    pub fn advance_reveal(&mut self, now: Instant) -> bool {
        let Some(start) = self.reveal_started else { return false; };
        let elapsed = now.saturating_duration_since(start);
        if elapsed >= REVEAL_DURATION {
            self.reveal = 1.0;
            self.reveal_started = None;
            return false;
        }
        let t = elapsed.as_secs_f64() / REVEAL_DURATION.as_secs_f64();
        self.reveal = 1.0 - (1.0 - t).powi(3);
        true
    }

    fn rebuild_indices(&mut self) {
        self.indices.clear();
        self.drag = None;
        for minimized in [false, true] {
            self.indices.extend(self.entries.iter().enumerate().filter_map(|(i, entry)|
                (entry.workspace == self.workspace && entry.minimized == minimized).then_some(i)));
        }
        self.selected = 0;
    }

    pub fn browse(&mut self, workspace: u8) -> bool {
        if !(1..=WORKSPACE_COUNT).contains(&workspace) || workspace == self.workspace { return false; }
        self.workspace = workspace;
        self.rebuild_indices();
        true
    }

    pub fn entry(&self, index: usize) -> Option<&Entry<T>> {
        self.indices.get(index).and_then(|&i| self.entries.get(i))
    }

    pub fn page(&self) -> usize { self.selected / PAGE_SIZE }
    pub fn pages(&self) -> usize { self.indices.len().div_ceil(PAGE_SIZE).max(1) }

    pub fn step(&mut self, reverse: bool) {
        self.drag = None;
        let len = self.indices.len();
        if len == 0 { return; }
        self.selected = if reverse {
            if self.selected == 0 { len - 1 } else { self.selected - 1 }
        } else {
            (self.selected + 1) % len
        };
    }

    pub fn step_page(&mut self, reverse: bool) {
        self.drag = None;
        let page = self.page();
        let pages = self.pages();
        let target = if reverse { page.saturating_sub(1) } else { (page + 1).min(pages - 1) };
        if page != target { self.selected = target * PAGE_SIZE; }
    }

    pub fn layout(&self, area: Rectangle<i32, Logical>) -> Option<Layout> {
        let first = self.page() * PAGE_SIZE;
        layout(area, first, self.indices.len().saturating_sub(first).min(PAGE_SIZE), self.pages() > 1)
    }

    pub fn move_entry(&self, index: usize, destination: u8) -> Option<&Entry<T>> {
        let entry = self.entry(index)?;
        valid_destination(entry.workspace, destination).then_some(entry)
    }

    pub fn has_windows(&self, workspace: u8) -> bool {
        self.entries.iter().any(|entry| entry.workspace == workspace)
    }
}

impl<T: PartialEq> Overview<T> {
    pub fn matches<'a>(&self, workspace: u8, windows: impl Iterator<Item = (&'a T, u8, bool)>) -> bool
    where T: 'a
    {
        self.active_workspace == workspace &&
            self.entries.iter().map(|entry| (&entry.window, entry.workspace, entry.minimized)).eq(windows)
    }

    pub fn shows_live(&self, window: &T) -> bool {
        if self.workspace != self.active_workspace { return false; }
        let first = self.page() * PAGE_SIZE;
        self.indices.iter().skip(first).take(PAGE_SIZE).any(|&i| {
            let entry = &self.entries[i];
            !entry.minimized && &entry.window == window
        })
    }
}

#[derive(Debug)]
pub struct Layout {
    pub cards: Vec<(usize, Rectangle<i32, Logical>)>,
    pub previous: Option<Rectangle<i32, Logical>>,
    pub next: Option<Rectangle<i32, Logical>>,
    pub progress: Option<Rectangle<i32, Logical>>,
    pub workspaces: Vec<(u8, Rectangle<i32, Logical>)>,
    pub empty: Option<Rectangle<i32, Logical>>,
}

fn contains(rect: Rectangle<i32, Logical>, p: Point<f64, Logical>) -> bool {
    p.x >= f64::from(rect.loc.x) && p.y >= f64::from(rect.loc.y)
        && p.x < f64::from(rect.loc.x) + f64::from(rect.size.w)
        && p.y < f64::from(rect.loc.y) + f64::from(rect.size.h)
}

impl Layout {
    /// Directional navigation follows the actual card centers, not the
    /// linear Tab order. Vertical motion chooses the closest column in
    /// the adjacent row, including a centered incomplete final row.
    pub fn neighbor(&self, index: usize, direction: Direction) -> Option<usize> {
        let center = |rect: &Rectangle<i32, Logical>| (
            2 * i64::from(rect.loc.x) + i64::from(rect.size.w),
            2 * i64::from(rect.loc.y) + i64::from(rect.size.h),
        );
        let (x, y) = center(&self.cards.iter().find(|(i, _)| *i == index)?.1);
        self.cards.iter().filter_map(|(i, rect)| {
            let (nx, ny) = center(rect);
            let dx = nx - x;
            let dy = ny - y;
            let (primary, lateral) = match direction {
                Direction::Left if dy == 0 => (-dx, 0),
                Direction::Right if dy == 0 => (dx, 0),
                Direction::Up => (-dy, dx.abs()),
                Direction::Down => (dy, dx.abs()),
                _ => return None,
            };
            (primary > 0).then_some((primary, lateral, *i))
        }).min().map(|(_, _, i)| i)
    }

    pub fn hit(&self, point: Point<f64, Logical>) -> Hit {
        if let Some((workspace, _)) = self.workspaces.iter().find(|(_, rect)| contains(*rect, point)) {
            return Hit::Workspace(*workspace);
        }
        if self.empty.is_some_and(|r| contains(r, point)) { return Hit::EnterWorkspace; }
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
    if w < 120 || h < 120 || count > PAGE_SIZE { return None; }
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
    let tab_height = (h / 14).clamp(20, 44);
    let tab_gap = (gap / 3).clamp(2, 8);
    let tab_margin = (w / 30).clamp(4, 32);
    let tab_width = (w - 2 * tab_margin - 8 * tab_gap) / i64::from(WORKSPACE_COUNT);
    if tab_width < 6 { return None; }
    let mut workspaces = Vec::with_capacity(WORKSPACE_COUNT as usize);
    let strip_width = i64::from(WORKSPACE_COUNT) * tab_width + 8 * tab_gap;
    for n in 0..WORKSPACE_COUNT {
        workspaces.push((n + 1, rect((w - strip_width) / 2 + i64::from(n) * (tab_width + tab_gap), margin, tab_width, tab_height)?));
    }
    let grid_top = margin + tab_height + gap;
    let cols = (if w >= h { 3 } else { 2 }).min(count.max(1)) as i64;
    let rows = (count.max(1) as i64 + cols - 1) / cols;
    let grid_w = w - 2 * margin;
    let grid_h = h - margin - grid_top - footer;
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
        let y = grid_top + row * (cell_h + gap);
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
    let empty = if count == 0 {
        let ew = grid_w.min(300);
        let eh = grid_h.min(120);
        Some(rect((w - ew) / 2, grid_top + (grid_h - eh) / 2, ew, eh)?)
    } else { None };
    Some(Layout { cards, previous, next, progress, workspaces, empty })
}

impl State {
    fn overview_allowed(&self) -> bool {
        self.can_toggle_desktop()
            && !self.seat.keyboard_shortcuts_inhibited()
            && !self.seat.get_touch().is_some_and(|touch| touch.is_grabbed())
            && !matches!(&self.focus, Some(FocusTarget::Layer(_) | FocusTarget::Lock(_)))
    }

    pub fn validate_overview(&mut self) {
        if self.overview.as_ref().is_some_and(|view| {
            !self.overview_allowed()
                || !view.matches(self.stack.active_workspace(), self.stack.overview_entries().rev())
                || view.layout(self.output_geometry()).is_none()
        }) {
            self.close_overview();
        }
    }

    pub fn can_open_overview(&self) -> bool {
        self.overview_allowed()
            && self.overview_buttons.is_empty()
            && self.overview_touches.is_empty()
            && self.stack.all().next().is_some()
            && self.output_geometry().size.w >= 120
            && self.output_geometry().size.h >= 120
    }

    pub fn toggle_overview(&mut self) {
        if self.overview.is_some() {
            self.close_overview();
        } else if self.can_open_overview() {
            let entries = self.stack.overview_entries().rev().map(|(window, workspace, minimized)| Entry {
                window: window.clone(), workspace, minimized
            }).collect::<Vec<Entry<Window>>>();
            self.overview = Overview::new(entries, self.stack.active_workspace())
                .filter(|view| view.layout(self.output_geometry()).is_some());
            if let Some(view) = &mut self.overview {
                view.start_reveal(self.config.overview_animations, Instant::now());
                self.clear_drag_snap();
                // Virtual keyboard events can bypass process_input_event;
                // remove actual client keyboard focus while the modal owns it.
                if let Some(keyboard) = self.seat.get_keyboard() {
                    keyboard.set_focus(self, None, SERIAL_COUNTER.next_serial());
                }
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
            // Lock/layer focus is applied by update_focus; never restore an
            // ordinary client during the lock transition.
            if !self.lock.is_locked() {
                let surface = self.focus.as_ref().map(|focus| match focus {
                    FocusTarget::Window(s) | FocusTarget::Layer(s) | FocusTarget::Lock(s) => s.clone(),
                });
                if let Some(keyboard) = self.seat.get_keyboard() {
                    keyboard.set_focus(self, surface, SERIAL_COUNTER.next_serial());
                }
            }
            self.refresh_workspace_pointer();
        }
    }

    pub fn overview_hit(&self, point: Point<f64, Logical>) -> Hit {
        self.overview.as_ref().and_then(|view| view.layout(self.output_geometry()))
            .map_or(Hit::Dismiss, |layout| layout.hit(point))
    }

    pub fn advance_overview_animation(&mut self) -> bool {
        self.overview.as_mut().is_some_and(|view| view.advance_reveal(Instant::now()))
    }

    /// Change visual feedback only; never move a window before release.
    pub fn set_overview_drag(&mut self, press: Option<Press>) {
        if let Some(view) = &mut self.overview {
            let drag = press.and_then(|p| p.visual(view.workspace));
            if view.drag != drag {
                view.drag = drag;
                self.needs_redraw = true;
            }
        }
    }

    pub fn cancel_overview_press(&mut self) {
        self.overview_pointer_press = None;
        self.overview_touch_press = None;
        self.set_overview_drag(None);
    }

    pub fn release_overview_press(&mut self, press: Press) {
        self.validate_overview();
        let Some(workspace) = self.overview.as_ref().map(|view| view.workspace) else { return; };
        self.set_overview_drag(None);
        match press.release(workspace) {
            Some(Release::Activate(hit)) => self.apply_overview_hit(hit),
            Some(Release::Move { index, workspace }) => self.move_overview_window(index, workspace),
            None => {}
        }
    }

    pub fn move_selected_overview_window(&mut self, workspace: u8) {
        self.validate_overview();
        if let Some(index) = self.overview.as_ref().map(|view| view.selected) {
            self.move_overview_window(index, workspace);
        }
    }

    pub fn move_overview_window(&mut self, index: usize, workspace: u8) {
        self.validate_overview();
        let Some(entry) = self.overview.as_ref().and_then(|view| view.move_entry(index, workspace)).cloned() else { return; };
        // Recheck the actual membership and minimized bit immediately before
        // committing. Reuse the same trusted local move path as Super+Shift+N.
        // Do not require the opt-in external client window-control protocol.
        if self.stack.workspace_of(&entry.window) != Some(entry.workspace)
            || self.stack.is_minimized(&entry.window) != entry.minimized
        { return; }
        self.close_overview();
        self.move_window_to_workspace(&entry.window, workspace);
    }

    pub fn step_overview(&mut self, reverse: bool, page: bool) {
        self.validate_overview();
        if let Some(view) = &mut self.overview {
            // A keyboard/page action must not commit a pointer/touch press
            // captured on an earlier page. Still consume its matching release.
            self.overview_pointer_press = None;
            self.overview_touch_press = None;
            let old_page = view.page();
            if page { view.step_page(reverse); } else { view.step(reverse); }
            if view.page() != old_page {
                view.start_reveal(self.config.overview_animations, Instant::now());
            }
            self.needs_redraw = true;
        }
    }

    pub fn navigate_overview(&mut self, direction: Direction) {
        self.validate_overview();
        let area = self.output_geometry();
        if let Some(view) = &mut self.overview {
            let next = view.layout(area).and_then(|layout| layout.neighbor(view.selected, direction));
            if let Some(next) = next {
                view.selected = next;
                view.drag = None;
                self.overview_pointer_press = None;
                self.overview_touch_press = None;
                self.needs_redraw = true;
            }
        }
    }

    pub fn confirm_overview(&mut self) {
        self.validate_overview();
        if let Some(view) = &self.overview {
            let hit = if view.entry(view.selected).is_some() { Hit::Window(view.selected) } else { Hit::EnterWorkspace };
            self.apply_overview_hit(hit);
        }
    }

    pub fn browse_overview(&mut self, workspace: u8) {
        self.validate_overview();
        let area = self.output_geometry();
        if let Some(view) = &mut self.overview {
            let prior = (view.workspace, view.selected, view.drag);
            if view.browse(workspace) {
                if view.layout(area).is_none() {
                    view.browse(prior.0);
                    view.selected = prior.1;
                    view.drag = prior.2;
                    return;
                }
                view.start_reveal(self.config.overview_animations, Instant::now());
                self.overview_pointer_press = None;
                self.overview_touch_press = None;
                self.needs_redraw = true;
            }
        }
    }

    pub fn apply_overview_hit(&mut self, hit: Hit) {
        self.validate_overview();
        match hit {
            Hit::Previous => self.step_overview(true, true),
            Hit::Next => self.step_overview(false, true),
            Hit::Dismiss => self.close_overview(),
            Hit::Workspace(workspace) => self.browse_overview(workspace),
            Hit::EnterWorkspace => {
                let workspace = self.overview.as_ref().filter(|view| view.entry(0).is_none()).map(|view| view.workspace);
                self.close_overview();
                if let Some(workspace) = workspace { self.switch_workspace(workspace); }
            }
            Hit::Window(index) => {
                let entry = self.overview.as_ref().and_then(|view| view.entry(index)).cloned();
                self.close_overview();
                if let Some(entry) = entry {
                    if self.stack.workspace_of(&entry.window) == Some(entry.workspace)
                        && self.stack.is_minimized(&entry.window) == entry.minimized {
                        self.activate_window(&entry.window);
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

    fn entries(items: impl IntoIterator<Item = u32>, workspace: u8) -> Vec<Entry<u32>> {
        items.into_iter().map(|window| Entry { window, workspace, minimized: false }).collect()
    }

    #[test]
    fn reveal_is_monotonic_time_based_and_stops_at_endpoint() {
        let now = Instant::now();
        let mut view = Overview::new(entries([1, 2], 1), 1).unwrap();
        let area = Rectangle::new((0, 0).into(), (1280, 800).into());
        let cards = view.layout(area).unwrap().cards;
        view.start_reveal(true, now);
        assert_eq!(view.reveal, 0.0);
        assert!(view.advance_reveal(now + Duration::from_millis(45)));
        let first = view.reveal;
        assert!(first > 0.0 && first < 1.0);
        assert!(view.advance_reveal(now + Duration::from_millis(90)));
        assert!(view.reveal > first && view.reveal < 1.0);
        assert_eq!(view.layout(area).unwrap().cards, cards);
        assert!(!view.advance_reveal(now + REVEAL_DURATION));
        assert_eq!(view.reveal, 1.0);
        assert!(!view.advance_reveal(now + Duration::from_secs(1)));
        view.start_reveal(false, now);
        assert_eq!(view.reveal, 1.0);
        assert!(!view.advance_reveal(now));
    }

    #[test]
    fn drag_visual_updates_inside_same_target_without_changing_drop_policy() {
        let mut press = Press::new(Hit::Window(1), (100.0, 100.0).into());
        press.advance((160.0, 20.0).into(), Hit::Workspace(2));
        let a = press.visual(1).unwrap();
        press.advance((164.0, 22.0).into(), Hit::Workspace(2));
        let b = press.visual(1).unwrap();
        assert_ne!(a, b);
        assert_eq!(b.position, (164, 22));
        assert_eq!(a.target, b.target);
        assert_eq!(press.release(1), Some(Release::Move { index: 1, workspace: 2 }));
    }

    #[test]
    fn card_drag_requires_threshold_and_valid_workspace_release() {
        let p = (100.0, 100.0).into();
        let mut click = Press::new(Hit::Window(2), p);
        click.advance((107.0, 107.0).into(), Hit::Window(2));
        assert_eq!(click.release(1), Some(Release::Activate(Hit::Window(2))));
        let mut drag = Press::new(Hit::Window(2), p);
        drag.advance((112.0, 100.0).into(), Hit::Window(2));
        assert_eq!(drag.visual(1), Some(DragVisual { index: 2, target: None, position: (112, 100) }));
        assert_eq!(drag.release(1), None);
        drag.advance((200.0, 10.0).into(), Hit::Workspace(3));
        assert_eq!(drag.visual(1), Some(DragVisual { index: 2, target: Some(3), position: (200, 10) }));
        assert_eq!(drag.release(1), Some(Release::Move { index: 2, workspace: 3 }));
        drag.advance((150.0, 10.0).into(), Hit::Workspace(1));
        assert_eq!(drag.release(1), None);
        drag.advance(p, Hit::Window(2));
        assert_eq!(drag.release(1), None);
    }

    #[test]
    fn non_card_drag_and_invalid_coordinates_cannot_commit() {
        let p = (100.0, 100.0).into();
        for origin in [Hit::Workspace(2), Hit::Next, Hit::Previous, Hit::Dismiss, Hit::EnterWorkspace] {
            let mut press = Press::new(origin, p);
            assert_eq!(press.release(1), Some(Release::Activate(origin)));
            press.advance((101.0, 100.0).into(), Hit::Window(1));
            press.advance(p, origin);
            assert_eq!(press.release(1), None);
        }
        let mut press = Press::new(Hit::Window(0), p);
        press.advance((f64::NAN, 0.0).into(), Hit::Workspace(2));
        press.advance((200.0, 100.0).into(), Hit::Workspace(2));
        assert_eq!(press.visual(1), None);
        assert_eq!(press.release(1), None);
        let mut press = Press::new(Hit::Window(0), p);
        press.advance((200.0, 100.0).into(), Hit::Workspace(10));
        assert_eq!(press.release(1), None);
    }

    #[test]
    fn move_targets_use_browsed_membership_and_preserve_snapshot() {
        let snapshot = vec![
            Entry { window: 1, workspace: 2, minimized: true },
            Entry { window: 2, workspace: 2, minimized: false },
            Entry { window: 3, workspace: 1, minimized: false },
        ];
        let mut view = Overview::new(snapshot.clone(), 1).unwrap();
        assert_eq!(view.move_entry(0, 2).unwrap().window, 3);
        assert!(view.browse(2));
        assert!(view.move_entry(0, 2).is_none());
        assert_eq!(view.move_entry(0, 1).unwrap().window, 2);
        assert!(view.move_entry(1, 9).unwrap().minimized);
        assert!(view.move_entry(2, 9).is_none());
        assert!(view.move_entry(0, 0).is_none());
        assert!(view.move_entry(0, 10).is_none());
        assert_eq!(view.entries, snapshot);
        assert_eq!(view.active_workspace, 1);
    }

    #[test]
    fn stable_order_selection_and_pages() {
        let mut view = Overview::new(entries(0..17, 2), 2).unwrap();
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
        assert_eq!(view.entries, entries(0..17, 2));
    }

    #[test]
    fn rejects_stale_workspace_or_stack() {
        let view = Overview::new(entries([3, 2, 1], 1), 1).unwrap();
        assert!(view.matches(1, [3, 2, 1].iter().map(|w| (w, 1, false))));
        assert!(!view.matches(2, [3, 2, 1].iter().map(|w| (w, 1, false))));
        assert!(!view.matches(1, [2, 3, 1].iter().map(|w| (w, 1, false))));
        assert!(!view.matches(1, [3, 1].iter().map(|w| (w, 1, false))));
        assert!(!view.matches(1, [3, 2, 1].iter().map(|w| (w, 1, *w == 2))));
        assert!(Overview::<u32>::new(Vec::new(), 1).is_none());
    }

    #[test]
    fn workspace_browsing_is_transactional_and_hidden_windows_are_not_live() {
        let snapshot = vec![
            Entry { window: 1, workspace: 1, minimized: true },
            Entry { window: 2, workspace: 2, minimized: false },
            Entry { window: 3, workspace: 1, minimized: false },
        ];
        let mut view = Overview::new(snapshot.clone(), 1).unwrap();
        assert_eq!(view.entry(0).unwrap().window, 3);
        assert_eq!(view.entry(1).unwrap().window, 1);
        assert!(view.shows_live(&3));
        assert!(!view.shows_live(&1));
        assert!(view.browse(2));
        assert_eq!(view.entry(0).unwrap().window, 2);
        assert!(!view.shows_live(&2));
        assert_eq!(view.active_workspace, 1);
        assert!(view.browse(9));
        view.step(false);
        view.step(true);
        view.step_page(false);
        assert!(view.entry(0).is_none());
        assert_eq!(view.pages(), 1);
        assert!(view.matches(1, snapshot.iter().map(|e| (&e.window, e.workspace, e.minimized))));
        assert!(!view.browse(10));
        assert_eq!(view.entries, snapshot);
    }

    #[test]
    fn directional_navigation_follows_rows_not_linear_order() {
        let landscape = layout(Rectangle::new((0, 0).into(), (1280, 800).into()), 6, 5, false).unwrap();
        assert_eq!(landscape.neighbor(6, Direction::Right), Some(7));
        assert_eq!(landscape.neighbor(8, Direction::Right), None);
        assert_eq!(landscape.neighbor(8, Direction::Down), Some(10));
        assert_eq!(landscape.neighbor(9, Direction::Up), Some(6));
        assert_eq!(landscape.neighbor(10, Direction::Down), None);
        let portrait = layout(Rectangle::new((0, 0).into(), (800, 1280).into()), 0, 6, false).unwrap();
        assert_eq!(portrait.neighbor(0, Direction::Down), Some(2));
        assert_eq!(portrait.neighbor(2, Direction::Down), Some(4));
        assert_eq!(portrait.neighbor(5, Direction::Up), Some(3));
        assert_eq!(portrait.neighbor(1, Direction::Right), None);
        assert_eq!(portrait.neighbor(1, Direction::Left), Some(0));
    }

    #[test]
    fn workspace_tabs_and_empty_target_are_disjoint_and_exact() {
        for (w, h) in [(120, 120), (320, 640), (640, 320), (1920, 1080)] {
            let area = Rectangle::new((11, -9).into(), (w, h).into());
            let layout = layout(area, 0, 0, false).unwrap();
            assert_eq!(layout.workspaces.len(), 9);
            for (n, rect) in &layout.workspaces {
                assert_eq!(layout.hit(rect.loc.to_f64()), Hit::Workspace(*n));
                assert!(rect.loc.x >= area.loc.x && rect.loc.x + rect.size.w <= area.loc.x + w);
                assert!(rect.loc.y + rect.size.h <= layout.empty.unwrap().loc.y);
            }
            assert_eq!(layout.hit(layout.empty.unwrap().loc.to_f64()), Hit::EnterWorkspace);
        }
    }

    #[test]
    fn cards_stay_inside_and_hit_exactly_across_sizes() {
        for (w, h) in [(120, 120), (320, 640), (640, 320), (1920, 1080), (3840, 2160)] {
            let area = Rectangle::new((19, -23).into(), (w, h).into());
            for count in 1..=PAGE_SIZE {
                for paged in [false, true] {
                    let Some(layout) = layout(area, 6, count, paged) else {
                        // A too-small layout must fail rather than overlap.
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
