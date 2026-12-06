// SPDX-License-Identifier: GPL-3.0-or-later
//! Stacking order of toplevel windows, including minimized ones.
//!
//! The stack is the single source of truth for z-order; the Smithay `Space`
//! is re-synchronised from it after every change.

#[derive(Debug, Clone)]
struct Entry<T> {
    item: T,
    minimized: bool,
}

/// Bottom-to-top list of windows. The last visible entry is the topmost one.
#[derive(Debug, Clone)]
pub struct Stack<T> {
    entries: Vec<Entry<T>>,
    /// Minimized windows, most recently minimized last.
    minimize_order: Vec<T>,
}

impl<T> Default for Stack<T> {
    fn default() -> Self {
        Self {
            entries: Vec::new(),
            minimize_order: Vec::new(),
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

    /// Adds a new window on top. Adding a known window only raises it.
    pub fn push(&mut self, item: T) {
        if self.contains(&item) {
            self.raise(&item);
        } else {
            self.entries.push(Entry {
                item,
                minimized: false,
            });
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
        self.raise(item)
    }

    /// The window minimized most recently, if any.
    pub fn last_minimized(&self) -> Option<&T> {
        self.minimize_order.last()
    }

    /// The topmost window that is not minimized.
    pub fn top_visible(&self) -> Option<&T> {
        self.visible_bottom_to_top().last()
    }

    /// Visible windows from bottom to top.
    pub fn visible_bottom_to_top(&self) -> impl DoubleEndedIterator<Item = &T> {
        self.entries
            .iter()
            .filter(|entry| !entry.minimized)
            .map(|entry| &entry.item)
    }

    /// Every window, minimized or not, from bottom to top.
    pub fn all(&self) -> impl Iterator<Item = &T> {
        self.entries.iter().map(|entry| &entry.item)
    }
}

#[cfg(test)]
mod tests {
    use super::Stack;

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
    fn all_includes_minimized_windows() {
        let mut stack = stack_of(&[1, 2]);
        stack.minimize(&1);
        assert_eq!(stack.all().copied().collect::<Vec<_>>(), vec![1, 2]);
    }
}
