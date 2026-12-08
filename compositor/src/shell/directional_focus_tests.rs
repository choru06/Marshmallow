// SPDX-License-Identifier: GPL-3.0-or-later
//! Real Wayland clients exercise spatial keyboard navigation.
use smithay::{backend::input::KeyState, desktop::Window};
use crate::{test_support::{TestClient, TestServer}, wm::focus::FocusDirection};

fn window(server: &mut TestServer, client: &mut TestClient, location: (i32, i32)) -> Window {
    let window = server.window(client, 160, 120).window;
    server.state.space.map_element(window.clone(), location, false);
    window
}
fn shortcut(server: &mut TestServer, evdev: u32) {
    for key in [125, 56, evdev] {
        server.state.on_key((key + 8).into(), KeyState::Pressed, 0);
    }
    for key in [evdev, 56, 125] {
        server.state.on_key((key + 8).into(), KeyState::Released, 0);
    }
}
#[test]
fn directional_shortcuts_focus_neighbors_without_moving_windows() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let left = window(&mut server, &mut client, (20, 200));
    let right = window(&mut server, &mut client, (600, 200));
    let up = window(&mut server, &mut client, (320, 20));
    let down = window(&mut server, &mut client, (320, 450));
    let center = window(&mut server, &mut client, (320, 200));
    let positions: Vec<_> = [&left, &right, &up, &down, &center].into_iter()
        .map(|w| server.state.space.element_location(w)).collect();
    for (key, target) in [(35, &left), (38, &right), (37, &up), (36, &down)] {
        server.state.activate_window(&center);
        shortcut(&mut server, key);
        assert_eq!(server.state.focused_window().as_ref(), Some(target));
    }
    let after: Vec<_> = [&left, &right, &up, &down, &center].into_iter()
        .map(|w| server.state.space.element_location(w)).collect();
    assert_eq!(positions, after);
    server.roundtrip(&mut client);
    assert!(!client.data.keyboard_keys.iter().any(|(_, key, _)| [35, 36, 37, 38].contains(key)));
}
#[test]
fn directional_focus_excludes_minimized_other_workspace_and_offscreen_windows() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    server.state.switch_workspace(2);
    let hidden = window(&mut server, &mut client, (300, 200));
    server.state.switch_workspace(1);
    let minimized = window(&mut server, &mut client, (320, 200));
    server.state.minimize(&minimized);
    let offscreen = window(&mut server, &mut client, (850, 200));
    let source = window(&mut server, &mut client, (20, 200));
    assert!(server.state.directional_focus_target(FocusDirection::Right).is_none());
    shortcut(&mut server, 38);
    assert_eq!(server.state.focused_window().as_ref(), Some(&source));
    assert_eq!(server.state.stack.active_workspace(), 1);
    assert!(server.state.stack.is_minimized(&minimized));
    assert!(server.state.space.element_location(&hidden).is_none());
    assert_eq!(server.state.space.element_location(&offscreen), Some((850, 200).into()));
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_keys.iter().filter(|(_, key, _)| *key == 38).count(), 2,
        "unhandled shortcut press and release must reach the focused client");
}
#[test]
fn directional_focus_cannot_escape_fullscreen_or_lock() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let _other = window(&mut server, &mut client, (20, 200));
    let source = window(&mut server, &mut client, (320, 200));
    server.state.set_fullscreen(&source, true);
    assert!(server.state.directional_focus_target(FocusDirection::Left).is_none());
    server.state.set_fullscreen(&source, false);
    let lock = client.data.lock_manager.as_ref().unwrap().lock(&client.queue.handle(), ());
    server.roundtrip(&mut client);
    assert!(server.state.lock.is_locked());
    assert!(server.state.directional_focus_target(FocusDirection::Left).is_none());
    shortcut(&mut server, 35);
    assert!(server.state.focused_window().is_none());
    server.state.render_frame();
    server.roundtrip(&mut client);
    lock.unlock_and_destroy();
    server.roundtrip(&mut client);
    assert_eq!(server.state.focused_window().as_ref(), Some(&source));
}
