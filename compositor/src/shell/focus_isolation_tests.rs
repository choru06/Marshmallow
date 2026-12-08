// SPDX-License-Identifier: GPL-3.0-or-later
//! Real xdg-shell clients exercise reversible focus isolation.
use crate::test_support::TestServer;
use smithay::backend::input::KeyState;

fn shortcut(server: &mut TestServer) {
    for key in [125u32, 56, 50] {
        server.state.on_key((key + 8).into(), KeyState::Pressed, 0);
    }
    for key in [50u32, 56, 125] {
        server.state.on_key((key + 8).into(), KeyState::Released, 0);
    }
}

#[test]
fn isolation_preserves_positions_focus_and_existing_minimized_windows() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let hidden = server.window(&mut client, 200, 150);
    server.state.minimize(&hidden.window);
    let a = server.window(&mut client, 240, 160);
    let b = server.window(&mut client, 220, 150);
    let anchor = server.window(&mut client, 300, 200);
    let original: Vec<_> = [&a.window, &b.window, &anchor.window].into_iter()
        .map(|w| server.state.space.element_geometry(w)).collect();
    shortcut(&mut server);
    assert!(server.state.space.element_location(&a.window).is_none());
    assert!(server.state.space.element_location(&b.window).is_none());
    assert_eq!(server.state.focused_window().as_ref(), Some(&anchor.window));
    assert_eq!(server.state.space.element_geometry(&anchor.window), original[2]);
    shortcut(&mut server);
    let restored: Vec<_> = [&a.window, &b.window, &anchor.window].into_iter()
        .map(|w| server.state.space.element_geometry(w)).collect();
    assert_eq!(restored, original);
    assert!(server.state.stack.is_minimized(&hidden.window));
    assert_eq!(server.state.focused_window().as_ref(), Some(&anchor.window));
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&anchor.surface));
    assert!(!client.data.keyboard_keys.iter().any(|(_, key, _)| *key == 50));
}

#[test]
fn isolation_keeps_snap_and_restores_only_its_batch() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let a = server.window(&mut client, 240, 160);
    server.state.snap_window(&a.window, crate::wm::geometry::SnapSide::Left);
    let location = server.state.space.element_location(&a.window);
    let b = server.window(&mut client, 200, 160);
    shortcut(&mut server);
    assert!(server.state.stack.is_minimized(&a.window));
    assert!(server.state.is_snapped(&a.window));
    server.state.toggle_desktop();
    assert!(server.state.space.element_location(&b.window).is_none());
    server.state.toggle_desktop();
    assert!(server.state.stack.is_minimized(&a.window));
    shortcut(&mut server);
    assert!(server.state.is_snapped(&a.window));
    assert_eq!(server.state.space.element_location(&a.window), location);
    assert_eq!(server.state.focused_window().as_ref(), Some(&b.window));
}

#[test]
fn isolation_does_not_mutate_windows_while_locked_or_overview_is_open() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let a = server.window(&mut client, 240, 160);
    let _b = server.window(&mut client, 220, 150);
    server.state.toggle_overview();
    assert!(!server.state.can_toggle_focus_isolation());
    server.state.toggle_focus_isolation();
    assert!(!server.state.stack.is_minimized(&a.window));
    server.state.close_overview();
    let lock = client.data.lock_manager.as_ref().unwrap().lock(&client.queue.handle(), ());
    server.roundtrip(&mut client);
    assert!(!server.state.can_toggle_focus_isolation());
    server.state.toggle_focus_isolation();
    assert!(!server.state.stack.is_minimized(&a.window));
    server.state.render_frame();
    server.roundtrip(&mut client);
    lock.unlock_and_destroy();
    server.roundtrip(&mut client);
    shortcut(&mut server);
    assert!(server.state.stack.is_minimized(&a.window));
}
