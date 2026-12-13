// SPDX-License-Identifier: GPL-3.0-or-later
//! Stacking order of toplevel windows, including minimized ones.
//!
//! The stack is the single source of truth for z-order; the Smithay `Space`
//! is re-synchronised from it after every change.

use std::{collections::HashSet, hash::Hash};

use super::geometry::{DEFAULT_VIEWPORT_COLUMNS, MAX_AUTO_WINDOWS, MAX_VIEWPORT_COLUMNS};

#[path = "stack/transient.rs"]
mod transient;

/// Number of leading desired entries that need not be raised. When both
/// orders contain the same unique elements (at a common z-index), the
/// longest desired prefix already present as a subsequence can stay in
/// place. Raising only the remaining suffix produces the same order as
/// raising every element, with the minimum number of move-to-top calls.
/// On inconsistent membership, replay the full legacy sequence instead.
pub(crate) fn raise_suffix_start<'a, T: Eq + Hash + 'a>(
    current: impl Iterator<Item = &'a T>,
    desired: &[&'a T],
) -> usize {
    let mut remaining: HashSet<&T> = desired.iter().copied().collect();
    if remaining.len() != desired.len() {
        return 0;
    }
    let mut prefix = 0;
    for item in current {
        if !remaining.remove(&item) {
            return 0;
        }
        if desired.get(prefix).copied() == Some(item) {
            prefix += 1;
        }
    }
    if remaining.is_empty() { prefix } else { 0 }
}

#[derive(Debug, Clone)]
struct Entry<T> {
    item: T,
    minimized: bool,
    workspace: u8,
    parent: Option<T>,
    layout_order: u64,
    /// Always-on-top: kept above every unpinned entry of its workspace.
    pinned: bool,
    /// The screen whose numbered workspaces this entry belongs to.
    screen: Screen,
}

/// Numbered workspaces are available on demand; no windows are persisted.
pub const WORKSPACE_COUNT: u8 = 9;

/// A screen (output) with its own numbered workspaces. Every screen shows one
/// of its workspaces at a time, independently of the others. The shell maps
/// output names to screens; a screen that was unplugged keeps its slot.
pub type Screen = u8;

/// Screens beyond this share the last slot. Real seats have far fewer.
pub const MAX_SCREENS: usize = 32;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct ScreenWorkspaces {
    active: u8,
    /// Last successfully departed workspace, including empty ones.
    previous: Option<u8>,
}

impl Default for ScreenWorkspaces {
    fn default() -> Self {
        Self { active: 1, previous: None }
    }
}

fn screen_index(screen: Screen) -> usize {
    usize::from(screen).min(MAX_SCREENS - 1)
}

/// Resolve navigation against the live stack, not stale shell state.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WorkspaceTarget {
    Number(u8),
    Previous,
    Next,
    Last,
    PreviousOccupied,
    NextOccupied,
    NextEmpty,
}

/// Bottom-to-top list of windows. The last visible entry is the topmost one.
#[derive(Debug, Clone)]
pub struct Stack<T> {
    entries: Vec<Entry<T>>,
    /// Active and previous workspace of each screen, indexed by screen.
    screens: Vec<ScreenWorkspaces>,
    /// The screen whose active workspace selects the automatic layout mode
    /// and supplies the default for unqualified workspace queries.
    layout_screen: Screen,
    auto_layout: [bool; WORKSPACE_COUNT as usize],
    viewport_layout: [bool; WORKSPACE_COUNT as usize],
    strip_layout: [bool; WORKSPACE_COUNT as usize],
    viewport_columns: [u8; WORKSPACE_COUNT as usize],
    next_layout_order: u64,
    /// Minimized windows, most recently minimized last.
    minimize_order: Vec<T>,
    /// Windows hidden by the last show-desktop action, bottom to top.
    desktop_hidden: Vec<T>,
    /// Windows minimized by focus isolation, independently of show desktop.
    isolation_hidden: Vec<T>,
}

/// A single transactional change in the visible window set.
#[derive(Debug, PartialEq, Eq)]
pub enum DesktopChange<T> {
    Hidden(Vec<T>),
    Restored(Vec<T>),
}

impl<T> Default for Stack<T> {
    fn default() -> Self {
        Self {
            entries: Vec::new(),
            screens: vec![ScreenWorkspaces::default()],
            layout_screen: 0,
            auto_layout: [false; WORKSPACE_COUNT as usize],
            viewport_layout: [false; WORKSPACE_COUNT as usize],
            strip_layout: [false; WORKSPACE_COUNT as usize],
            viewport_columns: [DEFAULT_VIEWPORT_COLUMNS; WORKSPACE_COUNT as usize],
            next_layout_order: 0,
            minimize_order: Vec::new(),
            desktop_hidden: Vec::new(),
            isolation_hidden: Vec::new(),
        }
    }
}

impl<T: Clone + PartialEq> Stack<T> {
    fn position(&self, item: &T) -> Option<usize> {
        self.entries.iter().position(|entry| &entry.item == item)
    }

    pub fn contains(&self, item: &T) -> bool {
        self.position(item).is_some()
    }

    fn screen_state(&self, screen: Screen) -> ScreenWorkspaces {
        self.screens.get(screen_index(screen)).copied().unwrap_or_default()
    }

    fn screen_state_mut(&mut self, screen: Screen) -> &mut ScreenWorkspaces {
        let index = screen_index(screen);
        if self.screens.len() <= index {
            self.screens.resize(index + 1, ScreenWorkspaces::default());
        }
        &mut self.screens[index]
    }

    /// Whether an entry is on the workspace its screen shows.
    fn on_active(&self, entry: &Entry<T>) -> bool {
        entry.workspace == self.active_on(entry.screen)
    }

    /// The active workspace of the layout screen.
    pub fn active_workspace(&self) -> u8 {
        self.active_on(self.layout_screen)
    }

    /// The workspace `screen` shows.
    pub fn active_on(&self, screen: Screen) -> u8 {
        self.screen_state(screen).active
    }

    /// The screen that holds the primary role.
    pub fn layout_screen(&self) -> Screen {
        self.layout_screen
    }

    /// Hand the primary role to `screen`. Each screen keeps its own active
    /// workspace; only the unqualified queries follow the new screen.
    pub fn set_layout_screen(&mut self, screen: Screen) -> bool {
        let screen = screen_index(screen) as Screen;
        if self.layout_screen == screen {
            return false;
        }
        self.screen_state_mut(screen);
        self.layout_screen = screen;
        true
    }

    /// The screen a window belongs to.
    pub fn screen_of(&self, item: &T) -> Option<Screen> {
        self.position(item).map(|index| self.entries[index].screen)
    }

    /// The last successfully left workspace of the layout screen.
    #[cfg(test)]
    pub fn last_workspace(&self) -> Option<u8> {
        self.last_workspace_on(self.layout_screen)
    }

    /// The last successfully left workspace of `screen`, not the last moved window.
    pub fn last_workspace_on(&self, screen: Screen) -> Option<u8> {
        self.screen_state(screen).previous
    }

    #[cfg(test)]
    pub fn adjacent_workspace(&self, next: bool) -> Option<u8> {
        self.adjacent_workspace_on(self.layout_screen, next)
    }

    pub fn adjacent_workspace_on(&self, screen: Screen, next: bool) -> Option<u8> {
        let active = self.active_on(screen);
        if next {
            (active < WORKSPACE_COUNT).then(|| active + 1)
        } else {
            (active > 1).then(|| active - 1)
        }
    }

    pub fn with_auto_layout(mut auto_layout: [bool; WORKSPACE_COUNT as usize], mut viewport_layout: [bool; WORKSPACE_COUNT as usize], strip_layout: [bool; WORKSPACE_COUNT as usize], viewport_columns: u8) -> Self {
        for ((enabled, viewport), strip) in auto_layout.iter_mut().zip(viewport_layout.iter_mut()).zip(strip_layout) {
            *viewport |= strip;
            *enabled |= *viewport;
        }
        let viewport_columns = [viewport_columns.clamp(1, MAX_VIEWPORT_COLUMNS); WORKSPACE_COUNT as usize];
        Self { auto_layout, viewport_layout, strip_layout, viewport_columns, ..Self::default() }
    }

    pub fn auto_layout_enabled(&self) -> bool {
        self.auto_layout[usize::from(self.active_workspace() - 1)]
    }

    pub fn set_auto_layout(&mut self, enabled: bool) {
        let index = usize::from(self.active_workspace() - 1);
        self.auto_layout[index] = enabled;
        self.viewport_layout[index] = false;
        self.strip_layout[index] = false;
    }

    pub fn viewport_enabled(&self) -> bool {
        self.viewport_layout[usize::from(self.active_workspace() - 1)]
    }

    pub fn viewport_columns(&self) -> u8 {
        self.viewport_columns[usize::from(self.active_workspace() - 1)]
    }

    pub fn set_viewport_columns(&mut self, columns: u8) -> bool {
        if !self.viewport_enabled() || !(1..=MAX_VIEWPORT_COLUMNS).contains(&columns) {
            return false;
        }
        let value = &mut self.viewport_columns[usize::from(self.active_workspace() - 1)];
        if *value == columns { return false; }
        *value = columns;
        true
    }

    pub fn enable_viewport(&mut self) {
        let index = usize::from(self.active_workspace() - 1);
        self.auto_layout[index] = true;
        self.viewport_layout[index] = true;
        self.strip_layout[index] = false;
    }

    pub fn strip_enabled(&self) -> bool {
        self.strip_layout[usize::from(self.active_workspace() - 1)]
    }

    pub fn enable_strip(&mut self) {
        self.enable_viewport();
        self.strip_layout[usize::from(self.active_workspace() - 1)] = true;
    }

    /// Stable map order independent of the z-order. Bound sorting and cloning
    /// to MAX_AUTO_WINDOWS; one additional entry detects overflow.
    pub fn layout_candidates(&self) -> Option<Vec<T>> {
        // The mode belongs to a workspace number. Each output showing that
        // workspace lays out its own visible windows in this stable order.
        let workspace = self.active_workspace();
        let mut entries: Vec<_> = self.entries.iter()
            .filter(|entry| entry.workspace == workspace && self.on_active(entry) && !entry.minimized)
            .take(MAX_AUTO_WINDOWS + 1).collect();
        if entries.len() > MAX_AUTO_WINDOWS {
            return None;
        }
        entries.sort_by_key(|entry| entry.layout_order);
        Some(entries.into_iter().map(|entry| entry.item.clone()).collect())
    }

    /// Exchange only stable layout slots, not focus/z-order or visibility.
    pub fn swap_layout_order(&mut self, first: &T, second: &T) -> bool {
        let (Some(a), Some(b)) = (self.position(first), self.position(second)) else { return false; };
        if a == b || !self.is_visible(first) || !self.is_visible(second) {
            return false;
        }
        let order = self.entries[a].layout_order;
        self.entries[a].layout_order = self.entries[b].layout_order;
        self.entries[b].layout_order = order;
        true
    }

