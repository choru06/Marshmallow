// SPDX-License-Identifier: GPL-3.0-or-later
//! In-memory snap groups, independent of the stack and Wayland lifetimes.
const MAX_GROUPS: usize = 32;
const MAX_MEMBERS: usize = 32;

#[derive(Debug)]
pub struct Group<T> {
    pub workspace: u8,
    pub members: Vec<T>,
    hidden: Vec<T>,
    hidden_stamp: u64,
}

#[derive(Debug)]
pub struct Groups<T> {
    groups: Vec<Group<T>>,
    stamp: u64,
}
impl<T> Default for Groups<T> {
    fn default() -> Self {
        Self {
            groups: Vec::new(),
            stamp: 0,
        }
    }
}
impl<T: Clone + Eq> Groups<T> {
    pub fn group_of(&self, item: &T) -> Option<&Group<T>> {
        self.groups.iter().find(|g| g.members.contains(item))
    }

    /// Only an explicitly accepted assist may join a free candidate to its
    /// anchor. Never merge two existing groups or silently evict a group.
    pub fn link(&mut self, workspace: u8, anchor: &T, candidate: &T) -> bool {
        if anchor == candidate || self.group_of(candidate).is_some() {
            return false;
        }
        if let Some(group) = self.groups.iter_mut().find(|g| g.members.contains(anchor)) {
            if group.workspace != workspace || group.members.len() >= MAX_MEMBERS {
                return false;
            }
            group.members.push(candidate.clone());
            return true;
        }
        if self.groups.len() >= MAX_GROUPS {
            return false;
        }
        self.groups.push(Group {
            workspace,
            members: vec![anchor.clone(), candidate.clone()],
            hidden: Vec::new(),
            hidden_stamp: 0,
        });
        true
    }

    /// Removing or re-placing a member does not move any other window.
    /// A singleton dissolves; its hidden window stays individually minimized.
    pub fn detach(&mut self, item: &T) {
        for group in &mut self.groups {
            group.members.retain(|m| m != item);
            group.hidden.retain(|m| m != item);
        }
        self.groups.retain(|g| g.members.len() >= 2);
    }

    pub fn dissolve(&mut self, item: &T) {
        self.groups.retain(|g| !g.members.contains(item));
    }

    /// Explicit individual operations supersede group-owned minimization.
    pub fn forget_hidden(&mut self, item: &T) {
        for group in &mut self.groups {
            group.hidden.retain(|m| m != item);
        }
    }

    /// Only newly hidden members are added to the ownership batch. Repeated
    /// group minimization preserves still-owned earlier members.
    pub fn record_hidden(&mut self, anchor: &T, batch: &[T]) {
        if batch.is_empty() {
            return;
        }
        let Some(group) = self.groups.iter_mut().find(|g| g.members.contains(anchor)) else {
            return;
        };
        for item in batch {
            if group.members.contains(item) && !group.hidden.contains(item) {
                group.hidden.push(item.clone());
            }
        }
        self.stamp = self.stamp.saturating_add(1);
        group.hidden_stamp = self.stamp;
    }

    pub fn has_hidden(&self, workspace: u8) -> bool {
        self.groups
            .iter()
            .any(|g| g.workspace == workspace && !g.hidden.is_empty())
    }

    pub fn take_latest_hidden(&mut self, workspace: u8) -> Vec<T> {
        self.groups
            .iter_mut()
            .filter(|g| g.workspace == workspace && !g.hidden.is_empty())
            .max_by_key(|g| g.hidden_stamp)
            .map(|g| std::mem::take(&mut g.hidden))
            .unwrap_or_default()
    }

