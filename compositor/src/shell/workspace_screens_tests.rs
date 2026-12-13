// SPDX-License-Identifier: GPL-3.0-or-later
//! Every display shows its own workspace.
//!
//! Headless layout: primary 800x600 at (0, 0), second output 640x480 at
//! (800, 0).
use smithay::{
    output::Output,
    utils::{Logical, Point},
};

use crate::{
    backend::headless,
    config::Action,
    test_support::{TestServer, TestWindow},
    wm::stack::{Screen, WorkspaceTarget},
};

fn two_outputs() -> TestServer {
    let mut server = TestServer::new();
    let extra = headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)])
        .expect("second output");
    server.state.add_extra_outputs(extra);
    server
}

fn extra_output(server: &TestServer) -> Output {
    server.state.extra_outputs[0].output.clone()
}

fn screens(server: &mut TestServer) -> (Screen, Screen) {
    let primary = server.state.output.clone();
    let extra = extra_output(server);
    let primary = server.state.screen_of_output(&primary);
    let extra = server.state.screen_of_output(&extra);
    assert_ne!(primary, extra);
    (primary, extra)
}

fn place(server: &mut TestServer, window: &TestWindow, x: i32, y: i32) {
    server.state.space.map_element(window.window.clone(), (x, y), false);
    server.state.reconcile_window_screens();
}

fn shown_at(server: &TestServer, window: &TestWindow) -> Option<Point<i32, Logical>> {
    server.state.space.element_location(&window.window)
}

#[test]
fn each_display_switches_only_its_own_windows() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let (primary, extra) = screens(&mut server);
    let left = server.window(&mut client, 200, 150);
    let right = server.window(&mut client, 200, 150);
    place(&mut server, &left, 100, 100);
    place(&mut server, &right, 900, 100);
    assert_eq!(server.state.window_screen(&left.window), primary);
    assert_eq!(server.state.window_screen(&right.window), extra);

    assert!(server.state.switch_workspace_on(extra, 2));
    assert_eq!(server.state.stack.active_on(extra), 2);
    assert_eq!(server.state.stack.active_on(primary), 1);
    assert!(shown_at(&server, &right).is_none());
    assert_eq!(shown_at(&server, &left), Some((100, 100).into()));

    // The unqualified switch addresses the primary display.
    assert!(server.state.switch_workspace(2));
    assert!(shown_at(&server, &left).is_none());
    assert_eq!(server.state.stack.active_on(extra), 2);

    assert!(server.state.switch_workspace_on(extra, 1));
    assert_eq!(shown_at(&server, &right), Some((900, 100).into()));
    assert!(shown_at(&server, &left).is_none());
}

#[test]
fn workspace_shortcuts_act_on_the_display_under_the_pointer() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let (primary, extra) = screens(&mut server);
    let left = server.window(&mut client, 200, 150);
    let right = server.window(&mut client, 200, 150);
    place(&mut server, &left, 100, 100);
    place(&mut server, &right, 900, 100);

    server.pointer_motion((1000.0, 200.0).into());
    server.state.run_action(Action::SwitchWorkspace(3));
    assert_eq!(server.state.stack.active_on(extra), 3);
    assert_eq!(server.state.stack.active_on(primary), 1);
    assert!(shown_at(&server, &right).is_none());
    assert!(shown_at(&server, &left).is_some());

    server.state.run_action(Action::LastWorkspace);
    assert_eq!(server.state.stack.active_on(extra), 1);
    assert!(shown_at(&server, &right).is_some());

    server.pointer_motion((300.0, 200.0).into());
    server.state.run_action(Action::AdjacentWorkspace { next: true, move_window: false });
    assert_eq!(server.state.stack.active_on(primary), 2);
    assert_eq!(server.state.stack.active_on(extra), 1);
    assert!(shown_at(&server, &left).is_none());
    assert!(shown_at(&server, &right).is_some());
}

#[test]
fn a_window_moved_to_another_display_joins_the_workspace_it_shows() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let (primary, extra) = screens(&mut server);
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 100, 100);
    assert!(server.state.switch_workspace_on(extra, 4));

    place(&mut server, &window, 900, 100);
    assert_eq!(server.state.window_screen(&window.window), extra);
    assert_eq!(server.state.stack.workspace_of(&window.window), Some(4));
    assert_eq!(shown_at(&server, &window), Some((900, 100).into()));

    // Switching the primary display leaves the moved window alone.
    assert!(server.state.switch_workspace_on(primary, 2));
    assert_eq!(shown_at(&server, &window), Some((900, 100).into()));
    assert!(server.state.switch_workspace_on(extra, 1));
    assert!(shown_at(&server, &window).is_none());
}

#[test]
fn moving_and_following_stays_on_the_window_display() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let (primary, extra) = screens(&mut server);
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 900, 100);
    server.state.activate_window(&window.window);
    // The pointer is over the primary display; the window decides.
    server.pointer_motion((300.0, 200.0).into());
    server.state.navigate_workspace(WorkspaceTarget::Number(5), true);
    assert_eq!(server.state.stack.active_on(extra), 5);
    assert_eq!(server.state.stack.active_on(primary), 1);
    assert_eq!(server.state.stack.workspace_of(&window.window), Some(5));
    assert!(shown_at(&server, &window).is_some());
}

#[test]
fn a_new_window_opens_on_the_workspace_its_display_shows() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let (_, extra) = screens(&mut server);
    assert!(server.state.switch_workspace_on(extra, 6));
    server.pointer_motion((1000.0, 200.0).into());
    let window = server.window(&mut client, 200, 150);
    assert_eq!(server.state.window_screen(&window.window), extra);
    assert_eq!(server.state.stack.workspace_of(&window.window), Some(6));
    assert!(shown_at(&server, &window).is_some());
}
