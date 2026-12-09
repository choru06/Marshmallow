// SPDX-License-Identifier: GPL-3.0-or-later
//! Real Wayland requests must not turn guessed serials into keyboard grabs.

use smithay::{backend::input::KeyState, utils::SERIAL_COUNTER};
use wayland_client::protocol::wl_surface::WlSurface;
use wayland_protocols::xdg::shell::client::{xdg_popup::XdgPopup, xdg_surface::XdgSurface};

use crate::test_support::{TestClient, TestServer};

const BTN_LEFT: u32 = 0x110;

fn popup(
    server: &mut TestServer,
    client: &mut TestClient,
    parent: &XdgSurface,
    serial: u32,
) -> (WlSurface, XdgSurface, XdgPopup) {
    let qh = client.queue.handle();
    let wm = client.data.wm_base.as_ref().unwrap();
    let positioner = wm.create_positioner(&qh, ());
    positioner.set_size(60, 40);
    positioner.set_anchor_rect(0, 0, 10, 10);
    let surface = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_surface(&qh, ());
    let xdg = wm.get_xdg_surface(&surface, &qh, ());
    let popup = xdg.get_popup(Some(parent), &positioner, &qh, ());
    popup.grab(client.data.seat.as_ref().unwrap(), serial);
    positioner.destroy();
    server.roundtrip(client);
    (surface, xdg, popup)
}

#[test]
fn background_popup_cannot_steal_keyboard_with_a_guessed_serial() {
    let mut server = TestServer::new();
    let mut background = server.connect();
    let first = server.window(&mut background, 300, 200);
    let mut foreground = server.connect();
    let second = server.window(&mut foreground, 300, 200);
    let (_, _, rejected) = popup(&mut server, &mut background, &first.xdg, 0);
    server.roundtrip(&mut foreground);

    assert!(background.data.dismissed_popups.contains(&rejected));
    assert!(!server.state.seat.get_keyboard().unwrap().is_grabbed());
    assert_eq!(
        foreground.data.keyboard_focus.as_ref(),
        Some(&second.surface)
    );
}

#[test]
fn keyboard_enter_serial_does_not_authorize_a_popup() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let enter = client.data.keyboard_enter_serial.unwrap();
    let (_, _, rejected) = popup(&mut server, &mut client, &window.xdg, enter);

    assert!(client.data.dismissed_popups.contains(&rejected));
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&window.surface));
}

#[test]
fn pointer_press_in_another_window_of_the_same_client_cannot_authorize_a_popup() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 300, 200);
    let second = server.window(&mut client, 300, 200);
    let serial = server.pointer_press(&second.server_surface, BTN_LEFT);
    let (_, _, rejected) = popup(&mut server, &mut client, &first.xdg, serial.into());

    assert!(client.data.dismissed_popups.contains(&rejected));
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&second.surface));
}

#[test]
fn real_pointer_press_authorizes_popup_and_nested_popup_with_the_same_trigger() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let serial = server.pointer_press(&window.server_surface, BTN_LEFT);
    let (_, first_xdg, first) = popup(&mut server, &mut client, &window.xdg, serial.into());
    let (second_surface, _, second) = popup(&mut server, &mut client, &first_xdg, serial.into());

    assert!(!client.data.dismissed_popups.contains(&first));
    assert!(!client.data.dismissed_popups.contains(&second));
    assert!(server.state.seat.get_keyboard().unwrap().is_grabbed());
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&second_surface));
}

#[test]
fn nested_popup_with_an_unrelated_serial_is_dismissed_without_revoking_parent() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let serial = server.pointer_press(&window.server_surface, BTN_LEFT);
    let (first_surface, first_xdg, first) =
        popup(&mut server, &mut client, &window.xdg, serial.into());
    let forged = SERIAL_COUNTER.next_serial();
    let (_, _, rejected) = popup(&mut server, &mut client, &first_xdg, forged.into());

    assert!(client.data.dismissed_popups.contains(&rejected));
    assert!(!client.data.dismissed_popups.contains(&first));
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&first_surface));
}

