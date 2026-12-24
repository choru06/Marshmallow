// SPDX-License-Identifier: GPL-3.0-or-later
//! Parent relationships constrain stacking without imposing modality or moving
//! windows between workspaces. `modal_group` only names the windows a caller
//! moves together. Traversals are iterative for client-made chains.

use super::Stack;

impl<T: Clone + PartialEq> Stack<T> {
    /// Change a relationship between mapped windows. Reject invalid graphs
    /// before mutation, so a bad request cannot corrupt the current ordering.
    pub fn set_parent(&mut self, item: &T, parent: Option<&T>) -> bool {
        let Some(index) = self.position(item) else {
            return false;
        };
        if self.entries[index].parent.as_ref() == parent {
            return false;
        }
        if let Some(parent) = parent {
            let Some(mut ancestor) = self.position(parent) else {
                return false;
            };
            for remaining in (0..self.entries.len()).rev() {
                if ancestor == index {
                    return false;
                }
                let Some(next) = self.parent_index(ancestor) else {
                    break;
                };
                if remaining == 0 {
                    return false;
                }
                ancestor = next;
            }
        }
        self.entries[index].parent = parent.cloned();
        self.normalize_transients();
        true
    }

    fn parent_index(&self, index: usize) -> Option<usize> {
        self.entries[index]
            .parent
            .as_ref()
            .and_then(|parent| self.position(parent))
    }

