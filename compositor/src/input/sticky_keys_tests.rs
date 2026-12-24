// SPDX-License-Identifier: GPL-3.0-or-later
//! Sticky keys and bounce keys through the real keyboard path. The state
//! machine itself is covered by the unit tests in `a11y_keys.rs`.

use std::{
    io::{BufRead, BufReader, Write},
    os::unix::net::UnixStream,
    time::{Duration, Instant},
};

use super::*;
use crate::{
    a11y_dbus::A11yBus,
    ipc::IpcRequest,
    test_support::{TestClient, TestServer, TestWindow},
};
use wayland_client::{protocol::wl_keyboard, WEnum};
use wayland_protocols::ext::session_lock::v1::client::ext_session_lock_v1::ExtSessionLockV1;

// xkb keycodes (evdev + 8) of the default US layout.
const SHIFT_L: u32 = 50;
const CTRL_L: u32 = 37;
const ALT_L: u32 = 64;
const SUPER_L: u32 = 133;
const KEY_A: u32 = 38;
const KEY_B: u32 = 56;
const KEY_EQUAL: u32 = 21;
const KEY_TAB: u32 = 23;
const KEY_F2: u32 = 68;
const BTN_LEFT: u32 = 0x110;

const STICKY: Settings = Settings { sticky: true, bounce_ms: 0 };

fn server_with(settings: Settings) -> TestServer {
    let mut server = TestServer::new();
    server.state.configure_a11y_keys(settings);
    server
}