    /// Rotate only visible layout slots; minimized windows and other
    /// workspaces retain their exact order keys, focus and z-order.
    pub fn move_layout_item(&mut self, item: &T, target: usize) -> bool {
        let Some(windows) = self.layout_candidates() else { return false; };
        let Some(source) = windows.iter().position(|window| window == item) else { return false; };
        if source == target || target >= windows.len() { return false; }
        let Some(indices) = windows.iter().map(|window| self.position(window)).collect::<Option<Vec<_>>>() else { return false; };
        let mut keys: Vec<_> = indices.iter().map(|&index| self.entries[index].layout_order).collect();
        if source < target { keys[source..=target].rotate_right(1); }
        else { keys[target..=source].rotate_left(1); }
        for (index, key) in indices.into_iter().zip(keys) { self.entries[index].layout_order = key; }
        true
    }

    /// Ordered navigation is independent of Alt+Tab and stops at boundaries.
    pub fn layout_neighbor(&self, item: &T, next: bool) -> Option<T> {
        let windows = self.layout_candidates()?;
        let index = windows.iter().position(|window| window == item)?;
        let target = if next { index.checked_add(1)? } else { index.checked_sub(1)? };
        windows.get(target).cloned()
    }

    pub fn workspace_of(&self, item: &T) -> Option<u8> {
        self.position(item).map(|index| self.entries[index].workspace)
    }

    pub fn is_visible(&self, item: &T) -> bool {
        self.position(item).is_some_and(|index| {
            let entry = &self.entries[index];
            self.on_active(entry) && !entry.minimized
        })
    }

    /// Numeric navigation wraps. Occupied means any mapped toplevel,
    /// including minimized ones and those temporarily hidden by show desktop.
    /// The active workspace is never returned.
    #[cfg(test)]
    pub fn resolve_workspace(&self, target: WorkspaceTarget) -> Option<u8> {
        self.resolve_workspace_on(self.layout_screen, target)
    }

    /// Resolve `target` among the workspaces of `screen`. Occupied counts only
    /// the windows of that screen.
    pub fn resolve_workspace_on(&self, screen: Screen, target: WorkspaceTarget) -> Option<u8> {
        use WorkspaceTarget::*;
        let current = self.active_on(screen);
        let offset = |distance: u8, reverse: bool| {
            let delta = if reverse { WORKSPACE_COUNT - distance } else { distance };
            (current - 1 + delta) % WORKSPACE_COUNT + 1
        };
        match target {
            Number(number) => ((1..=WORKSPACE_COUNT).contains(&number) && number != current).then_some(number),
            Previous => Some(offset(1, true)),
            Next => Some(offset(1, false)),
            Last => self.last_workspace_on(screen).filter(|number| *number != current),
            PreviousOccupied | NextOccupied | NextEmpty => {
                let mut occupied = [false; WORKSPACE_COUNT as usize + 1];
                for entry in self.entries.iter().filter(|entry| entry.screen == screen) {
                    occupied[usize::from(entry.workspace)] = true;
                }
                let reverse = target == PreviousOccupied;
                let want_occupied = target != NextEmpty;
                (1..WORKSPACE_COUNT).map(|distance| offset(distance, reverse))
                    .find(|number| occupied[usize::from(*number)] == want_occupied)
            }
        }
    }

    /// Switching never changes the minimized state or z-order of any entry.
    #[cfg(test)]
    pub fn switch_workspace(&mut self, workspace: u8) -> bool {
        self.switch_workspace_on(self.layout_screen, workspace)
    }

    /// Show `workspace` on `screen`. Other screens keep what they show.
    pub fn switch_workspace_on(&mut self, screen: Screen, workspace: u8) -> bool {
        let state = self.screen_state_mut(screen);
        if !(1..=WORKSPACE_COUNT).contains(&workspace) || workspace == state.active {
            return false;
        }
        state.previous = Some(state.active);
        state.active = workspace;
        true
    }

    /// Move a visible window only, without following it to the destination.
    pub fn move_visible_to_workspace(&mut self, item: &T, workspace: u8) -> bool {
        if !(1..=WORKSPACE_COUNT).contains(&workspace)
            || self.screen_of(item).is_some_and(|screen| workspace == self.active_on(screen))
            || !self.is_visible(item)
        {
            return false;
        }
        self.move_to_workspace(item, workspace)
    }

    /// Explicit relocation preserves minimized state but supersedes a
    /// show-desktop batch from the old workspace.
    pub fn move_to_workspace(&mut self, item: &T, workspace: u8) -> bool {
        if !(1..=WORKSPACE_COUNT).contains(&workspace) {
            return false;
        }
        let Some(index) = self.position(item) else { return false; };
        if self.entries[index].workspace == workspace {
            return false;
        }
        self.desktop_hidden.retain(|other| other != item);
        self.isolation_hidden.retain(|other| other != item);
        self.entries[index].workspace = workspace;
        self.raise(item)
    }

