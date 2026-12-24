// SPDX-License-Identifier: GPL-3.0-or-later
//! Transient windows must stay above their ancestors through every stack edit.

use super::Stack;

fn stack(items: &[u32], parents: &[(u32, u32)]) -> Stack<u32> {
    let mut stack = Stack::default();
    for &item in items {
        stack.push(item);
    }
    for &(child, parent) in parents {
        assert!(stack.set_parent(&child, Some(&parent)));
    }
    stack
}

#[test]
fn raising_parent_keeps_nested_dialogs_above_it() {
    let mut stack = stack(&[1, 2, 3, 4, 5, 6], &[(3, 2), (4, 3), (5, 2)]);
    assert!(stack.raise(&2));
    assert_eq!(stack.all().copied().collect::<Vec<_>>(), [1, 6, 2, 3, 4, 5]);
}

#[test]
fn raising_dialog_promotes_ancestors_and_its_branch() {
    let mut stack = stack(&[1, 2, 3, 4, 5], &[(2, 1), (3, 2), (4, 1)]);
    assert!(stack.raise(&2));
    assert_eq!(stack.all().copied().collect::<Vec<_>>(), [5, 1, 4, 2, 3]);
}

#[test]
fn changing_parent_repairs_order_without_waiting_for_activation() {
    let mut stack = stack(&[1, 2, 3], &[]);
    assert!(stack.set_parent(&1, Some(&3)));
    assert_eq!(stack.all().copied().collect::<Vec<_>>(), [2, 3, 1]);
}

#[test]
fn clearing_parent_restores_independent_raising() {
    let mut stack = stack(&[1, 2, 3], &[(2, 1)]);
    assert!(stack.set_parent(&2, None));
    stack.raise(&1);
    assert_eq!(stack.all().copied().collect::<Vec<_>>(), [2, 3, 1]);
}

#[test]
fn cycles_and_unknown_parents_do_not_corrupt_existing_relationships() {
    let mut stack = stack(&[1, 2, 3], &[(2, 1), (3, 2)]);
    assert!(!stack.set_parent(&1, Some(&3)));
    assert!(!stack.set_parent(&2, Some(&2)));
    assert!(!stack.set_parent(&2, Some(&99)));
    assert!(!stack.set_parent(&99, Some(&1)));
    stack.raise(&1);
    assert_eq!(stack.all().copied().collect::<Vec<_>>(), [1, 2, 3]);
}

#[test]
fn removing_parent_reparents_children_to_the_surviving_ancestor() {
    let mut stack = stack(&[1, 2, 3, 4], &[(2, 1), (3, 2)]);
    assert!(stack.remove(&2));
    stack.raise(&1);
    assert_eq!(stack.all().copied().collect::<Vec<_>>(), [4, 1, 3]);
}

#[test]
fn removing_parent_on_another_workspace_restores_local_ancestor_order() {
    let mut stack = stack(&[1, 2, 3], &[(2, 1), (3, 2)]);
    stack.move_to_workspace(&2, 2);
    stack.raise(&1);
    assert_eq!(
        stack.visible_bottom_to_top().copied().collect::<Vec<_>>(),
        [3, 1]
    );

    assert!(stack.remove(&2));

    assert_eq!(
        stack.visible_bottom_to_top().copied().collect::<Vec<_>>(),
        [1, 3]
    );
    assert_eq!(stack.ancestors(&3).copied().collect::<Vec<_>>(), [1]);
}

#[test]
fn readding_removed_parent_does_not_restore_old_relationship() {
    let mut stack = stack(&[1, 2, 3], &[(2, 1)]);
    stack.remove(&1);
    stack.push(1);
    stack.raise(&2);
    assert_eq!(stack.all().copied().collect::<Vec<_>>(), [3, 1, 2]);
    stack.raise(&1);
    assert_eq!(stack.all().copied().collect::<Vec<_>>(), [3, 2, 1]);
}

