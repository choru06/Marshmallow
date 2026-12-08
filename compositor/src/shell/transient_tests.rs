// SPDX-License-Identifier: GPL-3.0-or-later
//! Live xdg parent requests, not fabricated parent metadata.

use crate::test_support::TestServer;

#[test]
fn activating_parent_keeps_dialogs_above_it_in_stack_and_space() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));
    let other = server.window(&mut client, 200, 150);

    server.state.activate_window(&parent.window);

    let expected = [other.window, parent.window, child.window];
    assert_eq!(server.state.stack.visible_bottom_to_top().cloned().collect::<Vec<_>>(), expected);
    assert_eq!(server.state.space.elements().cloned().collect::<Vec<_>>(), expected);
}

#[test]
fn activating_dialog_raises_its_parent_with_it() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));
    let other = server.window(&mut client, 200, 150);

    server.state.activate_window(&child.window);

    assert_eq!(server.state.space.elements().cloned().collect::<Vec<_>>(),
        [other.window, parent.window, child.window]);
}

#[test]
fn mapped_parent_changes_are_applied_without_a_surface_commit() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let child = server.window(&mut client, 180, 120);
    let other = server.window(&mut client, 200, 150);
    let parent = server.window(&mut client, 320, 240);
    let original = server.state.space.element_geometry(&child.window);

    child.toplevel.set_parent(Some(&parent.toplevel));
    server.roundtrip(&mut client);

    assert_eq!(server.state.space.elements().cloned().collect::<Vec<_>>(),
        [other.window, parent.window, child.window.clone()]);
    assert_eq!(server.state.space.element_geometry(&child.window), original,
        "changing parent must not silently move an already placed window");
}

#[test]
fn clearing_parent_allows_independent_activation() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));

    child.toplevel.set_parent(None);
    server.roundtrip(&mut client);
    server.state.activate_window(&parent.window);

    assert_eq!(server.state.space.elements().cloned().collect::<Vec<_>>(),
        [child.window, parent.window]);
}

#[test]
fn unmapping_parent_reparents_nested_dialog_and_remapping_does_not_reattach_it() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let root = server.window(&mut client, 360, 280);
    let parent = server.window_with_parent(&mut client, 260, 200, Some(&root.toplevel));
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));

    parent.surface.attach(None, 0, 0);
    parent.surface.commit();
    server.roundtrip(&mut client);

    assert_eq!(child.window.toplevel().unwrap().parent(), Some(root.server_surface.clone()));
    assert!(parent.window.toplevel().unwrap().parent().is_none());
    server.state.activate_window(&root.window);
    assert_eq!(server.state.space.elements().cloned().collect::<Vec<_>>(),
        [root.window.clone(), child.window.clone()]);

    parent.surface.commit();
    server.roundtrip(&mut client);
    parent.xdg.ack_configure(client.latest_configure(&parent.xdg));
    parent.surface.attach(Some(&parent.buffer), 0, 0);
    parent.surface.damage_buffer(0, 0, 260, 200);
    parent.surface.commit();
    server.roundtrip(&mut client);
    server.state.activate_window(&parent.window);

    assert_eq!(child.window.toplevel().unwrap().parent(), Some(root.server_surface));
    assert_eq!(server.state.stack.top_visible(), Some(&parent.window));
}

#[test]
fn selecting_an_unmapped_parent_is_equivalent_to_clearing_parent() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let child = server.window(&mut client, 180, 120);
    parent.surface.attach(None, 0, 0);
    parent.surface.commit();
    server.roundtrip(&mut client);

    child.toplevel.set_parent(Some(&parent.toplevel));
    server.roundtrip(&mut client);

    assert!(child.window.toplevel().unwrap().parent().is_none());
    assert!(server.state.stack.contains(&child.window));
    assert!(!server.state.stack.contains(&parent.window));
}

#[test]
fn destroying_parent_detaches_surviving_dialog() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));

    parent.toplevel.destroy();
    parent.xdg.destroy();
    parent.surface.destroy();
    server.roundtrip(&mut client);

    assert!(child.window.toplevel().unwrap().parent().is_none());
    assert_eq!(server.state.space.elements().cloned().collect::<Vec<_>>(), [child.window]);
}

#[test]
fn transient_parent_does_not_move_a_background_window_or_restore_minimized_parent() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    server.state.minimize(&parent.window);
    assert!(server.state.switch_workspace(2));
    let child = server.window(&mut client, 180, 120);

    child.toplevel.set_parent(Some(&parent.toplevel));
    server.roundtrip(&mut client);

    assert_eq!(server.state.stack.workspace_of(&child.window), Some(2));
    assert_eq!(server.state.stack.workspace_of(&parent.window), Some(1));
    assert!(server.state.stack.is_minimized(&parent.window));
    assert_eq!(server.state.stack.active_workspace(), 2);
    assert_eq!(server.state.space.elements().cloned().collect::<Vec<_>>(), [child.window]);
}