    // Validate the complete batch against the authoritative stack in one
    // pass. The set borrows the caller's IDs and never survives the action.
    fn validated_batch<'a>(&self, members: &'a [T], source: u8, destination: u8)
        -> Option<HashSet<&'a T>>
    where T: Eq + Hash
    {
        if source == destination || !(1..=WORKSPACE_COUNT).contains(&source)
            || !(1..=WORKSPACE_COUNT).contains(&destination) || members.is_empty()
        {
            return None;
        }
        let wanted: HashSet<&T> = members.iter().collect();
        if wanted.len() != members.len() { return None; }
        let found = self.entries.iter()
            .filter(|entry| entry.workspace == source && wanted.contains(&entry.item))
            .count();
        (found == wanted.len()).then_some(wanted)
    }

    pub(super) fn can_move_batch_to_workspace(
        &self,
        members: &[T],
        source: u8,
        destination: u8,
    ) -> bool
    where T: Eq + Hash
    {
        self.validated_batch(members, source, destination).is_some()
    }

    /// Move the whole batch above existing destination windows. Validate before
    /// changing the stack, and keep the members' order and minimize history.
    pub(super) fn move_batch_to_workspace(
        &mut self,
        members: &[T],
        source: u8,
        destination: u8,
    ) -> bool
    where T: Eq + Hash
    {
        let Some(wanted) = self.validated_batch(members, source, destination) else {
            return false;
        };
        let mut remaining = Vec::with_capacity(self.entries.len());
        let mut moved = Vec::with_capacity(members.len());
        for mut entry in self.entries.drain(..) {
            if wanted.contains(&entry.item) {
                entry.workspace = destination;
                moved.push(entry);
            } else {
                remaining.push(entry);
            }
        }
        remaining.extend(moved);
        self.entries = remaining;
        self.normalize_transients();
        // These visibility actions own batches only on the original workspace.
        self.desktop_hidden.retain(|item| !wanted.contains(item));
        self.isolation_hidden.retain(|item| !wanted.contains(item));
        true
    }

    /// Adds a new window on top of the layout screen's active workspace.
    /// Adding a known window only raises it.
    #[cfg(test)]
    pub fn push(&mut self, item: T) {
        self.push_on(item, self.layout_screen);
    }

    /// Adds a new window on top of the active workspace of `screen`.
    /// Adding a known window only raises it.
    pub fn push_on(&mut self, item: T, screen: Screen) {
        if self.contains(&item) {
            self.raise(&item);
        } else {
            let screen = screen_index(screen) as Screen;
            self.screen_state_mut(screen);
            let workspace = self.active_on(screen);
            self.entries.push(Entry {
                item,
                minimized: false,
                workspace,
                parent: None,
                layout_order: self.next_layout_order,
                pinned: false,
                screen,
            });
            self.next_layout_order = self.next_layout_order.saturating_add(1);
            self.lift_pinned();
        }
    }

    /// Raise a window and its ancestors, keeping transient descendants above
    /// them. This changes stacking only, never workspace or minimized state.
    /// Pinned windows always remain above unpinned ones.
    pub fn raise(&mut self, item: &T) -> bool {
        let raised = self.raise_transient_chain(item);
        if raised {
            self.lift_pinned();
        }
        raised
    }

    pub fn is_pinned(&self, item: &T) -> bool {
        self.position(item).is_some_and(|index| self.entries[index].pinned)
    }

    /// Marks a window always-on-top (or clears it) and re-establishes the
    /// stacking invariant. Returns `false` for unknown windows or no change.
    pub fn set_pinned(&mut self, item: &T, pinned: bool) -> bool {
        let Some(index) = self.position(item) else { return false; };
        if self.entries[index].pinned == pinned {
            return false;
        }
        self.entries[index].pinned = pinned;
        if pinned {
            self.raise(item);
        }
        true
    }

    /// Moves pinned, non-minimized windows from `from` to the active workspace
    /// so they stay visible. Returns whether any window moved.
    #[cfg(test)]
    pub fn carry_pinned_to_active(&mut self, from: u8) -> bool {
        self.carry_pinned_on(self.layout_screen, from)
    }

    /// Like `carry_pinned_to_active`, for the windows of `screen` only.
    pub fn carry_pinned_on(&mut self, screen: Screen, from: u8) -> bool {
        let active = self.active_on(screen);
        if from == active {
            return false;
        }
        let mut moved = false;
        for entry in &mut self.entries {
            if entry.pinned && !entry.minimized && entry.screen == screen && entry.workspace == from {
                entry.workspace = active;
                moved = true;
            }
        }
        if moved {
            self.lift_pinned();
        }
        moved
    }

    /// Stable partition: unpinned entries first, pinned entries last, then
    /// restore parent-before-child order. No-op when nothing is pinned or the
    /// order is already valid.
    fn lift_pinned(&mut self) {
        let mut seen_pinned = false;
        let mut needs_lift = false;
        for entry in &self.entries {
            if entry.pinned {
                seen_pinned = true;
            } else if seen_pinned {
                needs_lift = true;
                break;
            }
        }
        if !needs_lift {
            return;
        }
        let (mut ordered, pinned): (Vec<_>, Vec<_>) =
            self.entries.drain(..).partition(|entry| !entry.pinned);
        ordered.extend(pinned);
        self.entries = ordered;
        self.normalize_transients();
    }

    pub fn remove(&mut self, item: &T) -> bool {
        self.minimize_order.retain(|other| other != item);
        self.desktop_hidden.retain(|other| other != item);
        self.isolation_hidden.retain(|other| other != item);
        match self.position(item) {
            Some(index) => {
                let removed = self.entries.remove(index);
                for entry in &mut self.entries {
                    if entry.parent.as_ref() == Some(item) {
                        entry.parent.clone_from(&removed.parent);
                    }
                }
                // A parent on another workspace can leave its child below
                // the newly inherited ancestor when that parent disappears.
                self.normalize_transients();
                true
            }
            None => false,
        }
    }

    pub fn is_minimized(&self, item: &T) -> bool {
        self.position(item)
            .is_some_and(|index| self.entries[index].minimized)
    }

    /// Hides a window. Returns `false` when it was unknown or already minimized.
    pub fn minimize(&mut self, item: &T) -> bool {
        let Some(index) = self.position(item) else {
            return false;
        };
        // An explicit minimize request supersedes the desktop batch, even
        // if the window was already hidden by that batch.
        self.desktop_hidden.retain(|other| other != item);
        self.isolation_hidden.retain(|other| other != item);
        if self.entries[index].minimized {
            return false;
        }
        self.entries[index].minimized = true;
        self.minimize_order.push(item.clone());
        true
    }

    /// Shows a minimized window again and raises it.
    pub fn restore(&mut self, item: &T) -> bool {
        let Some(index) = self.position(item) else {
            return false;
        };
        if !self.entries[index].minimized {
            return false;
        }
        self.entries[index].minimized = false;
        self.minimize_order.retain(|other| other != item);
        self.desktop_hidden.retain(|other| other != item);
        self.isolation_hidden.retain(|other| other != item);
        self.raise(item)
    }

    /// The window minimized most recently, if any.
    pub fn last_minimized(&self) -> Option<&T> {
        self.minimized_recent_first().next()
    }

    /// Most recently minimized first, limited to the workspaces the screens show.
    pub fn minimized_recent_first(&self) -> impl Iterator<Item = &T> {
        self.minimize_order.iter().rev().filter(move |item| self.is_on_active_workspace(item))
    }

    /// Whether a window, minimized or not, is on the workspace its screen shows.
    pub fn is_on_active_workspace(&self, item: &T) -> bool {
        self.position(item).is_some_and(|index| self.on_active(&self.entries[index]))
    }

    /// Most recently minimized first, across every workspace.
    pub fn minimized_recent_first_any_workspace(&self) -> impl Iterator<Item = &T> {
        self.minimize_order.iter().rev()
    }

    /// The topmost window that is not minimized.
    pub fn top_visible(&self) -> Option<&T> {
        self.visible_bottom_to_top().next_back()
    }

    /// Visible windows of every screen from bottom to top.
    pub fn visible_bottom_to_top(&self) -> impl DoubleEndedIterator<Item = &T> {
        self.entries
            .iter()
            .filter(move |entry| self.on_active(entry) && !entry.minimized)
            .map(|entry| &entry.item)
    }

    /// Visible windows of one screen from bottom to top.
    pub fn visible_on(&self, screen: Screen) -> impl DoubleEndedIterator<Item = &T> {
        self.non_minimized_on(screen, self.active_on(screen))
    }

    /// Windows of `screen` eligible to be shown in a workspace, even when inactive.
    pub fn non_minimized_on(&self, screen: Screen, workspace: u8) -> impl DoubleEndedIterator<Item = &T> {
        self.entries
            .iter()
            .filter(move |entry| entry.screen == screen && entry.workspace == workspace && !entry.minimized)
            .map(|entry| &entry.item)
    }

    /// Give a window to `screen`. A window that stays on screen while it
    /// changes screens (dragged or moved across) takes the workspace the new
    /// screen shows; a hidden one keeps its number. Returns whether the
    /// window's screen or workspace changed.
    pub fn assign_screen(&mut self, item: &T, screen: Screen, follow_active: bool) -> bool {
        let screen = screen_index(screen) as Screen;
        let Some(index) = self.position(item) else { return false; };
        if self.entries[index].screen == screen {
            return false;
        }
        self.screen_state_mut(screen);
        let active = self.active_on(screen);
        let entry = &mut self.entries[index];
        entry.screen = screen;
        if follow_active && entry.workspace != active {
            entry.workspace = active;
            // Show-desktop and isolation batches belong to the old screen.
            self.desktop_hidden.retain(|other| other != item);
            self.isolation_hidden.retain(|other| other != item);
        }
        true
    }

    /// Cycle visible windows in stacking order without restoring minimized ones.
    /// Forward moves the topmost window behind the other visible windows;
    /// reverse brings the bottommost visible window to the top.
    /// Minimized entries stay in their slots and keep their restore order.
    pub fn cycle_visible(&mut self, reverse: bool) -> bool {
        self.cycle_visible_matching(reverse, |_| true)
    }

    /// Rotate only the selected visible slots, grouped by transient family.
    /// Other entries retain their slots unless ancestor ordering requires a lift.
    pub fn cycle_visible_matching(&mut self, reverse: bool, matches: impl Fn(&T) -> bool) -> bool {
        let changed = self.cycle_visible_unpinned(reverse, matches);
        if changed {
            self.lift_pinned();
        }
        changed
    }

    fn cycle_visible_unpinned(&mut self, reverse: bool, matches: impl Fn(&T) -> bool) -> bool {
        if self.entries.iter().any(|entry| entry.parent.is_some()) {
            return self.cycle_transient_families(reverse, &matches);
        }
        // Scan in the same direction as the old adjacent-slot swaps.
        // The next index has not been mutated, so eligibility is evaluated
        // once per original entry, without allocating a slot vector.
        let len = self.entries.len();
        let mut previous = None;
        let mut changed = false;
        for offset in 0..len {
            let index = if reverse { offset } else { len - 1 - offset };
            let entry = &self.entries[index];
            if !self.on_active(entry) || entry.minimized || !matches(&entry.item) {
                continue;
            }
            if let Some(previous) = previous {
                self.entries.swap(previous, index);
                changed = true;
            }
            previous = Some(index);
        }
        changed
    }

    /// Extract the local portion in the original hide order, independently
    /// of any subsequent z-order change. Small batches avoid a hash allocation.
    fn local_hidden(&self, hidden: &[T]) -> Vec<T>
    where T: Eq + Hash
    {
        if hidden.len() <= 4 {
            return hidden.iter().filter(|item| self.is_on_active_workspace(item))
                .cloned().collect();
        }
        let local: HashSet<&T> = self.entries.iter()
            .filter(|entry| self.on_active(entry))
            .map(|entry| &entry.item).collect();
        hidden.iter().filter(|item| local.contains(*item)).cloned().collect()
    }

    /// Restore the batch without raising it. Each history is filtered once,
    /// and every entry is visited at most once, rather than once per ID.
    fn restore_hidden(&mut self, batch: &[T], isolation: bool)
    where T: Eq + Hash
    {
        let wanted: HashSet<&T> = batch.iter().collect();
        let hidden = if isolation { &mut self.isolation_hidden } else { &mut self.desktop_hidden };
        hidden.retain(|item| !wanted.contains(item));
        for entry in &mut self.entries {
            if wanted.contains(&entry.item) { entry.minimized = false; }
        }
        self.minimize_order.retain(|item| !wanted.contains(item));
    }

    /// Hide visible entries in bottom-to-top order with a single stack pass.
    /// Like explicit minimize(), retire any superseded visibility ownership.
    /// Only windows `scope` accepts are hidden; the rest stay as they are.
    fn hide_visible(&mut self, keep: Option<&T>, scope: impl Fn(&T) -> bool) -> Vec<T>
    where T: Eq + Hash
    {
        let mut batch = Vec::new();
        let shown: Vec<bool> = self.entries.iter().map(|entry| self.on_active(entry)).collect();
        for (entry, shown) in self.entries.iter_mut().zip(shown) {
            if shown && !entry.minimized && Some(&entry.item) != keep && scope(&entry.item) {
                entry.minimized = true;
                batch.push(entry.item.clone());
            }
        }
        if !batch.is_empty() {
            if !self.desktop_hidden.is_empty() || !self.isolation_hidden.is_empty() {
                let wanted: HashSet<&T> = batch.iter().collect();
                self.desktop_hidden.retain(|item| !wanted.contains(item));
                self.isolation_hidden.retain(|item| !wanted.contains(item));
            }
            self.minimize_order.extend(batch.iter().cloned());
        }
        batch
    }

    /// Hide the currently visible windows, or restore only those still owned
    /// by the previous desktop action. Keep the stack order on restore, so
    /// a window opened or explicitly raised meanwhile stays above them.
    pub fn toggle_desktop(&mut self) -> DesktopChange<T>
    where T: Eq + Hash
    {
        let batch = self.local_hidden(&self.desktop_hidden);
        if !batch.is_empty() {
            self.restore_hidden(&batch, false);
            DesktopChange::Restored(batch)
        } else {
            let batch = self.hide_visible(None, |_| true);
            self.desktop_hidden.extend(batch.iter().cloned());
            DesktopChange::Hidden(batch)
        }
    }

    /// Only a previous local batch or at least two visible windows can
    /// consume the isolation chord. A closed anchor does not strand a batch.
    #[cfg(test)]
    pub fn can_toggle_isolation(&self, keep: Option<&T>) -> bool
    where T: Eq + Hash
    {
        self.can_toggle_isolation_in(keep, |_| true)
    }

    /// `can_toggle_isolation` limited to the windows `scope` accepts, such as
    /// the windows on one output. Windows outside it neither form a batch nor
    /// count as another visible window.
    pub fn can_toggle_isolation_in(&self, keep: Option<&T>, scope: impl Fn(&T) -> bool) -> bool
    where T: Eq + Hash
    {
        let local = if self.isolation_hidden.len() <= 4 {
            self.isolation_hidden.iter().any(|item| self.is_on_active_workspace(item) && scope(item))
        } else {
            let hidden: HashSet<&T> = self.isolation_hidden.iter().collect();
            self.entries.iter().any(|entry| self.on_active(entry)
                && hidden.contains(&entry.item) && scope(&entry.item))
        };
        local || keep.is_some_and(|item| self.is_visible(item)
                && self.visible_bottom_to_top().any(|other| other != item && scope(other)))
    }

    /// Minimize the other currently visible windows or restore only the
    /// remaining windows from the local isolation batch. Keep stack order.
    /// Later windows, individual actions and show-desktop batches are not owned.
    #[cfg(test)]
    pub fn toggle_isolation(&mut self, keep: Option<&T>) -> DesktopChange<T>
    where T: Eq + Hash
    {
        self.toggle_isolation_in(keep, |_| true)
    }

    /// `toggle_isolation` limited to the windows `scope` accepts: restore
    /// only the part of the local batch inside it, or hide only the visible
    /// windows inside it. Batches outside the scope stay hidden.
    pub fn toggle_isolation_in(&mut self, keep: Option<&T>, scope: impl Fn(&T) -> bool) -> DesktopChange<T>
    where T: Eq + Hash
    {
        let mut batch = self.local_hidden(&self.isolation_hidden);
        batch.retain(|item| scope(item));
        if !batch.is_empty() {
            self.restore_hidden(&batch, true);
            return DesktopChange::Restored(batch);
        }
        let Some(keep) = keep.filter(|item| self.is_visible(item)) else {
            return DesktopChange::Hidden(Vec::new());
        };
        let batch = self.hide_visible(Some(keep), scope);
        self.isolation_hidden.extend(batch.iter().cloned());
        DesktopChange::Hidden(batch)
    }

    /// Snapshot source for Overview; no lookup per item and no z-order mutation.
    pub fn overview_entries(&self) -> impl DoubleEndedIterator<Item = (&T, u8, bool)> {
        self.entries.iter().map(|entry| (&entry.item, entry.workspace, entry.minimized))
    }

    /// All mapped windows with authoritative workspace membership, including minimized ones.
    pub fn all_with_workspace(&self) -> impl Iterator<Item = (&T, u8)> {
        self.entries.iter().map(|entry| (&entry.item, entry.workspace))
    }

    /// Every window, minimized or not, from bottom to top.
    pub fn all(&self) -> impl Iterator<Item = &T> {
        self.entries.iter().map(|entry| &entry.item)
    }
}

#[cfg(test)]
#[path = "stack/transient_tests.rs"]
mod transient_tests;

