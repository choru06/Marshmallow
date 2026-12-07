// SPDX-License-Identifier: GPL-3.0-or-later
//! Stacking order of toplevel windows, including minimized ones.
//!
//! The stack is the single source of truth for z-order; the Smithay `Space`
//! is re-synchronised from it after every change.

use super::geometry::{DEFAULT_VIEWPORT_COLUMNS, MAX_AUTO_WINDOWS, MAX_VIEWPORT_COLUMNS};

#[derive(Debug, Clone)]
struct Entry<T> {
    item: T,
    minimized: bool,
    workspace: u8,
    layout_order: u64,
}

/// Numbered workspaces are available on demand; no windows are persisted.
pub const WORKSPACE_COUNT: u8 = 9;

/// Bottom-to-top list of windows. The last visible entry is the topmost one.
#[derive(Debug, Clone)]
pub struct Stack<T> {
    entries: Vec<Entry<T>>,
    active_workspace: u8,
    last_workspace: Option<u8>,
    auto_layout: [bool; WORKSPACE_COUNT as usize],
    viewport_layout: [bool; WORKSPACE_COUNT as usize],
    strip_layout: [bool; WORKSPACE_COUNT as usize],
    viewport_columns: [u8; WORKSPACE_COUNT as usize],
    next_layout_order: u64,
    /// Minimized windows, most recently minimized last.
    minimize_order: Vec<T>,
    /// Windows hidden by the last show-desktop action, bottom to top.
    desktop_hidden: Vec<T>,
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
            active_workspace: 1,
            last_workspace: None,
            auto_layout: [false; WORKSPACE_COUNT as usize],
            viewport_layout: [false; WORKSPACE_COUNT as usize],
            strip_layout: [false; WORKSPACE_COUNT as usize],
            viewport_columns: [DEFAULT_VIEWPORT_COLUMNS; WORKSPACE_COUNT as usize],
            next_layout_order: 0,
            minimize_order: Vec::new(),
            desktop_hidden: Vec::new(),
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

    pub fn active_workspace(&self) -> u8 {
        self.active_workspace
    }

    /// The last successfully left workspace, not the last moved window.
    pub fn last_workspace(&self) -> Option<u8> {
        self.last_workspace
    }

