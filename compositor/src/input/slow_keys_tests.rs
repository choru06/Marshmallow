// SPDX-License-Identifier: GPL-3.0-or-later
//! Slow keys through the real keyboard path. The state machine itself is
//! covered by the unit tests in `a11y_slow_keys.rs`.
//!
//! All but one test use a delay nobody waits for and let the hold time end by
//! hand (`hold`), so that nothing here depends on how fast the machine is.

use std::time::Instant;

use super::*;
use crate::{
    a11y_keys::Settings,
    test_support::{TestClient, TestServer, TestWindow},
};
use wayland_client::{protocol::wl_keyboard, WEnum};
use wayland_protocols::ext::session_lock::v1::client::ext_session_lock_v1::ExtSessionLockV1;

// xkb keycodes (evdev + 8) of the default US layout.
const SHIFT_L: u32 = 50;
const ALT_L: u32 = 64;
const SUPER_L: u32 = 133;
const KEY_A: u32 = 38;
const KEY_B: u32 = 56;
const KEY_EQUAL: u32 = 21;

/// A delay no test waits for.
const NEVER: u32 = 2000;

fn server_with(delay_ms: u32) -> TestServer {
    let mut server = TestServer::new();
    server.state.configure_slow_keys(delay_ms);
    server
}

fn focused_app(delay_ms: u32) -> (TestServer, TestClient, TestWindow) {
    let mut server = server_with(delay_ms);
    let mut app = server.connect();
    let window = server.window(&mut app, 300, 200);
    server.state.activate_window(&window.window);
    server.roundtrip(&mut app);
    app.data.keyboard_keys.clear();
    (server, app, window)
}

fn press(server: &mut TestServer, key: u32, time: u32) {
    server.state.on_key(Keycode::new(key), KeyState::Pressed, time);
}

fn release(server: &mut TestServer, key: u32, time: u32) {
    server.state.on_key(Keycode::new(key), KeyState::Released, time);
}

/// The ticket of the press of `key` that is waiting.
fn ticket(server: &TestServer, key: u32) -> u64 {
    server.state.slow_keys.waiting().into_iter()
        .find(|(waiting, _)| *waiting == key)
        .map(|(_, ticket)| ticket)
        .unwrap_or_else(|| panic!("key {key} is not waiting"))
}

/// The hold time of the waiting press of `key` is over.
fn hold(server: &mut TestServer, key: u32) {
    let ticket = ticket(server, key);
    server.state.slow_key_due(Keycode::new(key), ticket);
}

/// Presses `key` and keeps it down until it is accepted.
fn press_and_hold(server: &mut TestServer, key: u32, time: u32) {
    press(server, key, time);
    hold(server, key);
}

/// Keys the seat holds, in keycode order.
fn seat_keys(server: &TestServer) -> Vec<u32> {
    let keyboard = server.state.seat.get_keyboard().unwrap();
    let mut keys: Vec<u32> = keyboard.pressed_keys().into_iter().map(|key| key.raw()).collect();
    keys.sort_unstable();
    keys
}

/// `(xkb keycode, pressed)` for every key event the client received.
fn client_keys(client: &TestClient) -> Vec<(u32, bool)> {
    client.data.keyboard_keys.iter()
        .map(|(_, key, state)| (*key + 8, *state == WEnum::Value(wl_keyboard::KeyState::Pressed)))
        .collect()
}

fn lock_session(server: &mut TestServer, locker: &mut TestClient) -> ExtSessionLockV1 {
    let lock = locker.data.lock_manager.as_ref().unwrap().lock(&locker.queue.handle(), ());
    server.roundtrip(locker);
    server.state.render_frame();
    server.roundtrip(locker);
    assert!(locker.data.locked);
    lock
}

#[test]
fn slow_keys_are_off_by_default() {
    let (mut server, mut app, _window) = focused_app(0);
    assert!(server.state.slow_keys.is_idle());
    press(&mut server, KEY_A, 10);
    assert_eq!(seat_keys(&server), [KEY_A], "delivered at once");
    release(&mut server, KEY_A, 11);
    server.roundtrip(&mut app);
    assert_eq!(client_keys(&app), [(KEY_A, true), (KEY_A, false)]);
    assert!(server.state.slow_keys.waiting().is_empty());
}