fn focused_app(settings: Settings) -> (TestServer, TestClient, TestWindow) {
    let mut server = server_with(settings);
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

fn tap(server: &mut TestServer, key: u32, time: u32) {
    press(server, key, time);
    release(server, key, time + 1);
}

/// Keys the seat holds, real or held for the user, in keycode order.
fn seat_keys(server: &TestServer) -> Vec<u32> {
    let keyboard = server.state.seat.get_keyboard().unwrap();
    let mut keys: Vec<u32> = keyboard.pressed_keys().into_iter().map(|key| key.raw()).collect();
    keys.sort_unstable();
    keys
}

fn modifiers(server: &TestServer) -> smithay::input::keyboard::ModifiersState {
    server.state.seat.get_keyboard().unwrap().modifier_state()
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
fn both_features_are_off_by_default() {
    let (mut server, mut app, _window) = focused_app(Settings::default());
    assert!(server.state.a11y_keys.is_idle());
    tap(&mut server, SHIFT_L, 10);
    tap(&mut server, KEY_A, 12);
    tap(&mut server, KEY_A, 14);
    server.roundtrip(&mut app);
    assert_eq!(client_keys(&app), [
        (SHIFT_L, true), (SHIFT_L, false), (KEY_A, true), (KEY_A, false), (KEY_A, true), (KEY_A, false),
    ]);
}

#[test]
fn a_tapped_modifier_is_held_for_the_next_key_press_only() {
    let (mut server, mut app, _window) = focused_app(STICKY);
    tap(&mut server, SHIFT_L, 10);
    assert_eq!(seat_keys(&server), [SHIFT_L]);
    assert!(modifiers(&server).shift, "XKB still sees Shift down");
    press(&mut server, KEY_A, 20);
    assert!(!modifiers(&server).shift, "let go as soon as the press was delivered");
    release(&mut server, KEY_A, 21);
    tap(&mut server, KEY_B, 30);
    assert!(seat_keys(&server).is_empty());
    server.roundtrip(&mut app);
    assert_eq!(client_keys(&app), [
        (SHIFT_L, true), (KEY_A, true), (SHIFT_L, false), (KEY_A, false), (KEY_B, true), (KEY_B, false),
    ]);
}

#[test]
fn a_second_tap_locks_until_the_third_tap() {
    let (mut server, mut app, _window) = focused_app(STICKY);
    tap(&mut server, CTRL_L, 10);
    tap(&mut server, CTRL_L, 20);
    tap(&mut server, KEY_A, 30);
    tap(&mut server, KEY_B, 40);
    assert!(modifiers(&server).ctrl, "a lock outlives ordinary keys");
    press(&mut server, CTRL_L, 50);
    assert!(modifiers(&server).ctrl);
    release(&mut server, CTRL_L, 51);
    assert!(!modifiers(&server).ctrl);
    assert!(seat_keys(&server).is_empty());
    server.roundtrip(&mut app);
    assert_eq!(client_keys(&app), [
        (CTRL_L, true), (KEY_A, true), (KEY_A, false), (KEY_B, true), (KEY_B, false), (CTRL_L, false),
    ], "the client sees one long Ctrl press, never the taps");
}

#[test]
fn a_modifier_held_as_a_chord_does_not_stick() {
    let mut server = server_with(STICKY);
    press(&mut server, SHIFT_L, 10);
    tap(&mut server, KEY_A, 20);
    release(&mut server, SHIFT_L, 30);
    assert!(seat_keys(&server).is_empty());
}

#[test]
fn latched_modifiers_reach_compositor_keybindings() {
    let (mut server, mut app, _window) = focused_app(STICKY);
    assert_eq!(server.state.zoom_factor, 1.0);
    tap(&mut server, SUPER_L, 10);
    tap(&mut server, ALT_L, 20);
    // Super+Alt+= is the default zoom-in binding.
    tap(&mut server, KEY_EQUAL, 30);
    assert_eq!(server.state.zoom_factor, 1.25);
    assert!(seat_keys(&server).is_empty());
    assert!(server.state.suppressed_keys.is_empty(), "the binding still owned the key's release");
    // The latch covered exactly one key.
    tap(&mut server, KEY_EQUAL, 40);
    assert_eq!(server.state.zoom_factor, 1.25);
    server.roundtrip(&mut app);
    let keys = client_keys(&app);
    assert_eq!(keys[..2], [(SUPER_L, true), (ALT_L, true)]);
    assert!(keys[2..4].contains(&(SUPER_L, false)) && keys[2..4].contains(&(ALT_L, false)), "{keys:?}");
    assert_eq!(keys[4..], [(KEY_EQUAL, true), (KEY_EQUAL, false)], "only the unmodified key reached the app");
}

#[test]
fn latched_ctrl_alt_still_switch_virtual_terminals() {
    let mut server = server_with(STICKY);
    let requested = std::rc::Rc::new(std::cell::Cell::new(0_i32));
    let seen = requested.clone();
    server.state.vt_switcher = Some(Box::new(move |vt: i32| -> Result<(), String> {
        seen.set(vt);
        Ok(())
    }));
    tap(&mut server, CTRL_L, 10);
    tap(&mut server, ALT_L, 20);
    press(&mut server, KEY_F2, 30);
    assert_eq!(requested.get(), 2);
    release(&mut server, KEY_F2, 31);
    assert!(seat_keys(&server).is_empty());
}

#[test]
fn latched_alt_tab_switches_to_the_previous_window_at_once() {
    let mut server = server_with(STICKY);
    let mut client = server.connect();
    let first = server.window(&mut client, 200, 150);
    let second = server.window(&mut client, 200, 150);
    assert_eq!(server.state.focused_window(), Some(second.window.clone()));
    tap(&mut server, ALT_L, 10);
    press(&mut server, KEY_TAB, 20);
    assert!(server.state.switcher.is_none(), "letting go of Alt after the Tab press commits the selection");
    assert_eq!(server.state.focused_window(), Some(first.window.clone()));
    release(&mut server, KEY_TAB, 21);
    assert!(seat_keys(&server).is_empty());
}

#[test]
fn a_super_tap_latches_instead_of_running_the_tap_command() {
    let mut server = server_with(STICKY);
    server.state.config.super_tap_command = Some(vec!["true".into()]);
    press(&mut server, SUPER_L, 10);
    assert_eq!(server.state.super_tap_armed, Some(Keycode::new(SUPER_L)));
    release(&mut server, SUPER_L, 11);
    assert!(server.state.super_tap_armed.is_none(), "a withheld release is not a tap");
    assert_eq!(seat_keys(&server), [SUPER_L]);
    // Neither is the release the compositor makes when the lock is undone.
    tap(&mut server, SUPER_L, 20);
    press(&mut server, SUPER_L, 30);
    assert!(server.state.super_tap_armed.is_none());
    release(&mut server, SUPER_L, 31);
    assert!(seat_keys(&server).is_empty());
}

#[test]
fn a_click_uses_a_latch_and_a_modifier_held_for_a_click_does_not_stick() {
    let mut server = server_with(STICKY);
    tap(&mut server, CTRL_L, 10);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 20);
    assert!(modifiers(&server).ctrl, "the click is a Ctrl+click until the button comes back up");
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 21);
    assert!(seat_keys(&server).is_empty());

    press(&mut server, CTRL_L, 30);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 31);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 32);
    release(&mut server, CTRL_L, 33);
    assert!(seat_keys(&server).is_empty());
}