#[test]
fn a_rejected_popup_cannot_reenter_the_scene_on_a_late_commit() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let serial = server.pointer_press(&window.server_surface, BTN_LEFT);
    let (parent_surface, parent_xdg, parent_popup) =
        popup(&mut server, &mut client, &window.xdg, serial.into());
    parent_surface.commit();
    server.roundtrip(&mut client);
    parent_xdg.ack_configure(client.latest_configure(&parent_xdg));
    let buffer = server.buffer(&client, 60, 40);
    parent_surface.attach(Some(&buffer), 0, 0);
    parent_surface.commit();
    server.roundtrip(&mut client);

    let (surface, xdg, rejected) = popup(&mut server, &mut client, &parent_xdg, 0);
    assert!(client.data.dismissed_popups.contains(&rejected));
    // A delayed initial commit after popup_done must not revive the dismissed
    // child or make the compositor configure it for presentation.
    surface.commit();
    server.roundtrip(&mut client);

    assert!(
        !client
            .data
            .configures
            .iter()
            .any(|(configured, _)| configured == &xdg),
        "dismissed popup must not be configured after its late commit"
    );
    let server_surface = server.surface(&client, &surface);
    assert!(server.state.popups.find_popup(&server_surface).is_none());
    assert!(!client.data.dismissed_popups.contains(&parent_popup));
    assert!(server.state.seat.get_keyboard().unwrap().is_grabbed());
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&parent_surface));
}

#[test]
fn real_keyboard_press_authorizes_popup_after_the_key_is_released() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    server.state.on_key(38u32.into(), KeyState::Pressed, 1);
    server.roundtrip(&mut client);
    let serial = client.data.keyboard_keys.last().unwrap().0;
    server.state.on_key(38u32.into(), KeyState::Released, 2);
    let (surface, _, accepted) = popup(&mut server, &mut client, &window.xdg, serial);

    assert!(!client.data.dismissed_popups.contains(&accepted));
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&surface));
}

#[test]
fn nested_popup_accepts_a_new_key_press_delivered_to_the_parent_popup() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let serial = server.pointer_press(&window.server_surface, BTN_LEFT);
    let (_, first_xdg, _) = popup(&mut server, &mut client, &window.xdg, serial.into());
    server.pointer_release(BTN_LEFT);
    server.state.on_key(38u32.into(), KeyState::Pressed, 2);
    server.roundtrip(&mut client);
    let serial = client.data.keyboard_keys.last().unwrap().0;
    server.state.on_key(38u32.into(), KeyState::Released, 3);
    let (surface, _, accepted) = popup(&mut server, &mut client, &first_xdg, serial);

    assert!(!client.data.dismissed_popups.contains(&accepted));
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&surface));
}

#[test]
fn touch_down_authorizes_popup_only_on_its_own_surface_tree() {
    use smithay::input::touch::{DownEvent, UpEvent};

    for correct_parent in [false, true] {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let first = server.window(&mut client, 300, 200);
        let second = server.window(&mut client, 300, 200);
        let touch = server.state.seat.get_touch().unwrap();
        let serial = SERIAL_COUNTER.next_serial();
        let slot = Some(0).into();
        // Real touch input registers the live contact with the compositor
        // before Smithay sees it; only such a contact may authorize a popup.
        assert!(server.state.touch_input.begin(smithay::input::touch::MotionEvent {
            slot,
            location: (100.0, 100.0).into(),
            time: 1,
        }));
        touch.down(
            &mut server.state,
            Some((second.server_surface.clone(), (0.0, 0.0).into())),
            &DownEvent {
                slot,
                location: (100.0, 100.0).into(),
                serial,
                time: 1,
            },
        );
        touch.frame(&mut server.state);
        let parent = if correct_parent {
            &second.xdg
        } else {
            &first.xdg
        };
        let (surface, _, requested) = popup(&mut server, &mut client, parent, serial.into());

        assert_eq!(
            client.data.dismissed_popups.contains(&requested),
            !correct_parent
        );
        let expected = if correct_parent {
            &surface
        } else {
            &second.surface
        };
        assert_eq!(client.data.keyboard_focus.as_ref(), Some(expected));
        touch.up(
            &mut server.state,
            &UpEvent {
                slot,
                serial: SERIAL_COUNTER.next_serial(),
                time: 2,
            },
        );
        touch.frame(&mut server.state);
    }
}