#[cfg(test)]
mod tests {
    use super::{raise_suffix_start, DesktopChange, Stack};
    use std::{cell::Cell, hash::{Hash, Hasher}, rc::Rc};

    #[derive(Clone)]
    struct CountedId {
        value: usize,
        comparisons: Rc<Cell<usize>>,
    }

    impl PartialEq for CountedId {
        fn eq(&self, other: &Self) -> bool {
            self.comparisons.set(self.comparisons.get() + 1);
            self.value == other.value
        }
    }

    impl Eq for CountedId {}

    impl Hash for CountedId {
        fn hash<H: Hasher>(&self, state: &mut H) {
            self.value.hash(state);
        }
    }

    fn counted_batch(size: usize) -> (Stack<CountedId>, Vec<CountedId>, Rc<Cell<usize>>) {
        let comparisons = Rc::new(Cell::new(0));
        // Build directly so setup does not count repeated single-window lookups.
        // No transient parents: this isolates batch membership costs.
        let stack = Stack {
            entries: (0..size).map(|value| super::Entry {
                item: CountedId { value, comparisons: Rc::clone(&comparisons) },
                minimized: false,
                workspace: 1,
                parent: None,
                layout_order: value as u64,
                pinned: false,
                screen: 0,
            }).collect(),
            ..Stack::default()
        };
        let members = stack.entries.iter().step_by(2).rev()
            .map(|entry| entry.item.clone()).collect();
        (stack, members, comparisons)
    }

    #[test]
    fn batch_validation_comparisons_scale_linearly_without_transient_parents() {
        for size in [256, 1024, 4096] {
            let (stack, members, comparisons) = counted_batch(size);
            assert!(stack.can_move_batch_to_workspace(&members, 1, 2));
            let count = comparisons.get();
            eprintln!("batch validation: {size} windows, {count} comparisons");
            // Allow hash collisions, but reject a scan per member or duplicate.
            assert!(count <= 8 * size, "{size} windows required {count} comparisons");
        }
    }

    #[test]
    fn batch_relocation_comparisons_scale_linearly_without_transient_parents() {
        for size in [256, 1024, 4096] {
            // Exercise each visibility history separately so a slice scan in
            // either cleanup cannot hide behind an empty history.
            for isolation in [false, true] {
                let (mut stack, members, comparisons) = counted_batch(size);
                for entry in &mut stack.entries {
                    entry.minimized = true;
                }
                stack.minimize_order = stack.entries.iter().map(|entry| entry.item.clone()).collect();
                if isolation {
                    stack.isolation_hidden = stack.minimize_order.clone();
                } else {
                    stack.desktop_hidden = stack.minimize_order.clone();
                }
                assert!(stack.move_batch_to_workspace(&members, 1, 2));
                let count = comparisons.get();
                eprintln!("batch relocation: {size} windows, isolation={isolation}, {count} comparisons");
                assert!(count <= 16 * size, "{size} windows required {count} comparisons");
                let hidden = if isolation { &stack.isolation_hidden } else { &stack.desktop_hidden };
                assert_eq!(hidden.iter().map(|item| item.value).collect::<Vec<_>>(),
                    (1..size).step_by(2).collect::<Vec<_>>());
                assert!(stack.entries.iter().all(|entry| entry.minimized
                    && entry.workspace == if entry.item.value % 2 == 0 { 2 } else { 1 }));
                assert_eq!(stack.entries.iter().map(|entry| entry.item.value).collect::<Vec<_>>(),
                    (1..size).step_by(2).chain((0..size).step_by(2)).collect::<Vec<_>>());
                assert_eq!(stack.minimize_order.iter().map(|item| item.value).collect::<Vec<_>>(),
                    (0..size).collect::<Vec<_>>());
            }
        }
    }

    fn planned_raises(current: &[u32], desired: &[u32]) -> usize {
        let refs: Vec<_> = desired.iter().collect();
        desired.len() - raise_suffix_start(current.iter(), &refs)
    }

    #[test]
    fn reconciliation_avoids_redundant_raises_for_common_window_actions() {
        for n in [4, 16, 64, 256] {
            let current: Vec<u32> = (0..n).collect();
            assert_eq!(planned_raises(&current, &current), 0);
            let mut promoted = current.clone();
            promoted.rotate_left(1);
            assert_eq!(planned_raises(&current, &promoted), 1);
            let mut cycled = current.clone();
            cycled.rotate_right(1);
            assert_eq!(planned_raises(&current, &cycled), (n - 1) as usize);
        }
    }

    #[test]
    fn inconsistent_membership_replays_all_raises() {
        assert_eq!(planned_raises(&[1, 2], &[1, 3]), 2);
        assert_eq!(planned_raises(&[1, 2], &[1]), 1);
        assert_eq!(planned_raises(&[1], &[1, 2]), 2);
        assert_eq!(planned_raises(&[1, 1], &[1, 2]), 2);
        assert_eq!(planned_raises(&[1, 2], &[1, 1]), 2);
    }

    #[test]
    fn reconciliation_matches_full_replay_and_is_minimal_for_every_small_permutation() {
        fn replay(current: &[u32], desired: &[u32], start: usize) -> Vec<u32> {
            let mut result = current.to_vec();
            for item in &desired[start..] {
                if let Some(index) = result.iter().position(|value| value == item) {
                    let value = result.remove(index);
                    result.push(value);
                }
            }
            result
        }
        fn verify(current: &[u32], desired: &mut [u32], index: usize) {
            if index == desired.len() {
                let start = desired.len() - planned_raises(current, desired);
                assert_eq!(replay(current, desired, start), replay(current, desired, 0));
                for shorter in start + 1..=desired.len() {
                    assert_ne!(replay(current, desired, shorter).as_slice(), &*desired);
                }
                return;
            }
            for swap in index..desired.len() {
                desired.swap(index, swap);
                verify(current, desired, index + 1);
                desired.swap(index, swap);
            }
        }
        for n in 0..=7 {
            let current: Vec<u32> = (0..n).collect();
            verify(&current, &mut current.clone(), 0);
        }
    }

    #[test]
    fn allocation_free_cycle_matches_reference_rotation_for_all_slot_masks() {
        // Mask models app membership; hidden and inactive entries also
        // participate as fixed slots, not candidates.
        for mask in 0u32..256 {
            for reverse in [false, true] {
                let mut stack = stack_of(&[0, 1, 2, 3, 4, 5, 6, 7]);
                stack.minimize(&2);
                stack.move_to_workspace(&5, 2);
                let mut expected: Vec<_> = stack.all().copied().collect();
                let slots: Vec<_> = expected.iter().enumerate()
                    .filter_map(|(i, &item)| (item != 2 && item != 5 && mask & (1 << item) != 0).then_some(i))
                    .collect();
                let mut values: Vec<_> = slots.iter().map(|&i| expected[i]).collect();
                if !values.is_empty() {
                    if reverse { values.rotate_left(1); } else { values.rotate_right(1); }
                }
                for (&i, value) in slots.iter().zip(values) { expected[i] = value; }
                assert_eq!(stack.cycle_visible_matching(reverse, |item| mask & (1 << *item) != 0), slots.len() >= 2);
                assert_eq!(stack.all().copied().collect::<Vec<_>>(), expected);
                assert!(stack.is_minimized(&2));
                assert_eq!(stack.workspace_of(&5), Some(2));
            }
        }
    }

    #[test]
    fn viewport_density_is_local_and_survives_mode_toggles() {
        let mut stack = Stack::<u32>::with_auto_layout([false; 9], [true; 9], [false; 9], 3);
        assert_eq!(stack.viewport_columns(), 3);
        assert!(stack.set_viewport_columns(1));
        assert!(!stack.set_viewport_columns(0));
        assert!(!stack.set_viewport_columns(4));
        stack.switch_workspace(2);
        assert_eq!(stack.viewport_columns(), 3);
        assert!(stack.set_viewport_columns(2));
        stack.switch_workspace(1);
        assert_eq!(stack.viewport_columns(), 1);
        stack.set_auto_layout(false);
        assert!(!stack.set_viewport_columns(3));
        stack.enable_viewport();
        assert_eq!(stack.viewport_columns(), 1);
    }

    #[test]
    fn strip_mode_is_workspace_local_and_exclusive() {
        let mut stack = stack_of(&[1, 2]);
        stack.enable_strip();
        assert!(stack.auto_layout_enabled() && stack.viewport_enabled() && stack.strip_enabled());
        stack.switch_workspace(2);
        stack.enable_viewport();
        assert!(stack.viewport_enabled() && !stack.strip_enabled());
        stack.switch_workspace(1);
        assert!(stack.strip_enabled());
        stack.enable_viewport();
        assert!(!stack.strip_enabled() && stack.viewport_enabled());
        stack.enable_strip();
        stack.set_auto_layout(false);
        assert!(!stack.strip_enabled() && !stack.viewport_enabled() && !stack.auto_layout_enabled());
    }

    #[test]
    fn viewport_mode_is_workspace_local_and_exclusive_with_balanced_mode() {
        let mut stack = stack_of(&[1, 2]);
        stack.enable_viewport();
        assert!(stack.auto_layout_enabled() && stack.viewport_enabled());
        stack.switch_workspace(2);
        assert!(!stack.auto_layout_enabled() && !stack.viewport_enabled());
        stack.set_auto_layout(true);
        assert!(stack.auto_layout_enabled() && !stack.viewport_enabled());
        stack.switch_workspace(1);
        assert!(stack.viewport_enabled());
        stack.set_auto_layout(false);
        assert!(!stack.auto_layout_enabled() && !stack.viewport_enabled());
    }

    #[test]
    fn moving_layout_item_rotates_only_visible_slots() {
        let mut stack = stack_of(&[1, 2, 3, 4, 5]);
        stack.minimize(&2);
        stack.move_visible_to_workspace(&5, 2);
        stack.raise(&1);
        let z = visible(&stack);
        assert!(stack.move_layout_item(&1, 2));
        assert_eq!(stack.layout_candidates(), Some(vec![3, 4, 1]));
        assert_eq!(visible(&stack), z);
        assert_eq!(stack.last_minimized(), Some(&2));
        assert!(!stack.move_layout_item(&2, 0));
        assert!(!stack.move_layout_item(&5, 0));
        assert!(!stack.move_layout_item(&1, 3));
        assert!(stack.move_layout_item(&1, 0));
        assert!(stack.restore(&2));
        assert_eq!(stack.layout_candidates(), Some(vec![1, 2, 3, 4]));
    }

    #[test]
    fn swapping_layout_order_does_not_change_z_order_or_minimize_history() {
        let mut stack = stack_of(&[1, 2, 3, 4]);
        stack.raise(&1);
        stack.minimize(&4);
        let z = visible(&stack);
        assert!(stack.swap_layout_order(&1, &3));
        assert_eq!(stack.layout_candidates(), Some(vec![3, 2, 1]));
        assert_eq!(visible(&stack), z);
        assert_eq!(stack.last_minimized(), Some(&4));
        assert!(stack.restore(&4));
        assert_eq!(stack.layout_candidates(), Some(vec![3, 2, 1, 4]));
        assert!(stack.swap_layout_order(&3, &1));
        assert_eq!(stack.layout_candidates(), Some(vec![1, 2, 3, 4]));
    }

