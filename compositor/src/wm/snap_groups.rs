// SPDX-License-Identifier: GPL-3.0-or-later
//! In-memory snap groups, independent of the stack and Wayland lifetimes.
use std::hash::Hash;

use super::{
    snap_assist::{overlaps, Rect},
    stack::{Stack, WORKSPACE_COUNT},
};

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
    /// Borrow the stable group inventory without repeated member searches.
    pub(crate) fn iter(&self) -> impl ExactSizeIterator<Item = &Group<T>> {
        self.groups.iter()
    }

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

    pub fn can_create(&self, workspace: u8, members: &[T]) -> bool {
        (1..=WORKSPACE_COUNT).contains(&workspace)
            && (2..=MAX_MEMBERS).contains(&members.len())
            && self.groups.len() < MAX_GROUPS
            && members.iter().enumerate().all(|(index, item)| {
                !members[..index].contains(item) && self.group_of(item).is_none()
            })
    }

    /// Create an independent group without taking members from another group.
    pub fn create(&mut self, workspace: u8, members: Vec<T>) -> bool {
        if !self.can_create(workspace, &members) {
            return false;
        }
        self.groups.push(Group {
            workspace,
            members,
            hidden: Vec::new(),
            hidden_stamp: 0,
        });
        true
    }

    /// Find the active group only if the stack can relocate all its members.
    pub fn movable_group(&self, stack: &Stack<T>, anchor: &T, destination: u8) -> Option<&Group<T>>
    where T: Hash
    {
        let group = self.group_of(anchor)?;
        (group.workspace == stack.active_workspace()
            && stack.is_visible(anchor)
            && stack.can_move_batch_to_workspace(&group.members, group.workspace, destination))
        .then_some(group)
    }

    /// Change both workspace records before the caller publishes any updates.
    /// The owned restore batch and its timestamp travel with the group.
    pub fn move_with_stack(
        &mut self,
        stack: &mut Stack<T>,
        anchor: &T,
        destination: u8,
    ) -> bool
    where T: Hash
    {
        let source = stack.active_workspace();
        if !stack.is_visible(anchor) {
            return false;
        }
        let Some(group) = self.groups.iter_mut().find(|group| {
            group.workspace == source && group.members.contains(anchor)
        }) else {
            return false;
        };
        if !stack.move_batch_to_workspace(&group.members, source, destination) {
            return false;
        }
        group.workspace = destination;
        true
    }

    /// Explicitly relocate a group from any workspace, including a hidden
    /// anchor. Validation precedes all mutation; the restore batch and its
    /// timestamp travel with the group without changing the active workspace.
    pub fn relocate_with_stack(
        &mut self,
        stack: &mut Stack<T>,
        anchor: &T,
        source: u8,
        destination: u8,
    ) -> bool
    where T: Hash
    {
        let Some(group) = self.groups.iter_mut().find(|group| {
            group.workspace == source && group.members.contains(anchor)
        }) else {
            return false;
        };
        if !stack.move_batch_to_workspace(&group.members, source, destination) {
            return false;
        }
        group.workspace = destination;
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

/// A corner has zero shared length. Widen edge arithmetic for signed origins.
fn shares_edge(a: Rect, b: Rect) -> bool {
    if a.size.w <= 0 || a.size.h <= 0 || b.size.w <= 0 || b.size.h <= 0 {
        return false;
    }
    let (ax, ay) = (i64::from(a.loc.x), i64::from(a.loc.y));
    let (bx, by) = (i64::from(b.loc.x), i64::from(b.loc.y));
    let (ar, ab) = (ax + i64::from(a.size.w), ay + i64::from(a.size.h));
    let (br, bb) = (bx + i64::from(b.size.w), by + i64::from(b.size.h));
    ((ar == bx || br == ax) && ay < bb && by < ab)
        || ((ab == by || bb == ay) && ax < br && bx < ar)
}

/// Grow from the focused snap. Try the topmost eligible window first on each
/// pass, since a newly connected neighbor can make another window eligible.
pub fn connected_members<T: Clone + Eq>(anchor: &T, candidates: &[(&T, Rect)]) -> Vec<T> {
    let Some(seed) = candidates.iter().position(|(item, _)| *item == anchor) else {
        return Vec::new();
    };
    // Each candidate's eligibility changes monotonically as the group grows:
    // touching any chosen rectangle connects it, overlapping any chosen
    // rectangle (or sharing its identity) permanently excludes it.
    // Cache the evaluated prefix; candidates below the first eligible row
    // need not be visited until a later pass.
    let mut status = vec![(0usize, false, false); candidates.len()];
    let mut chosen = vec![seed];
    while chosen.len() < MAX_MEMBERS {
        let next = candidates.iter().zip(&mut status).position(
            |((item, rect), (checked, connected, blocked))| {
                if *blocked {
                    return false;
                }
                for &member in &chosen[*checked..] {
                    let (selected, geometry) = candidates[member];
                    if *item == selected || overlaps(geometry, *rect) {
                        *blocked = true;
                        return false;
                    }
                    if !*connected {
                        *connected = shares_edge(geometry, *rect);
                    }
                }
                *checked = chosen.len();
                *connected
            },
        );
        // First eligible index is still the topmost candidate, including one
        // that only became connected through the most recent addition.
        let Some(index) = next else { break; };
        chosen.push(index);
    }
    if chosen.len() < 2 {
        return Vec::new();
    }
    chosen.into_iter().map(|index| (*candidates[index].0).clone()).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn non_relocation_operations_accept_non_hashable_handles() {
        #[derive(Clone, PartialEq, Eq)]
        struct Handle(u32);

        let mut groups = Groups::default();
        assert!(groups.create(1, vec![Handle(1), Handle(2)]));
        assert!(groups.link(1, &Handle(1), &Handle(3)));
        groups.detach(&Handle(2));
        assert_eq!(groups.group_of(&Handle(1)).unwrap().members.len(), 2);
    }

    #[test]
    fn group_relocation_reunites_parent_below_its_destination_transient() {
        let mut stack = Stack::default();
        for item in [1, 2, 3] {
            stack.push(item);
        }
        assert!(stack.set_parent(&2, Some(&1)));
        assert!(stack.move_to_workspace(&2, 2));
        let mut groups = Groups::default();
        assert!(groups.create(1, vec![1, 3]));
        assert!(groups.movable_group(&stack, &1, 2).is_some());
        assert!(groups.move_with_stack(&mut stack, &1, 2));
        assert_eq!(groups.group_of(&1).unwrap().workspace, 2);
        assert!(stack.switch_workspace(2));
        assert_eq!(stack.visible_bottom_to_top().copied().collect::<Vec<_>>(), [1, 2, 3]);
        assert_eq!(stack.ancestors(&2).copied().collect::<Vec<_>>(), [1]);
    }

    #[test]
    fn manual_group_prefers_topmost_neighbors_and_rejects_corner_only_contact() {
        let rect = |x, y, width, height| Rect::new((x, y).into(), (width, height).into());
        let candidates = [
            (&4, rect(20, 60, 20, 20)), // Touches the bottom neighbor at its corner.
            (&2, rect(0, 0, 20, 30)),   // Topmost of two overlapping neighbors.
            (&3, rect(0, 0, 20, 60)),   // Overlaps 2 and would exclude 5 if chosen.
            (&5, rect(0, 30, 20, 30)),
            (&1, rect(-20, 0, 20, 30)),
        ];
        assert_eq!(connected_members(&1, &candidates), vec![1, 2, 5]);
        assert!(connected_members(&4, &candidates).is_empty());
        assert!(connected_members(&99, &candidates).is_empty());
    }

    fn reference_connected_members<T: Clone + Eq>(anchor: &T, candidates: &[(&T, Rect)]) -> Vec<T> {
        let Some(seed) = candidates.iter().find(|(item, _)| *item == anchor) else {
            return Vec::new();
        };
        let mut chosen = vec![seed];
        while chosen.len() < MAX_MEMBERS {
            let next = candidates.iter().find(|(item, rect)| {
                !chosen.iter().any(|(other, _)| other == item)
                    && chosen.iter().any(|(_, other)| shares_edge(*other, *rect))
                    && !chosen.iter().any(|(_, other)| overlaps(*other, *rect))
            });
            let Some(next) = next else { break };
            chosen.push(next);
        }
        if chosen.len() < 2 {
            return Vec::new();
        }
        chosen.into_iter().map(|(item, _)| (*item).clone()).collect()
    }

    #[test]
    fn incremental_connectivity_matches_previous_selection_order() {
        let rect = |x, y, width, height| Rect::new((x, y).into(), (width, height).into());
        let ids: Vec<_> = (0..40).collect();
        let mut seed = 0x31b9_514du32;
        let mut random = |n: u32| {
            seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
            (seed % n) as i32
        };
        for case in 0..1000 {
            let mut candidates = Vec::new();
            let count = 1 + random(100);
            for index in 0..count {
                // Duplicate identities, overlapping rectangles, zero-size
                // geometry, negative coordinates, and many disconnected rows.
                let item = &ids[if index == 0 { 0 } else { random(40) as usize }];
                candidates.push((item, rect(
                    (random(13) - 6) * 10, (random(13) - 6) * 10,
                    random(5) * 10, random(5) * 10)));
            }
            assert_eq!(connected_members(&0, &candidates),
                reference_connected_members(&0, &candidates), "case {case}");
        }
        // More than MAX_MEMBERS with the next connected row near the end.
        let candidates: Vec<_> = ids.iter().rev().map(|id| {
            (id, rect(*id * 10, -20, 10, 20))
        }).collect();
        assert_eq!(connected_members(&0, &candidates), (0..32).collect::<Vec<_>>());
        assert_eq!(connected_members(&0, &candidates), reference_connected_members(&0, &candidates));
    }

    #[test]
    fn manual_create_rejects_existing_or_duplicate_members() {
        let mut groups = Groups::default();
        assert!(groups.link(1, &1, &2));
        assert!(!groups.create(1, vec![3, 3]));
        assert!(!groups.create(1, vec![3, 2]));
        assert!(!groups.create(0, vec![3, 4]));
        assert_eq!(groups.group_of(&2).unwrap().members, vec![1, 2]);
        assert!(groups.group_of(&3).is_none());
        assert!(groups.create(1, vec![3, 4]));
    }

    #[test]
    fn stale_group_move_leaves_stack_and_restore_batch_on_the_source() {
        let mut stack = Stack::default();
        let mut groups = Groups::default();
        for item in 1..=3 {
            stack.push(item);
        }
        assert!(groups.create(1, vec![1, 2, 3]));
        assert!(stack.minimize(&2));
        groups.record_hidden(&1, &[2]);

        assert!(stack.move_to_workspace(&3, 2));
        assert!(groups.movable_group(&stack, &1, 3).is_none());
        assert!(!groups.move_with_stack(&mut stack, &1, 3));
        assert_eq!(stack.workspace_of(&1), Some(1));
        assert_eq!(stack.workspace_of(&2), Some(1));
        assert_eq!(stack.workspace_of(&3), Some(2));
        assert_eq!(groups.group_of(&1).unwrap().workspace, 1);
        assert!(!groups.has_hidden(3));
        assert_eq!(groups.take_latest_hidden(1), vec![2]);
    }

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
    fn r(x:i32,y:i32,w:i32,h:i32)->Rect { Rect::new((x,y).into(),(w,h).into()) }

    #[test]
    fn manual_group_connects_edges_not_corners_or_overlapping_regions() {
        let candidates=vec![(&1,r(-20,40,500,700)),(&2,r(480,40,300,350)),
            (&3,r(480,390,300,350)),(&4,r(780,740,100,100)),
            (&5,r(470,40,310,700)),(&6,r(900,40,100,100))];
        assert_eq!(connected_members(&1,&candidates),vec![1,2,3]);
        assert!(connected_members(&6,&candidates).is_empty());
        assert!(connected_members(&99,&candidates).is_empty());
        assert!(!shares_edge(r(0,0,100,100),r(100,100,100,100)));
        assert!(shares_edge(r(0,0,100,100),r(100,30,100,100)));
    }

    #[test]
    fn manual_group_creation_and_relocation_preserve_hidden_batch() {
        let mut groups=Groups::default();
        assert!(!groups.create(1,vec![1,1]));
        assert!(!groups.create(0,vec![1,2]));
        assert!(groups.create(1,vec![1,2,3]));
        assert!(!groups.create(1,vec![3,4]));
        let mut stack=Stack::default();
        for item in 1..=4 { stack.push(item); }
        assert!(stack.minimize(&2));
        groups.record_hidden(&1,&[2]);
        assert!(!groups.relocate_with_stack(&mut stack,&1,2,3));
        assert!(!groups.relocate_with_stack(&mut stack,&1,1,10));
        // Simulate a stale membership: one member has already moved.
        assert!(stack.move_to_workspace(&3,2));
        assert!(!groups.relocate_with_stack(&mut stack,&1,1,3));
        assert_eq!(stack.workspace_of(&1),Some(1));
        assert_eq!(groups.group_of(&1).unwrap().workspace,1);
        assert!(stack.move_to_workspace(&3,1));
        assert!(groups.relocate_with_stack(&mut stack,&1,1,3));
        assert!(!groups.has_hidden(1));
        assert_eq!(groups.group_of(&3).unwrap().workspace,3);
        assert_eq!(stack.active_workspace(),1);
        assert_eq!(stack.visible_bottom_to_top().copied().collect::<Vec<_>>(),vec![4]);
        assert!(stack.switch_workspace(3));
        assert_eq!(stack.visible_bottom_to_top().copied().collect::<Vec<_>>(),vec![1,3]);
        assert!(stack.is_minimized(&2));
        assert_eq!(groups.take_latest_hidden(3),vec![2]);
        assert!(stack.restore(&2));
        assert_eq!(stack.visible_bottom_to_top().copied().collect::<Vec<_>>(),vec![1,3,2]);
    }

    #[test]
    fn move_from_inactive_space_to_active_and_between_inactive_spaces() {
        let mut stack=Stack::default();
        for item in 1..=4 { stack.push(item); }
        assert!(stack.minimize(&2));
        let mut groups=Groups::default();
        assert!(groups.create(1,vec![1,2,3]));
        groups.record_hidden(&1,&[2]);
        assert!(groups.relocate_with_stack(&mut stack,&1,1,3));
        assert!(groups.relocate_with_stack(&mut stack,&2,3,4));
        assert_eq!(stack.active_workspace(),1);
        assert_eq!(stack.visible_bottom_to_top().copied().collect::<Vec<_>>(),vec![4]);
        assert!(groups.relocate_with_stack(&mut stack,&2,4,1));
        assert_eq!(stack.active_workspace(),1);
        assert_eq!(stack.visible_bottom_to_top().copied().collect::<Vec<_>>(),vec![4,1,3]);
        assert!(stack.is_minimized(&2));
        assert_eq!(groups.take_latest_hidden(1),vec![2]);
    }

    #[test]
    fn moved_group_is_removed_from_old_show_desktop_batch() {
        use super::super::stack::DesktopChange;
        let mut stack=Stack::default();
        for item in 1..=3 { stack.push(item); }
        let mut groups=Groups::default();
        assert!(groups.create(1,vec![1,2]));
        assert_eq!(stack.toggle_desktop(),DesktopChange::Hidden(vec![1,2,3]));
        assert!(stack.restore(&1));
        assert!(groups.relocate_with_stack(&mut stack,&1,1,2));
        assert_eq!(stack.toggle_desktop(),DesktopChange::Restored(vec![3]));
        assert!(stack.switch_workspace(2));
        assert!(stack.is_minimized(&2));
        assert!(!groups.has_hidden(2));
        assert_eq!(stack.visible_bottom_to_top().copied().collect::<Vec<_>>(),vec![1]);
    }

    #[test]
    fn standard_move_rejects_minimized_anchor_without_consuming_hidden_batch() {
        let mut stack = Stack::default();
        stack.push(1);
        stack.push(2);
        let mut groups = Groups::default();
        assert!(groups.create(1, vec![1, 2]));
        assert!(stack.minimize(&1));
        groups.record_hidden(&1, &[1]);

        assert!(groups.movable_group(&stack, &1, 2).is_none());
        assert!(!groups.move_with_stack(&mut stack, &1, 2));
        assert_eq!(stack.workspace_of(&1), Some(1));
        assert_eq!(stack.workspace_of(&2), Some(1));
        assert_eq!(groups.group_of(&1).unwrap().workspace, 1);
        assert_eq!(groups.take_latest_hidden(1), vec![1]);
    }

    #[test]
    fn standard_move_rejects_inactive_group_without_changing_stack() {
        let mut stack = Stack::default();
        stack.push(1);
        stack.push(2);
        let mut groups = Groups::default();
        assert!(groups.create(1, vec![1, 2]));
        assert!(stack.switch_workspace(2));

        assert!(groups.movable_group(&stack, &1, 3).is_none());
        assert!(!groups.move_with_stack(&mut stack, &1, 3));
        assert_eq!(stack.active_workspace(), 2);
        assert_eq!(stack.workspace_of(&1), Some(1));
        assert_eq!(stack.workspace_of(&2), Some(1));
        assert_eq!(groups.group_of(&1).unwrap().workspace, 1);
        assert_eq!(stack.visible_bottom_to_top().count(), 0);
    }

    #[test]
    fn explicit_relocation_preserves_hidden_batch_restore_priority() {
        let mut stack = Stack::default();
        stack.push(1);
        stack.push(2);
        let mut groups = Groups::default();
        assert!(groups.create(1, vec![1, 2]));
        assert!(stack.minimize(&2));
        groups.record_hidden(&1, &[2]);
        assert!(stack.switch_workspace(2));
        stack.push(3);
        stack.push(4);
        assert!(groups.create(2, vec![3, 4]));
        assert!(stack.minimize(&4));
        groups.record_hidden(&3, &[4]);

        assert!(groups.relocate_with_stack(&mut stack, &1, 1, 2));
        assert_eq!(stack.active_workspace(), 2);
        assert_eq!(groups.take_latest_hidden(2), vec![4]);
        assert_eq!(groups.take_latest_hidden(2), vec![2]);
        assert!(stack.is_minimized(&2));
    }

}