#[test]
fn the_screen_reader_hears_a_latched_modifier_as_held_and_then_released() {
    const READER: &str = ":1.42";
    let mut server = server_with(STICKY);
    let (bus, mut signals) = A11yBus::capture();
    server.state.a11y_bus = Some(bus);
    server.state.a11y.monitor().set_watched(READER, true).unwrap();
    tap(&mut server, SHIFT_L, 10);
    tap(&mut server, KEY_A, 20);
    let mut heard = Vec::new();
    while let Ok(batch) = signals.try_recv() {
        heard.extend(batch);
    }
    let events: Vec<_> = heard.iter().map(|delivery| (u32::from(delivery.event.keycode), delivery.event.released)).collect();
    assert_eq!(events, [(SHIFT_L, false), (KEY_A, false), (SHIFT_L, true), (KEY_A, true)]);
    assert_eq!(heard[1].event.state & 1, 1, "the key press carries Shift");
}

#[test]
fn latches_and_locks_end_at_session_lock_and_at_unlock() {
    let mut server = server_with(STICKY);
    let mut locker = server.connect();
    tap(&mut server, SHIFT_L, 10);
    tap(&mut server, CTRL_L, 20);
    tap(&mut server, CTRL_L, 30);
    assert_eq!(seat_keys(&server), [CTRL_L, SHIFT_L]);
    let lock = lock_session(&mut server, &mut locker);
    assert!(server.state.lock.is_locked());
    assert!(seat_keys(&server).is_empty(), "nothing is carried onto the lock screen");

    // Sticky keys keep working for the password, but stay behind the lock.
    tap(&mut server, SHIFT_L, 40);
    tap(&mut server, ALT_L, 50);
    tap(&mut server, ALT_L, 60);
    assert_eq!(seat_keys(&server), [SHIFT_L, ALT_L]);
    lock.unlock_and_destroy();
    server.roundtrip(&mut locker);
    assert!(!server.state.lock.is_locked());
    assert!(seat_keys(&server).is_empty(), "nothing is carried back into the session");
    tap(&mut server, SHIFT_L, 70);
    assert_eq!(seat_keys(&server), [SHIFT_L], "and the next tap starts from scratch");
}

#[test]
fn a_config_reload_lets_go_first_and_applies_the_new_settings() {
    let directory = std::env::temp_dir().join(format!("mm-sticky-keys-reload-{}", std::process::id()));
    std::fs::create_dir(&directory).unwrap();
    let path = directory.join("config.toml");
    std::fs::write(&path, "[accessibility]\nbounce_keys_ms = 250\n").unwrap();

    let (mut server, mut app, _window) = focused_app(STICKY);
    tap(&mut server, SHIFT_L, 10);
    tap(&mut server, CTRL_L, 20);
    tap(&mut server, CTRL_L, 30);
    assert_eq!(seat_keys(&server), [CTRL_L, SHIFT_L]);
    server.state.config_path = Some(path);
    server.state.request_config_reload();
    assert!(seat_keys(&server).is_empty(), "a held modifier must not postpone the reload");
    let deadline = Instant::now() + Duration::from_secs(5);
    while server.state.config_reload.is_pending() {
        server.pump();
        assert!(Instant::now() < deadline, "reload did not complete");
    }
    let _ = std::fs::remove_dir_all(&directory);
    assert_eq!(server.state.config.accessibility.keys, Settings { sticky: false, bounce_ms: 250 });

    // Sticky keys are off now and bounce keys are on.
    tap(&mut server, SHIFT_L, 1000);
    assert!(seat_keys(&server).is_empty());
    server.roundtrip(&mut app);
    app.data.keyboard_keys.clear();
    tap(&mut server, KEY_A, 2000);
    tap(&mut server, KEY_A, 2100);
    tap(&mut server, KEY_B, 2150);
    tap(&mut server, KEY_A, 2400);
    server.roundtrip(&mut app);
    assert_eq!(client_keys(&app), [
        (KEY_A, true), (KEY_A, false), (KEY_B, true), (KEY_B, false), (KEY_A, true), (KEY_A, false),
    ]);
}