    #[test]
    fn swap_rejects_hidden_unknown_same_and_other_workspace_windows() {
        let mut stack = stack_of(&[1, 2, 3]);
        stack.minimize(&2);
        stack.move_visible_to_workspace(&3, 2);
        for target in [1, 2, 3, 99] {
            assert!(!stack.swap_layout_order(&1, &target));
        }
        assert_eq!(stack.layout_candidates(), Some(vec![1]));
        stack.switch_workspace(2);
        assert_eq!(stack.layout_candidates(), Some(vec![3]));
    }

    #[test]
    fn ordered_focus_stops_at_edges_and_ignores_stacking_changes() {
        let mut stack = stack_of(&[1, 2, 3, 4]);
        stack.raise(&1);
        stack.minimize(&2);
        stack.swap_layout_order(&1, &4);
        assert_eq!(stack.layout_neighbor(&4, false), None);
        assert_eq!(stack.layout_neighbor(&4, true), Some(3));
        assert_eq!(stack.layout_neighbor(&3, false), Some(4));
        assert_eq!(stack.layout_neighbor(&3, true), Some(1));
        assert_eq!(stack.layout_neighbor(&1, true), None);
        assert_eq!(stack.layout_neighbor(&2, true), None);
        assert_eq!(stack.layout_neighbor(&99, false), None);
    }

    #[test]
    fn dynamic_modes_are_workspace_local_and_disabled_by_default() {
        let mut stack = stack_of(&[1]);
        assert!(!stack.auto_layout_enabled());
        stack.set_auto_layout(true);
        assert!(stack.auto_layout_enabled());
        assert!(stack.switch_workspace(2));
        assert!(!stack.auto_layout_enabled());
        stack.set_auto_layout(true);
        assert!(stack.switch_workspace(1));
        stack.set_auto_layout(false);
        assert!(!stack.auto_layout_enabled());
        assert!(stack.switch_workspace(2));
        assert!(stack.auto_layout_enabled());
    }

    #[test]
    fn dynamic_layout_order_is_independent_of_focus_and_minimize_restore() {
        let mut stack = stack_of(&[1, 2, 3]);
        assert_eq!(stack.layout_candidates(), Some(vec![1, 2, 3]));
        stack.raise(&1);
        stack.cycle_visible(false);
        assert_eq!(stack.layout_candidates(), Some(vec![1, 2, 3]));
        assert!(stack.minimize(&2));
        assert_eq!(stack.layout_candidates(), Some(vec![1, 3]));
        assert!(stack.restore(&2));
        assert_eq!(stack.layout_candidates(), Some(vec![1, 2, 3]));
        assert!(stack.remove(&1));
        stack.push(1);
        assert_eq!(stack.layout_candidates(), Some(vec![2, 3, 1]));
    }

    #[test]
    fn dynamic_layout_excludes_other_workspaces_and_rejects_overflow() {
        let items: Vec<u32> = (1..=17).collect();
        let mut stack = stack_of(&items);
        assert_eq!(stack.layout_candidates(), None);
        assert!(stack.move_visible_to_workspace(&2, 2));
        let expected: Vec<_> = items.into_iter().filter(|&item| item != 2).collect();
        assert_eq!(stack.layout_candidates(), Some(expected));
        stack.switch_workspace(2);
        stack.push(18);
        assert_eq!(stack.layout_candidates(), Some(vec![2, 18]));
        stack.toggle_desktop();
        assert_eq!(stack.layout_candidates(), Some(Vec::new()));
        stack.toggle_desktop();
        assert_eq!(stack.layout_candidates(), Some(vec![2, 18]));
    }

    #[test]
    fn adjacent_workspaces_stop_at_boundaries_and_history_tracks_successful_switches() {
        let mut stack = stack_of(&[1]);
        assert_eq!(stack.adjacent_workspace(false), None);
        assert_eq!(stack.adjacent_workspace(true), Some(2));
        assert_eq!(stack.last_workspace(), None);
        assert!(stack.switch_workspace(2));
        assert_eq!(stack.last_workspace(), Some(1));
        assert_eq!(stack.adjacent_workspace(false), Some(1));
        assert_eq!(stack.adjacent_workspace(true), Some(3));
        assert!(!stack.switch_workspace(2));
        assert!(!stack.switch_workspace(0));
        assert_eq!(stack.last_workspace(), Some(1));
        assert!(stack.switch_workspace(9));
        assert_eq!(stack.adjacent_workspace(true), None);
        assert_eq!(stack.last_workspace(), Some(2));
        assert!(stack.switch_workspace(stack.last_workspace().unwrap()));
        assert_eq!(stack.active_workspace(), 2);
        assert_eq!(stack.last_workspace(), Some(9));
        assert!(stack.switch_workspace(stack.last_workspace().unwrap()));
        assert_eq!(stack.active_workspace(), 9);
    }

    #[test]
    fn moving_to_adjacent_workspace_does_not_change_switch_history() {
        let mut stack = stack_of(&[1, 2]);
        assert!(stack.switch_workspace(2));
        stack.push(3);
        assert!(stack.move_visible_to_workspace(&3, stack.adjacent_workspace(true).unwrap()));
        assert_eq!(stack.workspace_of(&3), Some(3));
        assert_eq!(stack.active_workspace(), 2);
        assert_eq!(stack.last_workspace(), Some(1));
        assert!(visible(&stack).is_empty());
        assert!(stack.switch_workspace(3));
        assert_eq!(visible(&stack), vec![3]);
    }

    fn stack_of(items: &[u32]) -> Stack<u32> {
        let mut stack = Stack::default();
        for item in items {
            stack.push(*item);
        }
        stack
    }

    fn visible(stack: &Stack<u32>) -> Vec<u32> {
        stack.visible_bottom_to_top().copied().collect()
    }

    #[test]
    fn overview_management_of_hidden_workspace_preserves_active_workspace() {
        let mut stack = stack_of(&[1, 2, 3]);
        assert!(stack.move_to_workspace(&2, 5));
        assert!(stack.minimize(&2));
        assert!(stack.is_minimized(&2));
        assert!(stack.restore(&2));
        assert!(!stack.is_minimized(&2));
        assert_eq!(stack.workspace_of(&2), Some(5));
        assert_eq!(stack.active_workspace(), 1);
        assert_eq!(visible(&stack), vec![1, 3]);
        assert!(stack.switch_workspace(5));
        assert_eq!(visible(&stack), vec![2]);
    }

    #[test]
    fn overview_move_preserves_minimized_and_does_not_follow() {
        let mut stack = stack_of(&[1, 2, 3]);
        assert!(stack.minimize(&2));
        assert!(stack.move_to_workspace(&2, 5));
        assert_eq!(stack.active_workspace(), 1);
        assert!(stack.is_minimized(&2));
        assert_eq!(stack.workspace_of(&2), Some(5));
        assert_eq!(visible(&stack), vec![1, 3]);
        assert!(stack.move_to_workspace(&3, 5));
        assert_eq!(visible(&stack), vec![1]);
        assert_eq!(stack.active_workspace(), 1);
        assert!(!stack.move_to_workspace(&3, 5));
        assert!(!stack.move_to_workspace(&3, 10));
        assert!(stack.switch_workspace(5));
        assert_eq!(visible(&stack), vec![3]);
        assert_eq!(stack.last_minimized(), Some(&2));
        assert!(stack.restore(&2));
        assert_eq!(visible(&stack), vec![3, 2]);
    }

    #[test]
    fn workspaces_isolate_visible_windows_and_keep_order() {
        let mut stack = stack_of(&[1, 2, 3]);
        assert_eq!(stack.active_workspace(), 1);
        assert!(stack.switch_workspace(2));
        assert!(visible(&stack).is_empty());
        stack.push(4);
        stack.push(5);
        assert_eq!(visible(&stack), vec![4, 5]);
        assert_eq!(stack.all().count(), 5);
        assert!(stack.switch_workspace(1));
        assert_eq!(visible(&stack), vec![1, 2, 3]);
        assert!(stack.switch_workspace(2));
        assert_eq!(visible(&stack), vec![4, 5]);
    }

    #[test]
    fn workspace_move_does_not_follow_and_preserves_other_windows() {
        let mut stack = stack_of(&[1, 2, 3]);
        stack.switch_workspace(2);
        stack.push(4);
        stack.switch_workspace(1);
        assert!(stack.move_visible_to_workspace(&3, 2));
        assert_eq!(stack.workspace_of(&3), Some(2));
        assert!(!stack.is_minimized(&3));
        assert!(!stack.is_visible(&3));
        assert_eq!(visible(&stack), vec![1, 2]);
        assert!(!stack.move_visible_to_workspace(&3, 9));
        stack.switch_workspace(2);
        assert_eq!(visible(&stack), vec![4, 3]);
    }

    // Retain the pre-optimization algorithms as an independent oracle.
    // Compare full stack/history state, not merely visible window counts.
    fn legacy_toggle(stack: &mut Stack<u32>, isolation: bool, keep: Option<&u32>) -> DesktopChange<u32> {
        let hidden = if isolation { &stack.isolation_hidden } else { &stack.desktop_hidden };
        let batch: Vec<_> = hidden.iter()
            .filter(|item| stack.workspace_of(item) == Some(stack.active_workspace())).copied().collect();
        if !batch.is_empty() {
            let hidden = if isolation { &mut stack.isolation_hidden } else { &mut stack.desktop_hidden };
            hidden.retain(|item| !batch.contains(item));
            for item in &batch {
                if let Some(index) = stack.position(item) {
                    stack.entries[index].minimized = false;
                }
            }
            stack.minimize_order.retain(|item| !batch.contains(item));
            return DesktopChange::Restored(batch);
        }
        if isolation && !keep.is_some_and(|item| stack.is_visible(item)) {
            return DesktopChange::Hidden(Vec::new());
        }
        let batch: Vec<_> = stack.visible_bottom_to_top()
            .filter(|item| !isolation || Some(*item) != keep).copied().collect();
        for item in &batch { stack.minimize(item); }
        let hidden = if isolation { &mut stack.isolation_hidden } else { &mut stack.desktop_hidden };
        hidden.extend(batch.iter().copied());
        DesktopChange::Hidden(batch)
    }

    fn legacy_move(stack: &mut Stack<u32>, members: &[u32], source: u8, destination: u8) -> bool {
        if source == destination || !(1..=super::WORKSPACE_COUNT).contains(&source)
            || !(1..=super::WORKSPACE_COUNT).contains(&destination) || members.is_empty()
            || !members.iter().enumerate().all(|(i, item)| !members[..i].contains(item)
                && stack.workspace_of(item) == Some(source))
        {
            return false;
        }
        let mut remaining = Vec::new();
        let mut moved = Vec::new();
        for mut entry in stack.entries.drain(..) {
            if members.contains(&entry.item) {
                entry.workspace = destination;
                moved.push(entry);
            } else { remaining.push(entry); }
        }
        remaining.extend(moved);
        stack.entries = remaining;
        stack.desktop_hidden.retain(|item| !members.contains(item));
        stack.isolation_hidden.retain(|item| !members.contains(item));
        true
    }