    pub fn adjacent_workspace(&self, next: bool) -> Option<u8> {
        if next {
            (self.active_workspace < WORKSPACE_COUNT).then(|| self.active_workspace + 1)
        } else {
            (self.active_workspace > 1).then(|| self.active_workspace - 1)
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
        self.auto_layout[usize::from(self.active_workspace - 1)]
    }

    pub fn set_auto_layout(&mut self, enabled: bool) {
        let index = usize::from(self.active_workspace - 1);
        self.auto_layout[index] = enabled;
        self.viewport_layout[index] = false;
        self.strip_layout[index] = false;
    }

    pub fn viewport_enabled(&self) -> bool {
        self.viewport_layout[usize::from(self.active_workspace - 1)]
    }

    pub fn viewport_columns(&self) -> u8 {
        self.viewport_columns[usize::from(self.active_workspace - 1)]
    }

    pub fn set_viewport_columns(&mut self, columns: u8) -> bool {
        if !self.viewport_enabled() || !(1..=MAX_VIEWPORT_COLUMNS).contains(&columns) {
            return false;
        }
        let value = &mut self.viewport_columns[usize::from(self.active_workspace - 1)];
        if *value == columns { return false; }
        *value = columns;
        true
    }

    pub fn enable_viewport(&mut self) {
        let index = usize::from(self.active_workspace - 1);
        self.auto_layout[index] = true;
        self.viewport_layout[index] = true;
        self.strip_layout[index] = false;
    }

    pub fn strip_enabled(&self) -> bool {
        self.strip_layout[usize::from(self.active_workspace - 1)]
    }

    pub fn enable_strip(&mut self) {
        self.enable_viewport();
        self.strip_layout[usize::from(self.active_workspace - 1)] = true;
    }

    /// Stable map order independent of the z-order. Bound sorting and cloning
    /// to MAX_AUTO_WINDOWS; one additional entry detects overflow.
    pub fn layout_candidates(&self) -> Option<Vec<T>> {
        let mut entries: Vec<_> = self.entries.iter()
            .filter(|entry| entry.workspace == self.active_workspace && !entry.minimized)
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
            entry.workspace == self.active_workspace && !entry.minimized
        })
    }

    /// Switching never changes the minimized state or z-order of any entry.
    pub fn switch_workspace(&mut self, workspace: u8) -> bool {
        if !(1..=WORKSPACE_COUNT).contains(&workspace) || workspace == self.active_workspace {
            return false;
        }
        self.last_workspace = Some(self.active_workspace);
        self.active_workspace = workspace;
        true
    }

    /// Move a visible window only, without following it to the destination.
    pub fn move_visible_to_workspace(&mut self, item: &T, workspace: u8) -> bool {
        if !(1..=WORKSPACE_COUNT).contains(&workspace) || workspace == self.active_workspace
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
        self.entries[index].workspace = workspace;
        self.raise(item)
    }

    /// Adds a new window on top. Adding a known window only raises it.
    pub fn push(&mut self, item: T) {
        if self.contains(&item) {
            self.raise(&item);
        } else {
            self.entries.push(Entry {
                item,
                minimized: false,
                workspace: self.active_workspace,
                layout_order: self.next_layout_order,
            });
            self.next_layout_order = self.next_layout_order.saturating_add(1);
        }
    }

    /// Moves a window to the top. Returns `false` for unknown windows.
    pub fn raise(&mut self, item: &T) -> bool {
        let Some(index) = self.position(item) else {
            return false;
        };
        let entry = self.entries.remove(index);
        self.entries.push(entry);
        true
    }

    pub fn remove(&mut self, item: &T) -> bool {
        self.minimize_order.retain(|other| other != item);
        self.desktop_hidden.retain(|other| other != item);
        match self.position(item) {
            Some(index) => {
                self.entries.remove(index);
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
        self.raise(item)
    }

    /// The window minimized most recently, if any.
    pub fn last_minimized(&self) -> Option<&T> {
        self.minimize_order.iter().rev().find(|item| self.workspace_of(item) == Some(self.active_workspace))
    }

    /// The topmost window that is not minimized.
    pub fn top_visible(&self) -> Option<&T> {
        self.visible_bottom_to_top().last()
    }

    /// Visible windows from bottom to top.
    pub fn visible_bottom_to_top(&self) -> impl DoubleEndedIterator<Item = &T> {
        self.entries
            .iter()
            .filter(move |entry| entry.workspace == self.active_workspace && !entry.minimized)
            .map(|entry| &entry.item)
    }

    /// Cycle visible windows in stacking order without restoring minimized ones.
    /// Forward moves the topmost window behind the other visible windows;
    /// reverse brings the bottommost visible window to the top.
    /// Minimized entries stay in their slots and keep their restore order.
    pub fn cycle_visible(&mut self, reverse: bool) -> bool {
        let slots: Vec<usize> = self
            .entries
            .iter()
            .enumerate()
            .filter_map(|(index, entry)| (entry.workspace == self.active_workspace && !entry.minimized).then_some(index))
            .collect();
        if slots.len() < 2 {
            return false;
        }
        if reverse {
            for pair in slots.windows(2) {
                self.entries.swap(pair[0], pair[1]);
            }
        } else {
            for pair in slots.windows(2).rev() {
                self.entries.swap(pair[0], pair[1]);
            }
        }
        true
    }

    /// Hide the currently visible windows, or restore only those still owned
    /// by the previous desktop action. Keep the stack order on restore, so
    /// a window opened or explicitly raised meanwhile stays above them.
    pub fn toggle_desktop(&mut self) -> DesktopChange<T> {
        let batch: Vec<T> = self.desktop_hidden.iter()
            .filter(|item| self.workspace_of(item) == Some(self.active_workspace))
            .cloned().collect();
        if !batch.is_empty() {
            self.desktop_hidden.retain(|item| !batch.contains(item));
            for item in &batch {
                if let Some(index) = self.position(item) {
                    self.entries[index].minimized = false;
                }
            }
            self.minimize_order.retain(|item| !batch.contains(item));
            DesktopChange::Restored(batch)
        } else {
            let batch: Vec<T> = self.visible_bottom_to_top().cloned().collect();
            for item in &batch {
                self.minimize(item);
            }
            self.desktop_hidden.extend(batch.iter().cloned());
            DesktopChange::Hidden(batch)
        }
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
mod tests {
    use super::{DesktopChange, Stack};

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
    fn all_includes_minimized_windows() {
        let mut stack = stack_of(&[1, 2]);
        stack.minimize(&1);
        assert_eq!(stack.all().copied().collect::<Vec<_>>(), vec![1, 2]);
    }
}
