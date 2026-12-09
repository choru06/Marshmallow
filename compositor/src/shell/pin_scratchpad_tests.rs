// SPDX-License-Identifier: GPL-3.0-or-later
//! Sticky always-on-top pin and scratchpad behaviour with real clients.
use crate::{config::Action, test_support::TestServer};

#[test]
fn toggle_pin_floats_follows_workspaces_and_unpins_cleanly() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 220, 160);
    let second = server.window(&mut client, 200, 150);
    server.state.activate_window(&first.window);
    server.state.run_action(Action::TogglePin);
    assert!(super::is_window_pinned(&first.window));
    assert!(server.state.is_window_floating(&first.window));
    assert!(server.state.stack.is_pinned(&first.window));
    // Pinned stays above a window raised afterwards.
    server.state.activate_window(&second.window);
    assert_eq!(server.state.stack.top_visible(), Some(&first.window));

    assert!(server.state.switch_workspace(3));
    assert_eq!(server.state.stack.workspace_of(&first.window), Some(3));
    assert!(server.state.space.element_location(&first.window).is_some());
    assert_eq!(server.state.stack.workspace_of(&second.window), Some(1));
    assert!(server.state.space.element_location(&second.window).is_none());

    server.state.activate_window(&first.window);
    server.state.run_action(Action::TogglePin);
    assert!(!super::is_window_pinned(&first.window));
    assert!(!server.state.stack.is_pinned(&first.window));
    assert!(server.state.switch_workspace(1));
    assert_eq!(server.state.stack.workspace_of(&first.window), Some(3));
}

#[test]
fn pin_is_ignored_while_overview_is_open() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 220, 160);
    server.state.toggle_overview();
    server.state.toggle_pin_focused();
    server.state.close_overview();
    assert!(!super::is_window_pinned(&window.window));
}

#[test]
fn scratchpad_hides_summons_across_workspaces_and_hides_again() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let pad = server.window(&mut client, 220, 160);
    server.state.activate_window(&pad.window);
    server.state.run_action(Action::MoveToScratchpad);
    assert!(super::is_window_scratchpad(&pad.window));
    assert!(server.state.stack.is_minimized(&pad.window));
    assert!(!super::is_window_pinned(&pad.window));
    assert!(server.state.space.element_location(&pad.window).is_none());

    assert!(server.state.switch_workspace(4));
    server.state.run_action(Action::ToggleScratchpad);
    assert_eq!(server.state.stack.workspace_of(&pad.window), Some(4));
    assert!(server.state.stack.is_visible(&pad.window));
    assert!(server.state.space.element_location(&pad.window).is_some());
    assert_eq!(server.state.focused_window().as_ref(), Some(&pad.window));

    server.state.run_action(Action::ToggleScratchpad);
    assert!(server.state.stack.is_minimized(&pad.window));
    assert!(server.state.space.element_location(&pad.window).is_none());
}

#[test]
fn closed_scratchpad_window_is_not_summoned() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let pad = server.window(&mut client, 220, 160);
    server.state.activate_window(&pad.window);
    server.state.run_action(Action::MoveToScratchpad);
    server.state.remove_window(&pad.window);
    server.state.run_action(Action::ToggleScratchpad);
    assert!(!server.state.stack.contains(&pad.window));
    assert!(server.state.focused_window().is_none());
}
