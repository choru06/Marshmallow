// SPDX-License-Identifier: GPL-3.0-or-later
//! Screen-reader keyboard monitor through the real keyboard path.

use super::*;
use crate::{a11y_dbus::A11yBus, a11y_keyboard::Delivery, state::LockState, test_support::TestServer};
use smithay::input::keyboard::Keycode;
use tokio::sync::mpsc::UnboundedReceiver;

const READER: &str = ":1.42";
const INSERT_KEYSYM: u32 = 0xff63;
// xkb keycodes (evdev + 8).
const INSERT: u32 = 118;
const KEY_A: u32 = 38;
const SUPER_L: u32 = 133;
const SHIFT_L: u32 = 50;
const KEY_E: u32 = 26;
const CTRL_L: u32 = 37;
const ALT_L: u32 = 64;
const ESC: u32 = 9;
// evdev codes the client sees.
const EV_INSERT: u32 = 110;
const EV_A: u32 = 30;

fn tap(server: &mut TestServer, keycode: u32, time: u32) {
    server.state.on_key(Keycode::from(keycode), KeyState::Pressed, time);
    server.state.on_key(Keycode::from(keycode), KeyState::Released, time + 1);
}

fn drain(receiver: &mut UnboundedReceiver<Vec<Delivery>>) -> Vec<Delivery> {
    let mut all = Vec::new();
    while let Ok(batch) = receiver.try_recv() {
        all.extend(batch);
    }
    all
}

fn client_keys(keys: &[(u32, u32, wayland_client::WEnum<wayland_client::protocol::wl_keyboard::KeyState>)]) -> Vec<u32> {
    keys.iter().map(|(_, key, _)| *key).collect()
}

fn monitored_server() -> (TestServer, UnboundedReceiver<Vec<Delivery>>) {
    let mut server = TestServer::new();
    let (bus, receiver) = A11yBus::capture();
    server.state.a11y_bus = Some(bus);
    (server, receiver)
}

#[test]
fn grabbed_reader_key_goes_only_to_the_reader_and_other_keys_still_reach_the_app() {
    let (mut server, mut signals) = monitored_server();
    let mut app = server.connect();
    let window = server.window(&mut app, 300, 200);
    server.state.activate_window(&window.window);
    server.roundtrip(&mut app);
    app.data.keyboard_keys.clear();
    {
        let mut monitor = server.state.a11y.monitor();
        monitor.set_watched(READER, true).unwrap();
        monitor.set_key_grabs(READER, &[INSERT_KEYSYM], &[]).unwrap();
    }

    tap(&mut server, INSERT, 10);
    tap(&mut server, KEY_A, 20);
    server.roundtrip(&mut app);

    let keys = client_keys(&app.data.keyboard_keys);
    assert!(!keys.contains(&EV_INSERT), "Insert is the reader's");
    assert_eq!(keys, [EV_A, EV_A], "A is still the app's");
    let seen: Vec<_> = drain(&mut signals).iter().map(|d| (d.client.clone(), d.event.keycode, d.event.released)).collect();
    assert_eq!(seen, [
        (READER.to_owned(), INSERT as u16, false), (READER.to_owned(), INSERT as u16, true),
        (READER.to_owned(), KEY_A as u16, false), (READER.to_owned(), KEY_A as u16, true),
    ]);
}

#[test]
fn locked_session_reports_nothing_and_grabs_nothing() {
    let (mut server, mut signals) = monitored_server();
    server.state.a11y.monitor().set_grab_all(READER, true).unwrap();
    server.state.lock = LockState::Locked;
    tap(&mut server, KEY_A, 10);
    assert!(drain(&mut signals).is_empty(), "a lock-screen password must never reach a monitor");
    server.state.lock = LockState::Unlocked;
    tap(&mut server, KEY_A, 20);
    assert_eq!(drain(&mut signals).len(), 2, "reporting resumes after unlock");
}

#[test]
fn a_full_grab_owns_the_normal_request_but_not_the_emergency_exit() {
    let (mut server, mut signals) = monitored_server();
    {
        let mut monitor = server.state.a11y.monitor();
        monitor.set_watched(READER, true).unwrap();
        monitor.set_grab_all(READER, true).unwrap();
    }
    for key in [SUPER_L, SHIFT_L, KEY_E] {
        server.state.on_key(Keycode::from(key), KeyState::Pressed, 10);
    }
    assert!(server.state.suppressed_keys.is_empty(), "the reader owns normal shortcuts");
    for key in [KEY_E, SHIFT_L, SUPER_L] {
        server.state.on_key(Keycode::from(key), KeyState::Released, 11);
    }
    for key in [SUPER_L, CTRL_L, ALT_L, ESC] {
        server.state.on_key(Keycode::from(key), KeyState::Pressed, 12);
    }
    assert_eq!(server.state.suppressed_keys, [Keycode::from(ESC)], "the compositor owns emergency exit");
    for key in [ESC, ALT_L, CTRL_L, SUPER_L] {
        server.state.on_key(Keycode::from(key), KeyState::Released, 13);
    }
    assert!(server.state.suppressed_keys.is_empty());
    let seen: Vec<_> = drain(&mut signals).iter()
        .filter(|d| [KEY_E, ESC].contains(&u32::from(d.event.keycode)))
        .map(|d| (u32::from(d.event.keycode), d.event.released))
        .collect();
    assert_eq!(seen, [(KEY_E, false), (KEY_E, true), (ESC, false), (ESC, true)]);
}
