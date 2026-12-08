// SPDX-License-Identifier: GPL-3.0-or-later
//! Workspace navigation with real Wayland clients and seat input.
use crate::{config::Action, test_support::TestServer, wm::stack::WorkspaceTarget};
use smithay::backend::input::KeyState;

fn chord(server: &mut TestServer, modifiers: &[u32], key: u32) {
    for code in modifiers.iter().copied().chain(std::iter::once(key)) {
        server.state.on_key((code + 8).into(), KeyState::Pressed, 0);
    }
    for code in std::iter::once(key).chain(modifiers.iter().rev().copied()) {
        server.state.on_key((code + 8).into(), KeyState::Released, 0);
    }
}

#[test]
fn workspace_history_and_occupied_navigation_work_from_the_seat() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 220, 160);
    assert!(server.state.switch_workspace(4));
    let fourth = server.window(&mut client, 200, 150);
    chord(&mut server, &[125], 41); // Super+grave
    assert_eq!(server.state.stack.active_workspace(), 1);
    assert_eq!(server.state.focused_window().as_ref(), Some(&first.window));
    chord(&mut server, &[125, 56], 109); // Super+Alt+Page_Down
    assert_eq!(server.state.stack.active_workspace(), 4);
    assert_eq!(server.state.focused_window().as_ref(), Some(&fourth.window));
    chord(&mut server, &[125, 56], 49); // Super+Alt+N
    assert_eq!(server.state.stack.active_workspace(), 5);
    assert!(server.state.focused_window().is_none());
    chord(&mut server, &[125], 41);
    assert_eq!(server.state.stack.active_workspace(), 4);
}

#[test]
fn move_and_follow_preserves_geometry_and_avoids_intermediate_source_focus() {
    let mut server = TestServer::new();
    let mut old_client = server.connect();
    let old = server.window(&mut old_client, 220, 160);
    assert!(server.state.switch_workspace(2));
    let mut target_client = server.connect();
    let existing = server.window(&mut target_client, 180, 120);
    assert!(server.state.switch_workspace(1));
    let mut moving_client = server.connect();
    let moving = server.window(&mut moving_client, 300, 200);
    server.roundtrip(&mut old_client);
    assert!(old_client.data.keyboard_focus.is_none());
    let old_serial = old_client.data.keyboard_enter_serial;
    let rect = server.state.space.element_geometry(&moving.window);
    chord(&mut server, &[125, 42], 109); // Super+Shift+Page_Down
    assert_eq!(server.state.stack.active_workspace(), 2);
    assert_eq!(server.state.stack.workspace_of(&moving.window), Some(2));
    assert_eq!(server.state.space.element_geometry(&moving.window), rect);
    assert!(server.state.space.element_location(&old.window).is_none());
    assert!(server.state.space.element_location(&existing.window).is_some());
    assert_eq!(server.state.focused_window().as_ref(), Some(&moving.window));
    server.roundtrip(&mut old_client);
    server.roundtrip(&mut moving_client);
    assert_eq!(old_client.data.keyboard_enter_serial, old_serial,
        "move and follow must not temporarily focus a window left behind");
    assert!(old_client.data.keyboard_focus.is_none());
    assert_eq!(moving_client.data.keyboard_focus.as_ref(), Some(&moving.surface));
    assert!(!moving_client.data.keyboard_keys.iter().any(|(_, key, _)| *key == 109));
}

#[test]
fn workspace_navigation_respects_lock_and_overview_and_requires_a_window_to_follow() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let w = server.window(&mut client, 220, 160);
    server.state.toggle_overview();
    assert!(server.state.workspace_navigation_target(WorkspaceTarget::Next, false).is_none());
    server.state.close_overview();
    let lock = client.data.lock_manager.as_ref().unwrap().lock(&client.queue.handle(), ());
    server.roundtrip(&mut client);
    server.state.run_action(Action::NavigateWorkspace { target: WorkspaceTarget::Next, follow: true });
    assert_eq!(server.state.stack.workspace_of(&w.window), Some(1));
    assert_eq!(server.state.stack.active_workspace(), 1);
    server.state.render_frame();
    server.roundtrip(&mut client);
    lock.unlock_and_destroy();
    server.roundtrip(&mut client);
    assert!(server.state.switch_workspace(2));
    assert!(server.state.workspace_navigation_target(WorkspaceTarget::Next, true).is_none());
    assert_eq!(server.state.workspace_navigation_target(WorkspaceTarget::Next, false), Some(3));
}