#[test]
fn cycling_families_does_not_get_stuck_on_parent_child_pairs() {
    let mut stack = stack(&[1, 2, 3], &[(2, 1)]);
    for _ in 0..3 {
        assert!(stack.cycle_visible(false));
        assert_eq!(stack.all().copied().collect::<Vec<_>>(), [3, 1, 2]);
        assert!(stack.cycle_visible(false));
        assert_eq!(stack.all().copied().collect::<Vec<_>>(), [1, 2, 3]);
    }
    assert!(stack.cycle_visible(true));
    assert_eq!(stack.all().copied().collect::<Vec<_>>(), [3, 1, 2]);
}

#[test]
fn one_family_does_not_consume_a_window_cycle() {
    let mut stack = stack(&[1, 2, 3], &[(2, 1), (3, 2)]);
    assert!(!stack.cycle_visible(false));
    assert!(!stack.cycle_visible(true));
}

#[test]
fn raising_or_cycling_does_not_restore_minimized_relatives() {
    let mut stack = stack(&[1, 2, 3], &[(2, 1)]);
    stack.minimize(&2);
    stack.raise(&1);
    assert!(stack.is_minimized(&2));
    assert_eq!(stack.last_minimized(), Some(&2));
    assert_eq!(
        stack.visible_bottom_to_top().copied().collect::<Vec<_>>(),
        [3, 1]
    );
    assert!(stack.cycle_visible(false));
    assert_eq!(
        stack.visible_bottom_to_top().copied().collect::<Vec<_>>(),
        [1, 3]
    );
}

#[test]
fn relocation_preserves_membership_and_reconciles_when_reunited() {
    let mut stack = stack(&[1, 2, 3], &[(2, 1)]);
    assert!(stack.move_to_workspace(&2, 2));
    stack.raise(&1);
    assert_eq!(stack.workspace_of(&2), Some(2));
    assert_eq!(
        stack.visible_bottom_to_top().copied().collect::<Vec<_>>(),
        [3, 1]
    );
    assert!(stack.move_to_workspace(&1, 2));
    stack.switch_workspace(2);
    assert_eq!(
        stack.visible_bottom_to_top().copied().collect::<Vec<_>>(),
        [1, 2]
    );
}

#[test]
fn restoring_parent_keeps_independently_visible_dialog_above_it() {
    let mut stack = stack(&[1, 2, 3], &[(2, 1)]);
    stack.minimize(&1);
    assert!(stack.restore(&1));
    assert_eq!(stack.all().copied().collect::<Vec<_>>(), [3, 1, 2]);
}

#[test]
fn fullscreen_subtree_excludes_unrelated_windows_and_hidden_ancestor_branches() {
    let mut stack = stack(&[1, 2, 3, 4, 5], &[(2, 1), (3, 2), (5, 1)]);
    assert_eq!(stack.visible_transient_tree(&1), [&1, &2, &3, &5]);
    stack.minimize(&2);
    assert_eq!(stack.visible_transient_tree(&1), [&1, &5]);
    stack.move_to_workspace(&5, 2);
    assert_eq!(stack.visible_transient_tree(&1), [&1]);
    stack.minimize(&1);
    assert!(stack.visible_transient_tree(&1).is_empty());
}

#[test]
fn every_small_stack_permutation_preserves_ancestry_and_membership_through_edits() {
    fn assert_order(stack: &Stack<u32>) {
        let order: Vec<_> = stack.all().copied().collect();
        let mut members = order.clone();
        members.sort_unstable();
        assert_eq!(members, [1, 2, 3, 4, 5]);
        for (child, parent) in [(2, 1), (3, 2), (5, 4)] {
            if stack.workspace_of(&child) == stack.workspace_of(&parent) {
                assert!(
                    order.iter().position(|item| *item == parent)
                        < order.iter().position(|item| *item == child)
                );
            }
        }
    }
    fn visit(items: &mut [u32], at: usize) {
        if at == items.len() {
            let mut stack = stack(items, &[(2, 1), (3, 2), (5, 4)]);
            for item in 1..=5 {
                stack.raise(&item);
                assert_order(&stack);
                stack.cycle_visible(false);
                assert_order(&stack);
                stack.cycle_visible(true);
                assert_order(&stack);
                stack.minimize(&item);
                stack.cycle_visible_matching(false, |candidate| *candidate != 4);
                assert_order(&stack);
                stack.restore(&item);
                stack.move_to_workspace(&item, 2);
                assert_order(&stack);
                stack.move_to_workspace(&item, 1);
                assert_order(&stack);
            }
            return;
        }
        for next in at..items.len() {
            items.swap(at, next);
            visit(items, at + 1);
            items.swap(at, next);
        }
    }
    visit(&mut [1, 2, 3, 4, 5], 0);
}