#[test]
fn a_keyboard_serial_loses_popup_authority_when_focus_moves_to_another_root() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 300, 200);
    server.state.on_key(38u32.into(), KeyState::Pressed, 1);
    server.roundtrip(&mut client);
    let serial = client.data.keyboard_keys.last().unwrap().0;
    server.state.on_key(38u32.into(), KeyState::Released, 2);
    let second = server.window(&mut client, 300, 200);
    let (_, _, rejected) = popup(&mut server, &mut client, &first.xdg, serial);

    assert!(client.data.dismissed_popups.contains(&rejected));
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&second.surface));
}

#[test]
fn hiding_a_popup_parent_releases_keyboard_focus_before_the_next_key() {
    for unmap in [false, true] {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let fallback = server.window(&mut client, 300, 200);
        let parent = server.window(&mut client, 300, 200);
        let serial = server.pointer_press(&parent.server_surface, BTN_LEFT);
        let (_, _, grabbed) = popup(&mut server, &mut client, &parent.xdg, serial.into());
        assert!(server.state.seat.get_keyboard().unwrap().is_grabbed());
        if unmap {
            parent.surface.attach(None, 0, 0);
            parent.surface.commit();
        } else {
            parent.toplevel.set_minimized();
        }
        server.roundtrip(&mut client);

        assert!(!server.state.seat.get_keyboard().unwrap().is_grabbed());
        assert!(client.data.dismissed_popups.contains(&grabbed));
        assert_eq!(client.data.keyboard_focus.as_ref(), Some(&fallback.surface));
        client.data.pointer_buttons.clear();
        server.pointer_release(BTN_LEFT);
        server.roundtrip(&mut client);
        assert!(
            client.data.pointer_buttons.is_empty(),
            "the held popup button must drain"
        );
    }
}

#[test]
fn popup_parent_destruction_does_not_restore_a_dead_keyboard_target() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let fallback = server.window(&mut client, 300, 200);
    let parent = server.window(&mut client, 300, 200);
    let serial = server.pointer_press(&parent.server_surface, BTN_LEFT);
    let (_, _, grabbed) = popup(&mut server, &mut client, &parent.xdg, serial.into());
    parent.toplevel.destroy();
    server.roundtrip(&mut client);

    assert!(!server.state.seat.get_keyboard().unwrap().is_grabbed());
    assert!(client.data.dismissed_popups.contains(&grabbed));
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&fallback.surface));
}

#[test]
fn an_exclusive_overlay_revokes_the_desktop_popup_keyboard_grab() {
    use wayland_protocols_wlr::layer_shell::v1::client::{
        zwlr_layer_shell_v1::Layer,
        zwlr_layer_surface_v1::{Anchor, KeyboardInteractivity},
    };

    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let serial = server.pointer_press(&window.server_surface, BTN_LEFT);
    let (_, _, grabbed) = popup(&mut server, &mut client, &window.xdg, serial.into());
    let mut panel = server.connect();
    let qh = panel.queue.handle();
    let surface = panel
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_surface(&qh, ());
    let role = panel.data.layer_shell.as_ref().unwrap().get_layer_surface(
        &surface,
        None,
        Layer::Overlay,
        "popup-focus-test".into(),
        &qh,
        (),
    );
    role.set_size(800, 80);
    role.set_anchor(Anchor::Top | Anchor::Left);
    role.set_keyboard_interactivity(KeyboardInteractivity::Exclusive);
    surface.commit();
    server.roundtrip(&mut panel);
    let (_, serial, width, height) = *panel.data.layer_configures.last().unwrap();
    role.ack_configure(serial);
    let buffer = server.buffer(&panel, width as i32, height as i32);
    surface.attach(Some(&buffer), 0, 0);
    surface.commit();
    server.roundtrip(&mut panel);
    server.roundtrip(&mut client);

    assert!(!server.state.seat.get_keyboard().unwrap().is_grabbed());
    assert!(client.data.dismissed_popups.contains(&grabbed));
    assert_eq!(panel.data.keyboard_focus.as_ref(), Some(&surface));

    server.pointer_release(BTN_LEFT);
    let serial = server.pointer_press(&window.server_surface, BTN_LEFT);
    let (_, _, rejected) = popup(&mut server, &mut client, &window.xdg, serial.into());
    server.roundtrip(&mut panel);
    assert!(client.data.dismissed_popups.contains(&rejected));
    assert_eq!(panel.data.keyboard_focus.as_ref(), Some(&surface));
}
