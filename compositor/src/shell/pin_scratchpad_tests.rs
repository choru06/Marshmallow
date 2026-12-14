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

#[test]
fn pin_keeps_stacking_but_click_and_keyboard_go_to_the_other_client() {
    use smithay::backend::input::{ButtonState, KeyState};
    let mut server = TestServer::new();
    let mut editor = server.connect();
    let mut player = server.connect();
    let document = server.window(&mut editor, 280, 200);
    let video = server.window(&mut player, 200, 150);
    server.state.space.map_element(document.window.clone(), (32, 64), false);
    server.state.space.map_element(video.window.clone(), (240, 64), false);
    server.state.run_action(Action::TogglePin);
    assert!(server.state.stack.is_pinned(&video.window));

    // Click the exposed part of the document and type A.
    server.state.on_pointer_motion((64.0, 96.0).into(), 1);
    server.state.on_pointer_button(0x110, ButtonState::Pressed, 2);
    server.state.on_pointer_button(0x110, ButtonState::Released, 3);
    server.state.on_key(38u32.into(), KeyState::Pressed, 4);
    server.state.on_key(38u32.into(), KeyState::Released, 5);
    server.roundtrip(&mut editor);
    server.roundtrip(&mut player);

    assert_eq!(editor.data.pointer_buttons.len(), 2);
    assert_eq!(server.state.stack.top_visible(), Some(&video.window));
    assert_eq!(server.state.hit_test((260.0, 96.0).into()).unwrap().1, video.server_surface);
    assert_eq!(editor.data.keyboard_keys.iter().map(|(_, key, _)| *key).collect::<Vec<_>>(), [30, 30]);
    assert!(player.data.keyboard_keys.is_empty());
    assert_eq!(editor.data.keyboard_focus, Some(document.surface));
    assert!(player.data.keyboard_focus.is_none());
}

#[test]
fn pin_does_not_steal_focus_from_new_restored_or_modal_windows() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 200, 150);
    let pin = server.window(&mut client, 180, 120);
    server.state.run_action(Action::TogglePin);
    server.state.activate_window(&first.window);
    let next = server.window(&mut client, 240, 160);
    assert_eq!(client.data.keyboard_focus, Some(next.surface.clone()));
    server.state.minimize(&next.window);
    assert_eq!(server.state.focused_window().as_ref(), Some(&first.window));
    server.state.restore(&next.window);
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_focus, Some(next.surface.clone()));

    let child = server.window_with_parent(&mut client, 120, 90, Some(&next.toplevel));
    server.state.activate_window(&next.window);
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_focus, Some(next.surface));
    let dialog = client.data.dialog_manager.as_ref().unwrap()
        .get_xdg_dialog(&child.toplevel, &client.queue.handle(), ());
    dialog.set_modal();
    server.roundtrip(&mut client);
    server.state.activate_window(&pin.window);
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_focus, Some(pin.surface));
    server.state.activate_window(&next.window);
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_focus, Some(child.surface));
    assert_eq!(server.state.stack.top_visible(), Some(&pin.window));
}

#[test]
fn alt_tab_switches_both_ways_with_a_pin_above_the_focused_window() {
    use smithay::backend::input::KeyState;
    let mut server = TestServer::new();
    let mut client = server.connect();
    let document = server.window(&mut client, 220, 160);
    let pin = server.window(&mut client, 180, 120);
    server.state.run_action(Action::TogglePin);

    for expected in [&document.surface, &pin.surface] {
        server.state.on_key(64u32.into(), KeyState::Pressed, 1); // Alt
        server.state.on_key(23u32.into(), KeyState::Pressed, 2); // Tab
        server.state.on_key(23u32.into(), KeyState::Released, 3);
        server.state.on_key(64u32.into(), KeyState::Released, 4);
        server.roundtrip(&mut client);
        assert_eq!(client.data.keyboard_focus.as_ref(), Some(expected));
        assert_eq!(server.state.stack.top_visible(), Some(&pin.window));
    }
}

#[test]
fn dismissing_a_pins_dialog_returns_focus_to_its_parent() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let _other = server.window(&mut client, 220, 160);
    let pin = server.window(&mut client, 180, 120);
    server.state.run_action(Action::TogglePin);
    let child = server.window_with_parent(&mut client, 120, 90, Some(&pin.toplevel));
    assert_eq!(client.data.keyboard_focus, Some(child.surface.clone()));

    child.surface.attach(None, 0, 0);
    child.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_focus, Some(pin.surface));
}

#[test]
fn closing_a_background_pin_dialog_keeps_the_explicitly_selected_client() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let editor = server.window(&mut client, 220, 160);
    let pin = server.window(&mut client, 180, 120);
    server.state.run_action(Action::TogglePin);
    let child = server.window_with_parent(&mut client, 120, 90, Some(&pin.toplevel));
    server.state.activate_window(&editor.window);
    child.toplevel.destroy();
    child.xdg.destroy();
    child.surface.destroy();
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_focus, Some(editor.surface));
}