    fn assert_same_stack(a: &Stack<u32>, b: &Stack<u32>) {
        assert_eq!(a.overview_entries().collect::<Vec<_>>(), b.overview_entries().collect::<Vec<_>>());
        assert_eq!(a.screens, b.screens);
        assert_eq!(a.layout_screen, b.layout_screen);
        assert_eq!(a.minimize_order, b.minimize_order);
        assert_eq!(a.desktop_hidden, b.desktop_hidden);
        assert_eq!(a.isolation_hidden, b.isolation_hidden);
        assert_eq!(a.minimized_recent_first().collect::<Vec<_>>(), b.minimized_recent_first().collect::<Vec<_>>());
    }

    #[test]
    fn linear_batches_match_legacy_across_mixed_workspace_and_identity_changes() {
        for seed in 0..24u32 {
            let mut rng = seed + 1;
            let mut random = || { rng = rng.wrapping_mul(1664525).wrapping_add(1013904223); rng >> 16 };
            let mut a = stack_of(&(0..40).collect::<Vec<_>>());
            let mut b = a.clone();
            // Explicit large batches in both ownership modes.
            assert_eq!(a.toggle_desktop(), legacy_toggle(&mut b, false, None));
            assert_same_stack(&a, &b);
            assert_eq!(a.toggle_desktop(), legacy_toggle(&mut b, false, None));
            assert_eq!(a.toggle_isolation(Some(&39)), legacy_toggle(&mut b, true, Some(&39)));
            assert_same_stack(&a, &b);
            assert_eq!(a.toggle_isolation(None), legacy_toggle(&mut b, true, None));
            let members: Vec<_> = (0..30).rev().collect();
            assert_eq!(a.move_batch_to_workspace(&members, 1, 2), legacy_move(&mut b, &members, 1, 2));
            assert_same_stack(&a, &b);
            for _ in 0..512 {
                let item = random() % 48;
                let destination = (random() % 11) as u8;
                match random() % 10 {
                    0 => { a.push(item); b.push(item); }
                    1 => { assert_eq!(a.minimize(&item), b.minimize(&item)); }
                    2 => { assert_eq!(a.restore(&item), b.restore(&item)); }
                    3 => { assert_eq!(a.remove(&item), b.remove(&item)); }
                    4 => { assert_eq!(a.raise(&item), b.raise(&item)); }
                    5 => { assert_eq!(a.switch_workspace(destination), b.switch_workspace(destination)); }
                    6 => { assert_eq!(a.move_to_workspace(&item, destination), b.move_to_workspace(&item, destination)); }
                    7 => { assert_eq!(a.toggle_desktop(), legacy_toggle(&mut b, false, None)); }
                    8 => {
                        let keep = (item % 3 != 0).then_some(&item);
                        let expected = b.isolation_hidden.iter().any(|item| b.workspace_of(item) == Some(b.active_workspace()))
                            || keep.is_some_and(|item| b.is_visible(item)
                                && b.visible_bottom_to_top().any(|other| other != item));
                        assert_eq!(a.can_toggle_isolation(keep), expected);
                        assert_eq!(a.toggle_isolation(keep), legacy_toggle(&mut b, true, keep));
                    }
                    _ => {
                        let members = [item, random() % 48, random() % 48];
                        let source = a.active_workspace();
                        let expected = legacy_move(&mut b, &members, source, destination);
                        assert_eq!(a.can_move_batch_to_workspace(&members, source, destination), expected);
                        assert_eq!(a.move_batch_to_workspace(&members, source, destination), expected);
                    }
                }
                assert_same_stack(&a, &b);
            }
        }
    }

    #[test]
    fn batch_relocation_validates_the_whole_batch_and_preserves_order_and_history() {
        let mut stack = stack_of(&[1, 2, 3, 4, 5]);
        assert!(stack.move_to_workspace(&5, 2));
        assert!(stack.minimize(&2));
        for members in [&[][..], &[1, 99], &[1, 1], &[1, 5]] {
            assert!(!stack.move_batch_to_workspace(members, 1, 2));
        }
        assert!(!stack.move_batch_to_workspace(&[1], 1, 1));
        assert!(!stack.move_batch_to_workspace(&[1], 1, 10));
        assert_eq!(stack.workspace_of(&1), Some(1));
        assert_eq!(visible(&stack), vec![1, 3, 4]);

        assert!(stack.move_batch_to_workspace(&[3, 2, 1], 1, 2));
        assert_eq!(stack.active_workspace(), 1);
        assert_eq!(visible(&stack), vec![4]);
        assert!(stack.switch_workspace(2));
        assert_eq!(visible(&stack), vec![5, 1, 3]);
        assert_eq!(stack.last_minimized(), Some(&2));
        assert!(stack.restore(&2));
        assert_eq!(visible(&stack), vec![5, 1, 3, 2]);
    }

    #[test]
    fn batch_relocation_removes_only_moved_members_from_visibility_batches() {
        for isolate in [false, true] {
            let mut stack = stack_of(&[1, 2, 3, 4]);
            let toggle = |stack: &mut Stack<_>| {
                if isolate {
                    stack.toggle_isolation(Some(&4))
                } else {
                    stack.toggle_desktop()
                }
            };
            let DesktopChange::Hidden(_) = toggle(&mut stack) else {
                panic!("expected a new visibility batch");
            };
            assert!(stack.restore(&1));
            assert!(stack.move_batch_to_workspace(&[1, 2], 1, 2));
            let restored = if isolate { vec![3] } else { vec![3, 4] };
            assert_eq!(toggle(&mut stack), DesktopChange::Restored(restored));
            assert!(stack.switch_workspace(2));
            assert!(matches!(toggle(&mut stack), DesktopChange::Hidden(_)));
            assert!(stack.is_minimized(&2));
        }
    }

    #[test]
    fn explicit_workspace_relocation_preserves_minimized_and_desktop_batches() {
        let mut stack = stack_of(&[1, 2, 3]);
        stack.minimize(&1);
        assert_eq!(stack.toggle_desktop(), DesktopChange::Hidden(vec![2, 3]));
        assert!(stack.move_to_workspace(&2, 2));
        assert!(stack.is_minimized(&2));
        assert_eq!(stack.toggle_desktop(), DesktopChange::Restored(vec![3]));
        assert_eq!(visible(&stack), vec![3]);
        assert!(stack.switch_workspace(2));
        assert!(visible(&stack).is_empty());
        assert_eq!(stack.toggle_desktop(), DesktopChange::Hidden(vec![]));
        assert_eq!(stack.last_minimized(), Some(&2));
        assert!(stack.restore(&2));
        assert_eq!(visible(&stack), vec![2]);
        assert!(stack.move_to_workspace(&3, 2));
        assert_eq!(visible(&stack), vec![2, 3]);
        assert!(!stack.move_to_workspace(&3, 2));
        assert!(!stack.move_to_workspace(&9, 1));
        assert!(!stack.move_to_workspace(&3, 10));
        let mut membership: Vec<_> = stack.all_with_workspace().map(|(id,ws)| (*id,ws)).collect();
        membership.sort_unstable();
        assert_eq!(membership, vec![(1,1),(2,2),(3,2)]);
    }

    #[test]
    fn workspace_minimize_and_cycle_are_local() {
        let mut stack = stack_of(&[1, 2, 3]);
        stack.minimize(&1);
        stack.switch_workspace(2);
        stack.push(4);
        stack.push(5);
        stack.minimize(&4);
        assert_eq!(stack.last_minimized(), Some(&4));
        stack.switch_workspace(1);
        assert_eq!(stack.last_minimized(), Some(&1));
        assert!(stack.cycle_visible(false));
        assert_eq!(visible(&stack), vec![3, 2]);
        assert!(!stack.move_visible_to_workspace(&1, 2));
        stack.switch_workspace(2);
        assert_eq!(visible(&stack), vec![5]);
        assert!(!stack.cycle_visible(false));
        assert!(stack.restore(&4));
        assert_eq!(visible(&stack), vec![5, 4]);
    }

    #[test]
    fn show_desktop_batches_are_independent_across_workspaces() {
        let mut stack = stack_of(&[1, 2]);
        stack.minimize(&1);
        assert_eq!(stack.toggle_desktop(), DesktopChange::Hidden(vec![2]));
        stack.switch_workspace(2);
        stack.push(3);
        assert_eq!(stack.toggle_desktop(), DesktopChange::Hidden(vec![3]));
        stack.switch_workspace(1);
        assert_eq!(stack.toggle_desktop(), DesktopChange::Restored(vec![2]));
        assert!(stack.is_minimized(&1));
        stack.switch_workspace(2);
        assert_eq!(stack.toggle_desktop(), DesktopChange::Restored(vec![3]));
    }

    #[test]
    fn background_minimize_restore_and_close_do_not_leak_into_active_workspace() {
        let mut stack = stack_of(&[1, 2]);
        stack.switch_workspace(2);
        stack.push(3);
        assert!(stack.minimize(&1));
        assert_eq!(stack.last_minimized(), None);
        assert!(stack.restore(&1));
        assert!(!stack.is_visible(&1));
        assert_eq!(visible(&stack), vec![3]);
        assert!(stack.minimize(&2));
        assert!(stack.remove(&2));
        stack.switch_workspace(1);
        assert_eq!(visible(&stack), vec![1]);
        assert_eq!(stack.last_minimized(), None);
    }

    #[test]
    fn invalid_workspace_and_closed_hidden_windows_do_not_change_state() {
        let mut stack = stack_of(&[1, 2]);
        assert!(!stack.switch_workspace(0));
        assert!(!stack.switch_workspace(10));
        assert!(!stack.switch_workspace(1));
        assert!(!stack.move_visible_to_workspace(&1, 0));
        assert!(!stack.move_visible_to_workspace(&9, 2));
        stack.switch_workspace(9);
        assert!(stack.remove(&1));
        stack.push(3);
        stack.switch_workspace(1);
        assert_eq!(visible(&stack), vec![2]);
        assert_eq!(stack.workspace_of(&1), None);
        stack.switch_workspace(9);
        assert_eq!(visible(&stack), vec![3]);
    }

    #[test]
    fn push_places_new_window_on_top() {
        assert_eq!(visible(&stack_of(&[1, 2, 3])), vec![1, 2, 3]);
    }

    #[test]
    fn pushing_known_window_raises_instead_of_duplicating() {
        let mut stack = stack_of(&[1, 2, 3]);
        stack.push(1);
        assert_eq!(visible(&stack), vec![2, 3, 1]);
    }

    #[test]
    fn raise_moves_window_to_top() {
        let mut stack = stack_of(&[1, 2, 3]);
        assert!(stack.raise(&2));
        assert_eq!(visible(&stack), vec![1, 3, 2]);
    }

    #[test]
    fn pinned_window_stays_above_raised_and_new_windows() {
        let mut stack = stack_of(&[1, 2, 3]);
        assert!(stack.set_pinned(&1, true));
        assert!(!stack.set_pinned(&1, true));
        assert_eq!(visible(&stack), vec![2, 3, 1]);
        stack.raise(&2);
        stack.push(4);
        assert_eq!(visible(&stack), vec![3, 2, 4, 1]);
        assert!(stack.set_pinned(&1, false));
        assert!(!stack.is_pinned(&1));
        stack.raise(&3);
        assert_eq!(visible(&stack), vec![2, 4, 1, 3]);
    }

