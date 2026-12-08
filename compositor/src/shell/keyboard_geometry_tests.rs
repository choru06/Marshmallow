// SPDX-License-Identifier: GPL-3.0-or-later
//! Exercise keyboard geometry via real xdg-shell clients and seat input.
use crate::{config::Action, test_support::TestServer, wm::keyboard_geometry::{Nudge, SizePreset}};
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
fn keyboard_nudge_moves_without_resizing_or_losing_focus() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let w = server.window(&mut client, 300, 200);
    let original = server.state.space.element_geometry(&w.window).unwrap();
    chord(&mut server, &[125, 42], 38); // Super+Shift+L
    chord(&mut server, &[125, 29, 42], 37); // Super+Ctrl+Shift+K
    let moved = server.state.space.element_geometry(&w.window).unwrap();
    assert_eq!((moved.loc.x, moved.loc.y), (original.loc.x + 32, original.loc.y - 8));
    assert_eq!(moved.size, original.size);
    assert_eq!(server.state.focused_window().as_ref(), Some(&w.window));
    server.roundtrip(&mut client);
    assert!(!client.data.keyboard_keys.iter().any(|(_, key, _)| [37, 38].contains(key)));
}

#[test]
fn keyboard_size_presets_send_configures_and_preserve_floating_state() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let w = server.window(&mut client, 300, 200);
    chord(&mut server, &[125, 29], 2); // Super+Ctrl+1
    server.roundtrip(&mut client);
    assert_eq!(client.latest_toplevel_size(&w.toplevel), Some((400, 300)));
    let buffer = server.buffer(&client, 400, 300);
    w.xdg.ack_configure(client.latest_configure(&w.xdg));
    w.xdg.set_window_geometry(0, 0, 400, 300);
    w.surface.attach(Some(&buffer), 0, 0);
    w.surface.damage_buffer(0, 0, 400, 300);
    w.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.element_geometry(&w.window).unwrap().size, (400, 300).into());
    assert!(!server.state.is_snapped(&w.window));
    assert!(server.state.can_move_floating(&w.window));
    chord(&mut server, &[125, 29], 17); // Super+Ctrl+W
    server.roundtrip(&mut client);
    assert_eq!(client.latest_toplevel_size(&w.toplevel), Some((800, 300)));
}

#[test]
fn geometry_shortcuts_do_not_change_fixed_or_modal_windows() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let w = server.window(&mut client, 300, 200);
    server.state.snap_window(&w.window, crate::wm::geometry::SnapSide::Left);
    let snapped = server.state.space.element_location(&w.window);
    assert!(server.state.keyboard_geometry_target(Action::NudgeFloating { direction: Nudge::Right, fine: false }).is_none());
    server.state.run_action(Action::PresetFloating(SizePreset::Large));
    assert!(server.state.is_snapped(&w.window));
    assert_eq!(server.state.space.element_location(&w.window), snapped);
    server.state.restore_floating(&w.window);
    server.state.toggle_overview();
    assert!(server.state.keyboard_geometry_target(Action::PresetFloating(SizePreset::Half)).is_none());
    server.state.close_overview();
    server.state.set_fullscreen(&w.window, true);
    assert!(server.state.keyboard_geometry_target(Action::PresetFloating(SizePreset::Half)).is_none());
}