#[test]
fn turning_sticky_keys_on_and_off_keeps_held_keys_balanced() {
    let (mut server, mut app, _window) = focused_app(Settings::default());
    press(&mut server, SHIFT_L, 10);
    server.state.configure_a11y_keys(STICKY);
    release(&mut server, SHIFT_L, 20);
    assert!(seat_keys(&server).is_empty(), "held since before sticky keys were on: an ordinary release");

    tap(&mut server, ALT_L, 30);
    tap(&mut server, SUPER_L, 40);
    tap(&mut server, SUPER_L, 50);
    assert_eq!(seat_keys(&server), [ALT_L, SUPER_L]);
    // Turned off in the middle of the tap that would undo the lock.
    press(&mut server, SUPER_L, 60);
    server.state.configure_a11y_keys(Settings::default());
    assert!(seat_keys(&server).is_empty());
    release(&mut server, SUPER_L, 61);
    assert!(server.state.a11y_keys.is_idle());
    tap(&mut server, SHIFT_L, 70);
    assert!(seat_keys(&server).is_empty());

    server.roundtrip(&mut app);
    let keys = client_keys(&app);
    for key in [SHIFT_L, ALT_L, SUPER_L] {
        let presses = keys.iter().filter(|event| **event == (key, true)).count();
        let releases = keys.iter().filter(|event| **event == (key, false)).count();
        assert_eq!(presses, releases, "key {key}: {keys:?}");
    }
}

#[test]
fn seat_recovery_releases_each_held_modifier_exactly_once() {
    let (mut server, mut app, _window) = focused_app(STICKY);
    tap(&mut server, SHIFT_L, 10);
    tap(&mut server, CTRL_L, 20);
    tap(&mut server, CTRL_L, 30);
    // A session pause sweeps every key the seat still holds.
    let held: Vec<Keycode> = server.state.seat.get_keyboard().unwrap().pressed_keys().into_iter().collect();
    assert_eq!(held.len(), 2);
    server.state.recover_host_input(&held, &[], 40);
    assert!(seat_keys(&server).is_empty());
    server.roundtrip(&mut app);
    assert_eq!(client_keys(&app).iter().filter(|(_, pressed)| !pressed).count(), 2, "none released twice");

    // Losing the host's focus sweeps nothing: only physical keys are listed.
    tap(&mut server, SHIFT_L, 50);
    press(&mut server, ALT_L, 60);
    server.state.recover_host_input(&[Keycode::new(ALT_L)], &[], 70);
    assert!(seat_keys(&server).is_empty(), "a key released for the user is not a tap");
}

#[test]
fn a_bounced_strike_reaches_neither_the_client_nor_a_keybinding() {
    let (mut server, mut app, _window) = focused_app(Settings { sticky: false, bounce_ms: 200 });
    tap(&mut server, KEY_A, 1000);
    tap(&mut server, KEY_A, 1100);
    tap(&mut server, KEY_A, 1301);
    server.roundtrip(&mut app);
    assert_eq!(client_keys(&app), [(KEY_A, true), (KEY_A, false), (KEY_A, true), (KEY_A, false)]);

    press(&mut server, SUPER_L, 2000);
    press(&mut server, ALT_L, 2001);
    tap(&mut server, KEY_EQUAL, 2010);
    tap(&mut server, KEY_EQUAL, 2050);
    assert_eq!(server.state.zoom_factor, 1.25, "the double strike zoomed once");
    release(&mut server, ALT_L, 2100);
    release(&mut server, SUPER_L, 2101);
    assert!(seat_keys(&server).is_empty());
    assert!(server.state.suppressed_keys.is_empty());
}

