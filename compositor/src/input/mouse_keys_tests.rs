// SPDX-License-Identifier: GPL-3.0-or-later
//! Mouse keys through the real keyboard and pointer paths. Which key does
//! what is covered by the unit tests in `a11y_mouse_keys.rs`.
//!
//! All but one test step the travel timer by hand (`step`) with a time of
//! their own and never run the event loop while a direction key is down, so
//! that nothing here depends on how fast the machine is.

use std::{
    io::{BufRead, BufReader, Write},
    os::unix::net::UnixStream,
    time::Instant,
};

use super::*;
use crate::{
    a11y_keys::Settings,
    ipc::IpcRequest,
    test_support::{TestClient, TestServer, TestWindow},
};
use wayland_client::{
    protocol::{wl_keyboard, wl_pointer},
    WEnum,
};

// xkb keycodes (evdev + 8) of the default US layout.
const CTRL_L: u32 = 37;
const SUPER_L: u32 = 133;
const KEY_A: u32 = 38;
const KP_7: u32 = 79;
const KP_4: u32 = 83;
const KP_5: u32 = 84;
const KP_6: u32 = 85;
const KP_PLUS: u32 = 86;
const KP_2: u32 = 88;
const KP_0: u32 = 90;
const KP_DOT: u32 = 91;
const KP_ENTER: u32 = 104;
const KP_MINUS: u32 = 82;

const BTN_LEFT: u32 = 0x110;
const BTN_RIGHT: u32 = 0x111;

fn server_on() -> TestServer {
    let mut server = TestServer::new();
    server.state.configure_mouse_keys(true);
    server
}