#[test]
fn only_a_key_held_for_the_delay_reaches_the_client() {
    let (mut server, mut app, _window) = focused_app(NEVER);
    // Brushed in passing: let go before the hold time is over.
    press(&mut server, KEY_A, 10);
    let brushed = ticket(&server, KEY_A);
    assert!(seat_keys(&server).is_empty());
    release(&mut server, KEY_A, 20);
    server.state.slow_key_due(Keycode::new(KEY_A), brushed);
    assert!(seat_keys(&server).is_empty(), "its timer finds nothing to deliver");

    press(&mut server, KEY_B, 30);
    assert!(seat_keys(&server).is_empty(), "not yet");
    hold(&mut server, KEY_B);
    assert_eq!(seat_keys(&server), [KEY_B]);
    release(&mut server, KEY_B, 500);
    assert!(seat_keys(&server).is_empty());

    server.roundtrip(&mut app);
    assert_eq!(client_keys(&app), [(KEY_B, true), (KEY_B, false)], "the brushed key typed nothing");
    assert!(server.state.slow_keys.waiting().is_empty());
}

#[test]
fn a_real_timer_delivers_a_held_key() {
    let (mut server, mut app, _window) = focused_app(30);
    press(&mut server, KEY_A, 10);
    let deadline = Instant::now() + Duration::from_secs(5);
    while seat_keys(&server).is_empty() {
        server.pump();
        assert!(Instant::now() < deadline, "the held key was never delivered");
    }
    assert_eq!(seat_keys(&server), [KEY_A]);
    release(&mut server, KEY_A, 500);
    server.roundtrip(&mut app);
    assert_eq!(client_keys(&app), [(KEY_A, true), (KEY_A, false)]);
}

#[test]
fn a_shortcut_needs_each_key_held() {
    let mut server = server_with(NEVER);
    press_and_hold(&mut server, SUPER_L, 10);
    press_and_hold(&mut server, ALT_L, 20);
    // A quick strike of the last key does nothing.
    press(&mut server, KEY_EQUAL, 30);
    release(&mut server, KEY_EQUAL, 40);
    assert_eq!(server.state.zoom_factor, 1.0);
    press_and_hold(&mut server, KEY_EQUAL, 50);
    assert_eq!(server.state.zoom_factor, 1.25, "the held key ran the shortcut");
    release(&mut server, KEY_EQUAL, 60);
    release(&mut server, ALT_L, 70);
    release(&mut server, SUPER_L, 80);
    assert!(seat_keys(&server).is_empty());
    assert!(server.state.suppressed_keys.is_empty());
}

#[test]
fn sticky_keys_only_see_accepted_keys() {
    let (mut server, mut app, _window) = focused_app(NEVER);
    server.state.configure_a11y_keys(Settings { sticky: true, bounce_ms: 0 });
    // A brushed Shift does not latch.
    press(&mut server, SHIFT_L, 10);
    release(&mut server, SHIFT_L, 20);
    assert!(seat_keys(&server).is_empty());
    // A held one does, when it is let go.
    press_and_hold(&mut server, SHIFT_L, 30);
    release(&mut server, SHIFT_L, 40);
    assert_eq!(seat_keys(&server), [SHIFT_L], "latched for the next key");
    // The latch waits for a key that is accepted, not for one that is brushed.
    press(&mut server, KEY_A, 50);
    release(&mut server, KEY_A, 60);
    assert_eq!(seat_keys(&server), [SHIFT_L]);
    press_and_hold(&mut server, KEY_B, 70);
    assert_eq!(seat_keys(&server), [KEY_B], "used up by the accepted press");
    release(&mut server, KEY_B, 80);
    server.roundtrip(&mut app);
    assert_eq!(client_keys(&app), [(SHIFT_L, true), (KEY_B, true), (SHIFT_L, false), (KEY_B, false)]);
}