    /// Cycle stable group creation order, skipping entirely hidden groups.
    /// If focus is outside a group, choose the first visible group.
    pub fn next_visible(
        &self,
        workspace: u8,
        focused: Option<&T>,
        visible: impl Fn(&T) -> bool,
    ) -> Option<Vec<T>> {
        let groups: Vec<_> = self
            .groups
            .iter()
            .filter(|g| g.workspace == workspace && g.members.iter().any(&visible))
            .collect();
        if groups.is_empty() {
            return None;
        }
        let index = focused
            .and_then(|item| groups.iter().position(|g| g.members.contains(item)))
            .map_or(0, |i| (i + 1) % groups.len());
        Some(
            groups[index]
                .members
                .iter()
                .filter(|m| visible(m))
                .cloned()
                .collect(),
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn link_extends_but_never_merges_existing_groups() {
        let mut g = Groups::default();
        assert!(!g.link(1, &1, &1));
        assert!(g.link(1, &1, &2));
        assert!(g.link(1, &2, &3));
        assert!(!g.link(2, &1, &4));
        assert!(g.link(1, &4, &5));
        assert!(!g.link(1, &1, &4));
        assert_eq!(g.group_of(&3).unwrap().members, vec![1, 2, 3]);
        g.detach(&2);
        assert_eq!(g.group_of(&3).unwrap().members, vec![1, 3]);
        g.detach(&1);
        assert!(g.group_of(&3).is_none());
        g.dissolve(&4);
        assert!(g.group_of(&5).is_none());
    }
    #[test]
    fn hidden_batches_are_workspace_local_and_latest_first() {
        let mut g = Groups::default();
        g.link(1, &1, &2);
        g.link(1, &3, &4);
        g.link(2, &5, &6);
        g.record_hidden(&1, &[1, 2, 99]);
        g.record_hidden(&3, &[3]);
        g.record_hidden(&5, &[5, 6]);
        g.forget_hidden(&2);
        assert_eq!(g.take_latest_hidden(1), vec![3]);
        assert_eq!(g.take_latest_hidden(1), vec![1]);
        assert!(!g.has_hidden(1));
        assert_eq!(g.take_latest_hidden(2), vec![5, 6]);
    }
    #[test]
    fn repeat_hide_preserves_ownership_and_detach_discards_only_member() {
        let mut g = Groups::default();
        g.link(1, &1, &2);
        g.link(1, &2, &3);
        g.record_hidden(&1, &[1]);
        g.record_hidden(&2, &[2, 3]);
        g.detach(&2);
        assert_eq!(g.take_latest_hidden(1), vec![1, 3]);
        g.record_hidden(&1, &[3]);
        g.detach(&1);
        assert!(!g.has_hidden(1));
    }
    #[test]
    fn cycling_skips_other_workspaces_and_hidden_members() {
        let mut g = Groups::default();
        g.link(1, &1, &2);
        g.link(1, &3, &4);
        g.link(2, &5, &6);
        g.link(1, &7, &8);
        let visible = |m: &i32| [1, 3, 4, 5, 6].contains(m);
        assert_eq!(g.next_visible(1, None, visible), Some(vec![1]));
        assert_eq!(g.next_visible(1, Some(&1), visible), Some(vec![3, 4]));
        assert_eq!(g.next_visible(1, Some(&4), visible), Some(vec![1]));
        assert_eq!(g.next_visible(2, None, visible), Some(vec![5, 6]));
        assert_eq!(g.next_visible(3, None, visible), None);
    }
    #[test]
    fn group_hidden_batch_coexists_with_stack_desktop_and_individual_restore() {
        use crate::wm::stack::{DesktopChange, Stack};
        let mut stack = Stack::default();
        let mut g = Groups::default();
        for item in 1..=5 {
            stack.push(item);
        }
        g.link(1, &1, &2);
        g.link(1, &1, &3);
        // Member 1 was individually minimized before the group action.
        assert!(stack.minimize(&1));
        let visible: Vec<_> = stack
            .visible_bottom_to_top()
            .filter(|w| g.group_of(&2).unwrap().members.contains(w))
            .copied()
            .collect();
        assert_eq!(visible, vec![2, 3]);
        for w in &visible {
            assert!(stack.minimize(w));
        }
        g.record_hidden(&2, &visible);
        assert_eq!(stack.toggle_desktop(), DesktopChange::Hidden(vec![4, 5]));
        // Explicitly restoring 2 supersedes its group-owned hidden entry.
        g.forget_hidden(&2);
        assert!(stack.restore(&2));
        for w in g.take_latest_hidden(1) {
            assert!(stack.restore(&w));
        }
        assert!(stack.is_minimized(&1));
        assert_eq!(
            stack.visible_bottom_to_top().copied().collect::<Vec<_>>(),
            vec![2, 3]
        );
        assert_eq!(stack.toggle_desktop(), DesktopChange::Restored(vec![4, 5]));
        assert!(stack.is_minimized(&1));
        assert_eq!(
            stack.visible_bottom_to_top().copied().collect::<Vec<_>>(),
            vec![4, 5, 2, 3]
        );
    }

    #[test]
    fn capacity_does_not_evict_groups_or_members() {
        let mut g = Groups::default();
        for i in 0..MAX_GROUPS {
            assert!(g.link(1, &(i * 2), &(i * 2 + 1)));
        }
        assert!(!g.link(1, &1000, &1001));
        for i in 0..MAX_MEMBERS - 2 {
            assert!(g.link(1, &0, &(2000 + i)));
        }
        assert!(!g.link(1, &0, &3000));
        assert_eq!(g.group_of(&0).unwrap().members.len(), MAX_MEMBERS);
        assert!(g.group_of(&(MAX_GROUPS * 2 - 1)).is_some());
    }
}
