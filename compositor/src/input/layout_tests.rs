// SPDX-License-Identifier: GPL-3.0-or-later

use super::*;
use crate::{ipc::IpcRequest, test_support::{TestClientState, TestServer}};
use smithay::input::keyboard::{Keycode, XkbConfig};
use std::sync::{Arc, OnceLock};
use wayland_client::{
    delegate_noop,
    protocol::{wl_keyboard, wl_registry::{self, WlRegistry}},
    Connection, Dispatch, QueueHandle, WEnum,
};
use wayland_protocols::wp::keyboard_shortcuts_inhibit::zv1::client::{
    zwp_keyboard_shortcuts_inhibit_manager_v1::ZwpKeyboardShortcutsInhibitManagerV1,
    zwp_keyboard_shortcuts_inhibitor_v1::ZwpKeyboardShortcutsInhibitorV1,
};

// Use the existing socket-pair fixture and queue without changing its shared
// registry bindings. Only this additional registry discovers the inhibitor.
pub(super) type InhibitorRegistry = Arc<OnceLock<ZwpKeyboardShortcutsInhibitManagerV1>>;

impl Dispatch<WlRegistry, InhibitorRegistry> for TestClientState {
    fn event(
        _: &mut Self, registry: &WlRegistry, event: wl_registry::Event,
        manager: &InhibitorRegistry, _: &Connection, qh: &QueueHandle<Self>,
    ) {
        if let wl_registry::Event::Global { name, interface, .. } = event {
            if interface == "zwp_keyboard_shortcuts_inhibit_manager_v1" {
                assert!(manager.set(registry.bind(name, 1, qh, ())).is_ok());
            }
        }
    }
}

delegate_noop!(TestClientState: ignore ZwpKeyboardShortcutsInhibitManagerV1);
delegate_noop!(TestClientState: ignore ZwpKeyboardShortcutsInhibitorV1);

fn two_layouts(server: &mut TestServer) {
    let keyboard = server.state.seat.get_keyboard().unwrap();
    keyboard.set_xkb_config(&mut server.state, XkbConfig {
        layout: "us,de", ..XkbConfig::default()
    }).unwrap();
}

#[test]
fn layout_action_reports_live_xkb_state_and_wraps_without_releasing_held_modifiers() {
    let mut server = TestServer::new();
    two_layouts(&mut server);
    let ctrl = Keycode::from(29u32 + 8);
    server.state.on_key(ctrl, KeyState::Pressed, 1);
    let keyboard = server.state.seat.get_keyboard().unwrap();
    for expected in ["English (US)", "German", "English (US)"] {
        let status = server.state.handle_ipc_request(IpcRequest::Status);
        assert!(status.contains(&format!("\"keyboard_layout\":\"{expected}\"")), "{status}");
        assert!(keyboard.modifier_state().ctrl);
        let reply = server.state.handle_ipc_request(IpcRequest::Action("switch-keyboard-layout".into()));
        assert!(reply.contains("\"ok\":true"), "{reply}");
    }
    server.state.on_key(ctrl, KeyState::Released, 2);
    assert!(!keyboard.modifier_state().ctrl);
}

#[test]
fn default_and_custom_layout_shortcuts_work_while_locked() {
    for custom in [false, true] {
        let mut server = TestServer::new();
        two_layouts(&mut server);
        if custom {
            server.state.config = crate::config::parse(
                "default_bindings = false\n[[binding]]\nkeys = \"Super+space\"\naction = \"switch-keyboard-layout\""
            ).unwrap();
        }
        let mut locker = server.connect();
        let _lock = locker.data.lock_manager.as_ref().unwrap().lock(&locker.queue.handle(), ());
        server.roundtrip(&mut locker);
        assert!(server.state.lock.is_locked());
        // Linux evdev Super_L and space, translated to XKB keycodes.
        for (code, state) in [(125u32, KeyState::Pressed), (57, KeyState::Pressed),
            (57, KeyState::Released), (125, KeyState::Released)] {
            server.state.on_key(Keycode::from(code + 8), state, 1);
        }
        let status = server.state.handle_ipc_request(IpcRequest::Status);
        assert!(status.contains("\"keyboard_layout\":\"German\""), "{status}");
        assert!(server.state.seat.get_keyboard().unwrap().pressed_keys().is_empty());
    }
}

