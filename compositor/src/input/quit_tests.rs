// SPDX-License-Identifier: GPL-3.0-or-later
//! Real keyboard filtering and loop termination on disposable headless seats.

use super::*;
use crate::test_support::TestServer;
use smithay::input::keyboard::Keycode;
use std::time::Duration;

// XKB codes (evdev + 8), sent through the physical input entry point.
const SUPER: u32 = 133;
const SHIFT: u32 = 50;
const E: u32 = 26;
const CTRL: u32 = 37;
const ALT: u32 = 64;
const ESC: u32 = 9;
const TAB: u32 = 23;
const REQUEST: &[u32] = &[SUPER, SHIFT, E];
const EMERGENCY: &[u32] = &[SUPER, CTRL, ALT, ESC];

fn key(state: &mut State, code: u32, edge: KeyState) {
    state.on_key(Keycode::new(code), edge, 10);
}

fn chord(state: &mut State, keys: &[u32]) {
    for &code in keys { key(state, code, KeyState::Pressed); }
    for &code in keys.iter().rev() { key(state, code, KeyState::Released); }
}

// Calling dispatch() alone cannot observe a stop. Enter the real run loop,
// exercise the shortcut on turn one, and stop on turn two if still alive.
fn stops(server: &mut TestServer, input: impl Fn(&mut State)) -> bool {
    let mut turns = 0;
    server.event_loop.run(Duration::ZERO, &mut server.state, |state| {
        turns += 1;
        if turns == 1 { input(state); } else { state.loop_signal.stop(); }
    }).unwrap();
    assert!(server.state.suppressed_keys.is_empty());
    assert!(server.state.seat.get_keyboard().unwrap().pressed_keys().is_empty());
    turns == 1
}

#[test]
fn request_repeat_and_host_focus_loss_do_not_stop_or_leak_an_orphan_release() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let _window = server.window(&mut app, 240, 160);
    app.data.keyboard_keys.clear();
    assert!(!stops(&mut server, |state| {
        for &code in REQUEST { key(state, code, KeyState::Pressed); }
        key(state, E, KeyState::Pressed);
        assert_eq!(state.suppressed_keys, [Keycode::new(E)]);
        let held = [E, SHIFT, SUPER].map(Keycode::new);
        state.recover_host_input(&held, &[], 11);
    }));
    server.roundtrip(&mut app);
    let keys: Vec<_> = app.data.keyboard_keys.iter().map(|(_, code, _)| code + 8).collect();
    assert_eq!(keys, [SUPER, SHIFT, SHIFT, SUPER]);
}

#[test]
fn only_deliberate_emergency_or_explicit_quit_stops_the_loop_without_a_shell() {
    let mut server = TestServer::new();
    assert!(!stops(&mut server, |state| chord(state, REQUEST)));
    assert!(stops(&mut server, |state| chord(state, EMERGENCY)));
    server.state.config = crate::config::parse(
        "default_bindings = false\n[[binding]]\nkeys = \"Super+Shift+E\"\naction = \"quit\""
    ).unwrap();
    assert!(stops(&mut server, |state| chord(state, REQUEST)));
    assert!(!stops(&mut server, |state| chord(state, EMERGENCY)));
}

#[test]
fn switcher_escape_does_not_steal_an_explicit_emergency_exit() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let _first = server.window(&mut app, 240, 160);
    let _second = server.window(&mut app, 240, 160);
    // Explicitly bind this even when testing a version without this default:
    // the switcher's Escape filter used to run before the emergency binding.
    server.state.config = crate::config::parse(
        "default_bindings = true\n[[binding]]\nkeys = \"Super+Ctrl+Alt+Escape\"\naction = \"quit\""
    ).unwrap();
    assert!(stops(&mut server, |state| {
        key(state, ALT, KeyState::Pressed);
        chord(state, &[TAB]);
        assert!(state.switcher.is_some());
        chord(state, &[SUPER, CTRL, ESC]);
        key(state, ALT, KeyState::Released);
    }));
}

#[test]
fn normal_request_respects_real_shortcut_inhibition_emergency_remains_available() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = server.window(&mut app, 240, 160);
    let manager = super::layout_tests::InhibitorRegistry::default();
    let qh = app.queue.handle();
    let _registry = app.connection.display().get_registry(&qh, manager.clone());
    server.roundtrip(&mut app);
    let _inhibitor = manager.get().unwrap().inhibit_shortcuts(
        &window.surface, app.data.seat.as_ref().unwrap(), &qh, (),
    );
    server.roundtrip(&mut app);
    assert!(server.state.seat.keyboard_shortcuts_inhibited());
    app.data.keyboard_keys.clear();
    assert!(!stops(&mut server, |state| chord(state, REQUEST)));
    server.roundtrip(&mut app);
    let keys: Vec<_> = app.data.keyboard_keys.iter().map(|(_, code, _)| code + 8).collect();
    assert_eq!(keys, [SUPER, SHIFT, E, E, SHIFT, SUPER]);
    assert!(stops(&mut server, |state| chord(state, EMERGENCY)));
}

#[test]
fn lock_and_overview_allow_only_the_emergency_route() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let _window = server.window(&mut app, 240, 160);
    server.state.toggle_overview();
    assert!(server.state.overview.is_some());
    assert!(!stops(&mut server, |state| chord(state, REQUEST)));
    assert!(stops(&mut server, |state| chord(state, EMERGENCY)));
    let mut locker = server.connect();
    let _lock = locker.data.lock_manager.as_ref().unwrap().lock(&locker.queue.handle(), ());
    server.roundtrip(&mut locker);
    assert!(server.state.lock.is_locked());
    assert!(!stops(&mut server, |state| chord(state, REQUEST)));
    assert!(stops(&mut server, |state| chord(state, EMERGENCY)));
}

#[test]
fn held_escape_cannot_turn_into_an_emergency_exit_after_modifiers_change() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let _window = server.window(&mut app, 240, 160);
    app.data.keyboard_keys.clear();
    assert!(!stops(&mut server, |state| {
        key(state, ESC, KeyState::Pressed);
        chord(state, EMERGENCY); // duplicate Escape down, one physical up
    }));
    server.roundtrip(&mut app);
    let keys: Vec<_> = app.data.keyboard_keys.iter().map(|(_, code, _)| code + 8).collect();
    assert_eq!(keys, [ESC, SUPER, CTRL, ALT, ESC, ALT, CTRL, SUPER]);
}

#[test]
fn a_new_reader_grab_cannot_steal_the_release_of_an_existing_chord() {
    let mut server = TestServer::new();
    assert!(!stops(&mut server, |state| {
        for &code in REQUEST { key(state, code, KeyState::Pressed); }
        state.a11y.monitor().set_grab_all(":1.42", true).unwrap();
        key(state, E, KeyState::Pressed);
        for &code in REQUEST.iter().rev() { key(state, code, KeyState::Released); }
    }));
    assert!(stops(&mut server, |state| chord(state, EMERGENCY)));
}

#[test]
fn a_reader_starting_during_an_app_key_cannot_take_its_release_on_a_repeat() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let _window = server.window(&mut app, 240, 160);
    app.data.keyboard_keys.clear();
    assert!(!stops(&mut server, |state| {
        key(state, E, KeyState::Pressed);
        state.a11y.monitor().set_grab_all(":1.42", true).unwrap();
        chord(state, REQUEST); // duplicate E down after the grab
    }));
    server.roundtrip(&mut app);
    let keys: Vec<_> = app.data.keyboard_keys.iter().map(|(_, code, _)| code + 8).collect();
    assert_eq!(keys, [E, E]);
}