#[test]
fn modal_target_is_the_item_without_a_modal_child() {
    let stack = stack(&[1, 2, 3], &[(2, 1)]);
    // A plain transient (not modal) does not block its parent.
    assert_eq!(stack.modal_target(&1, |_| false), 1);
    assert_eq!(stack.modal_target(&3, |_| true), 3);
    // Unknown windows resolve to themselves.
    assert_eq!(stack.modal_target(&99, |_| true), 99);
}

#[test]
fn modal_child_blocks_its_parent_and_nested_modals_chain() {
    let stack = stack(&[1, 2, 3, 4], &[(2, 1), (3, 2), (4, 1)]);
    let modal = |item: &u32| matches!(item, 2 | 3);
    assert_eq!(stack.modal_target(&1, modal), 3);
    assert_eq!(stack.modal_target(&2, modal), 3);
    assert_eq!(stack.modal_target(&3, modal), 3);
    // A non-modal sibling is not a target and is not blocked itself.
    assert_eq!(stack.modal_target(&4, modal), 4);
}

#[test]
fn modal_chain_stops_at_a_non_modal_dialog() {
    let stack = stack(&[1, 2, 3], &[(2, 1), (3, 2)]);
    let modal = |item: &u32| *item == 3;
    // 2 is an ordinary dialog: 1 stays usable, while 2 is blocked by 3.
    assert_eq!(stack.modal_target(&1, modal), 1);
    assert_eq!(stack.modal_target(&2, modal), 3);
}

#[test]
fn modal_target_prefers_the_topmost_modal_child() {
    let mut stack = stack(&[1, 2, 3], &[(2, 1), (3, 1)]);
    assert_eq!(stack.modal_target(&1, |_| true), 3);
    assert!(stack.raise(&2));
    assert_eq!(stack.modal_target(&1, |_| true), 2);
}

#[test]
fn removing_or_minimizing_modal_child_updates_blocking() {
    let mut stack = stack(&[1, 2], &[(2, 1)]);
    assert!(stack.minimize(&2));
    // A minimized modal still owns its parent's input.
    assert_eq!(stack.modal_target(&1, |_| true), 2);
    assert!(stack.remove(&2));
    assert_eq!(stack.modal_target(&1, |_| true), 1);
}

#[test]
fn modal_group_joins_a_parent_with_its_nested_modal_dialogs() {
    // 1 <- 2 (modal) <- 3 (modal), 1 <- 4 (plain), 5 alone.
    let stack = stack(&[1, 2, 3, 4, 5], &[(2, 1), (3, 2), (4, 1)]);
    let modal = |item: &u32| matches!(item, 2 | 3);
    for item in [1, 2, 3] {
        assert_eq!(stack.modal_group(&item, modal), [1, 2, 3]);
    }
    // A plain transient child and an unrelated window stay on their own.
    assert_eq!(stack.modal_group(&4, modal), [4]);
    assert_eq!(stack.modal_group(&5, modal), [5]);
    assert!(stack.modal_group(&99, modal).is_empty());
}

#[test]
fn modal_group_starts_below_a_non_modal_dialog_and_lists_bottom_to_top() {
    // 1 <- 2 (plain) <- 3 (modal), 2 <- 4 (modal).
    let mut stack = stack(&[1, 2, 3, 4], &[(2, 1), (3, 2), (4, 2)]);
    let modal = |item: &u32| matches!(item, 3 | 4);
    // 1 is not blocked by 2's dialogs and keeps its own group.
    assert_eq!(stack.modal_group(&1, modal), [1]);
    assert_eq!(stack.modal_group(&3, modal), [2, 3, 4]);
    assert!(stack.raise(&3));
    assert_eq!(stack.modal_group(&4, modal), [2, 4, 3]);
    // Membership does not depend on workspace or minimized state.
    assert!(stack.minimize(&4));
    assert!(stack.move_to_workspace(&3, 2));
    assert_eq!(stack.modal_group(&2, modal), [2, 4, 3]);
}
