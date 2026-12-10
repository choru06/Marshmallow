// SPDX-License-Identifier: GPL-3.0-or-later

use super::*;
use crate::{ipc::IpcRequest, test_support::TestServer};
use smithay::input::keyboard::{Keycode, XkbConfig};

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