#[test]
fn immediate_cycle_visits_each_visible_family_both_ways_below_a_pin() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let editor = server.window(&mut client, 220, 160);
    let hidden = server.window(&mut client, 150, 100);
    server.state.move_window_to_workspace(&hidden.window, 2);
    let browser = server.window(&mut client, 240, 160);
    let minimized = server.window(&mut client, 160, 120);
    server.state.minimize(&minimized.window);
    let pin = server.window(&mut client, 180, 120);
    server.state.run_action(Action::TogglePin);
    let child = server.window_with_parent(&mut client, 120, 90, Some(&browser.toplevel));
    let dialog = client.data.dialog_manager.as_ref().unwrap()
        .get_xdg_dialog(&child.toplevel, &client.queue.handle(), ());
    dialog.set_modal();
    server.roundtrip(&mut client);
    server.state.activate_window(&pin.window);

    for (reverse, expected) in [
        (false, [&child.surface, &editor.surface, &pin.surface]),
        (true, [&editor.surface, &child.surface, &pin.surface]),
    ] {
        for surface in expected {
            server.state.run_action(Action::CycleWindows { reverse });
            server.roundtrip(&mut client);
            assert_eq!(client.data.keyboard_focus.as_ref(), Some(surface));
            assert_eq!(server.state.stack.top_visible(), Some(&pin.window));
            assert!(server.state.switcher.is_none());
        }
    }
    assert!(server.state.stack.is_minimized(&minimized.window));
    assert!(!server.state.stack.is_visible(&hidden.window));
}

#[test]
fn same_app_cycle_alternates_with_a_pin_without_selecting_another_app() {
    use crate::config::AppWindowAction;
    let mut server = TestServer::new();
    let mut client = server.connect();
    let document = server.window(&mut client, 220, 160);
    document.toplevel.set_app_id("org.editor".into());
    let other = server.window(&mut client, 240, 180);
    other.toplevel.set_app_id("org.browser".into());
    let pin = server.window(&mut client, 180, 120);
    pin.toplevel.set_app_id("org.editor".into());
    server.roundtrip(&mut client);
    server.state.run_action(Action::TogglePin);

    for reverse in [false, true] {
        for expected in [&document.surface, &pin.surface] {
            server.state.run_action(Action::AppWindow(AppWindowAction::Cycle { reverse }));
            server.roundtrip(&mut client);
            assert_eq!(client.data.keyboard_focus.as_ref(), Some(expected));
            assert_eq!(server.state.stack.top_visible(), Some(&pin.window));
        }
    }
}

fn chord(server: &mut TestServer, keys: &[u32]) {
    use smithay::backend::input::KeyState;
    for key in keys {
        server.state.on_key((key + 8).into(), KeyState::Pressed, 0);
    }
    for key in keys.iter().rev() {
        server.state.on_key((key + 8).into(), KeyState::Released, 0);
    }
}

#[test]
fn same_app_cycle_reaches_a_dialog_inheriting_its_parents_pin() {
    let mut server = TestServer::new();
    let mut editor = server.connect();
    let mut browser = server.connect();
    let document = server.window(&mut editor, 220, 160);
    document.toplevel.set_app_id("org.editor".into());
    server.roundtrip(&mut editor);
    let pin = server.window(&mut browser, 180, 120);
    pin.toplevel.set_app_id("org.browser".into());
    server.roundtrip(&mut browser);
    server.state.run_action(Action::TogglePin);
    let child = server.window_with_parent(&mut browser, 120, 90, Some(&pin.toplevel));
    child.toplevel.set_app_id("org.editor".into());
    server.roundtrip(&mut browser);
    server.state.activate_window(&document.window);

    // Alt+grave and Alt+Shift+grave cycle by the dialog's own live app ID.
    for keys in [&[56, 41][..], &[56, 42, 41]] {
        for on_dialog in [true, false] {
            chord(&mut server, keys);
            server.roundtrip(&mut browser);
            server.roundtrip(&mut editor);
            assert_eq!(browser.data.keyboard_focus.as_ref(), on_dialog.then_some(&child.surface));
            assert_eq!(editor.data.keyboard_focus.as_ref(), (!on_dialog).then_some(&document.surface));
            assert_eq!(server.state.stack.top_visible(), Some(&child.window));
        }
    }
}

#[test]
fn move_and_follow_keeps_typing_in_the_selected_pin() {
    let mut server = TestServer::new();
    let mut destination = server.connect();
    let mut moving = server.connect();
    assert!(server.state.switch_workspace(2));
    let other = server.window(&mut destination, 220, 160);
    assert!(server.state.switch_workspace(1));
    let pin = server.window(&mut moving, 180, 120);
    server.state.run_action(Action::TogglePin);
    server.roundtrip(&mut destination);
    let last_enter = destination.data.keyboard_enter_serial;

    chord(&mut server, &[125, 42, 109]); // Super+Shift+Page_Down
    chord(&mut server, &[30]); // A
    server.roundtrip(&mut destination);
    server.roundtrip(&mut moving);
    assert_eq!(server.state.stack.active_workspace(), 2);
    assert!(server.state.stack.is_visible(&other.window));
    assert_eq!(server.state.stack.top_visible(), Some(&pin.window));
    assert!(!destination.data.keyboard_keys.iter().any(|(_, key, _)| *key == 30));
    assert_eq!(destination.data.keyboard_enter_serial, last_enter);
    assert_eq!(moving.data.keyboard_focus.as_ref(), Some(&pin.surface));
    assert_eq!(moving.data.keyboard_keys.iter().filter(|(_, key, _)| *key == 30).count(), 2);

    // Merely switching workspaces carries pins but does not select them.
    assert!(server.state.switch_workspace(1));
    assert!(server.state.switch_workspace(2));
    server.roundtrip(&mut destination);
    assert_eq!(destination.data.keyboard_focus.as_ref(), Some(&other.surface));
}
