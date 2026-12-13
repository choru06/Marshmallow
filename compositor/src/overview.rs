// SPDX-License-Identifier: GPL-3.0-or-later
//! A compositor-owned live window overview. The model never changes client
//! geometry, workspace membership, minimization or stacking before selection.

use std::{collections::HashMap, time::{Duration, Instant}};

use smithay::{
    backend::input::{Axis, AxisSource},
    desktop::Window,
    input::pointer::{CursorIcon, CursorImageStatus},
    output::Output,
    utils::{Logical, Point, Rectangle, SERIAL_COUNTER},
    wayland::keyboard_shortcuts_inhibit::KeyboardShortcutsInhibitorSeat,
};
use crate::{state::State, wm::{focus::FocusTarget, stack::WORKSPACE_COUNT}};

pub const PAGE_SIZE: usize = 6;
pub const MINIMAP_WINDOWS: usize = 12;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Hit {
    Window(usize),
    Previous,
    Next,
    Page(usize),
    Dismiss,
    Workspace(u8),
    EnterWorkspace,
    Search,
    ClearSearch,
    Manage(usize, Manage),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ScrollTarget { Workspace, Page, Selection }

/// Fractional wheel/touchpad deltas are accumulated in units of one step.
/// Keep state local to a gesture, discard stale/opposing deltas, and bound
/// any one event so a faulty device cannot spin through thousands of cards.
#[derive(Default)]
pub struct OverviewScroll {
    gesture: Option<(ScrollTarget, bool, u32)>,
    stream: Option<(String, AxisSource, Axis)>,
    remainder: f64,
}

impl OverviewScroll {
    pub fn reset(&mut self) { *self = Self::default(); }

    /// Fractional remainders belong to one physical source and axis.
    pub fn select_stream(&mut self, device: &str, source: AxisSource, axis: Axis) {
        if !self.stream.as_ref().is_some_and(|(id, s, a)| id == device && *s == source && *a == axis) {
            self.reset();
            self.stream = Some((device.to_owned(), source, axis));
        }
    }

    /// An axis stop is scoped to the device, source and axis that ended.
    /// It cannot replace an unrelated live fractional scroll transaction.
    pub(crate) fn stop_stream(&mut self, device: &str, source: AxisSource, axis: Axis) {
        if self.stream.as_ref().is_some_and(|(id, s, a)| id == device && *s == source && *a == axis) {
            self.reset();
        }
    }

    pub fn remove_device(&mut self, device: &str) {
        if self.stream.as_ref().is_some_and(|(id, _, _)| id == device) { self.reset(); }
    }

    pub fn advance(&mut self, target: ScrollTarget, discrete: bool, delta: f64, time: u32) -> i32 {
        if !delta.is_finite() || delta == 0.0 {
            self.reset();
            return 0;
        }
        if !self.gesture.is_some_and(|(old, wheel, last)|
            old == target && wheel == discrete && time.wrapping_sub(last) <= 350)
            || (self.remainder != 0.0 && self.remainder.signum() != delta.signum()) {
            self.remainder = 0.0;
        }
        self.gesture = Some((target, discrete, time));
        self.remainder += delta.clamp(-3.0, 3.0);
        let steps = self.remainder.trunc().clamp(-3.0, 3.0) as i32;
        self.remainder -= f64::from(steps);
        steps
    }

    #[cfg(test)]
    pub fn advance_device(&mut self, target: ScrollTarget, discrete: bool, delta: f64, time: u32, device: &str) -> i32 {
        self.select_stream(device, if discrete { AxisSource::Wheel } else { AxisSource::Continuous }, Axis::Vertical);
        self.advance(target, discrete, delta, time)
    }
}

/// Workspace strip scroll browses adjacent workspaces, never switches the
/// real desktop. Search controls do not navigate/erase the query.
fn scroll_target(hit: Hit, pages: usize, searching: bool) -> Option<ScrollTarget> {
    match hit {
        Hit::Workspace(_) if !searching => Some(ScrollTarget::Workspace),
        Hit::Workspace(_) | Hit::Search | Hit::ClearSearch | Hit::Manage(_, _) => None,
        _ if pages > 1 => Some(ScrollTarget::Page),
        _ => Some(ScrollTarget::Selection),
    }
}

/// Compositor-owned cursor feedback. Never inherit a client cursor (which
/// could be hidden or show an application-specific tool) in the gallery.
fn overview_cursor(hit: Hit, searching: bool, dragging: bool) -> CursorIcon {
    if dragging { return CursorIcon::Grabbing; }
    match hit {
        Hit::Window(_) => CursorIcon::Grab,
        Hit::Search if searching => CursorIcon::Text,
        Hit::Dismiss => CursorIcon::Default,
        _ => CursorIcon::Pointer,
    }
}

/// Explicit management controls, separate from the activation/drag region.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Manage { ToggleMinimized, Close }

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CloseDecision { Arm, Send }

#[derive(Clone, Copy, Debug)]
pub struct CardControls {
    pub minimize: Rectangle<i32, Logical>,
    pub close: Rectangle<i32, Logical>,
}

/// Both input and rendering use these exact logical rectangles. Keep
/// management controls at least 48 logical pixels for direct touch, with a
/// separating gap. On compact cards, omit both rather than steal the drag
/// region or overlap the title. Keyboard close still requires a visible
/// confirmation, as before.
pub fn card_controls(card: Rectangle<i32, Logical>) -> Option<CardControls> {
    const TARGET: i32 = 48;
    const INSET: i32 = 4;
    const GAP: i32 = 8;
    const ROW_WIDTH: i32 = 2 * TARGET + GAP;
    if card.size.w < ROW_WIDTH + 2 * INSET || card.size.h < 88 { return None; }
    let right = card.loc.x.checked_add(card.size.w)?;
    card.loc.y.checked_add(card.size.h)?;
    let y = card.loc.y + INSET;
    let row_x = right - INSET - ROW_WIDTH;
    let center_x = card.loc.x + card.size.w / 2;
    // On short cards the usual right-aligned minimize control can cover
    // the card center. Put the gap there so a center press still starts a drag.
    let minimize_x = if card.size.h / 2 < INSET + TARGET && (row_x..row_x + TARGET).contains(&center_x) {
        center_x - ROW_WIDTH / 2
    } else {
        row_x
    };
    let close_x = minimize_x + TARGET + GAP;
    let close = Rectangle::new((close_x, y).into(), (TARGET, TARGET).into());
    let minimize = Rectangle::new((minimize_x, y).into(), (TARGET, TARGET).into());
    Some(CardControls { minimize, close })
}

// Movement is measured in logical pixels, independently of output scale.
const DRAG_THRESHOLD: f64 = 12.0;
const REVEAL_DURATION: Duration = Duration::from_millis(180);
const CLOSE_CONFIRMATION_TTL: Duration = Duration::from_secs(4);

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

const MAX_QUERY: usize = 64;
const MAX_TITLE: usize = 160;

fn safe_text(text: &str) -> String {
    text.chars().take(MAX_TITLE * 8).filter(|c| !c.is_control() && !matches!(*c, '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}'))
        .take(MAX_TITLE).collect::<String>().trim().to_owned()
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
struct WindowText {
    title: String,
    app_id: String,
    searchable: String,
}

impl WindowText {
    fn new(title: &str, app_id: &str) -> Self {
        let title = safe_text(title);
        let app_id = safe_text(app_id);
        let searchable = format!("{} {}", title.to_lowercase(), app_id.to_lowercase());
        Self { title, app_id, searchable }
    }
    fn matches(&self, query: &str) -> bool {
        query.split_whitespace().all(|token| self.searchable.contains(token))
    }
    fn label(&self) -> &str {
        if !self.title.is_empty() { &self.title }
        else if !self.app_id.is_empty() { &self.app_id }
        else { "Untitled window" }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum MetadataUpdate { Unchanged, Label, Results }

// Membership is immutable for the lifetime of an Overview. Reconciliation
// constructs a fresh snapshot, so the render and search views cannot drift.
#[derive(Clone, Default)]
struct WorkspaceMembers {
    live: Vec<usize>,
    minimized: Vec<usize>,
}

#[derive(Clone)]
pub struct Overview<T> {
    entries: Vec<Entry<T>>,
    membership: HashMap<u8, WorkspaceMembers>,
    // Authoritative active workspace at entry; browsing never mutates it.
    pub active_workspace: u8,
    pub workspace: u8,
    indices: Vec<usize>,
    metadata: Vec<WindowText>,
    pub search: Option<String>,
    pub selected: usize,
    pub drag: Option<DragVisual>,
    armed_close: Option<(usize, Instant)>,
    reveal_started: Option<Instant>,
    pub entering: bool,
    pub reveal: f64,
}

impl<T> Overview<T> {
    pub fn new(entries: Vec<Entry<T>>, workspace: u8) -> Option<Self> {
        if entries.is_empty() || !(1..=WORKSPACE_COUNT).contains(&workspace) { return None; }
        let metadata = vec![WindowText::default(); entries.len()];
        let mut membership = HashMap::<u8, WorkspaceMembers>::new();
        for (index, entry) in entries.iter().enumerate() {
            let members = membership.entry(entry.workspace).or_default();
            if entry.minimized { members.minimized.push(index); }
            else { members.live.push(index); }
        }
        let mut view = Self { entries, membership, active_workspace: workspace, workspace, indices: Vec::new(), metadata, search: None, selected: 0, drag: None, armed_close: None, reveal_started: None, entering: false, reveal: 1.0 };
        view.rebuild_indices();
        Some(view)
    }

    /// A bounded, elapsed-time animation. Card hit rectangles do not move:
    /// only their contents scale inside the frames. Input is never delayed.
    pub fn start_reveal(&mut self, enabled: bool, now: Instant) {
        self.entering = false;
        self.reveal_started = enabled.then_some(now);
        self.reveal = if enabled { 0.0 } else { 1.0 };
    }

    pub fn start_entry_reveal(&mut self, enabled: bool, now: Instant) {
        self.start_reveal(enabled, now);
        self.entering = enabled;
    }

    /// Return true only while another frame is needed. Sampling is done by
    /// the renderer, not by input events, so frame rate cannot change duration.
    pub fn advance_reveal(&mut self, now: Instant) -> bool {
        let Some(start) = self.reveal_started else { return false; };
        let elapsed = now.saturating_duration_since(start);
        if elapsed >= REVEAL_DURATION {
            self.reveal = 1.0;
            self.reveal_started = None;
            self.entering = false;
            return false;
        }
        let t = elapsed.as_secs_f64() / REVEAL_DURATION.as_secs_f64();
        self.reveal = 1.0 - (1.0 - t).powi(3);
        true
    }

    fn rebuild_indices(&mut self) {
        self.indices.clear();
        self.entering = false;
        self.drag = None;
        self.armed_close = None;
        if let Some(query) = self.search.as_ref().map(|q| q.to_lowercase()) {
            // Preserve the live-then-minimized ordering but evaluate text
            // only in the matching partition, once per window instead of twice.
            for minimized in [false, true] {
                self.indices.extend(self.entries.iter().enumerate().filter_map(|(i, entry)| {
                    (entry.minimized == minimized && self.metadata[i].matches(&query)).then_some(i)
                }));
            }
        } else if let Some(members) = self.membership.get(&self.workspace) {
            self.indices.extend(members.live.iter().copied());
            self.indices.extend(members.minimized.iter().copied());
        }
        self.selected = 0;
    }

    pub fn set_metadata(&mut self, index: usize, title: &str, app_id: &str) {
        if let Some(text) = self.metadata.get_mut(index) { *text = WindowText::new(title, app_id); }
    }

    pub fn label(&self, index: usize) -> Option<String> {
        let i = *self.indices.get(index)?;
        let label = self.metadata[i].label();
        Some(if self.search.is_some() { format!("[{}] {label}", self.entries[i].workspace) } else { label.to_owned() })
    }

    /// Sanitized app ID of a card, used only as an icon lookup key.
    pub fn app_id(&self, index: usize) -> Option<&str> {
        let i = *self.indices.get(index)?;
        Some(self.metadata[i].app_id.as_str()).filter(|app_id| !app_id.is_empty())
    }

    pub fn result_count(&self) -> usize { self.indices.len() }

    /// Two distinct presses of the same control are required. Any change
    /// in the result mapping invalidates this index before it can be reused.
    /// An old confirmation must never authorize a later accidental click.
    /// Use a monotonic clock and check again at the actual release/command,
    /// not just when drawing or on the idle heartbeat.
    pub fn request_close(&mut self, index: usize, now: Instant) -> Option<CloseDecision> {
        if self.entry(index).is_none() {
            self.disarm_close();
            return None;
        }
        self.expire_close(now);
        self.selected = index;
        if self.armed_close.take().is_some_and(|(old, _)| old == index) {
            Some(CloseDecision::Send)
        } else {
            self.armed_close = Some((index, now));
            Some(CloseDecision::Arm)
        }
    }

    pub fn armed_close(&self) -> Option<usize> { self.armed_close.map(|(index, _)| index) }

    pub fn expire_close(&mut self, now: Instant) -> bool {
        if self.armed_close.is_some_and(|(_, started)| now.saturating_duration_since(started) >= CLOSE_CONFIRMATION_TTL) {
            self.disarm_close()
        } else {
            false
        }
    }

    pub fn disarm_close(&mut self) -> bool { self.armed_close.take().is_some() }

    pub fn toggle_search(&mut self) {
        self.search = if self.search.is_some() { None } else { Some(String::new()) };
        self.rebuild_indices();
    }

    pub fn edit_search(&mut self, edit: SearchEdit) -> bool {
        let Some(query) = &mut self.search else { return false; };
        let changed = match edit {
            SearchEdit::Insert(ch) if !ch.is_control() && !matches!(ch, '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}')
                && query.chars().count() < MAX_QUERY => { query.push(ch); true }
            SearchEdit::Backspace => query.pop().is_some(),
            SearchEdit::Clear if !query.is_empty() => { query.clear(); true }
            _ => false,
        };
        if changed { self.rebuild_indices(); }
        changed
    }

    fn press_workspace(&self, press: Press) -> u8 {
        if let Hit::Window(index) = press.origin {
            if let Some(entry) = self.entry(index) { return entry.workspace; }
        }
        self.workspace
    }

    pub fn browse(&mut self, workspace: u8) -> bool {
        if !(1..=WORKSPACE_COUNT).contains(&workspace) || (workspace == self.workspace && self.search.is_none()) { return false; }
        self.search = None;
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
        self.disarm_close();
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
        self.disarm_close();
        let page = self.page();
        let pages = self.pages();
        let target = if reverse { page.saturating_sub(1) } else { (page + 1).min(pages - 1) };
        if page != target { self.selected = target * PAGE_SIZE; }
    }

    pub fn layout(&self, area: Rectangle<i32, Logical>) -> Option<Layout> {
        self.layout_for_page(area, self.page())
    }

    fn layout_for_page(&self, area: Rectangle<i32, Logical>, page: usize) -> Option<Layout> {
        if page >= self.pages() { return None; }
        let first = page.checked_mul(PAGE_SIZE)?;
        let mut layout = layout_with_search(area, first, self.indices.len().saturating_sub(first).min(PAGE_SIZE), self.pages() > 1, self.search.is_some())?;
        layout.progress_pages = self.pages();
        Some(layout)
    }

    /// Jump without activating a window. Retain the selected row only for
    /// the same page; a new page starts on its first available card.
    pub fn select_page(&mut self, page: usize) -> bool {
        self.drag = None;
        self.disarm_close();
        if page >= self.pages() || page == self.page() { return false; }
        self.selected = page * PAGE_SIZE;
        true
    }

    /// Navigate spatially within the page first. At an edge, enter the
    /// neighboring page from the opposite edge, preferring the nearest
    /// row/column. Never wrap the first or final page or change workspace.
    pub fn directional_target(&self, area: Rectangle<i32, Logical>, direction: Direction) -> Option<usize> {
        let layout = self.layout(area)?;
        if let Some(next) = layout.neighbor(self.selected, direction) { return Some(next); }
        let from = layout.cards.iter().find(|(i, _)| *i == self.selected)?.1;
        let page = match direction {
            Direction::Left | Direction::Up => self.page().checked_sub(1)?,
            Direction::Right | Direction::Down => self.page().checked_add(1)?,
        };
        let adjacent = self.layout_for_page(area, page)?;
        adjacent.entry_from_edge(from, direction)
    }

    pub fn move_entry(&self, index: usize, destination: u8) -> Option<&Entry<T>> {
        let entry = self.entry(index)?;
        valid_destination(entry.workspace, destination).then_some(entry)
    }

    /// Full workspace membership, independent of the current search/page.
    /// Snapshot order is front to back, as required by the damage tracker.
    pub fn workspace_windows(&self, workspace: u8) -> impl Iterator<Item = &Entry<T>> {
        self.membership.get(&workspace).into_iter()
            .flat_map(|members| members.live.iter())
            .map(|&index| &self.entries[index])
    }

    pub fn minimized_count(&self, workspace: u8) -> usize {
        self.membership.get(&workspace).map_or(0, |members| members.minimized.len())
    }

    pub fn has_windows(&self, workspace: u8) -> bool {
        self.membership.contains_key(&workspace)
    }
}

impl<T: PartialEq> Overview<T> {
    /// Rebuild from authoritative membership without treating a numeric
    /// card index as an identity. Selection follows a surviving window
    /// even if a new window shifts it onto another page.
    fn reconcile(&self, entries: Vec<Entry<T>>, preferred: Option<&T>,
        mut metadata: impl FnMut(&T) -> (String, String)) -> Option<Self> {
        let previous = preferred.or_else(|| self.entry(self.selected).map(|entry| &entry.window));
        let mut next = Self::new(entries, self.active_workspace)?;
        next.workspace = self.workspace;
        next.search = self.search.clone();
        for (index, entry) in next.entries.iter().enumerate() {
            let (title, app_id) = metadata(&entry.window);
            next.metadata[index] = WindowText::new(&title, &app_id);
        }
        next.rebuild_indices();
        next.selected = previous.and_then(|window| next.indices.iter().position(|&i| &next.entries[i].window == window))
            .unwrap_or_else(|| self.selected.min(next.indices.len().saturating_sub(1)));
        Some(next)
    }

    fn refresh_metadata(&mut self, window: &T, title: &str, app_id: &str) -> MetadataUpdate {
        let Some(i) = self.entries.iter().position(|entry| &entry.window == window) else { return MetadataUpdate::Unchanged; };
        let new = WindowText::new(title, app_id);
        if self.metadata[i] == new { return MetadataUpdate::Unchanged; }
        // Only a change in search membership can reflow the cards. Compare
        // the old/new text directly; don't clone the whole result vector on
        // every title update (terminal/browser titles change frequently).
        let results_changed = self.search.as_ref().is_some_and(|query| {
            let query = query.to_lowercase();
            self.metadata[i].matches(&query) != new.matches(&query)
        });
        self.metadata[i] = new;
        if !results_changed {
            // A background terminal/browser may update its title continually.
            // Only the armed window's own identity/label change invalidates
            // that confirmation when the result mapping is unchanged.
            if self.armed_close().and_then(|index| self.indices.get(index)).copied() == Some(i) {
                self.disarm_close();
            }
            return MetadataUpdate::Label;
        }
        let previous_index = self.selected;
        let selected_entry = self.indices.get(previous_index).copied();
        self.rebuild_indices();
        self.selected = selected_entry.and_then(|entry| self.indices.iter().position(|i| *i == entry))
            .unwrap_or_else(|| previous_index.min(self.indices.len().saturating_sub(1)));
        MetadataUpdate::Results
    }

    fn management_press_targets(&self, press: Press, window: &T) -> bool {
        match press.origin {
            Hit::Manage(index, _) => self.entry(index).is_some_and(|entry| &entry.window == window),
            _ => false,
        }
    }

    pub fn matches<'a>(&'a self, workspace: u8, windows: impl Iterator<Item = (&'a T, u8, bool)>) -> bool
    where T: 'a
    {
        self.active_workspace == workspace &&
            self.entries.iter().map(|entry| (&entry.window, entry.workspace, entry.minimized)).eq(windows)
    }

    pub fn shows_live(&self, window: &T) -> bool {
        let first = self.page() * PAGE_SIZE;
        self.indices.iter().skip(first).take(PAGE_SIZE).any(|&i| {
            let entry = &self.entries[i];
            entry.workspace == self.active_workspace && !entry.minimized && &entry.window == window
        })
    }
}

#[derive(Debug)]
pub struct Layout {
    pub cards: Vec<(usize, Rectangle<i32, Logical>)>,
    pub previous: Option<Rectangle<i32, Logical>>,
    pub next: Option<Rectangle<i32, Logical>>,
    pub progress: Option<Rectangle<i32, Logical>>,
    pub progress_pages: usize,
    pub workspaces: Vec<(u8, Rectangle<i32, Logical>)>,
    pub empty: Option<Rectangle<i32, Logical>>,
    pub search: Option<Rectangle<i32, Logical>>,
    pub searching: bool,
    pub minimaps: bool,
}

/// Reserve independent result-count and clear-button hit areas.
pub struct SearchParts {
    pub query: Rectangle<i32, Logical>,
    pub count: Rectangle<i32, Logical>,
    pub clear: Rectangle<i32, Logical>,
}

pub fn search_parts(rect: Rectangle<i32, Logical>) -> Option<SearchParts> {
    if rect.size.w < 240 || rect.size.h < 26 { return None; }
    let right = rect.loc.x.checked_add(rect.size.w)?;
    rect.loc.y.checked_add(rect.size.h)?;
    let count_width = 104;
    let clear_width = 36;
    let count_x = right.checked_sub(clear_width + count_width + 4)?;
    let clear_x = right.checked_sub(clear_width + 2)?;
    Some(SearchParts {
        query: Rectangle::new((rect.loc.x.checked_add(4)?, rect.loc.y).into(),
            (rect.size.w - clear_width - count_width - 12, rect.size.h).into()),
        count: Rectangle::new((count_x, rect.loc.y).into(), (count_width, rect.size.h).into()),
        clear: Rectangle::new((clear_x, rect.loc.y.checked_add(2)?).into(),
            (clear_width, rect.size.h - 4).into()),
    })
}

fn contains(rect: Rectangle<i32, Logical>, p: Point<f64, Logical>) -> bool {
    p.x >= f64::from(rect.loc.x) && p.y >= f64::from(rect.loc.y)
        && p.x < f64::from(rect.loc.x) + f64::from(rect.size.w)
        && p.y < f64::from(rect.loc.y) + f64::from(rect.size.h)
}

fn card_center(rect: &Rectangle<i32, Logical>) -> (i64, i64) {
    (2 * i64::from(rect.loc.x) + i64::from(rect.size.w),
     2 * i64::from(rect.loc.y) + i64::from(rect.size.h))
}

/// Map a logical point into a page segment. The full footer height is
/// clickable, not just the narrow indicator. Huge page counts are safe;
/// keyboard and arrow controls remain available for sub-pixel segments.
fn progress_page(rect: Rectangle<i32, Logical>, pages: usize, point: Point<f64, Logical>) -> Option<usize> {
    if pages < 2 || rect.size.w <= 0 || rect.size.h <= 0 || !contains(rect, point) { return None; }
    // Match the rendered integer boundaries floor(width * page / pages).
    // Inverting those boundaries gives the last page whose start is at
    // or before this logical pixel, with no floating-point page arithmetic.
    let pixel = (point.x - f64::from(rect.loc.x)).floor() as u128;
    let page = ((pixel + 1) * pages as u128 - 1) / rect.size.w as u128;
    Some((page as usize).min(pages - 1))
}

/// The selected segment, never zero-width even when pages outnumber pixels.
pub fn progress_segment(rect: Rectangle<i32, Logical>, pages: usize, page: usize) -> Option<Rectangle<i32, Logical>> {
    if pages < 2 || page >= pages || rect.size.w <= 0 || rect.size.h <= 0 { return None; }
    let width = rect.size.w as u128;
    let start = (width * page as u128 / pages as u128) as i32;
    let end = (width * (page as u128 + 1) / pages as u128) as i32;
    let start = start.min(rect.size.w - 1);
    Some(Rectangle::new((rect.loc.x.checked_add(start)?, rect.loc.y).into(), ((end - start).max(1), rect.size.h).into()))
}

impl Layout {
    /// Directional navigation follows the actual card centers, not the
    /// linear Tab order. Vertical motion chooses the closest column in
    /// the adjacent row, including a centered incomplete final row.
    pub fn neighbor(&self, index: usize, direction: Direction) -> Option<usize> {
        let (x, y) = card_center(&self.cards.iter().find(|(i, _)| *i == index)?.1);
        self.cards.iter().filter_map(|(i, rect)| {
            let (nx, ny) = card_center(rect);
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

    fn entry_from_edge(&self, from: Rectangle<i32, Logical>, direction: Direction) -> Option<usize> {
        let (x, y) = card_center(&from);
        self.cards.iter().map(|(i, rect)| {
            let (nx, ny) = card_center(rect);
            // For horizontal movement, row distance takes priority: an
            // incomplete centered row still lands at its own outer edge.
            // Vertical movement chooses the first/last row before column.
            let (primary, lateral) = match direction {
                Direction::Left => ((ny - y).abs(), -nx),
                Direction::Right => ((ny - y).abs(), nx),
                Direction::Up => (-ny, (nx - x).abs()),
                Direction::Down => (ny, (nx - x).abs()),
            };
            (primary, lateral, *i)
        }).min().map(|(_, _, i)| i)
    }

    /// Scroll has a continuous strip target across the gaps. Clicks keep
    /// the original precise tab rectangles (gaps are not drop targets).
    fn scroll_hit(&self, point: Point<f64, Logical>) -> Hit {
        let hit = self.hit(point);
        if hit != Hit::Dismiss { return hit; }
        if let Some((number, first)) = self.workspaces.first() {
            if let Some((_, last)) = self.workspaces.last() {
                if point.x >= f64::from(first.loc.x)
                    && point.x < f64::from(last.loc.x) + f64::from(last.size.w)
                    && point.y >= f64::from(first.loc.y)
                    && point.y < f64::from(first.loc.y) + f64::from(first.size.h) {
                    return Hit::Workspace(*number);
                }
            }
        }
        hit
    }

    pub fn hit(&self, point: Point<f64, Logical>) -> Hit {
        if let Some((workspace, _)) = self.workspaces.iter().find(|(_, rect)| contains(*rect, point)) {
            return Hit::Workspace(*workspace);
        }
        if let Some(rect) = self.search {
            if self.searching && search_parts(rect).is_some_and(|parts| contains(parts.clear, point)) {
                return Hit::ClearSearch;
            }
            if contains(rect, point) { return Hit::Search; }
        }
        if self.empty.is_some_and(|r| contains(r, point)) { return if self.searching { Hit::Search } else { Hit::EnterWorkspace }; }
        if self.previous.is_some_and(|r| contains(r, point)) { return Hit::Previous; }
        if self.next.is_some_and(|r| contains(r, point)) { return Hit::Next; }
        if let Some(page) = self.progress.and_then(|rect| progress_page(rect, self.progress_pages, point)) {
            return Hit::Page(page);
        }
        self.cards.iter().find(|(_, rect)| contains(*rect, point))
            .map_or(Hit::Dismiss, |(index, card)| {
                if let Some(controls) = card_controls(*card) {
                    if contains(controls.close, point) { return Hit::Manage(*index, Manage::Close); }
                    if contains(controls.minimize, point) { return Hit::Manage(*index, Manage::ToggleMinimized); }
                }
                Hit::Window(*index)
            })
    }
}

/// Shared logical coordinates for rendering and input. Use i64 intermediate
/// arithmetic; reject unrepresentable output coordinates rather than wrap.
#[cfg(test)]
fn layout(area: Rectangle<i32, Logical>, first: usize, count: usize, paged: bool) -> Option<Layout> {
    layout_with_search(area, first, count, paged, false)
}

fn layout_with_search(area: Rectangle<i32, Logical>, first: usize, count: usize, paged: bool, searching: bool) -> Option<Layout> {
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
    // Larger workspace targets on normal desktop/tablet outputs. Keep the
    // original compact number strip when nine usable miniatures cannot fit.
    let minimaps = w >= 720 && h >= 480;
    let tab_height = if minimaps { (h / 9).clamp(64, 96) } else { (h / 14).clamp(20, 44) };
    let tab_gap = (gap / 3).clamp(2, 8);
    let tab_margin = (w / 30).clamp(4, 32);
    let tab_width = (w - 2 * tab_margin - 8 * tab_gap) / i64::from(WORKSPACE_COUNT);
    if tab_width < 6 { return None; }
    let mut workspaces = Vec::with_capacity(WORKSPACE_COUNT as usize);
    let strip_width = i64::from(WORKSPACE_COUNT) * tab_width + 8 * tab_gap;
    for n in 0..WORKSPACE_COUNT {
        workspaces.push((n + 1, rect((w - strip_width) / 2 + i64::from(n) * (tab_width + tab_gap), margin, tab_width, tab_height)?));
    }
    let header_y = margin + tab_height + gap;
    let search = if h >= 240 && w >= 240 {
        Some(rect(margin, header_y, w - 2 * margin, 28)?)
    } else if searching { return None; } else { None };
    let grid_top = header_y + if search.is_some() { 28 + gap } else { 0 };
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
         Some(rect(margin + button + gap, y, track_w, height)?))
    } else { (None, None, None) };
    let empty = if count == 0 {
        let ew = grid_w.min(300);
        let eh = grid_h.min(120);
        Some(rect((w - ew) / 2, grid_top + (grid_h - eh) / 2, ew, eh)?)
    } else { None };
    Some(Layout { cards, previous, next, progress, progress_pages: if paged { 2 } else { 1 }, workspaces, empty, search, searching, minimaps })
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SearchEdit { Insert(char), Backspace, Clear }

impl State {
    /// The output a new Overview opens on: the one under the pointer, else
    /// the output that holds the primary role.
    pub(crate) fn overview_target_output(&self) -> Output {
        self.seat.get_pointer()
            .and_then(|pointer| self.output_at(pointer.current_location()).cloned())
            .unwrap_or_else(|| self.layout_primary())
    }

    /// Geometry of the output that shows the Overview and its exit
    /// transition. Empty once that output has left the layout, so no
    /// gallery layout fits there any more.
    pub(crate) fn overview_area(&self) -> Rectangle<i32, Logical> {
        self.overview_output.as_ref()
            .and_then(|output| self.space.output_geometry(output))
            .unwrap_or_default()
    }

    /// Whether `output` draws the Overview and its exit transition. Every
    /// other output keeps showing its ordinary desktop.
    pub(crate) fn shows_overview(&self, output: &Output) -> bool {
        self.overview_output.as_ref() == Some(output)
    }

    /// Whether `output`'s frames advance the Overview's entry, reveal and
    /// exit animations. Only the output that shows the Overview does, so the
    /// clock moves once per frame there and that output alone keeps asking
    /// for frames. The primary keeps the clock when no independently rendered
    /// secondary output shows the Overview, so an animation can never stall.
    pub(crate) fn drives_overview_animation(&self, output: &Output) -> bool {
        let secondary = self.overview_output.as_ref().filter(|shown| {
            matches!(self.backend, crate::backend::Backend::Headless(_))
                && self.extra_outputs.iter().any(|extra| &extra.output == *shown)
        });
        match secondary {
            Some(shown) => shown == output,
            None => output == &self.output,
        }
    }

    pub fn toggle_overview_search(&mut self) {
        self.validate_overview();
        let area = self.overview_area();
        if self.overview.as_ref().is_some_and(|view| view.search.is_none())
            && layout_with_search(area, 0, PAGE_SIZE, true, true).is_none() { return; }
        self.cancel_overview_press();
        if let Some(view) = &mut self.overview {
            view.toggle_search();
            self.needs_redraw = true;
        }
    }

    pub fn edit_overview_search(&mut self, edit: SearchEdit) {
        self.validate_overview();
        self.cancel_overview_press();
        if self.overview.as_mut().is_some_and(|view| view.edit_search(edit)) {
            self.needs_redraw = true;
        }
    }

    pub fn cancel_overview_or_search(&mut self) {
        if self.disarm_overview_close() {
            self.cancel_overview_press();
            return;
        }
        if self.overview.as_ref().is_some_and(|view| view.search.is_some()) {
            self.toggle_overview_search();
        } else { self.dismiss_overview(); }
    }

    pub fn refresh_overview_metadata(&mut self, window: &Window, title: &str, app_id: &str) {
        let Some(view) = &mut self.overview else { return; };
        let update = view.refresh_metadata(window, title, app_id);
        if update == MetadataUpdate::Unchanged { return; }
        // Reflow invalidates every captured index; a label-only update
        // invalidates only a management press on that exact window.
        let controls_pressed = self.overview_pointer_press.is_some_and(|(_, p)| view.management_press_targets(p, window))
            || self.overview_touch_press.is_some_and(|(_, p)| view.management_press_targets(p, window));
        if update == MetadataUpdate::Results {
            self.overview_input_epoch = self.overview_input_epoch.wrapping_add(1);
            self.overview_scroll.reset();
        }
        if update == MetadataUpdate::Results || controls_pressed {
            self.cancel_overview_press();
        }
        self.needs_redraw = true;
    }

    fn overview_allowed(&self) -> bool {
        self.can_toggle_desktop()
            && !self.seat.keyboard_shortcuts_inhibited()
            && !self.touch_input.has_contacts()
            && !self.seat.get_touch().is_some_and(|touch| touch.is_grabbed())
            && !matches!(&self.focus, Some(FocusTarget::Layer(_) | FocusTarget::Lock(_)))
    }

    pub fn validate_overview(&mut self) {
        // Also runs on the existing 250ms event-loop heartbeat, so a
        // confirmation expires visually even with no pointer/client activity.
        if self.overview.as_mut().is_some_and(|view| view.expire_close(Instant::now())) {
            self.needs_redraw = true;
        }
        if self.overview_exit.as_ref().is_some_and(|exit| {
            !self.overview_allowed()
                || !exit.matches(self.overview_area(), self.stack.active_workspace(), self.stack.visible_bottom_to_top())
        }) {
            self.cancel_overview_exit();
        }
        if self.overview.as_ref().is_some_and(|view| {
            !self.overview_allowed()
                || !view.matches(self.stack.active_workspace(), self.stack.overview_entries().rev())
                || view.layout(self.overview_area()).is_none()
        }) {
            // Also closes when the Overview's output has left the layout.
            self.close_overview();
        }
    }

    /// Called only for mapped-window lifecycle changes and local edits.
    /// Other stack/focus changes still go through strict validation and
    /// cancel the modal. This is synchronous with the authoritative stack.
    pub fn reconcile_overview_windows(&mut self, preferred: Option<&Window>) {
        let Some(old) = &self.overview else { return; };
        if !self.overview_allowed() || old.active_workspace != self.stack.active_workspace() {
            self.close_overview();
            return;
        }
        if old.matches(self.stack.active_workspace(), self.stack.overview_entries().rev()) {
            return;
        }
        let entries = self.stack.overview_entries().rev().map(|(window, workspace, minimized)| Entry {
            window: window.clone(), workspace, minimized,
        }).collect();
        let updated = old.reconcile(entries, preferred, crate::shell::title_and_app_id)
            .filter(|view| view.layout(self.overview_area()).is_some());
        // Invalidate all old index-bearing transactions before replacing
        // the snapshot. Keep consumed button/touch IDs until their release.
        self.cancel_overview_press();
        self.overview_scroll.reset();
        self.overview_input_epoch = self.overview_input_epoch.wrapping_add(1);
        if let Some(view) = updated {
            self.overview = Some(view);
            self.needs_redraw = true;
            self.refresh_workspace_pointer();
        } else {
            // Last window vanished, or layout no longer fits.
            self.close_overview();
        }
    }

    pub fn can_open_overview(&self) -> bool {
        let area = self.space.output_geometry(&self.overview_target_output()).unwrap_or_default();
        self.overview_allowed()
            && self.overview_buttons.is_empty()
            && self.overview_touches.is_empty()
            && self.stack.all().next().is_some()
            && area.size.w >= 120
            && area.size.h >= 120
    }

    pub fn toggle_overview(&mut self) {
        if self.overview.is_some() {
            self.dismiss_overview();
        } else if self.can_open_overview() {
            self.cancel_overview_exit();
            let entries = self.stack.overview_entries().rev().map(|(window, workspace, minimized)| Entry {
                window: window.clone(), workspace, minimized
            }).collect::<Vec<Entry<Window>>>();
            // Open on the output under the pointer; the others keep their desktop.
            let output = self.overview_target_output();
            let area = self.space.output_geometry(&output).unwrap_or_default();
            if let Some(mut view) = Overview::new(entries, self.stack.active_workspace())
                .filter(|view| view.layout(area).is_some()) {
                let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
                self.cancel_client_gesture(time);
                self.cancel_all_tablets(time);
                self.cancel_ssd_interaction();
                self.abandon_snap_assist();
                for index in 0..view.entries.len() {
                    let (title, app_id) = crate::shell::title_and_app_id(&view.entries[index].window);
                    view.set_metadata(index, &title, &app_id);
                }
                view.start_entry_reveal(self.config.overview_animations, Instant::now());
                self.overview = Some(view);
                self.overview_output = Some(output);
                self.overview_input_epoch = self.overview_input_epoch.wrapping_add(1);
                self.clear_drag_snap();
                self.cancel_switcher();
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

    /// Forced cancellation (lock, grabs, output/focus change) is immediate.
    pub fn close_overview(&mut self) {
        self.cancel_overview_exit();
        if self.overview.take().is_some() {
            self.overview_input_epoch = self.overview_input_epoch.wrapping_add(1);
            self.overview_scroll.reset();
            // Release the gallery cursor before the next real pointer enter;
            // the newly focused client may then request its own cursor.
            let status = CursorImageStatus::default_named();
            self.cursor_status = status;
            self.update_pointer_cursor();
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

    fn capture_overview_exit(&self) -> Option<crate::render::ExitSnapshot> {
        if !self.config.overview_animations { return None; }
        let output = self.overview_output.as_ref()?;
        self.overview.as_ref().and_then(|view|
            crate::render::capture_exit_snapshot(&self.space, output, view))
    }

    fn start_overview_exit(&mut self, snapshot: Option<crate::render::ExitSnapshot>) {
        if !self.overview_allowed() || self.overview.is_some() { return; }
        let Some(snapshot) = snapshot else { return; };
        self.overview_exit = Some(crate::render::OverviewExit::new(
            snapshot, self.overview_area(), self.stack.active_workspace(),
            self.stack.visible_bottom_to_top().cloned().collect(), Instant::now()));
        if self.overview_exit.is_some() { self.needs_redraw = true; }
    }

    pub fn cancel_overview_exit(&mut self) {
        if self.overview_exit.take().is_some() { self.needs_redraw = true; }
    }

    /// Capture only before explicit user dismissal; all forced closes bypass
    /// animation. Native input focus is restored immediately, not after a timer.
    fn dismiss_overview(&mut self) {
        self.validate_overview();
        let cards = self.capture_overview_exit();
        self.close_overview();
        self.start_overview_exit(cards);
    }

    fn disarm_overview_close(&mut self) -> bool {
        let changed = self.overview.as_mut().is_some_and(Overview::disarm_close);
        if changed { self.needs_redraw = true; }
        changed
    }

    pub fn begin_overview_press(&mut self, point: Point<f64, Logical>) -> Press {
        self.overview_scroll.reset();
        self.validate_overview();
        let hit = self.overview_hit(point);
        if !matches!(hit, Hit::Manage(index, Manage::Close)
            if self.overview.as_ref().is_some_and(|view| view.armed_close() == Some(index))) {
            self.disarm_overview_close();
        }
        Press::new(hit, point)
    }

    pub fn refresh_overview_cursor(&mut self) {
        let Some(view) = &self.overview else { return; };
        let Some(pointer) = self.seat.get_pointer() else { return; };
        let hit = self.overview_hit(pointer.current_location());
        let status = CursorImageStatus::Named(overview_cursor(hit, view.search.is_some(), view.drag.is_some()));
        if self.cursor_status != status {
            self.cursor_status = status;
            self.update_pointer_cursor();
            self.needs_redraw = true;
        }
    }

    pub fn overview_hit(&self, point: Point<f64, Logical>) -> Hit {
        self.overview.as_ref().and_then(|view| view.layout(self.overview_area()))
            .map_or(Hit::Dismiss, |layout| layout.hit(point))
    }

    pub fn advance_overview_animation(&mut self) -> bool {
        let now = Instant::now();
        let reveal = self.overview.as_mut().is_some_and(|view| view.advance_reveal(now));
        let exit = self.overview_exit.as_mut().is_some_and(|exit| exit.advance(now));
        // This render is already drawing the final native frame. Do not
        // schedule an unnecessary extra redraw merely to clear the state.
        if !exit { self.overview_exit = None; }
        reveal || exit
    }

    /// Change visual feedback only; never move a window before release.
    pub fn set_overview_drag(&mut self, press: Option<Press>) {
        if let Some(view) = &mut self.overview {
            let drag = press.and_then(|p| p.visual(view.press_workspace(p)));
            if drag.is_some() { view.entering = false; }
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
        self.disarm_overview_close();
    }

    pub fn release_overview_press(&mut self, press: Press) {
        self.validate_overview();
        let Some(workspace) = self.overview.as_ref().map(|view| view.press_workspace(press)) else { return; };
        self.set_overview_drag(None);
        match press.release(workspace) {
            Some(Release::Activate(hit)) => self.apply_overview_hit(hit),
            Some(Release::Move { index, workspace }) => self.move_overview_window(index, workspace),
            None => { self.disarm_overview_close(); }
        }
    }

    pub fn move_selected_overview_window(&mut self, workspace: u8) {
        self.validate_overview();
        self.disarm_overview_close();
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
        // Keep real keyboard/pointer focus detached until the final stack
        // mutation is complete. Closing first briefly re-enters the old app.
        self.overview_editing = true;
        self.move_window_to_workspace(&entry.window, workspace);
        self.overview_editing = false;
        self.close_overview();
    }

    /// Scroll input is owned by the modal. No wheel event is forwarded to
    /// a client, including when a drag/contact or a search control blocks it.
    pub(crate) fn scroll_overview_axes(&mut self, vertical: (f64, bool), horizontal: (f64, bool),
        stream: Option<(&str, AxisSource)>, time: u32) {
        if !self.overview_buttons.is_empty() || !self.overview_touches.is_empty() {
            self.overview_scroll.reset();
            return;
        }
        let Some(view) = &self.overview else { return; };
        let Some(pointer) = self.seat.get_pointer() else { return; };
        let Some(layout) = view.layout(self.overview_area()) else {
            self.overview_scroll.reset();
            return;
        };
        let hit = layout.scroll_hit(pointer.current_location());
        let Some(target) = scroll_target(hit, view.pages(), view.search.is_some()) else {
            self.overview_scroll.reset();
            return;
        };
        // On workspace tabs accept horizontal swipes as well as vertical
        // wheels. In the gallery, a horizontal swipe alone does not page.
        let (axis, (delta, discrete)) = if target == ScrollTarget::Workspace && horizontal.0.abs() > vertical.0.abs() {
            (Axis::Horizontal, horizontal)
        } else { (Axis::Vertical, vertical) };
        if let Some((device, source)) = stream {
            self.overview_scroll.select_stream(device, source, axis);
        }
        let steps = self.overview_scroll.advance(target, discrete, delta, time);
        if steps == 0 { return; }
        self.disarm_overview_close();
        match target {
            ScrollTarget::Workspace => {
                let Some(view) = &self.overview else { return; };
                let destination = (i32::from(view.workspace) + steps).clamp(1, i32::from(WORKSPACE_COUNT)) as u8;
                self.browse_overview(destination);
            }
            ScrollTarget::Page | ScrollTarget::Selection => {
                for _ in 0..steps.unsigned_abs() {
                    self.step_overview(steps < 0, target == ScrollTarget::Page);
                }
            }
        }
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
        self.disarm_overview_close();
        let area = self.overview_area();
        if let Some(view) = &mut self.overview {
            let next = view.directional_target(area, direction);
            if let Some(next) = next {
                let old_page = view.page();
                view.selected = next;
                view.drag = None;
                self.overview_pointer_press = None;
                self.overview_touch_press = None;
                if old_page != view.page() {
                    view.start_reveal(self.config.overview_animations, Instant::now());
                }
                self.needs_redraw = true;
            }
        }
    }

    pub fn confirm_overview(&mut self) {
        self.validate_overview();
        if let Some(view) = &self.overview {
            let hit = if view.entry(view.selected).is_some() { Hit::Window(view.selected) } else if view.search.is_some() { return; } else { Hit::EnterWorkspace };
            self.apply_overview_hit(hit);
        }
    }

    pub fn browse_overview(&mut self, workspace: u8) {
        self.validate_overview();
        self.disarm_overview_close();
        let area = self.overview_area();
        if let Some(view) = &mut self.overview {
            let prior = (view.workspace, view.selected, view.drag, view.search.clone());
            if view.browse(workspace) {
                if view.layout(area).is_none() {
                    view.browse(prior.0);
                    view.search = prior.3;
                    view.rebuild_indices();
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

    pub fn manage_selected_overview_window(&mut self, action: Manage) {
        self.validate_overview();
        if let Some(index) = self.overview.as_ref().map(|view| view.selected) {
            self.manage_overview_window(index, action);
        }
    }

    fn manage_overview_window(&mut self, index: usize, action: Manage) {
        self.validate_overview();
        let Some(entry) = self.overview.as_ref().and_then(|view| view.entry(index)).cloned() else { return; };
        if self.stack.workspace_of(&entry.window) != Some(entry.workspace)
            || self.stack.is_minimized(&entry.window) != entry.minimized { return; }

        // Keyboard commands must cancel any outstanding pointer transaction.
        // Keep its consumed identifiers until the corresponding release.
        self.overview_pointer_press = None;
        self.overview_touch_press = None;
        self.set_overview_drag(None);

        if action == Manage::Close {
            // A confirmation must be visible; do not arm a close on a
            // compact card without a close button and explanatory label.
            let area = self.overview_area();
            if !self.overview.as_ref().and_then(|view| view.layout(area))
                .is_some_and(|layout| layout.cards.iter().any(|(i, card)| *i == index && card_controls(*card).is_some())) { return; }
            let decision = self.overview.as_mut().and_then(|view| view.request_close(index, Instant::now()));
            self.needs_redraw = true;
            if decision == Some(CloseDecision::Send) {
                // A graceful xdg request only: never kill a client or close
                // another window, and leave the desktop available for save prompts.
                let toplevel = entry.window.toplevel().cloned();
                self.close_overview();
                if let Some(toplevel) = toplevel { toplevel.send_close(); }
            }
            return;
        }

        self.disarm_overview_close();
        // Minimize/restore may change the logical focus. Suppress only the
        // normal client focus transfer during this synchronous local edit;
        // lock/layer focus retains priority in update_focus.
        self.overview_editing = true;
        if entry.minimized { self.restore(&entry.window); }
        else { self.minimize(&entry.window); }
        self.overview_editing = false;

        // Preserve the managed window by identity rather than its old index.
        self.reconcile_overview_windows(Some(&entry.window));
    }

    pub fn apply_overview_hit(&mut self, hit: Hit) {
        self.validate_overview();
        if !matches!(hit, Hit::Manage(_, Manage::Close)) { self.disarm_overview_close(); }
        match hit {
            Hit::Manage(index, action) => self.manage_overview_window(index, action),
            Hit::Previous => self.step_overview(true, true),
            Hit::Next => self.step_overview(false, true),
            Hit::Page(page) => {
                self.cancel_overview_press();
                if let Some(view) = &mut self.overview {
                    if view.select_page(page) {
                        view.start_reveal(self.config.overview_animations, Instant::now());
                        self.needs_redraw = true;
                    }
                }
            }
            Hit::Dismiss => self.dismiss_overview(),
            Hit::Search => {
                if self.overview.as_ref().is_some_and(|view| view.search.is_none()) { self.toggle_overview_search(); }
            }
            Hit::ClearSearch => self.edit_overview_search(SearchEdit::Clear),
            Hit::Workspace(workspace) => self.browse_overview(workspace),
            Hit::EnterWorkspace => {
                let workspace = self.overview.as_ref().filter(|view| view.entry(0).is_none() && view.search.is_none()).map(|view| view.workspace);
                let snapshot = self.capture_overview_exit();
                if let Some(workspace) = workspace {
                    self.overview_editing = true;
                    let switched = self.switch_workspace(workspace);
                    self.overview_editing = false;
                    self.close_overview();
                    if switched { self.start_overview_exit(snapshot); }
                } else {
                    self.close_overview();
                }
            }
            Hit::Window(index) => {
                let entry = self.overview.as_ref().and_then(|view| view.entry(index)).cloned();
                let cards = self.capture_overview_exit();
                if let Some(entry) = entry.filter(|entry|
                    self.stack.workspace_of(&entry.window) == Some(entry.workspace)
                        && self.stack.is_minimized(&entry.window) == entry.minimized) {
                    // switch_workspace may first select another topmost
                    // window, then activate_window raises the chosen one.
                    // Neither intermediate focus is sent to a client.
                    self.overview_editing = true;
                    self.activate_window(&entry.window);
                    self.overview_editing = false;
                    self.close_overview();
                    if self.stack.is_visible(&entry.window) { self.start_overview_exit(cards); }
                } else {
                    self.close_overview();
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
    fn close_requires_same_target_twice_and_navigation_disarms() {
        let now = Instant::now();
        let mut view = Overview::new(entries([1, 2, 3], 1), 1).unwrap();
        assert_eq!(view.request_close(1, now), Some(CloseDecision::Arm));
        assert_eq!(view.selected, 1);
        assert_eq!(view.request_close(2, now), Some(CloseDecision::Arm));
        assert_eq!(view.request_close(2, now), Some(CloseDecision::Send));
        assert_eq!(view.armed_close(), None);
        assert_eq!(view.request_close(0, now), Some(CloseDecision::Arm));
        assert_eq!(view.request_close(99, now), None);
        assert_eq!(view.armed_close(), None);
        assert_eq!(view.request_close(0, now), Some(CloseDecision::Arm));
        view.step(false);
        assert_eq!(view.armed_close(), None);
        assert_eq!(view.request_close(1, now), Some(CloseDecision::Arm));
        view.toggle_search();
        assert_eq!(view.armed_close(), None);
        assert_eq!(view.request_close(0, now), Some(CloseDecision::Arm));
        assert_eq!(view.refresh_metadata(&1, "changed", ""), MetadataUpdate::Label);
        assert_eq!(view.armed_close(), None);
    }

    #[test]
    fn unrelated_title_churn_preserves_armed_close() {
        let mut view = Overview::new(entries(1..=8, 1), 1).unwrap();
        let now = Instant::now();
        assert_eq!(view.request_close(0, now), Some(CloseDecision::Arm));
        for n in 0..100 {
            assert_eq!(view.refresh_metadata(&8, &format!("Build {n}"), "terminal"), MetadataUpdate::Label);
            assert_eq!(view.armed_close(), Some(0));
        }
        assert_eq!(view.request_close(0, now), Some(CloseDecision::Send));
        assert_eq!(view.request_close(0, now), Some(CloseDecision::Arm));
        assert_eq!(view.refresh_metadata(&1, "new document", "editor"), MetadataUpdate::Label);
        assert_eq!(view.armed_close(), None);
        assert_eq!(view.request_close(0, now), Some(CloseDecision::Arm));
    }

    #[test]
    fn search_result_reflow_invalidates_even_an_unrelated_armed_close() {
        let mut view = Overview::new(entries([1, 2, 3], 1), 1).unwrap();
        view.set_metadata(0, "scene A", "");
        view.set_metadata(1, "scene B", "");
        view.set_metadata(2, "other", "");
        view.toggle_search();
        for ch in "scene".chars() { view.edit_search(SearchEdit::Insert(ch)); }
        let now = Instant::now();
        assert_eq!(view.request_close(0, now), Some(CloseDecision::Arm));
        assert_eq!(view.refresh_metadata(&2, "scene updated", ""), MetadataUpdate::Label);
        assert_eq!(view.armed_close(), Some(0));
        assert_eq!(view.refresh_metadata(&3, "scene added", ""), MetadataUpdate::Results);
        assert_eq!(view.armed_close(), None);
        assert_eq!(view.result_count(), 3);
    }

    #[test]
    fn close_confirmation_expires_and_requires_a_new_independent_confirmation() {
        let mut view = Overview::new(entries([1, 2], 1), 1).unwrap();
        let now = Instant::now();
        let expiry = now + CLOSE_CONFIRMATION_TTL;
        assert_eq!(view.request_close(0, now), Some(CloseDecision::Arm));
        assert!(!view.expire_close(expiry - Duration::from_millis(1)));
        assert_eq!(view.armed_close(), Some(0));
        // Simulate a delayed event-loop heartbeat: the command itself must
        // revalidate the time rather than relying on a prior redraw.
        assert_eq!(view.request_close(0, expiry), Some(CloseDecision::Arm));
        assert_eq!(view.request_close(0, expiry + Duration::from_millis(1)), Some(CloseDecision::Send));
        assert_eq!(view.armed_close(), None);

        assert_eq!(view.request_close(1, expiry), Some(CloseDecision::Arm));
        assert!(view.expire_close(expiry + CLOSE_CONFIRMATION_TTL));
        assert_eq!(view.armed_close(), None);
        assert!(!view.expire_close(expiry + CLOSE_CONFIRMATION_TTL));
        assert_eq!(view.request_close(1, expiry + CLOSE_CONFIRMATION_TTL), Some(CloseDecision::Arm));
        assert_eq!(view.selected, 1);
        assert_eq!(view.active_workspace, 1);
    }

    #[test]
    fn card_controls_do_not_overlap_title_or_card_drag_hit() {
        for (w, h) in [(112, 88), (200, 100), (216, 103), (300, 240), (1200, 800)] {
            let card = Rectangle::new((-19, 23).into(), (w, h).into());
            let controls = card_controls(card).unwrap();
            assert_eq!(controls.minimize.size, (48, 48).into());
            assert_eq!(controls.close.size, (48, 48).into());
            assert!(controls.minimize.loc.x >= card.loc.x + 4);
            assert_eq!(controls.close.loc.x - controls.minimize.loc.x - controls.minimize.size.w, 8);
            assert!(controls.minimize.loc.x + controls.minimize.size.w < controls.close.loc.x);
            assert!(controls.close.loc.x + controls.close.size.w <= card.loc.x + w);
            assert!(controls.close.loc.y + controls.close.size.h < card.loc.y + h - 32);
            let mut l = layout(Rectangle::new((0, 0).into(), (1280, 800).into()), 0, 1, false).unwrap();
            l.workspaces.clear(); l.search = None; l.cards = vec![(0, card)];
            assert_eq!(l.hit(controls.close.loc.to_f64()), Hit::Manage(0, Manage::Close));
            assert_eq!(l.hit(controls.minimize.loc.to_f64()), Hit::Manage(0, Manage::ToggleMinimized));
            assert_eq!(l.hit(card.loc.to_f64()), Hit::Window(0));
            let center = card.loc.to_f64() + Point::from((f64::from(w) / 2.0, f64::from(h) / 2.0));
            assert_eq!(l.hit(center), Hit::Window(0));
            for (rect, action) in [(controls.minimize, Manage::ToggleMinimized), (controls.close, Manage::Close)] {
                // Half-open bounds: all corners inside the displayed button
                // are actionable; its first pixel outside is not.
                for (dx, dy) in [(0, 0), (47, 0), (0, 47), (47, 47)] {
                    let point = rect.loc.to_f64() + Point::from((f64::from(dx), f64::from(dy)));
                    assert_eq!(l.hit(point), Hit::Manage(0, action));
                }
                assert_eq!(l.hit(rect.loc.to_f64() + Point::from((48.0, 24.0))), Hit::Window(0));
            }
        }
        assert!(card_controls(Rectangle::new((0, 0).into(), (111, 88).into())).is_none());
        assert!(card_controls(Rectangle::new((0, 0).into(), (112, 87).into())).is_none());
        assert!(card_controls(Rectangle::new((i32::MAX - 100, 0).into(), (112, 88).into())).is_none());
        assert!(card_controls(Rectangle::new((0, i32::MAX - 80).into(), (112, 88).into())).is_none());
    }

    #[test]
    fn close_and_minimize_controls_cannot_be_dragged_or_cross_released() {
        for action in [Manage::Close, Manage::ToggleMinimized] {
            let hit = Hit::Manage(1, action);
            let mut press = Press::new(hit, (50.0, 50.0).into());
            assert_eq!(press.release(1), Some(Release::Activate(hit)));
            press.advance((90.0, 10.0).into(), Hit::Workspace(2));
            assert_eq!(press.release(1), None);
            press.advance((50.0, 50.0).into(), hit);
            assert_eq!(press.release(1), None);
            let mut press = Press::new(Hit::Window(1), (50.0, 50.0).into());
            press.advance((51.0, 50.0).into(), hit);
            assert_eq!(press.release(1), None);
        }
    }

    #[test]
    fn entry_motion_is_distinct_from_page_reveal_and_respects_reduced_motion() {
        let now = Instant::now();
        let mut view = Overview::new(entries([1, 2], 1), 1).unwrap();
        view.start_entry_reveal(true, now);
        assert!(view.entering);
        assert!(view.advance_reveal(now + Duration::from_millis(90)));
        assert!(view.entering);
        assert!(!view.advance_reveal(now + REVEAL_DURATION));
        assert!(!view.entering);
        view.start_entry_reveal(false, now);
        assert!(!view.entering);
        assert_eq!(view.reveal, 1.0);
        view.start_entry_reveal(true, now);
        view.start_reveal(true, now);
        assert!(!view.entering);
        view.start_entry_reveal(true, now);
        view.toggle_search();
        assert!(!view.entering);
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
        for origin in [Hit::Workspace(2), Hit::Next, Hit::Previous, Hit::Dismiss, Hit::EnterWorkspace, Hit::Search] {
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
    fn global_search_matches_title_app_id_and_tokens() {
        let mut view = Overview::new(vec![
            Entry { window: 1, workspace: 1, minimized: false },
            Entry { window: 2, workspace: 4, minimized: true },
            Entry { window: 3, workspace: 9, minimized: false },
        ], 1).unwrap();
        view.set_metadata(0, "Other", "terminal");
        view.set_metadata(1, "캐릭터 Scene", "org.blender.Blender");
        view.set_metadata(2, "Scene preview", "krita");
        view.toggle_search();
        assert_eq!(view.result_count(), 3);
        for ch in "BLENDER scene".chars() { assert!(view.edit_search(SearchEdit::Insert(ch))); }
        assert_eq!(view.result_count(), 1);
        assert_eq!(view.entry(0).unwrap().window, 2);
        assert_eq!(view.label(0).unwrap(), "[4] 캐릭터 Scene");
        assert_eq!(view.app_id(0), Some("org.blender.Blender"));
        assert_eq!(view.app_id(1), None);
        assert_eq!(view.press_workspace(Press::new(Hit::Window(0), (0.0, 0.0).into())), 4);
        assert!(!view.shows_live(&2));
        assert_eq!(view.refresh_metadata(&2, "Changed", "blender"), MetadataUpdate::Results);
        assert_eq!(view.result_count(), 0);
        assert!(view.edit_search(SearchEdit::Clear));
        for ch in "캐릭터".chars() { view.edit_search(SearchEdit::Insert(ch)); }
        assert_eq!(view.result_count(), 0);
        assert!(view.browse(4));
        assert!(view.search.is_none());
        assert_eq!(view.entry(0).unwrap().window, 2);
        assert_eq!(view.active_workspace, 1);
    }

    #[test]
    fn title_updates_keep_selected_window_identity_when_results_shift() {
        let mut view = Overview::new(entries([1, 2, 3], 1), 1).unwrap();
        view.set_metadata(0, "Other", "");
        view.set_metadata(1, "Scene B", "");
        view.set_metadata(2, "Scene C", "");
        view.toggle_search();
        for ch in "scene".chars() { view.edit_search(SearchEdit::Insert(ch)); }
        view.step(false);
        assert_eq!(view.entry(view.selected).unwrap().window, 3);
        assert_eq!(view.refresh_metadata(&1, "Scene A", ""), MetadataUpdate::Results);
        assert_eq!(view.selected, 2);
        assert_eq!(view.entry(view.selected).unwrap().window, 3);
        assert_eq!(view.refresh_metadata(&2, "Other", ""), MetadataUpdate::Results);
        assert_eq!(view.selected, 1);
        assert_eq!(view.entry(view.selected).unwrap().window, 3);
        assert_eq!(view.refresh_metadata(&3, "Other", ""), MetadataUpdate::Results);
        assert_eq!(view.selected, 0);
        assert_eq!(view.entry(view.selected).unwrap().window, 1);
    }

    #[test]
    fn metadata_reflow_keeps_nearest_result_and_distinguishes_label_only_updates() {
        let mut view = Overview::new(entries(0..15, 1), 1).unwrap();
        for n in 0..15 { view.set_metadata(n, &format!("Scene {n}"), "modeler"); }
        view.toggle_search();
        for ch in "scene".chars() { view.edit_search(SearchEdit::Insert(ch)); }
        view.selected = 8;
        let drag = DragVisual { index: 8, target: Some(3), position: (10, 20) };
        view.drag = Some(drag);
        assert_eq!(view.refresh_metadata(&99, "Scene", ""), MetadataUpdate::Unchanged);
        assert_eq!(view.refresh_metadata(&8, "Scene 8", "modeler"), MetadataUpdate::Unchanged);
        assert_eq!(view.drag, Some(drag));
        assert_eq!(view.refresh_metadata(&8, "Scene updated", "modeler"), MetadataUpdate::Label);
        assert_eq!(view.drag, Some(drag));
        assert_eq!(view.entry(view.selected).unwrap().window, 8);
        assert_eq!(view.refresh_metadata(&8, "Other", "modeler"), MetadataUpdate::Results);
        assert_eq!(view.selected, 8);
        assert_eq!(view.page(), 1);
        assert_eq!(view.entry(view.selected).unwrap().window, 9);
        assert!(view.drag.is_none());
        view.selected = 13;
        assert_eq!(view.entry(view.selected).unwrap().window, 14);
        assert_eq!(view.refresh_metadata(&14, "Other", "modeler"), MetadataUpdate::Results);
        assert_eq!(view.selected, 12);
        assert_eq!(view.entry(view.selected).unwrap().window, 13);
        // App ID updates participate in exactly the same classification.
        assert_eq!(view.refresh_metadata(&8, "Other", "scene"), MetadataUpdate::Results);
        assert_eq!(view.entry(view.selected).unwrap().window, 13);
    }

    #[test]
    fn search_is_bounded_and_empty_search_never_switches_workspace() {
        let mut view = Overview::new(entries([1], 1), 1).unwrap();
        view.toggle_search();
        for _ in 0..100 { view.edit_search(SearchEdit::Insert('가')); }
        assert_eq!(view.search.as_ref().unwrap().chars().count(), MAX_QUERY);
        assert!(!view.edit_search(SearchEdit::Insert('\n')));
        assert!(view.edit_search(SearchEdit::Backspace));
        assert_eq!(view.search.as_ref().unwrap().chars().count(), MAX_QUERY - 1);
        let area = Rectangle::new((0, 0).into(), (1280, 800).into());
        let layout = view.layout(area).unwrap();
        assert_eq!(layout.hit(layout.empty.unwrap().loc.to_f64()), Hit::Search);
        assert_eq!(layout.hit(layout.search.unwrap().loc.to_f64()), Hit::Search);
        assert_eq!(safe_text("hello\u{202e}\nworld"), "helloworld");
        assert_eq!(safe_text(&"a".repeat(300)).len(), MAX_TITLE);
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
    fn lifecycle_reconcile_preserves_query_selection_and_invalidates_old_transactions() {
        let mut view = Overview::new(entries(1..=7, 1), 1).unwrap();
        let text = |window: &u32| (format!("fixture {window}"), "modeler".to_owned());
        for n in 0..view.entries.len() {
            let (title, app) = text(&view.entries[n].window);
            view.set_metadata(n, &title, &app);
        }
        assert!(view.browse(3));
        view.toggle_search();
        for ch in "fixture".chars() { view.edit_search(SearchEdit::Insert(ch)); }
        view.selected = 5;
        assert_eq!(view.entry(5).unwrap().window, 6);
        view.request_close(5, Instant::now());
        view.drag = Some(DragVisual { index: 5, target: Some(2), position: (10, 20) });
        let updated = view.reconcile(entries(0..=7, 1), None, text).unwrap();
        assert_eq!(updated.workspace, 3);
        assert_eq!(updated.active_workspace, 1);
        assert_eq!(updated.search.as_deref(), Some("fixture"));
        assert_eq!(updated.entry(updated.selected).unwrap().window, 6);
        assert_eq!(updated.selected, 6);
        assert_eq!(updated.page(), 1);
        assert_eq!(updated.armed_close(), None);
        assert!(updated.drag.is_none());
        assert_eq!(updated.reveal, 1.0);
        assert!(!updated.entering);

        // Removal of the selected window clamps to a surviving result.
        let fewer = updated.reconcile(entries([1, 2], 1), None, text).unwrap();
        assert_eq!(fewer.selected, 1);
        assert_eq!(fewer.entry(fewer.selected).unwrap().window, 2);
        assert!(fewer.reconcile(Vec::new(), None, text).is_none());
        let empty = fewer.reconcile(entries([9], 2), None, |_| ("other".into(), "".into())).unwrap();
        assert_eq!(empty.result_count(), 0);
        assert_eq!(empty.selected, 0);
        assert_eq!(empty.pages(), 1);
        let matching = empty.reconcile(entries([10, 9], 2), None, |window| {
            if *window == 10 { ("fixture new".into(), "".into()) } else { ("other".into(), "".into()) }
        }).unwrap();
        assert_eq!(matching.entry(0).unwrap().window, 10);
        assert_eq!(matching.workspace, 3);
    }

    #[test]
    fn page_hit_matches_every_rendered_pixel_at_uneven_boundaries() {
        for width in 1..=128 {
            let track = Rectangle::new((-37, 9).into(), (width, 4).into());
            for pages in 2..=width as usize {
                let mut previous_end = track.loc.x;
                for page in 0..pages {
                    let segment = progress_segment(track, pages, page).unwrap();
                    assert_eq!(segment.loc.x, previous_end);
                    previous_end = segment.loc.x + segment.size.w;
                    for x in segment.loc.x..previous_end {
                        assert_eq!(progress_page(track, pages, (f64::from(x), 10.0).into()), Some(page));
                        assert_eq!(progress_page(track, pages, (f64::from(x) + 0.99, 10.0).into()), Some(page));
                    }
                }
                assert_eq!(previous_end, track.loc.x + width);
            }
        }
        let tiny = Rectangle::new((-1, 0).into(), (1, 4).into());
        assert_eq!(progress_page(tiny, usize::MAX, (-0.5, 2.0).into()), Some(usize::MAX - 1));
        assert_eq!(progress_page(tiny, 2, (0.0, 2.0).into()), None);
        assert_eq!(progress_page(tiny, 2, (f64::NAN, 2.0).into()), None);
    }

    #[test]
    fn page_indicator_jumps_without_activation_and_has_consistent_hit_segments() {
        let area = Rectangle::new((0, 0).into(), (1280, 800).into());
        let mut view = Overview::new(entries(0..19, 1), 1).unwrap();
        let layout = view.layout(area).unwrap();
        assert_eq!(layout.progress_pages, 4);
        let track = layout.progress.unwrap();
        for page in 0..4 {
            let x = f64::from(track.loc.x) + (page as f64 + 0.5) * f64::from(track.size.w) / 4.0;
            let y = f64::from(track.loc.y) + 1.0;
            assert_eq!(layout.hit((x, y).into()), Hit::Page(page));
            let segment = progress_segment(track, 4, page).unwrap();
            assert!(contains(segment, (x, y).into()));
            assert_eq!(view.select_page(page), page != 0);
            assert_eq!(view.selected, page * PAGE_SIZE);
            assert_eq!(view.active_workspace, 1);
            assert_eq!(view.workspace, 1);
        }
        assert!(!view.select_page(4));
        assert!(!view.select_page(usize::MAX));
        assert_eq!(view.page(), 3);
        assert_eq!(layout.hit((f64::from(track.loc.x + track.size.w), f64::from(track.loc.y)).into()), Hit::Dismiss);
        let tiny = Rectangle::new((0, 0).into(), (1, 4).into());
        assert_eq!(progress_segment(tiny, usize::MAX, usize::MAX - 1).unwrap(), tiny);
        assert_eq!(progress_page(tiny, 0, (0.5, 2.0).into()), None);
        let mut press = Press::new(Hit::Page(0), (0.0, 0.0).into());
        press.advance((20.0, 0.0).into(), Hit::Page(1));
        assert_eq!(press.release(1), None);
    }

    #[test]
    fn directional_navigation_crosses_pages_and_keeps_nearest_row_or_column() {
        let landscape = Rectangle::new((-20, 17).into(), (1280, 800).into());
        let mut view = Overview::new(entries(0..11, 1), 1).unwrap();
        assert_eq!(view.directional_target(landscape, Direction::Left), None);
        view.selected = 2;
        assert_eq!(view.directional_target(landscape, Direction::Right), Some(6));
        view.selected = 5;
        assert_eq!(view.directional_target(landscape, Direction::Right), Some(9));
        assert_eq!(view.directional_target(landscape, Direction::Down), Some(8));
        view.selected = 9;
        assert_eq!(view.directional_target(landscape, Direction::Left), Some(5));
        assert_eq!(view.directional_target(landscape, Direction::Down), None);
        view.selected = 8;
        assert_eq!(view.directional_target(landscape, Direction::Up), Some(5));
        assert_eq!(view.active_workspace, 1);
        assert_eq!(view.workspace, 1);
        let portrait = Rectangle::new((0, 0).into(), (800, 1280).into());
        view.selected = 4;
        assert_eq!(view.directional_target(portrait, Direction::Down), Some(6));
        view.selected = 7;
        assert_eq!(view.directional_target(portrait, Direction::Up), Some(5));
        view.selected = 10;
        assert_eq!(view.directional_target(portrait, Direction::Down), None);
        // Empty results never invent a selection or page.
        view.toggle_search();
        view.edit_search(SearchEdit::Insert('z'));
        assert_eq!(view.directional_target(portrait, Direction::Right), None);
    }

    #[test]
    fn scroll_strip_gaps_are_continuous_but_not_click_or_drop_targets() {
        let area = Rectangle::new((-20, 17).into(), (1280, 800).into());
        let layout = layout(area, 0, 6, true).unwrap();
        for pair in layout.workspaces.windows(2) {
            let first = pair[0].1;
            let second = pair[1].1;
            let x = (f64::from(first.loc.x + first.size.w) + f64::from(second.loc.x)) / 2.0;
            let y = f64::from(first.loc.y + first.size.h / 2);
            let point = (x, y).into();
            assert_eq!(layout.hit(point), Hit::Dismiss);
            assert!(matches!(layout.scroll_hit(point), Hit::Workspace(_)));
            assert_eq!(scroll_target(layout.scroll_hit(point), 2, false), Some(ScrollTarget::Workspace));
            assert_eq!(scroll_target(layout.scroll_hit(point), 2, true), None);
        }
        let first = layout.workspaces[0].1;
        let outside = (f64::from(first.loc.x), f64::from(first.loc.y) - 1.0).into();
        assert_eq!(layout.scroll_hit(outside), Hit::Dismiss);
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
    fn metadata_update_keeps_drag_when_search_membership_is_unchanged() {
        let mut view = Overview::new(entries([1, 2], 1), 1).unwrap();
        view.set_metadata(0, "Blender scene A", "");
        view.set_metadata(1, "Other", "");
        view.toggle_search();
        for ch in "blender".chars() { view.edit_search(SearchEdit::Insert(ch)); }
        let drag = DragVisual { index: 0, target: Some(3), position: (100, 100) };
        view.drag = Some(drag);
        assert_eq!(view.refresh_metadata(&1, "Blender scene B", ""), MetadataUpdate::Label);
        assert_eq!(view.drag, Some(drag));
        assert_eq!(view.result_count(), 1);
        assert_eq!(view.refresh_metadata(&2, "Blender another", ""), MetadataUpdate::Results);
        assert_eq!(view.drag, None);
        assert_eq!(view.result_count(), 2);
    }

    // Keep the Xvfb test's fixed pixel coordinates honest. This fails in
    // the fast model suite if a future layout change requires updating them.
    #[test]
    fn scroll_accumulates_fractional_steps_and_rejects_invalid_or_stale_deltas() {
        let mut scroll = OverviewScroll::default();
        let page = ScrollTarget::Page;
        assert_eq!(scroll.advance(page, true, 0.25, 0), 0);
        assert_eq!(scroll.advance(page, true, 0.75, 10), 1);
        assert_eq!(scroll.advance(page, true, -1.0, 20), -1);
        assert_eq!(scroll.advance(page, false, 0.75, 30), 0);
        assert_eq!(scroll.advance(page, false, -0.5, 40), 0);
        assert_eq!(scroll.advance(page, false, -0.5, 50), -1);
        assert_eq!(scroll.advance(page, false, 0.75, 60), 0);
        assert_eq!(scroll.advance(page, false, 0.75, 500), 0);
        assert_eq!(scroll.advance(ScrollTarget::Workspace, false, 0.75, 510), 0);
        assert_eq!(scroll.advance(page, true, f64::INFINITY, 520), 0);
        assert_eq!(scroll.advance(page, true, 1e30, 530), 3);
        assert_eq!(scroll.advance(page, true, -1e30, 540), -3);
        scroll.reset();
        assert_eq!(scroll.advance(page, true, 0.5, u32::MAX - 5), 0);
        assert_eq!(scroll.advance(page, true, 0.5, 10), 1);
        assert_eq!(scroll.advance(page, true, 0.5, 20), 0);
        assert_eq!(scroll.advance(page, true, 0.0, 30), 0);
        assert_eq!(scroll.advance(page, true, 0.5, 40), 0);
    }

    #[test]
    fn scroll_remainders_do_not_cross_devices_sources_axes_or_unplug() {
        let mut scroll = OverviewScroll::default();
        let target = ScrollTarget::Workspace;
        for (device, source, axis) in [
            ("a", AxisSource::Wheel, Axis::Vertical),
            ("b", AxisSource::Wheel, Axis::Vertical),
            ("b", AxisSource::WheelTilt, Axis::Vertical),
            ("b", AxisSource::WheelTilt, Axis::Horizontal),
        ] {
            scroll.select_stream(device, source, axis);
            assert_eq!(scroll.advance(target, true, 0.75, 10), 0);
        }
        scroll.select_stream("b", AxisSource::WheelTilt, Axis::Horizontal);
        assert_eq!(scroll.advance(target, true, 0.25, 11), 1);
        assert_eq!(scroll.advance(target, true, 0.75, 12), 0);
        scroll.remove_device("unrelated");
        assert_eq!(scroll.advance(target, true, 0.25, 13), 1);
        assert_eq!(scroll.advance(target, true, 0.75, 14), 0);
        scroll.remove_device("b");
        scroll.select_stream("b", AxisSource::WheelTilt, Axis::Horizontal);
        assert_eq!(scroll.advance(target, true, 0.25, 15), 0);
    }

    #[test]
    fn overview_scroll_does_not_join_fractional_motion_across_devices() {
        let mut scroll = OverviewScroll::default();
        let target = ScrollTarget::Page;
        assert_eq!(scroll.advance_device(target, false, 0.75, 10, "pad-a"), 0);
        assert_eq!(scroll.advance_device(target, false, 0.50, 11, "pad-b"), 0);
        scroll.remove_device("pad-a");
        assert_eq!(scroll.advance_device(target, false, 0.50, 12, "pad-b"), 1);
        assert_eq!(scroll.advance_device(target, false, 0.75, 13, "pad-b"), 0);
        scroll.remove_device("pad-b");
        assert_eq!(scroll.advance_device(target, false, 0.50, 14, "pad-b"), 0);
        assert_eq!(scroll.advance_device(target, false, 0.50, 15, "pad-b"), 1);
    }

    #[test]
    fn scroll_targets_preserve_search_and_never_activate_windows() {
        assert_eq!(scroll_target(Hit::Workspace(1), 1, false), Some(ScrollTarget::Workspace));
        assert_eq!(scroll_target(Hit::Workspace(1), 3, true), None);
        assert_eq!(scroll_target(Hit::Search, 3, true), None);
        assert_eq!(scroll_target(Hit::ClearSearch, 3, true), None);
        assert_eq!(scroll_target(Hit::Manage(0, Manage::Close), 1, false), None);
        assert_eq!(scroll_target(Hit::Window(0), 2, false), Some(ScrollTarget::Page));
        assert_eq!(scroll_target(Hit::Dismiss, 1, false), Some(ScrollTarget::Selection));
        let mut view = Overview::new(entries(1..=13, 1), 1).unwrap();
        view.step_page(false);
        assert_eq!(view.selected, PAGE_SIZE);
        view.step_page(false);
        assert_eq!(view.selected, 2 * PAGE_SIZE);
        view.step_page(false);
        assert_eq!(view.selected, 2 * PAGE_SIZE);
        view.step_page(true);
        assert_eq!(view.selected, PAGE_SIZE);
        assert_eq!(view.active_workspace, 1);
        assert!(view.browse(2));
        assert_eq!(view.active_workspace, 1);
        assert_eq!(view.workspace, 2);
    }

    #[test]
    fn gallery_cursor_reflects_hit_and_drag_without_client_state() {
        assert_eq!(overview_cursor(Hit::Window(0), false, false), CursorIcon::Grab);
        assert_eq!(overview_cursor(Hit::Workspace(2), false, true), CursorIcon::Grabbing);
        assert_eq!(overview_cursor(Hit::Search, true, false), CursorIcon::Text);
        assert_eq!(overview_cursor(Hit::Search, false, false), CursorIcon::Pointer);
        assert_eq!(overview_cursor(Hit::ClearSearch, true, false), CursorIcon::Pointer);
        assert_eq!(overview_cursor(Hit::Manage(0, Manage::Close), false, false), CursorIcon::Pointer);
        assert_eq!(overview_cursor(Hit::Dismiss, false, false), CursorIcon::Default);
    }

    #[test]
    fn nested_test_pointer_targets_match_the_shared_layout() {
        let area = Rectangle::new((0, 0).into(), (1280, 800).into());
        let one = layout(area, 0, 1, false).unwrap();
        assert_eq!(one.hit((640.0, 450.0).into()), Hit::Window(0));
        assert_eq!(one.hit((96.0, 107.0).into()), Hit::Workspace(1));
        let two = layout(area, 0, 2, false).unwrap();
        assert_eq!(two.hit((564.0, 236.0).into()), Hit::Manage(0, Manage::ToggleMinimized));
        assert_eq!(two.hit((604.0, 236.0).into()), Hit::Manage(0, Manage::Close));
        let paged = Overview::new(entries(0..8, 1), 1).unwrap().layout(area).unwrap();
        assert_eq!(paged.hit((1000.0, 726.0).into()), Hit::Page(1));
        let search = layout_with_search(area, 0, 0, false, true).unwrap();
        assert_eq!(search.hit((1212.0, 174.0).into()), Hit::ClearSearch);
    }

    #[test]
    fn search_clear_is_separate_and_never_switches_workspace() {
        let area = Rectangle::new((-20, 17).into(), (1280, 800).into());
        let mut view = Overview::new(entries([1, 2], 1), 1).unwrap();
        view.toggle_search();
        view.edit_search(SearchEdit::Insert('z'));
        assert_eq!(view.result_count(), 0);
        let layout = view.layout(area).unwrap();
        let parts = search_parts(layout.search.unwrap()).unwrap();
        assert!(parts.query.loc.x + parts.query.size.w <= parts.count.loc.x);
        assert!(parts.count.loc.x + parts.count.size.w <= parts.clear.loc.x);
        assert_eq!(layout.hit(parts.clear.loc.to_f64()), Hit::ClearSearch);
        assert_eq!(layout.hit(parts.count.loc.to_f64()), Hit::Search);
        let mut press = Press::new(Hit::ClearSearch, parts.clear.loc.to_f64());
        assert_eq!(press.release(1), Some(Release::Activate(Hit::ClearSearch)));
        press.advance(parts.query.loc.to_f64(), Hit::Search);
        assert_eq!(press.release(1), None);
        assert!(view.edit_search(SearchEdit::Clear));
        assert_eq!(view.result_count(), 2);
        assert_eq!(view.workspace, 1);
        assert_eq!(view.search.as_deref(), Some(""));
        view.toggle_search();
        assert_eq!(view.layout(area).unwrap().hit(parts.clear.loc.to_f64()), Hit::Search);
        assert!(search_parts(Rectangle::new((0, 0).into(), (239, 28).into())).is_none());
    }

    #[test]
    fn client_title_scanning_is_bounded_even_for_control_only_input() {
        assert_eq!(safe_text(&format!("{}visible", "\u{0001}".repeat(MAX_TITLE * 8))), "");
        assert_eq!(safe_text("  Blender  "), "Blender");
    }

    #[test]
    fn minimap_membership_is_independent_of_search_and_minimized_cards() {
        let mut view = Overview::new(vec![
            Entry { window: 5, workspace: 2, minimized: false },
            Entry { window: 4, workspace: 1, minimized: false },
            Entry { window: 3, workspace: 2, minimized: true },
            Entry { window: 2, workspace: 2, minimized: false },
        ], 1).unwrap();
        view.toggle_search();
        view.edit_search(SearchEdit::Insert('z'));
        assert_eq!(view.result_count(), 0);
        assert_eq!(view.workspace_windows(2).map(|entry| entry.window).collect::<Vec<_>>(), vec![5, 2]);
        assert_eq!(view.minimized_count(2), 1);
        assert_eq!(view.workspace_windows(1).count(), 1);
        assert!(!view.has_windows(9));
    }

    #[test]
    fn workspace_index_matches_reference_order_and_reconciliation() {
        for mask in 0..256u32 {
            let entries: Vec<_> = (0..8u32).map(|window| Entry {
                window, workspace: (window % 4 + 1) as u8,
                minimized: mask & (1 << window) != 0,
            }).collect();
            let mut view = Overview::new(entries.clone(), 1).unwrap();
            for workspace in 1..=WORKSPACE_COUNT {
                let live: Vec<_> = entries.iter().filter(|entry| entry.workspace == workspace && !entry.minimized)
                    .map(|entry| entry.window).collect();
                let minimized: Vec<_> = entries.iter().filter(|entry| entry.workspace == workspace && entry.minimized)
                    .map(|entry| entry.window).collect();
                view.browse(workspace);
                assert_eq!(view.workspace_windows(workspace).map(|entry| entry.window).collect::<Vec<_>>(), live);
                assert_eq!(view.minimized_count(workspace), minimized.len());
                assert_eq!(view.has_windows(workspace), !live.is_empty() || !minimized.is_empty());
                let expected: Vec<_> = live.into_iter().chain(minimized).collect();
                assert_eq!((0..view.result_count()).map(|index| view.entry(index).unwrap().window).collect::<Vec<_>>(), expected);
            }
            let mut moved = entries.clone();
            moved[0].workspace = 9;
            moved[0].minimized = !moved[0].minimized;
            let next = view.reconcile(moved, None, |_| (String::new(), String::new())).unwrap();
            assert_eq!(next.minimized_count(9), usize::from(!entries[0].minimized));
            assert!(next.has_windows(9));
        }
    }

    #[test]
    fn large_output_minimap_targets_share_hit_geometry_and_compact_fallback() {
        for (w, h, expected) in [(719, 800, false), (1280, 479, false), (720, 480, true),
            (800, 1280, true), (1920, 1080, true), (3840, 2160, true)] {
            let area = Rectangle::new((-17, 29).into(), (w, h).into());
            for count in 0..=PAGE_SIZE {
                let layout = layout_with_search(area, 0, count, count > 0, true).unwrap();
                assert_eq!(layout.minimaps, expected);
                for (n, rect) in &layout.workspaces {
                    let bottom = rect.loc.y + rect.size.h;
                    assert!(bottom <= layout.search.unwrap().loc.y);
                    assert_eq!(layout.hit((f64::from(rect.loc.x + rect.size.w / 2),
                        f64::from(bottom - 1)).into()), Hit::Workspace(*n));
                }
            }
        }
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