/// A focused window with the pointer resting inside it.
fn pointed_app() -> (TestServer, TestClient, TestWindow) {
    let mut server = server_on();
    let mut app = server.connect();
    let window = server.window(&mut app, 300, 200);
    server.state.activate_window(&window.window);
    let origin = server.state.space.element_location(&window.window).unwrap().to_f64();
    server.state.on_pointer_motion((origin.x + 100.0, origin.y + 80.0).into(), 1);
    server.roundtrip(&mut app);
    app.data.keyboard_keys.clear();
    app.data.pointer_buttons.clear();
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

/// One step of the travel timer of the run that is under way, at `ms`.
fn step(server: &mut TestServer, ms: u64) -> bool {
    let run = server.state.mouse_keys.run();
    server.state.mouse_keys_step(run, Duration::from_millis(ms))
}

fn pointer(server: &TestServer) -> (f64, f64) {
    let at = server.state.seat.get_pointer().unwrap().current_location();
    (at.x, at.y)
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

/// `(button, pressed)` for every button event the client received.
fn client_buttons(client: &TestClient) -> Vec<(u32, bool)> {
    client.data.pointer_buttons.iter()
        .map(|(_, button, state)| (*button, *state == WEnum::Value(wl_pointer::ButtonState::Pressed)))
        .collect()
}

#[test]
fn mouse_keys_are_off_by_default() {
    let mut server = TestServer::new();
    assert!(server.state.mouse_keys.is_idle());
    let before = pointer(&server);
    press(&mut server, KP_6, 10);
    assert_eq!(seat_keys(&server), [KP_6], "the keypad types");
    assert_eq!(pointer(&server), before);
    release(&mut server, KP_6, 11);
    assert!(seat_keys(&server).is_empty());
}

#[test]
fn a_tap_moves_the_pointer_one_pixel_and_reaches_nobody() {
    let (mut server, mut app, _window) = pointed_app();
    let (x, y) = pointer(&server);
    tap(&mut server, KP_6, 10);
    assert_eq!(pointer(&server), (x + 1.0, y));
    tap(&mut server, KP_7, 20);
    assert_eq!(pointer(&server), (x, y - 1.0));
    tap(&mut server, KP_2, 30);
    assert_eq!(pointer(&server), (x, y));
    assert!(seat_keys(&server).is_empty());
    server.roundtrip(&mut app);
    assert!(client_keys(&app).is_empty(), "the application never sees the keypad keys");
    assert!(client_buttons(&app).is_empty());
}

#[test]
fn other_keys_type_as_usual() {
    let (mut server, mut app, _window) = pointed_app();
    let before = pointer(&server);
    tap(&mut server, KEY_A, 10);
    tap(&mut server, KP_ENTER, 20);
    server.roundtrip(&mut app);
    assert_eq!(client_keys(&app), [(KEY_A, true), (KEY_A, false), (KP_ENTER, true), (KP_ENTER, false)]);
    assert_eq!(pointer(&server), before);
}

#[test]
fn a_held_key_travels_until_it_is_let_go() {
    let mut server = server_on();
    server.state.on_pointer_motion((200.0, 200.0).into(), 1);
    press(&mut server, KP_6, 10);
    assert_eq!(pointer(&server), (201.0, 200.0));
    assert!(step(&mut server, 1_000));
    let first = pointer(&server).0 - 201.0;
    assert!(first > 0.0 && first < 2.0, "starts slowly: {first}");
    assert!(step(&mut server, 2_500));
    assert!(step(&mut server, 2_516));
    let fast = pointer(&server);
    assert!(fast.0 > 201.0 + first + 10.0, "picks up speed: {fast:?}");
    assert_eq!(fast.1, 200.0);

    let run = server.state.mouse_keys.run();
    release(&mut server, KP_6, 20);
    assert!(!server.state.mouse_keys_step(run, Duration::from_millis(2_532)), "the timer ends with the key");
    assert_eq!(pointer(&server), fast);
    assert!(seat_keys(&server).is_empty());
}

#[test]
fn the_pointer_stops_at_the_edge_of_the_screen() {
    let mut server = server_on();
    server.state.on_pointer_motion((3.0, 300.0).into(), 1);
    press(&mut server, KP_4, 10);
    for tick in 0..400 {
        assert!(step(&mut server, 1_000 + tick * 16));
    }
    let (x, y) = pointer(&server);
    assert!((0.0..=3.0).contains(&x), "{x}");
    assert_eq!(y, 300.0);
    release(&mut server, KP_4, 20);
}

#[test]
fn a_real_timer_makes_a_held_key_travel() {
    let mut server = server_on();
    server.state.on_pointer_motion((200.0, 200.0).into(), 1);
    press(&mut server, KP_6, 10);
    let deadline = Instant::now() + Duration::from_secs(5);
    while pointer(&server).0 < 203.0 {
        server.pump();
        assert!(Instant::now() < deadline, "the held key never travelled");
    }
    release(&mut server, KP_6, 500);
    // The timer finds its run over and goes away; the pointer rests.
    let rest = pointer(&server);
    let until = Instant::now() + Duration::from_millis(60);
    while Instant::now() < until {
        server.pump();
    }
    assert_eq!(pointer(&server), rest);
}

#[test]
fn five_clicks_where_the_pointer_is() {
    let (mut server, mut app, _window) = pointed_app();
    press(&mut server, KP_5, 10);
    assert_eq!(server.state.buttons_down, [BTN_LEFT]);
    server.roundtrip(&mut app);
    assert_eq!(client_buttons(&app), [(BTN_LEFT, true)]);
    release(&mut server, KP_5, 11);
    assert!(server.state.buttons_down.is_empty());
    server.roundtrip(&mut app);
    assert_eq!(client_buttons(&app), [(BTN_LEFT, true), (BTN_LEFT, false)]);
    assert!(client_keys(&app).is_empty());
}

#[test]
fn minus_makes_it_a_right_click_and_plus_a_double_click() {
    let (mut server, mut app, _window) = pointed_app();
    tap(&mut server, KP_MINUS, 10);
    tap(&mut server, KP_5, 20);
    server.roundtrip(&mut app);
    assert_eq!(client_buttons(&app), [(BTN_RIGHT, true), (BTN_RIGHT, false)]);

    app.data.pointer_buttons.clear();
    tap(&mut server, KP_PLUS, 30);
    server.roundtrip(&mut app);
    assert_eq!(client_buttons(&app),
        [(BTN_RIGHT, true), (BTN_RIGHT, false), (BTN_RIGHT, true), (BTN_RIGHT, false)]);
    assert!(server.state.buttons_down.is_empty());
}

#[test]
fn zero_holds_the_button_while_the_pointer_moves_and_dot_lets_go() {
    let (mut server, mut app, _window) = pointed_app();
    let (x, y) = pointer(&server);
    tap(&mut server, KP_0, 10);
    assert_eq!(server.state.buttons_down, [BTN_LEFT]);
    tap(&mut server, KP_6, 20);
    tap(&mut server, KP_6, 30);
    assert_eq!(pointer(&server), (x + 2.0, y));
    assert_eq!(server.state.buttons_down, [BTN_LEFT], "still dragging");
    tap(&mut server, KP_DOT, 40);
    assert!(server.state.buttons_down.is_empty());
    server.roundtrip(&mut app);
    assert_eq!(client_buttons(&app), [(BTN_LEFT, true), (BTN_LEFT, false)]);
    assert!(client_keys(&app).is_empty());
}

#[test]
fn a_click_uses_a_latched_modifier_and_moving_does_not() {
    let mut server = server_on();
    server.state.configure_a11y_keys(Settings { sticky: true, bounce_ms: 0 });
    tap(&mut server, CTRL_L, 10);
    assert_eq!(seat_keys(&server), [CTRL_L], "latched");
    // Getting the pointer there does not use the latch up.
    tap(&mut server, KP_6, 20);
    tap(&mut server, KP_2, 30);
    assert_eq!(seat_keys(&server), [CTRL_L]);
    press(&mut server, KP_5, 40);
    assert_eq!(seat_keys(&server), [CTRL_L], "the click is a Ctrl+click until the button comes back up");
    release(&mut server, KP_5, 41);
    assert!(seat_keys(&server).is_empty());
}

#[test]
fn bounce_keys_leave_the_pointer_keys_alone() {
    let mut server = server_on();
    server.state.configure_a11y_keys(Settings { sticky: false, bounce_ms: 500 });
    server.state.on_pointer_motion((200.0, 200.0).into(), 1);
    tap(&mut server, KP_6, 10);
    tap(&mut server, KP_6, 20);
    tap(&mut server, KP_6, 30);
    assert_eq!(pointer(&server), (203.0, 200.0));
}

#[test]
fn slow_keys_come_first() {
    let mut server = server_on();
    server.state.configure_slow_keys(2000);
    server.state.on_pointer_motion((200.0, 200.0).into(), 1);
    // Brushed in passing: nothing moves.
    tap(&mut server, KP_6, 10);
    assert_eq!(pointer(&server), (200.0, 200.0));
    // Held for the delay: now it is a mouse key.
    press(&mut server, KP_6, 20);
    assert_eq!(pointer(&server), (200.0, 200.0));
    let ticket = server.state.slow_keys.waiting().into_iter()
        .find(|(key, _)| *key == KP_6).map(|(_, ticket)| ticket).expect("a waiting press");
    server.state.slow_key_due(Keycode::new(KP_6), ticket);
    assert_eq!(pointer(&server), (201.0, 200.0));
    assert!(seat_keys(&server).is_empty());
    release(&mut server, KP_6, 30);
    assert!(seat_keys(&server).is_empty());
}

#[test]
fn a_keypad_key_while_super_is_down_is_not_a_super_tap() {
    let mut server = server_on();
    server.state.config.super_tap_command = Some(vec!["true".into()]);
    press(&mut server, SUPER_L, 10);
    assert!(server.state.super_tap_armed.is_some());
    tap(&mut server, KP_6, 20);
    assert!(server.state.super_tap_armed.is_none());
    release(&mut server, SUPER_L, 30);
    assert!(seat_keys(&server).is_empty());
}

#[test]
fn a_reset_stops_the_pointer_and_lets_go_of_the_button() {
    let (mut server, mut app, _window) = pointed_app();
    tap(&mut server, KP_0, 10);
    press(&mut server, KP_6, 20);
    let run = server.state.mouse_keys.run();
    let rest = pointer(&server);
    // What the lock screen, a reload and a lost keyboard all do.
    server.state.reset_a11y_keys();
    assert!(server.state.buttons_down.is_empty());
    assert!(!server.state.mouse_keys_step(run, Duration::from_millis(1_000)));
    assert_eq!(pointer(&server), rest);
    // The key that was still down goes nowhere when it comes up.
    release(&mut server, KP_6, 30);
    assert!(seat_keys(&server).is_empty());
    server.roundtrip(&mut app);
    assert_eq!(client_buttons(&app), [(BTN_LEFT, true), (BTN_LEFT, false)]);
    assert!(client_keys(&app).is_empty());
    // Mouse keys are still on.
    tap(&mut server, KP_4, 40);
    assert_eq!(pointer(&server), (rest.0 - 1.0, rest.1));
}

#[test]
fn losing_the_keyboard_focus_of_the_host_stops_the_pointer() {
    let mut server = server_on();
    server.state.on_pointer_motion((200.0, 200.0).into(), 1);
    press(&mut server, KP_6, 10);
    let run = server.state.mouse_keys.run();
    server.state.recover_host_input(&[Keycode::new(KP_6)], &[], 20);
    assert!(!server.state.mouse_keys_step(run, Duration::from_millis(1_000)));
    assert_eq!(pointer(&server), (201.0, 200.0));
    assert!(seat_keys(&server).is_empty());
}

#[test]
fn switching_off_gives_the_keypad_back() {
    let (mut server, mut app, _window) = pointed_app();
    tap(&mut server, KP_0, 10);
    press(&mut server, KP_6, 20);
    let rest = pointer(&server);
    server.state.configure_mouse_keys(false);
    assert!(server.state.buttons_down.is_empty(), "the held button is let go");
    // The key that moved the pointer is still down; its release is not typed.
    release(&mut server, KP_6, 30);
    assert!(server.state.mouse_keys.is_idle());
    tap(&mut server, KP_6, 40);
    server.roundtrip(&mut app);
    assert_eq!(client_keys(&app), [(KP_6, true), (KP_6, false)]);
    assert_eq!(pointer(&server), rest);
}

#[test]
fn a_config_reload_switches_mouse_keys() {
    let directory = std::env::temp_dir().join(format!("mm-mouse-keys-reload-{}", std::process::id()));
    std::fs::create_dir(&directory).unwrap();
    let path = directory.join("config.toml");
    std::fs::write(&path, "[accessibility]\nmouse_keys = true\n").unwrap();

    let mut server = TestServer::new();
    server.state.on_pointer_motion((200.0, 200.0).into(), 1);
    server.state.config_path = Some(path.clone());
    server.state.request_config_reload();
    let deadline = Instant::now() + Duration::from_secs(5);
    while server.state.config_reload.is_pending() {
        server.pump();
        assert!(Instant::now() < deadline, "reload did not complete");
    }
    assert!(server.state.config.accessibility.mouse_keys);
    tap(&mut server, KP_6, 10);
    assert_eq!(pointer(&server), (201.0, 200.0));

    std::fs::write(&path, "[accessibility]\nmouse_keys = false\n").unwrap();
    server.state.request_config_reload();
    let deadline = Instant::now() + Duration::from_secs(5);
    while server.state.config_reload.is_pending() {
        server.pump();
        assert!(Instant::now() < deadline, "reload did not complete");
    }
    let _ = std::fs::remove_dir_all(&directory);
    assert!(!server.state.config.accessibility.mouse_keys);
    press(&mut server, KP_6, 20);
    assert_eq!(seat_keys(&server), [KP_6]);
    assert_eq!(pointer(&server), (201.0, 200.0));
    release(&mut server, KP_6, 21);
}

/// A server with one IPC `subscribe` client attached and mouse keys still
/// off, so the first `mouse_keys` line read afterwards is the first change.
fn subscribed(name: &str) -> (TestServer, BufReader<UnixStream>) {
    let mut server = TestServer::new();
    let path = std::env::temp_dir().join(format!("mm-ipc-mouse-keys-{name}-{}.sock", std::process::id()));
    server.state.ipc_server = Some(crate::ipc::IpcServer::bind(path.clone()).unwrap());
    let mut subscriber = UnixStream::connect(&path).unwrap();
    subscriber.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    subscriber.write_all(b"subscribe\n").unwrap();
    server.state.poll_ipc();
    let mut lines = BufReader::new(subscriber);
    let mut line = String::new();
    lines.read_line(&mut line).expect("the subscription is acknowledged");
    assert_eq!(line, "{\"ok\":true,\"subscribed\":true}\n");
    (server, lines)
}

/// The next `mouse_keys` event; lines about anything else are skipped.
fn mouse_line(lines: &mut BufReader<UnixStream>) -> String {
    loop {
        let mut line = String::new();
        let read = lines.read_line(&mut line).expect("an IPC line before the read timeout");
        assert_ne!(read, 0, "the IPC stream closed");
        if line.starts_with("{\"event\":\"mouse_keys\",") {
            return line;
        }
    }
}

/// The event line for this reading; `held` is the content of its JSON array.
fn mouse_event(enabled: bool, button: &str, held: &str) -> String {
    format!("{{\"event\":\"mouse_keys\",\"enabled\":{enabled},\"button\":\"{button}\",\"held\":[{held}]}}\n")
}

fn mouse_status(server: &mut TestServer) -> String {
    let status = server.state.handle_ipc_request(IpcRequest::Status);
    let start = status.find("\"mouse_keys\":").expect("status has a mouse_keys member");
    let end = start + status[start..].find('}').expect("the member is an object") + 1;
    status[start..end].to_owned()
}

#[test]
fn subscribers_are_told_the_chosen_button_and_what_stays_down() {
    let (mut server, mut lines) = subscribed("events");
    assert_eq!(mouse_status(&mut server), "\"mouse_keys\":{\"enabled\":false,\"button\":\"left\",\"held\":[]}");
    server.state.configure_mouse_keys(true);
    assert_eq!(mouse_line(&mut lines), mouse_event(true, "left", ""));

    // Moving the pointer and clicking are not news: the next line is the next choice.
    tap(&mut server, KP_6, 10);
    tap(&mut server, KP_5, 20);
    tap(&mut server, KP_PLUS, 30);
    tap(&mut server, KP_MINUS, 40);
    assert_eq!(mouse_line(&mut lines), mouse_event(true, "right", ""));
    // 0 keeps the chosen button down until `.` lets go.
    tap(&mut server, KP_0, 50);
    assert_eq!(mouse_line(&mut lines), mouse_event(true, "right", "\"right\""));
    assert_eq!(mouse_status(&mut server), "\"mouse_keys\":{\"enabled\":true,\"button\":\"right\",\"held\":[\"right\"]}");
    // Holding it again changes nothing, so nothing is sent.
    tap(&mut server, KP_0, 60);
    tap(&mut server, KP_DOT, 70);
    assert_eq!(mouse_line(&mut lines), mouse_event(true, "right", ""));

    // A hold that is ended for the user (lock, reload, a lost keyboard) is told as well.
    tap(&mut server, KP_0, 80);
    assert_eq!(mouse_line(&mut lines), mouse_event(true, "right", "\"right\""));
    server.state.reset_a11y_keys();
    assert_eq!(mouse_line(&mut lines), mouse_event(true, "right", ""));
    assert_eq!(mouse_status(&mut server), "\"mouse_keys\":{\"enabled\":true,\"button\":\"right\",\"held\":[]}");

    // Switched off, the reading is the plain one again.
    tap(&mut server, KP_0, 90);
    assert_eq!(mouse_line(&mut lines), mouse_event(true, "right", "\"right\""));
    server.state.configure_mouse_keys(false);
    assert_eq!(mouse_line(&mut lines), mouse_event(false, "left", ""));
    assert_eq!(mouse_status(&mut server), "\"mouse_keys\":{\"enabled\":false,\"button\":\"left\",\"held\":[]}");
    assert!(server.state.buttons_down.is_empty(), "no button is left down");
}