/// A server with one IPC `subscribe` client attached. The socket is bound
/// before the settings are applied, as it is when the compositor starts, so
/// the first line read afterwards is the first change.
fn subscribed(name: &str, settings: Settings) -> (TestServer, BufReader<UnixStream>) {
    let mut server = TestServer::new();
    let path = std::env::temp_dir().join(format!("mm-ipc-sticky-keys-{name}-{}.sock", std::process::id()));
    server.state.ipc_server = Some(crate::ipc::IpcServer::bind(path.clone()).unwrap());
    server.state.configure_a11y_keys(settings);
    let mut subscriber = UnixStream::connect(&path).unwrap();
    subscriber.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    subscriber.write_all(b"subscribe\n").unwrap();
    server.state.poll_ipc();
    let mut lines = BufReader::new(subscriber);
    assert_eq!(next_line(&mut lines), "{\"ok\":true,\"subscribed\":true}\n");
    (server, lines)
}

fn next_line(lines: &mut BufReader<UnixStream>) -> String {
    let mut line = String::new();
    let read = lines.read_line(&mut line).expect("an IPC line before the read timeout");
    assert_ne!(read, 0, "the IPC stream closed");
    line
}

/// The next `sticky_keys` event; lines about anything else are skipped.
fn sticky_line(lines: &mut BufReader<UnixStream>) -> String {
    loop {
        let line = next_line(lines);
        if line.starts_with("{\"event\":\"sticky_keys\",") {
            return line;
        }
    }
}

/// The event line for these lists, each given as its JSON array content.
fn sticky_event(enabled: bool, latched: &str, locked: &str) -> String {
    format!("{{\"event\":\"sticky_keys\",\"enabled\":{enabled},\"latched\":[{latched}],\"locked\":[{locked}]}}\n")
}

fn sticky_status(server: &mut TestServer) -> String {
    let status = server.state.handle_ipc_request(IpcRequest::Status);
    let start = status.find("\"sticky_keys\":").expect("status has a sticky_keys member");
    let end = start + status[start..].find('}').expect("the member is an object") + 1;
    status[start..end].to_owned()
}

fn reload_config(server: &mut TestServer) {
    let deadline = Instant::now() + Duration::from_secs(5);
    while server.state.config_reload.is_pending() {
        server.pump();
        assert!(Instant::now() < deadline, "reload did not complete");
    }
}

#[test]
fn subscribers_get_one_sticky_keys_event_per_change() {
    let (mut server, mut lines) = subscribed("events", STICKY);
    tap(&mut server, SHIFT_L, 10);
    assert_eq!(next_line(&mut lines), sticky_event(true, "\"shift\"", ""));
    tap(&mut server, CTRL_L, 20);
    assert_eq!(next_line(&mut lines), sticky_event(true, "\"shift\",\"ctrl\"", ""));
    tap(&mut server, CTRL_L, 30);
    assert_eq!(next_line(&mut lines), sticky_event(true, "\"shift\"", "\"ctrl\""));
    assert_eq!(sticky_status(&mut server), "\"sticky_keys\":{\"enabled\":true,\"latched\":[\"shift\"],\"locked\":[\"ctrl\"]}");

    // The key that uses up the latch is not named: only the latch ending is told.
    tap(&mut server, KEY_A, 40);
    assert_eq!(next_line(&mut lines), sticky_event(true, "", "\"ctrl\""));
    // Typing under a lock changes nothing, so the next line is the next change.
    tap(&mut server, KEY_B, 50);
    tap(&mut server, CTRL_L, 60);
    assert_eq!(next_line(&mut lines), sticky_event(true, "", ""));

    // Neither does a plain chord. A click ends a latch once the button is back up.
    press(&mut server, SHIFT_L, 70);
    tap(&mut server, KEY_A, 80);
    release(&mut server, SHIFT_L, 90);
    tap(&mut server, CTRL_L, 100);
    assert_eq!(next_line(&mut lines), sticky_event(true, "\"ctrl\"", ""));
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 110);
    assert_eq!(sticky_status(&mut server), "\"sticky_keys\":{\"enabled\":true,\"latched\":[\"ctrl\"],\"locked\":[]}");
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 111);
    assert_eq!(next_line(&mut lines), sticky_event(true, "", ""));
    assert_eq!(sticky_status(&mut server), "\"sticky_keys\":{\"enabled\":true,\"latched\":[],\"locked\":[]}");
    assert!(seat_keys(&server).is_empty());
}