    #[test]
    fn pinned_windows_follow_active_workspace_unless_minimized() {
        let mut stack = stack_of(&[1, 2, 3]);
        stack.set_pinned(&1, true);
        stack.set_pinned(&2, true);
        stack.minimize(&2);
        assert!(stack.switch_workspace(2));
        assert!(stack.carry_pinned_to_active(1));
        assert_eq!(stack.workspace_of(&1), Some(2));
        assert_eq!(stack.workspace_of(&2), Some(1));
        assert_eq!(stack.workspace_of(&3), Some(1));
        assert!(!stack.carry_pinned_to_active(1));
    }

    #[test]
    fn raise_unknown_window_is_rejected() {
        let mut stack = stack_of(&[1]);
        assert!(!stack.raise(&9));
    }

    #[test]
    fn minimized_window_is_skipped_by_top_visible() {
        let mut stack = stack_of(&[1, 2]);
        stack.minimize(&2);
        assert_eq!(stack.top_visible(), Some(&1));
    }

    #[test]
    fn minimizing_twice_reports_no_change() {
        let mut stack = stack_of(&[1]);
        assert!(stack.minimize(&1));
        assert!(!stack.minimize(&1));
    }

    #[test]
    fn restore_raises_and_shows_window() {
        let mut stack = stack_of(&[1, 2, 3]);
        stack.minimize(&1);
        assert!(stack.restore(&1));
        assert_eq!(visible(&stack), vec![2, 3, 1]);
    }

    #[test]
    fn last_minimized_follows_minimize_order() {
        let mut stack = stack_of(&[1, 2, 3]);
        stack.minimize(&3);
        stack.minimize(&1);
        assert_eq!(stack.last_minimized(), Some(&1));
    }

    #[test]
    fn remove_forgets_minimized_window() {
        let mut stack = stack_of(&[1, 2]);
        stack.minimize(&2);
        stack.remove(&2);
        assert_eq!(stack.last_minimized(), None);
    }

    #[test]
    fn cycling_reaches_every_visible_window_and_wraps() {
        let mut stack = stack_of(&[1, 2, 3, 4]);
        for expected in [3, 2, 1, 4] {
            assert!(stack.cycle_visible(false));
            assert_eq!(stack.top_visible(), Some(&expected));
        }
        assert_eq!(visible(&stack), vec![1, 2, 3, 4]);
    }

    #[test]
    fn reverse_cycle_undoes_forward_cycle() {
        let mut stack = stack_of(&[1, 2, 3]);
        assert!(stack.cycle_visible(true));
        assert_eq!(visible(&stack), vec![2, 3, 1]);
        assert!(stack.cycle_visible(false));
        assert_eq!(visible(&stack), vec![1, 2, 3]);
    }

    #[test]
    fn cycling_skips_minimized_entries_and_preserves_restore_order() {
        let mut stack = stack_of(&[1, 2, 3, 4, 5]);
        assert!(stack.minimize(&2));
        assert!(stack.minimize(&5));
        assert!(stack.cycle_visible(false));
        assert_eq!(visible(&stack), vec![4, 1, 3]);
        assert_eq!(stack.all().copied().collect::<Vec<_>>(), vec![4, 2, 1, 3, 5]);
        assert_eq!(stack.last_minimized(), Some(&5));
        assert!(stack.cycle_visible(true));
        assert_eq!(visible(&stack), vec![1, 3, 4]);
        assert!(stack.restore(&5));
        assert_eq!(stack.last_minimized(), Some(&2));
        assert_eq!(stack.top_visible(), Some(&5));
    }

    #[test]
    fn cycling_empty_or_single_visible_stack_is_a_noop() {
        let mut stack = stack_of(&[]);
        assert!(!stack.cycle_visible(false));
        assert!(!stack.cycle_visible(true));
        stack.push(1);
        stack.push(2);
        stack.minimize(&2);
        assert!(!stack.cycle_visible(false));
        assert!(!stack.cycle_visible(true));
        assert_eq!(visible(&stack), vec![1]);
        assert_eq!(stack.last_minimized(), Some(&2));
    }

    #[test]
    fn show_desktop_restores_only_the_batch_in_original_order() {
        let mut stack = stack_of(&[1, 2, 3, 4]);
        stack.minimize(&2);
        assert_eq!(stack.toggle_desktop(), DesktopChange::Hidden(vec![1, 3, 4]));
        assert!(visible(&stack).is_empty());
        assert_eq!(stack.toggle_desktop(), DesktopChange::Restored(vec![1, 3, 4]));
        assert_eq!(visible(&stack), vec![1, 3, 4]);
        assert!(stack.is_minimized(&2));
        assert_eq!(stack.last_minimized(), Some(&2));
    }

    #[test]
    fn desktop_restore_does_not_resurrect_closed_or_manually_hidden_windows() {
        let mut stack = stack_of(&[1, 2, 3, 4]);
        stack.toggle_desktop();
        assert!(stack.remove(&2));
        assert!(!stack.minimize(&3));
        assert_eq!(stack.toggle_desktop(), DesktopChange::Restored(vec![1, 4]));
        assert_eq!(visible(&stack), vec![1, 4]);
        assert!(!stack.contains(&2));
        assert_eq!(stack.last_minimized(), Some(&3));
    }

    #[test]
    fn new_and_individually_restored_windows_keep_their_order() {
        let mut stack = stack_of(&[1, 2, 3]);
        stack.toggle_desktop();
        assert!(stack.restore(&1));
        stack.push(4);
        assert_eq!(visible(&stack), vec![1, 4]);
        assert_eq!(stack.toggle_desktop(), DesktopChange::Restored(vec![2, 3]));
        assert_eq!(visible(&stack), vec![2, 3, 1, 4]);
        assert_eq!(stack.top_visible(), Some(&4));
    }

    #[test]
    fn reopened_identity_does_not_rejoin_the_previous_batch() {
        let mut stack = stack_of(&[1, 2]);
        stack.toggle_desktop();
        stack.remove(&1);
        stack.push(1);
        assert_eq!(stack.toggle_desktop(), DesktopChange::Restored(vec![2]));
        assert_eq!(visible(&stack), vec![2, 1]);
    }

    #[test]
    fn empty_batch_never_restores_previously_minimized_windows() {
        let mut stack = stack_of(&[1]);
        stack.minimize(&1);
        for _ in 0..2 {
            assert_eq!(stack.toggle_desktop(), DesktopChange::Hidden(vec![]));
            assert!(visible(&stack).is_empty());
        }
        assert_eq!(stack.last_minimized(), Some(&1));
        stack.restore(&1);
        assert_eq!(stack.toggle_desktop(), DesktopChange::Hidden(vec![1]));
        assert!(stack.restore(&1));
        assert_eq!(stack.toggle_desktop(), DesktopChange::Hidden(vec![1]));
    }


    #[test]
    fn workspace_history_only_records_successful_switches_and_toggles() {
        use super::WorkspaceTarget::*;
        let mut stack = stack_of(&[1]);
        assert_eq!(stack.resolve_workspace(Last), None);
        assert!(stack.switch_workspace(5));
        assert!(!stack.switch_workspace(5));
        assert!(!stack.switch_workspace(0));
        assert!(!stack.switch_workspace(10));
        assert_eq!(stack.resolve_workspace(Last), Some(1));
        assert!(stack.switch_workspace(1));
        assert_eq!(stack.resolve_workspace(Last), Some(5));
        assert!(stack.switch_workspace(9));
        assert_eq!(stack.resolve_workspace(Last), Some(1));
    }

    #[test]
    fn workspace_neighbors_wrap_and_never_select_current() {
        use super::WorkspaceTarget::*;
        let mut stack = stack_of(&[]);
        assert_eq!(stack.resolve_workspace(Previous), Some(9));
        assert_eq!(stack.resolve_workspace(Next), Some(2));
        assert_eq!(stack.resolve_workspace(Number(1)), None);
        assert_eq!(stack.resolve_workspace(Number(0)), None);
        assert_eq!(stack.resolve_workspace(Number(10)), None);
        assert!(stack.switch_workspace(9));
        assert_eq!(stack.resolve_workspace(Next), Some(1));
        assert_eq!(stack.resolve_workspace(Previous), Some(8));
    }

    #[test]
    fn occupied_navigation_includes_minimized_windows_and_skips_empty_spaces() {
        use super::WorkspaceTarget::*;
        let mut stack = stack_of(&[1]);
        assert_eq!(stack.resolve_workspace(NextOccupied), None);
        assert!(stack.switch_workspace(4));
        stack.push(4);
        assert!(stack.minimize(&4));
        assert!(stack.switch_workspace(7));
        stack.push(7);
        assert!(stack.switch_workspace(1));
        assert_eq!(stack.resolve_workspace(NextOccupied), Some(4));
        assert_eq!(stack.resolve_workspace(PreviousOccupied), Some(7));
        assert!(stack.remove(&4));
        assert_eq!(stack.resolve_workspace(NextOccupied), Some(7));
        assert!(stack.move_to_workspace(&7, 2));
        assert_eq!(stack.resolve_workspace(NextOccupied), Some(2));
    }

    #[test]
    fn empty_workspace_search_respects_minimized_and_show_desktop_windows() {
        use super::WorkspaceTarget::*;
        let mut stack = stack_of(&[1]);
        stack.switch_workspace(2);
        stack.push(2);
        stack.toggle_desktop();
        stack.switch_workspace(3);
        stack.push(3);
        stack.minimize(&3);
        stack.switch_workspace(1);
        assert_eq!(stack.resolve_workspace(NextEmpty), Some(4));
        for ws in 4..=9 {
            stack.switch_workspace(ws);
            stack.push(u32::from(ws));
        }
        stack.switch_workspace(1);
        assert_eq!(stack.resolve_workspace(NextEmpty), None);
        assert!(stack.remove(&9));
        assert_eq!(stack.resolve_workspace(NextEmpty), Some(9));
    }

    #[test]
    fn filtered_cycle_rotates_only_matching_visible_slots() {
        let mut stack = stack_of(&[1, 2, 3, 4, 5, 6, 7]);
        stack.minimize(&3);
        let matches = |id: &u32| id % 2 == 1;
        for expected in [5, 1, 7] {
            assert!(stack.cycle_visible_matching(false, matches));
            assert_eq!(stack.top_visible(), Some(&expected));
        }
        assert_eq!(stack.all().copied().collect::<Vec<_>>(), vec![1, 2, 3, 4, 5, 6, 7]);
        assert!(stack.cycle_visible_matching(true, matches));
        assert_eq!(stack.top_visible(), Some(&1));
        assert_eq!(stack.last_minimized(), Some(&3));
    }

    #[test]
    fn filtered_cycle_is_local_and_noop_with_one_match() {
        let mut stack = stack_of(&[1, 2, 3]);
        stack.move_to_workspace(&3, 2);
        assert!(!stack.cycle_visible_matching(false, |id| id % 2 == 1));
        assert_eq!(visible(&stack), vec![1, 2]);
        assert_eq!(stack.workspace_of(&3), Some(2));
    }