    /// Live ancestors, nearest first. The bound also makes the traversal safe
    /// if a future caller accidentally introduces a malformed relationship.
    pub fn ancestors<'a>(&'a self, item: &T) -> impl Iterator<Item = &'a T> + 'a {
        let parent = self
            .position(item)
            .and_then(|index| self.parent_index(index));
        std::iter::successors(parent, move |&index| self.parent_index(index))
            .take(self.entries.len())
            .map(move |index| &self.entries[index].item)
    }

    /// The window that owns input for `item`: while `item` has a mapped modal
    /// child (xdg-dialog-v1), its topmost one, followed down nested modal
    /// dialogs. Otherwise `item` itself. Minimized and other-workspace
    /// dialogs still block their parent; the caller decides how to show them.
    pub fn modal_target(&self, item: &T, is_modal: impl Fn(&T) -> bool) -> T {
        let mut current = item.clone();
        for _ in 0..self.entries.len() {
            let child = self
                .entries
                .iter()
                .rev()
                .find(|entry| entry.parent.as_ref() == Some(&current) && is_modal(&entry.item));
            match child {
                Some(entry) => current = entry.item.clone(),
                None => break,
            }
        }
        current
    }

    /// The windows that minimize, restore and change workspace together with
    /// `item`: the window found by walking up from `item` while the current
    /// window is a modal dialog with a parent, then every modal dialog below
    /// it, nested ones included. That root comes first, the others follow in
    /// stacking order, bottom to top. Ordinary transient children are not
    /// members, so a window without modal dialogs forms a group of one. An
    /// unknown item yields an empty group.
    pub fn modal_group(&self, item: &T, is_modal: impl Fn(&T) -> bool) -> Vec<T> {
        let Some(mut root) = self.position(item) else {
            return Vec::new();
        };
        for _ in 0..self.entries.len() {
            if !is_modal(&self.entries[root].item) {
                break;
            }
            let Some(parent) = self.parent_index(root) else {
                break;
            };
            root = parent;
        }
        let mut member = vec![false; self.entries.len()];
        member[root] = true;
        let mut pending = vec![root];
        while let Some(index) = pending.pop() {
            let parent = &self.entries[index].item;
            for (child, entry) in self.entries.iter().enumerate() {
                if !member[child] && entry.parent.as_ref() == Some(parent) && is_modal(&entry.item) {
                    member[child] = true;
                    pending.push(child);
                }
            }
        }
        std::iter::once(root)
            .chain((0..self.entries.len()).filter(|&index| index != root && member[index]))
            .map(|index| self.entries[index].item.clone())
            .collect()
    }

    /// Membership is local to a workspace; a parent on another workspace must
    /// not preserve focus when a different foreground window becomes active.
    pub fn same_transient_family(&self, first: &T, second: &T) -> bool {
        self.position(first)
            .zip(self.position(second))
            .is_some_and(|(first, second)| self.family_root(first) == self.family_root(second))
    }

    /// Visible subtree, bottom to top. The stacking invariant places a parent
    /// before its child, so a single pass avoids walking every ancestor chain
    /// on each frame and pointer motion. Hidden ancestors break inheritance.
    pub fn visible_transient_tree<'a>(&'a self, root: &T) -> Vec<&'a T> {
        let mut tree = Vec::new();
        for entry in &self.entries {
            if self.on_active(entry)
                && !entry.minimized
                && (&entry.item == root
                    || entry
                        .parent
                        .as_ref()
                        .is_some_and(|parent| tree.contains(&parent)))
            {
                tree.push(&entry.item);
            }
        }
        tree
    }

    pub(super) fn raise_transient_chain(&mut self, item: &T) -> bool {
        let Some(index) = self.position(item) else {
            return false;
        };
        if !self.entries.iter().any(|entry| entry.parent.is_some()) {
            let entry = self.entries.remove(index);
            self.entries.push(entry);
            return true;
        }
        let workspace = self.entries[index].workspace;
        let mut chain = Vec::new();
        let mut current = index;
        // Stop at another workspace: raising a dialog never pulls an unrelated
        // workspace's windows out of their own stacking order.
        for _ in 0..self.entries.len() {
            chain.push(self.entries[current].item.clone());
            let Some(parent) = self.parent_index(current) else {
                break;
            };
            if self.entries[parent].workspace != workspace {
                break;
            }
            current = parent;
        }
        for item in chain.iter().rev() {
            if let Some(index) = self.position(item) {
                let entry = self.entries.remove(index);
                self.entries.push(entry);
            }
        }
        self.normalize_transients();
        true
    }

    /// Stable top-to-bottom traversal: visit children before their parent.
    /// A raise can only lift descendants, not lower the requested parent back
    /// beneath unrelated windows. An already valid order remains unchanged.
    pub(super) fn normalize_transients(&mut self) {
        if !self.entries.iter().any(|entry| entry.parent.is_some()) {
            return;
        }
        let len = self.entries.len();
        let mut children = vec![Vec::new(); len];
        let mut needs_reorder = false;
        for index in 0..len {
            if let Some(parent) = self.parent_index(index) {
                if self.entries[parent].workspace == self.entries[index].workspace {
                    children[parent].push(index);
                    needs_reorder |= parent > index;
                }
            }
        }
        if !needs_reorder {
            return;
        }

        let mut visited = vec![false; len];
        let mut order = Vec::with_capacity(len);
        let mut pending = Vec::new();
        for index in (0..len).rev() {
            pending.push((index, false));
            while let Some((index, complete)) = pending.pop() {
                if complete {
                    order.push(index);
                } else if !visited[index] {
                    visited[index] = true;
                    pending.push((index, true));
                    for &child in &children[index] {
                        pending.push((child, false));
                    }
                }
            }
        }
        let mut entries: Vec<_> = self.entries.drain(..).map(Some).collect();
        self.entries = order
            .into_iter()
            .rev()
            .filter_map(|index| entries[index].take())
            .collect();
    }

    fn family_root(&self, index: usize) -> usize {
        let workspace = self.entries[index].workspace;
        let mut root = index;
        for _ in 0..self.entries.len() {
            let Some(parent) = self.parent_index(root) else {
                break;
            };
            if self.entries[parent].workspace != workspace {
                break;
            }
            root = parent;
        }
        root
    }

    /// A pin always returns to the top after a raise, so rotating z-order
    /// can get stuck. Cycle the stable family layout slots instead. In a
    /// tie the topmost eligible member wins; hidden windows never enter.
    pub(crate) fn pinned_cycle_target(
        &self, focused: &T, reverse: bool, matches: impl Fn(&T) -> bool,
    ) -> Option<&T> {
        let order = |index| self.entries[self.family_root(index)].layout_order;
        let current = order(self.position(focused)?);
        self.entries.iter().enumerate().rev()
            .filter(|(_, entry)| self.on_active(entry) && !entry.minimized && matches(&entry.item))
            .filter_map(|(index, entry)| {
                let next = order(index);
                // Modular distance wraps at either end of the slot order.
                let distance = if reverse { next.wrapping_sub(current) } else { current.wrapping_sub(next) };
                (distance != 0).then_some((distance, &entry.item))
            })
            .min_by_key(|(distance, _)| *distance)
            .map(|(_, item)| item)
    }

    /// Rotate eligible families, not a parent below its own dialog. Other
    /// entries retain their slots, followed by the mandatory parent constraint.
    pub(super) fn cycle_transient_families(
        &mut self,
        reverse: bool,
        matches: &impl Fn(&T) -> bool,
    ) -> bool {
        let slots: Vec<_> = self
            .entries
            .iter()
            .enumerate()
            .filter_map(|(index, entry)| {
                (self.on_active(entry)
                    && !entry.minimized
                    && matches(&entry.item))
                .then_some(index)
            })
            .collect();
        let mut groups: Vec<(usize, Vec<usize>)> = Vec::new();
        for &index in &slots {
            let root = self.family_root(index);
            let mut group = groups
                .iter()
                .position(|(candidate, _)| *candidate == root)
                .map(|position| groups.remove(position))
                .unwrap_or((root, Vec::new()));
            group.1.push(index);
            // The family's topmost selected window determines its cycle order.
            groups.push(group);
        }
        if groups.len() < 2 {
            return false;
        }
        if reverse {
            groups.rotate_left(1);
        } else {
            groups.rotate_right(1);
        }
        let mut order = groups.into_iter().flat_map(|(_, members)| members);
        let mut slots = slots.into_iter().peekable();
        let mut entries: Vec<_> = self.entries.drain(..).map(Some).collect();
        for index in 0..entries.len() {
            let source = if slots.peek() == Some(&index) {
                slots.next();
                order.next().unwrap_or(index)
            } else {
                index
            };
            if let Some(entry) = entries[source].take() {
                self.entries.push(entry);
            }
        }
        self.normalize_transients();
        true
    }
}