#[test]
fn a_waiting_key_does_not_cross_the_lock_screen() {
    let mut server = server_with(NEVER);
    let mut locker = server.connect();
    press(&mut server, KEY_A, 10);
    let before = ticket(&server, KEY_A);
    let lock = lock_session(&mut server, &mut locker);
    assert!(server.state.lock.is_locked());
    assert!(server.state.slow_keys.waiting().is_empty(), "thrown away at the lock");
    server.state.slow_key_due(Keycode::new(KEY_A), before);
    assert!(seat_keys(&server).is_empty(), "nothing is typed into the lock screen");
    release(&mut server, KEY_A, 20);
    assert!(seat_keys(&server).is_empty());

    // Slow keys keep working for the password.
    press_and_hold(&mut server, KEY_B, 30);
    assert_eq!(seat_keys(&server), [KEY_B]);
    release(&mut server, KEY_B, 40);
    press(&mut server, KEY_A, 50);
    let behind = ticket(&server, KEY_A);
    lock.unlock_and_destroy();
    server.roundtrip(&mut locker);
    assert!(!server.state.lock.is_locked());
    server.state.slow_key_due(Keycode::new(KEY_A), behind);
    assert!(seat_keys(&server).is_empty(), "nothing is carried back into the session");
}

#[test]
fn a_config_reload_applies_the_new_delay_and_drops_waiting_keys() {
    let directory = std::env::temp_dir().join(format!("mm-slow-keys-reload-{}", std::process::id()));
    std::fs::create_dir(&directory).unwrap();
    let path = directory.join("config.toml");
    std::fs::write(&path, "[accessibility]\nslow_keys_ms = 0\n").unwrap();

    let (mut server, mut app, _window) = focused_app(NEVER);
    press(&mut server, KEY_A, 10);
    let waiting = ticket(&server, KEY_A);
    server.state.config_path = Some(path.clone());
    server.state.request_config_reload();
    let deadline = Instant::now() + Duration::from_secs(5);
    while server.state.config_reload.is_pending() {
        server.pump();
        assert!(Instant::now() < deadline, "reload did not complete");
    }
    assert_eq!(server.state.config.accessibility.slow_keys_ms, 0);
    server.state.slow_key_due(Keycode::new(KEY_A), waiting);
    release(&mut server, KEY_A, 20);
    assert!(seat_keys(&server).is_empty());
    assert!(server.state.slow_keys.is_idle(), "off, with nothing left over");

    // Off now: a quick strike types.
    press(&mut server, KEY_B, 30);
    release(&mut server, KEY_B, 31);
    server.roundtrip(&mut app);
    assert_eq!(client_keys(&app), [(KEY_B, true), (KEY_B, false)]);

    // And on again from the file.
    std::fs::write(&path, "[accessibility]\nslow_keys_ms = 1500\n").unwrap();
    server.state.request_config_reload();
    let deadline = Instant::now() + Duration::from_secs(5);
    while server.state.config_reload.is_pending() {
        server.pump();
        assert!(Instant::now() < deadline, "reload did not complete");
    }
    let _ = std::fs::remove_dir_all(&directory);
    assert_eq!(server.state.config.accessibility.slow_keys_ms, 1500);
    press(&mut server, KEY_B, 40);
    assert!(seat_keys(&server).is_empty(), "held back again");
    release(&mut server, KEY_B, 41);
}

#[test]
fn seat_recovery_leaves_no_key_behind() {
    let (mut server, mut app, _window) = focused_app(NEVER);
    press_and_hold(&mut server, KEY_A, 10);
    press(&mut server, KEY_B, 20);
    let waiting = ticket(&server, KEY_B);
    // Losing the host's focus sweeps the physical keys: one accepted, one waiting.
    server.state.recover_host_input(&[Keycode::new(KEY_A), Keycode::new(KEY_B)], &[], 30);
    assert!(seat_keys(&server).is_empty());
    server.state.slow_key_due(Keycode::new(KEY_B), waiting);
    assert!(seat_keys(&server).is_empty(), "a swept key is not delivered afterwards");
    assert!(server.state.slow_keys.waiting().is_empty());
    server.roundtrip(&mut app);
    assert_eq!(client_keys(&app), [(KEY_A, true), (KEY_A, false)]);

    // A sweep that does not name a waiting key throws it away as well.
    press(&mut server, KEY_B, 40);
    let unnamed = ticket(&server, KEY_B);
    server.state.recover_host_input(&[], &[], 50);
    server.state.slow_key_due(Keycode::new(KEY_B), unnamed);
    assert!(seat_keys(&server).is_empty());
    release(&mut server, KEY_B, 60);
    assert!(seat_keys(&server).is_empty(), "and its late release is swallowed");
}
