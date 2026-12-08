// SPDX-License-Identifier: GPL-3.0-or-later
//! Exercise app-scoped window actions through real xdg-shell clients.
use crate::{config::{Action, AppWindowAction}, test_support::{TestClient, TestServer, TestWindow}};
use smithay::backend::input::KeyState;

fn app(server: &mut TestServer, client: &mut TestClient, id: &str) -> TestWindow {
    let w = server.window(client, 240, 160);
    w.toplevel.set_app_id(id.to_owned());
    server.roundtrip(client);
    w
}

fn chord(server: &mut TestServer, modifiers: &[u32], key: u32) {
    for code in modifiers.iter().copied().chain(std::iter::once(key)) {
        server.state.on_key((code + 8).into(), KeyState::Pressed, 0);
    }
    for code in std::iter::once(key).chain(modifiers.iter().rev().copied()) {
        server.state.on_key((code + 8).into(), KeyState::Released, 0);
    }
}

#[test]
fn same_app_cycle_uses_live_exact_app_id_and_never_restores_hidden_windows() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let a = app(&mut server, &mut client, "org.editor");
    let different = app(&mut server, &mut client, "org.Editor");
    let hidden = app(&mut server, &mut client, "org.editor");
    server.state.minimize(&hidden.window);
    let b = app(&mut server, &mut client, "org.editor");
    let c = app(&mut server, &mut client, "org.editor");
    for target in [&b, &a, &c] {
        chord(&mut server, &[56], 41);
        assert_eq!(server.state.focused_window().as_ref(), Some(&target.window));
    }
    chord(&mut server, &[56, 42], 41);
    assert_eq!(server.state.focused_window().as_ref(), Some(&a.window));
    assert!(server.state.stack.is_minimized(&hidden.window));
    assert!(server.state.stack.is_visible(&different.window));
    server.roundtrip(&mut client);
    assert!(!client.data.keyboard_keys.iter().any(|(_, key, _)| *key == 41));
}

#[test]
fn switch_other_app_selects_topmost_different_identified_app() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let other = app(&mut server, &mut client, "org.browser");
    let _unknown = app(&mut server, &mut client, "");
    let _peer = app(&mut server, &mut client, "org.editor");
    let anchor = app(&mut server, &mut client, "org.editor");
    chord(&mut server, &[125, 56], 15);
    assert_eq!(server.state.focused_window().as_ref(), Some(&other.window));
    chord(&mut server, &[125, 56], 15);
    assert_eq!(server.state.focused_window().as_ref(), Some(&anchor.window));
}

#[test]
fn app_minimize_and_restore_only_local_peers_preserve_anchor_and_geometry() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    assert!(server.state.switch_workspace(2));
    let remote = app(&mut server, &mut client, "org.editor");
    server.state.minimize(&remote.window);
    assert!(server.state.switch_workspace(1));
    let other = app(&mut server, &mut client, "org.browser");
    let old = app(&mut server, &mut client, "org.editor");
    server.state.minimize(&old.window);
    let a = app(&mut server, &mut client, "org.editor");
    let b = app(&mut server, &mut client, "org.editor");
    let anchor = app(&mut server, &mut client, "org.editor");
    let rect = server.state.space.element_geometry(&a.window);
    server.state.run_action(Action::AppWindow(AppWindowAction::MinimizePeers));
    assert!(server.state.stack.is_minimized(&a.window));
    assert!(server.state.stack.is_minimized(&b.window));
    assert!(server.state.stack.is_visible(&other.window));
    assert_eq!(server.state.focused_window().as_ref(), Some(&anchor.window));
    server.state.run_action(Action::AppWindow(AppWindowAction::RestoreRecent));
    assert_eq!(server.state.focused_window().as_ref(), Some(&b.window));
    assert!(server.state.stack.is_minimized(&a.window));
    server.state.run_action(Action::AppWindow(AppWindowAction::RestoreAll));
    assert!(server.state.stack.is_visible(&old.window));
    assert!(server.state.stack.is_visible(&a.window));
    assert!(server.state.stack.is_minimized(&remote.window));
    assert_eq!(server.state.space.element_geometry(&a.window), rect);
    assert_eq!(server.state.focused_window().as_ref(), Some(&b.window));
}

#[test]
fn unknown_app_and_modal_states_do_not_consume_app_actions() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let _unknown = app(&mut server, &mut client, "");
    let anchor = app(&mut server, &mut client, "");
    assert!(!server.state.can_app_window_action(AppWindowAction::Cycle { reverse: false }));
    chord(&mut server, &[56], 41);
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_keys.iter().filter(|(_, key, _)| *key == 41).count(), 2);
    anchor.toplevel.set_app_id("org.editor".into());
    server.roundtrip(&mut client);
    let _peer = app(&mut server, &mut client, "org.editor");
    server.state.toggle_overview();
    assert!(!server.state.can_app_window_action(AppWindowAction::MinimizePeers));
    server.state.close_overview();
    let lock = client.data.lock_manager.as_ref().unwrap().lock(&client.queue.handle(), ());
    server.roundtrip(&mut client);
    assert!(!server.state.can_app_window_action(AppWindowAction::MinimizePeers));
    server.state.render_frame();
    server.roundtrip(&mut client);
    lock.unlock_and_destroy();
    server.roundtrip(&mut client);
    assert!(server.state.can_app_window_action(AppWindowAction::MinimizePeers));
}

#[test]
fn space_reconciliation_preserves_stack_focus_geometry_and_hidden_membership() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let a = app(&mut server, &mut client, "org.editor");
    let b = app(&mut server, &mut client, "org.browser");
    let c = app(&mut server, &mut client, "org.editor");
    let hidden = app(&mut server, &mut client, "org.editor");
    server.state.minimize(&hidden.window);
    assert!(server.state.switch_workspace(2));
    let remote = app(&mut server, &mut client, "org.editor");
    assert!(server.state.switch_workspace(1));
    let geometry = server.state.space.element_geometry(&b.window);
    for action in [AppWindowAction::Cycle { reverse: true }, AppWindowAction::Cycle { reverse: false }] {
        server.state.activate_window(&a.window);
        server.state.run_action(Action::AppWindow(action));
        assert!(server.state.space.elements().eq(server.state.stack.visible_bottom_to_top()));
        assert_eq!(server.state.focused_window().as_ref(), Some(&c.window));
        assert_eq!(server.state.space.element_geometry(&b.window), geometry);
        assert!(server.state.space.element_location(&hidden.window).is_none());
        assert!(server.state.space.element_location(&remote.window).is_none());
    }
    server.state.cycle_windows(false);
    assert!(server.state.space.elements().eq(server.state.stack.visible_bottom_to_top()));
    server.state.cycle_windows(true);
    assert!(server.state.space.elements().eq(server.state.stack.visible_bottom_to_top()));
    assert_eq!(server.state.focused_window().as_ref(), Some(&c.window));
    server.roundtrip(&mut client);
}