#[test]
fn layout_shortcut_is_forwarded_without_switching_while_client_inhibits_shortcuts() {
    for custom in [false, true] {
        let mut server = TestServer::new();
        two_layouts(&mut server);
        if custom {
            server.state.config = crate::config::parse(
                "default_bindings = false\n[[binding]]\nkeys = \"Super+space\"\naction = \"switch-keyboard-layout\"\nallow_when_locked = true"
            ).unwrap();
        }
        let mut client = server.connect();
        let window = server.window(&mut client, 240, 160);
        assert_eq!(client.data.keyboard_focus.as_ref(), Some(&window.surface));
        let manager = InhibitorRegistry::default();
        let qh = client.queue.handle();
        let _registry = client.connection.display().get_registry(&qh, manager.clone());
        server.roundtrip(&mut client);
        let inhibitor = manager.get().expect("shortcuts inhibitor manager").inhibit_shortcuts(
            &window.surface, client.data.seat.as_ref().unwrap(), &qh, (),
        );
        server.roundtrip(&mut client);
        assert!(server.state.seat.keyboard_shortcuts_inhibited());
        client.data.keyboard_keys.clear();

        for (code, state) in [(125u32, KeyState::Pressed), (57, KeyState::Pressed),
            (57, KeyState::Released), (125, KeyState::Released)] {
            server.state.on_key(Keycode::from(code + 8), state, 1);
        }
        server.roundtrip(&mut client);

        assert_eq!(server.state.active_keyboard_layout_name().as_deref(), Some("English (US)"));
        let keys: Vec<_> = client.data.keyboard_keys.iter()
            .map(|(_, key, state)| (*key, *state)).collect();
        assert_eq!(keys, [
            (125, WEnum::Value(wl_keyboard::KeyState::Pressed)),
            (57, WEnum::Value(wl_keyboard::KeyState::Pressed)),
            (57, WEnum::Value(wl_keyboard::KeyState::Released)),
            (125, WEnum::Value(wl_keyboard::KeyState::Released)),
        ]);
        assert!(server.state.seat.get_keyboard().unwrap().pressed_keys().is_empty());

        // Ending inhibition restores the shortcut and consumes both space
        // edges, with no stale suppression left from the forwarded chord.
        inhibitor.destroy();
        server.roundtrip(&mut client);
        assert!(!server.state.seat.keyboard_shortcuts_inhibited());
        client.data.keyboard_keys.clear();
        for (code, state) in [(125u32, KeyState::Pressed), (57, KeyState::Pressed),
            (57, KeyState::Released), (125, KeyState::Released)] {
            server.state.on_key(Keycode::from(code + 8), state, 2);
        }
        server.roundtrip(&mut client);
        assert_eq!(server.state.active_keyboard_layout_name().as_deref(), Some("German"));
        assert_eq!(client.data.keyboard_keys.iter().map(|(_, key, state)| (*key, *state)).collect::<Vec<_>>(), [
            (125, WEnum::Value(wl_keyboard::KeyState::Pressed)),
            (125, WEnum::Value(wl_keyboard::KeyState::Released)),
        ]);
        assert!(server.state.seat.get_keyboard().unwrap().pressed_keys().is_empty());
    }
}

#[test]
fn shifted_physical_bracket_shortcuts_move_the_window_between_outputs() {
    let mut server = TestServer::new();
    let extra = crate::backend::headless::virtual_outputs(
        &server.state.output, &[((640, 480), 60_000)],
    ).unwrap();
    server.state.add_extra_outputs(extra);
    let keyboard = server.state.seat.get_keyboard().unwrap();
    keyboard.set_xkb_config(&mut server.state, XkbConfig {
        layout: "us", ..XkbConfig::default()
    }).unwrap();
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    server.state.space.map_element(window.window.clone(), (100, 100), false);
    server.state.activate_window(&window.window);
    server.pointer_motion((150.0, 150.0).into());

    // Real US XKB input: Shift changes the modified symbols to braces. The
    // default bindings must still match the physical bracket keys via raw syms.
    for (bracket, expected) in [(27u32, (900, 100)), (26, (100, 100))] {
        for code in [125u32, 56, 42, bracket] {
            server.state.on_key(Keycode::from(code + 8), KeyState::Pressed, 1);
        }
        for code in [bracket, 42, 56, 125] {
            server.state.on_key(Keycode::from(code + 8), KeyState::Released, 2);
        }
        server.roundtrip(&mut client);
        assert_eq!(server.state.space.element_location(&window.window), Some(expected.into()));
        assert!(keyboard.pressed_keys().is_empty());
        assert!(!client.data.keyboard_keys.iter().any(|(_, key, _)| *key == bracket));
        client.data.keyboard_keys.clear();
    }
}