    #[test]
    fn filtered_minimized_iteration_respects_recency_and_workspace() {
        let mut stack = stack_of(&[1, 2, 3, 4]);
        stack.minimize(&3);
        stack.minimize(&1);
        stack.minimize(&2);
        stack.move_to_workspace(&2, 2);
        assert_eq!(stack.minimized_recent_first().copied().collect::<Vec<_>>(), vec![1, 3]);
        assert!(stack.restore(&1));
        assert_eq!(stack.minimized_recent_first().copied().collect::<Vec<_>>(), vec![3]);
    }

    #[test]
    fn isolation_restores_only_the_windows_it_hid_without_raising_them() {
        let mut stack = stack_of(&[1, 2, 3, 4]);
        assert!(stack.minimize(&2));
        assert!(stack.can_toggle_isolation(Some(&4)));
        assert_eq!(stack.toggle_isolation(Some(&4)), DesktopChange::Hidden(vec![1, 3]));
        assert_eq!(visible(&stack), vec![4]);
        stack.push(5);
        assert_eq!(stack.toggle_isolation(Some(&5)), DesktopChange::Restored(vec![1, 3]));
        assert_eq!(visible(&stack), vec![1, 3, 4, 5]);
        assert!(stack.is_minimized(&2));
        assert_eq!(stack.last_minimized(), Some(&2));
    }

    #[test]
    fn isolation_is_workspace_local_and_can_restore_after_anchor_closes() {
        let mut stack = stack_of(&[1, 2, 3]);
        stack.switch_workspace(2);
        stack.push(4);
        stack.push(5);
        assert_eq!(stack.toggle_isolation(Some(&5)), DesktopChange::Hidden(vec![4]));
        stack.switch_workspace(1);
        assert_eq!(stack.toggle_isolation(Some(&3)), DesktopChange::Hidden(vec![1, 2]));
        assert!(stack.remove(&3));
        assert!(stack.can_toggle_isolation(None));
        assert_eq!(stack.toggle_isolation(None), DesktopChange::Restored(vec![1, 2]));
        stack.switch_workspace(2);
        assert_eq!(visible(&stack), vec![5]);
        assert_eq!(stack.toggle_isolation(Some(&5)), DesktopChange::Restored(vec![4]));
        assert_eq!(visible(&stack), vec![4, 5]);
    }

    #[test]
    fn isolation_does_not_override_individual_restore_minimize_move_or_close() {
        let mut stack = stack_of(&[1, 2, 3, 4, 5, 6]);
        stack.toggle_isolation(Some(&6));
        assert!(stack.restore(&1));
        assert!(!stack.minimize(&2));
        assert!(stack.move_to_workspace(&3, 2));
        assert!(stack.remove(&4));
        stack.push(4);
        assert_eq!(stack.toggle_isolation(Some(&4)), DesktopChange::Restored(vec![5]));
        assert_eq!(visible(&stack), vec![5, 6, 1, 4]);
        assert!(stack.is_minimized(&2));
        assert!(stack.is_minimized(&3));
    }

    #[test]
    fn scoped_isolation_hides_and_restores_only_inside_its_scope() {
        // Odd windows on one output, even windows on another.
        let odd = |item: &u32| item % 2 == 1;
        let even = |item: &u32| item % 2 == 0;
        let mut stack = stack_of(&[1, 2, 3, 4, 5, 6]);
        assert!(stack.can_toggle_isolation_in(Some(&5), odd));
        assert_eq!(stack.toggle_isolation_in(Some(&5), odd), DesktopChange::Hidden(vec![1, 3]));
        assert_eq!(visible(&stack), vec![2, 4, 5, 6]);
        // The other scope has no batch of its own, so it isolates its anchor.
        assert_eq!(stack.toggle_isolation_in(Some(&6), even), DesktopChange::Hidden(vec![2, 4]));
        assert_eq!(visible(&stack), vec![5, 6]);
        // Restoring one scope leaves the other scope's batch hidden.
        assert_eq!(stack.toggle_isolation_in(Some(&5), odd), DesktopChange::Restored(vec![1, 3]));
        assert_eq!(visible(&stack), vec![1, 3, 5, 6]);
        assert!(stack.can_toggle_isolation_in(None, even));
        assert_eq!(stack.toggle_isolation_in(None, even), DesktopChange::Restored(vec![2, 4]));
        assert_eq!(visible(&stack), vec![1, 2, 3, 4, 5, 6]);
        // An anchor alone in its scope cannot isolate anything.
        let mut stack = stack_of(&[1, 2, 4]);
        assert!(!stack.can_toggle_isolation_in(Some(&1), odd));
        assert_eq!(stack.toggle_isolation_in(Some(&1), odd), DesktopChange::Hidden(Vec::new()));
        assert_eq!(visible(&stack), vec![1, 2, 4]);
    }

    #[test]
    fn isolation_and_show_desktop_keep_separate_restore_batches() {
        let mut stack = stack_of(&[1, 2, 3]);
        assert_eq!(stack.toggle_isolation(Some(&3)), DesktopChange::Hidden(vec![1, 2]));
        assert_eq!(stack.toggle_desktop(), DesktopChange::Hidden(vec![3]));
        assert_eq!(stack.toggle_desktop(), DesktopChange::Restored(vec![3]));
        assert_eq!(visible(&stack), vec![3]);
        assert_eq!(stack.toggle_isolation(Some(&3)), DesktopChange::Restored(vec![1, 2]));
        assert_eq!(visible(&stack), vec![1, 2, 3]);
    }

    #[test]
    fn isolation_without_visible_anchor_or_other_windows_is_noop() {
        let mut stack = stack_of(&[1, 2]);
        assert!(!stack.can_toggle_isolation(None));
        assert!(!stack.can_toggle_isolation(Some(&9)));
        assert_eq!(stack.toggle_isolation(Some(&9)), DesktopChange::Hidden(vec![]));
        stack.minimize(&1);
        assert!(!stack.can_toggle_isolation(Some(&2)));
        assert_eq!(stack.toggle_isolation(Some(&2)), DesktopChange::Hidden(vec![]));
        assert_eq!(visible(&stack), vec![2]);
        assert!(stack.is_minimized(&1));
    }

    #[test]
    fn all_includes_minimized_windows() {
        let mut stack = stack_of(&[1, 2]);
        stack.minimize(&1);
        assert_eq!(stack.all().copied().collect::<Vec<_>>(), vec![1, 2]);
    }

    #[test]
    fn each_screen_switches_its_own_workspace() {
        let mut stack: Stack<u32> = Stack::default();
        stack.push_on(1, 0);
        stack.push_on(2, 1);
        assert_eq!(stack.screen_of(&2), Some(1));
        assert!(stack.switch_workspace_on(1, 2));
        assert_eq!(stack.active_on(0), 1);
        assert_eq!(stack.active_on(1), 2);
        assert_eq!(stack.last_workspace_on(1), Some(1));
        assert_eq!(stack.last_workspace_on(0), None);
        assert!(stack.is_visible(&1), "the other screen keeps its workspace");
        assert!(!stack.is_visible(&2));
        assert_eq!(visible(&stack), vec![1]);
        stack.push_on(3, 1);
        assert_eq!(stack.workspace_of(&3), Some(2), "a new window opens on its screen's workspace");
        assert_eq!(stack.visible_on(1).copied().collect::<Vec<_>>(), vec![3]);
        assert_eq!(stack.visible_on(0).copied().collect::<Vec<_>>(), vec![1]);
        assert_eq!(visible(&stack), vec![1, 3]);
    }

    #[test]
    fn unqualified_queries_follow_the_layout_screen() {
        let mut stack: Stack<u32> = Stack::default();
        stack.push_on(1, 0);
        stack.push_on(2, 1);
        stack.switch_workspace_on(1, 4);
        assert_eq!(stack.active_workspace(), 1);
        assert_eq!(stack.layout_candidates(), Some(vec![1]), "only the layout screen arranges");
        assert!(stack.set_layout_screen(1));
        assert_eq!(stack.active_workspace(), 4);
        assert_eq!(stack.layout_candidates(), Some(vec![]));
        assert!(!stack.set_layout_screen(1));
        assert!(stack.switch_workspace(5));
        assert_eq!(stack.active_on(1), 5);
        assert_eq!(stack.active_on(0), 1);
    }

    #[test]
    fn occupied_navigation_counts_only_the_screens_own_windows() {
        let mut stack: Stack<u32> = Stack::default();
        stack.push_on(1, 0);
        stack.move_to_workspace(&1, 3);
        stack.push_on(2, 1);
        stack.move_to_workspace(&2, 5);
        assert_eq!(stack.resolve_workspace_on(0, super::WorkspaceTarget::NextOccupied), Some(3));
        assert_eq!(stack.resolve_workspace_on(1, super::WorkspaceTarget::NextOccupied), Some(5));
        assert_eq!(stack.resolve_workspace_on(1, super::WorkspaceTarget::Last), None);
    }

    #[test]
    fn a_window_dragged_across_takes_the_shown_workspace_and_a_hidden_one_keeps_its_number() {
        let mut stack: Stack<u32> = Stack::default();
        stack.push_on(1, 0);
        stack.push_on(2, 0);
        stack.move_to_workspace(&2, 3);
        stack.switch_workspace_on(1, 6);
        assert!(stack.assign_screen(&1, 1, true));
        assert_eq!((stack.screen_of(&1), stack.workspace_of(&1)), (Some(1), Some(6)));
        assert!(stack.is_visible(&1));
        assert!(stack.assign_screen(&2, 1, false));
        assert_eq!((stack.screen_of(&2), stack.workspace_of(&2)), (Some(1), Some(3)));
        assert!(!stack.is_visible(&2));
        assert!(!stack.assign_screen(&2, 1, true), "no change on the same screen");
    }

    #[test]
    fn pinned_windows_follow_only_their_own_screen() {
        let mut stack: Stack<u32> = Stack::default();
        stack.push_on(1, 0);
        stack.push_on(2, 1);
        stack.set_pinned(&1, true);
        stack.set_pinned(&2, true);
        stack.switch_workspace_on(1, 2);
        assert!(stack.carry_pinned_on(1, 1));
        assert_eq!(stack.workspace_of(&2), Some(2));
        assert_eq!(stack.workspace_of(&1), Some(1), "the other screen's pinned window stays");
    }

    #[test]
    fn show_desktop_hides_and_restores_every_screen() {
        let mut stack: Stack<u32> = Stack::default();
        stack.push_on(1, 0);
        stack.push_on(2, 1);
        stack.switch_workspace_on(1, 2);
        stack.push_on(3, 1);
        assert_eq!(stack.toggle_desktop(), DesktopChange::Hidden(vec![1, 3]));
        assert_eq!(stack.toggle_desktop(), DesktopChange::Restored(vec![1, 3]));
        assert_eq!(stack.workspace_of(&2), Some(1));
        assert!(!stack.is_minimized(&2));
    }

    #[test]
    fn screens_beyond_the_limit_share_the_last_slot() {
        let mut stack: Stack<u32> = Stack::default();
        stack.push_on(1, u8::MAX);
        assert_eq!(stack.screen_of(&1), Some((super::MAX_SCREENS - 1) as super::Screen));
        assert!(stack.switch_workspace_on(u8::MAX, 2));
        assert_eq!(stack.active_on((super::MAX_SCREENS - 1) as super::Screen), 2);
    }
}
