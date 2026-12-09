// SPDX-License-Identifier: GPL-3.0-or-later
//! Real xdg-shell map requests exercise the placement policy, not just math.

use crate::test_support::TestServer;

#[test]
fn smart_launches_preserve_existing_windows_and_use_empty_space() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 300, 200);
    let original = server.state.space.element_geometry(&first.window).unwrap();
    assert_eq!(original.loc, (250, 200).into());

    let second = server.window(&mut client, 300, 200);
    let next = server.state.space.element_geometry(&second.window).unwrap();
    assert!(next.loc.y + next.size.h <= original.loc.y
        || original.loc.y + original.size.h <= next.loc.y);
    assert_eq!(server.state.space.element_geometry(&first.window), Some(original));
    assert_eq!(server.state.focused_window(), Some(second.window.clone()));

    let third = server.window(&mut client, 300, 200);
    let third_geometry = server.state.space.element_geometry(&third.window).unwrap();
    assert_ne!(next.loc, third_geometry.loc);
    assert_eq!(server.state.space.element_geometry(&first.window), Some(original));
    assert_eq!(server.state.space.element_geometry(&second.window), Some(next));
}

#[test]
fn dialog_opens_over_its_parent_not_the_empty_desktop() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    server.state.space.map_element(parent.window.clone(), (30, 40), false);
    let dialog = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));
    let geometry = server.state.space.element_geometry(&dialog.window).unwrap();
    assert_eq!(geometry.loc, (100, 100).into());
    assert_eq!(server.state.space.element_location(&parent.window), Some((30, 40).into()));
}

#[test]
fn minimized_and_other_workspace_windows_do_not_obstruct_launch() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 300, 200);
    server.state.minimize(&first.window);
    let second = server.window(&mut client, 300, 200);
    assert_eq!(server.state.space.element_location(&second.window), Some((250, 200).into()));
    server.state.switch_workspace(2);
    let third = server.window(&mut client, 300, 200);
    assert_eq!(server.state.space.element_location(&third.window), Some((250, 200).into()));
    assert!(server.state.space.element_location(&second.window).is_none());
}

#[test]
fn legacy_opt_out_keeps_cascade_for_new_windows() {
    let mut server = TestServer::new();
    server.state.config.smart_placement = false;
    let mut client = server.connect();
    let first = server.window(&mut client, 300, 200);
    let second = server.window(&mut client, 300, 200);
    assert_eq!(server.state.space.element_location(&first.window), Some((250, 200).into()));
    assert_eq!(server.state.space.element_location(&second.window), Some((282, 232).into()));
}

#[test]
fn legacy_cascade_near_full_output_does_not_reuse_origins() {
    let mut server = TestServer::new();
    server.state.config.smart_placement = false;
    let mut client = server.connect();
    let mut opened = Vec::new();
    for _ in 0..6 {
        let mapped = server.window(&mut client, 790, 590);
        let location = server.state.space.element_location(&mapped.window).unwrap();
        assert!(location.x >= 0 && location.x <= 10 && location.y >= 0 && location.y <= 10);
        for (window, previous) in &opened {
            assert_ne!(location, *previous);
            assert_eq!(server.state.space.element_location(window), Some(*previous));
        }
        opened.push((mapped.window, location));
    }
}

#[test]
fn changing_placement_policy_does_not_move_open_windows() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 300, 200);
    let original = server.state.space.element_location(&first.window);
    server.state.config.smart_placement = false;
    let second = server.window(&mut client, 300, 200);
    let second_location = server.state.space.element_location(&second.window);
    server.state.config.smart_placement = true;
    let third = server.window(&mut client, 300, 200);
    assert_eq!(server.state.space.element_location(&first.window), original);
    assert_eq!(server.state.space.element_location(&second.window), second_location);
    assert_ne!(server.state.space.element_location(&third.window), second_location);
}