#[test]
fn nothing_is_published_while_sticky_keys_are_off() {
    let (mut server, mut lines) = subscribed("off", Settings { sticky: false, bounce_ms: 200 });
    assert_eq!(sticky_status(&mut server), "\"sticky_keys\":{\"enabled\":false,\"latched\":[],\"locked\":[]}");
    tap(&mut server, SHIFT_L, 1000);
    tap(&mut server, SHIFT_L, 1500);
    tap(&mut server, KEY_A, 2000);
    tap(&mut server, KEY_A, 2050);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2100);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 2101);
    server.state.reset_a11y_keys();
    // Turning it on is the first thing a subscriber hears.
    server.state.configure_a11y_keys(STICKY);
    assert_eq!(next_line(&mut lines), sticky_event(true, "", ""));
    server.state.configure_a11y_keys(STICKY);
    server.state.configure_a11y_keys(Settings::default());
    assert_eq!(next_line(&mut lines), sticky_event(false, "", ""));
}

#[test]
fn modifiers_held_behind_the_lock_are_not_reported() {
    let (mut server, mut lines) = subscribed("lock", STICKY);
    let mut locker = server.connect();
    tap(&mut server, SHIFT_L, 10);
    tap(&mut server, CTRL_L, 20);
    tap(&mut server, CTRL_L, 30);
    assert_eq!(sticky_line(&mut lines), sticky_event(true, "\"shift\"", ""));
    assert_eq!(sticky_line(&mut lines), sticky_event(true, "\"shift\",\"ctrl\"", ""));
    assert_eq!(sticky_line(&mut lines), sticky_event(true, "\"shift\"", "\"ctrl\""));
    let lock = lock_session(&mut server, &mut locker);
    assert_eq!(sticky_line(&mut lines), sticky_event(true, "", ""), "locking lets go of everything");

    // Sticky keys keep working for the password; nothing about them leaves.
    tap(&mut server, SHIFT_L, 40);
    tap(&mut server, ALT_L, 50);
    tap(&mut server, ALT_L, 60);
    assert_eq!(seat_keys(&server), [SHIFT_L, ALT_L]);
    assert_eq!(sticky_status(&mut server), "\"sticky_keys\":{\"enabled\":true,\"latched\":[],\"locked\":[]}");
    server.pump();
    lock.unlock_and_destroy();
    server.roundtrip(&mut locker);
    assert!(!server.state.lock.is_locked());
    assert!(seat_keys(&server).is_empty());

    // Had anything been sent meanwhile, it would be read here instead.
    tap(&mut server, ALT_L, 70);
    assert_eq!(sticky_line(&mut lines), sticky_event(true, "\"alt\"", ""));
}

#[test]
fn a_reload_that_flips_the_setting_is_published() {
    let directory = std::env::temp_dir().join(format!("mm-sticky-keys-ipc-reload-{}", std::process::id()));
    std::fs::create_dir(&directory).unwrap();
    let path = directory.join("config.toml");
    std::fs::write(&path, "[accessibility]\nsticky_keys = true\n").unwrap();

    let (mut server, mut lines) = subscribed("reload", Settings::default());
    server.state.config_path = Some(path.clone());
    server.state.request_config_reload();
    reload_config(&mut server);
    assert_eq!(sticky_line(&mut lines), sticky_event(true, "", ""));
    tap(&mut server, SHIFT_L, 10);
    assert_eq!(sticky_line(&mut lines), sticky_event(true, "\"shift\"", ""));

    // A reload asked for over IPC lets go of the latch while `poll_ipc` still
    // holds the server; the change is published once the request is answered.
    std::fs::write(&path, "[accessibility]\nbounce_keys_ms = 250\n").unwrap();
    let socket = server.state.ipc_server.as_ref().unwrap().path().to_path_buf();
    let mut request = UnixStream::connect(socket).unwrap();
    request.write_all(b"reload\n").unwrap();
    server.state.poll_ipc();
    assert!(seat_keys(&server).is_empty());
    assert_eq!(sticky_line(&mut lines), sticky_event(true, "", ""));
    reload_config(&mut server);
    let _ = std::fs::remove_dir_all(&directory);
    assert_eq!(server.state.config.accessibility.keys, Settings { sticky: false, bounce_ms: 250 });
    assert_eq!(sticky_line(&mut lines), sticky_event(false, "", ""));
    assert_eq!(sticky_status(&mut server), "\"sticky_keys\":{\"enabled\":false,\"latched\":[],\"locked\":[]}");
}
