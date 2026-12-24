// SPDX-License-Identifier: GPL-3.0-or-later
//! Exercise keyboard geometry via real xdg-shell clients and seat input.
use crate::{
    backend::headless,
    config::Action,
    test_support::{TestClient, TestServer, TestWindow},
    wm::{geometry::FloatingAnchor, keyboard_geometry::{Nudge, SizePreset}},
};
use smithay::{
    backend::input::{ButtonState, KeyState},
    output::Output,
    utils::{Logical, Point},
};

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

fn add_secondary(server: &mut TestServer) -> Output {
    let extra = headless::virtual_outputs(&server.state.output, &[((1000, 600), 60_000)]).unwrap();
    let output = extra[0].output.clone();
    server.state.add_extra_outputs(extra);
    output
}

fn unplug_with_window(origin: (i32, i32)) -> (TestServer, TestClient, TestWindow, Output) {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let home = add_secondary(&mut server);
    let window = server.window(&mut client, 200, 150);
    server.state.space.map_element(window.window.clone(), origin, false);
    server.roundtrip(&mut client);
    assert_eq!(server.state.window_output(&window.window), home);
    server.state.retire_extra_output(0);
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.outputs().count(), 1);
    assert_eq!(server.state.window_output(&window.window), server.state.output);
    assert_eq!(server.state.focused_window().as_ref(), Some(&window.window));
    (server, client, window, home)
}

fn origin(server: &TestServer, window: &TestWindow) -> Point<i32, Logical> {
    server.state.space.element_location(&window.window).unwrap()
}

fn replug(server: &mut TestServer, client: &mut TestClient, home: &Output) -> Output {
    let output = add_secondary(server);
    assert_ne!(&output, home);
    assert_eq!(output.name(), home.name());
    server.state.return_to_output(&output);
    server.state.output_layout_changed();
    server.roundtrip(client);
    output
}

#[test]
fn centering_an_evacuated_window_keeps_it_on_the_survivor_after_replug() {
    let (mut server, mut client, window, home) = unplug_with_window((1250, 250));
    assert_eq!(origin(&server, &window), (340, 250).into());
    chord(&mut server, &[125, 29], 46); // Super+Ctrl+C
    assert_eq!(origin(&server, &window), (300, 225).into());

    replug(&mut server, &mut client, &home);
    assert_eq!(origin(&server, &window), (300, 225).into());
    assert_eq!(server.state.window_output(&window.window), server.state.output);
}

#[test]
fn nudging_an_evacuated_window_keeps_it_on_the_survivor_after_replug() {
    let (mut server, mut client, window, home) = unplug_with_window((1250, 250));
    assert_eq!(origin(&server, &window), (340, 250).into());
    chord(&mut server, &[125, 42], 38); // Super+Shift+L
    assert_eq!(origin(&server, &window), (372, 250).into());

    replug(&mut server, &mut client, &home);
    assert_eq!(origin(&server, &window), (372, 250).into());
    assert_eq!(server.state.window_output(&window.window), server.state.output);
}

#[test]
fn no_op_centering_and_nudging_do_not_forget_the_disconnected_output() {
    for (at, expected, keys, key) in [
        ((1200, 225), (300, 225), [125, 29], 46), // already centered
        ((1600, 225), (600, 225), [125, 42], 38), // against the right edge
    ] {
        let (mut server, mut client, window, home) = unplug_with_window(at);
        assert_eq!(origin(&server, &window), expected.into());
        chord(&mut server, &keys, key);
        assert_eq!(origin(&server, &window), expected.into());

        let output = replug(&mut server, &mut client, &home);
        assert_eq!(origin(&server, &window), at.into());
        assert_eq!(server.state.window_output(&window.window), output);
    }
}

#[test]
fn unhandled_geometry_shortcuts_during_a_pointer_grab_do_not_forget_home() {
    let (mut server, mut client, window, home) = unplug_with_window((1250, 250));
    let evacuated = origin(&server, &window);
    server.state.on_pointer_motion((evacuated + Point::from((50, 50))).to_f64(), 1);
    server.state.on_pointer_button(0x110, ButtonState::Pressed, 2);
    assert!(server.state.seat.get_pointer().unwrap().is_grabbed());
    assert!(server.state.floating_anchor_target(FloatingAnchor::Center).is_none());
    assert!(server.state.keyboard_geometry_target(Action::NudgeFloating {
        direction: Nudge::Right, fine: false,
    }).is_none());
    chord(&mut server, &[125, 29], 46);
    chord(&mut server, &[125, 42], 38);
    assert_eq!(origin(&server, &window), evacuated);
    server.state.on_pointer_button(0x110, ButtonState::Released, 3);

    let output = replug(&mut server, &mut client, &home);
    assert_eq!(origin(&server, &window), (1250, 250).into());
    assert_eq!(server.state.window_output(&window.window), output);
}

#[test]
fn resizing_an_evacuated_window_with_a_preset_does_not_forget_home() {
    let (mut server, mut client, window, home) = unplug_with_window((1600, 225));
    assert_eq!(origin(&server, &window), (600, 225).into());
    chord(&mut server, &[125, 29], 2); // Super+Ctrl+1
    server.roundtrip(&mut client);
    assert_eq!(client.latest_toplevel_size(&window.toplevel), Some((400, 300)));
    // A size preset may clamp the origin to fit, but is not a move command.
    assert_eq!(origin(&server, &window), (400, 225).into());
    window.xdg.ack_configure(client.latest_configure(&window.xdg));
    window.xdg.set_window_geometry(0, 0, 400, 300);
    let buffer = server.buffer(&client, 400, 300);
    window.surface.attach(Some(&buffer), 0, 0);
    window.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(window.window.geometry().size, (400, 300).into());

    let output = replug(&mut server, &mut client, &home);
    assert_eq!(origin(&server, &window), (1400, 225).into());
    assert_eq!(server.state.window_output(&window.window), output);
}
