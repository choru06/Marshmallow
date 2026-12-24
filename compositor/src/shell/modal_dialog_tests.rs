// SPDX-License-Identifier: GPL-3.0-or-later
//! xdg-dialog-v1 modal hints from a live client: a modal child owns its
//! parent's activation and opens centred on it.

use smithay::backend::input::ButtonState;
use wayland_client::{
    protocol::{wl_pointer, wl_touch},
    WEnum,
};
use wayland_protocols::xdg::dialog::v1::client::xdg_dialog_v1::XdgDialogV1;

use super::Hit;
use crate::test_support::{TestClient, TestServer, TestWindow};

const BTN_LEFT: u32 = 0x110;

fn click(server: &mut TestServer, client: &mut TestClient, point: (f64, f64)) {
    server.state.on_pointer_motion(point.into(), 1);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 3);
    server.roundtrip(client);
}

fn button_states(client: &TestClient) -> Vec<WEnum<wl_pointer::ButtonState>> {
    client.data.pointer_buttons.iter().map(|(_, _, state)| *state).collect()
}

fn touch_downs_on(client: &TestClient, surface: &wayland_client::protocol::wl_surface::WlSurface) -> usize {
    client
        .data
        .touch_events
        .iter()
        .filter(|event| matches!(event, wl_touch::Event::Down { surface: target, .. } if target == surface))
        .count()
}

/// Map a child that declares itself modal before its first commit, as GTK 4
/// and Qt do.
fn modal_dialog(
    server: &mut TestServer,
    client: &mut TestClient,
    parent: &TestWindow,
    width: i32,
    height: i32,
) -> (TestWindow, XdgDialogV1) {
    let qh = client.queue.handle();
    let surface = client.data.compositor.as_ref().expect("wl_compositor").create_surface(&qh, ());
    let xdg = client.data.wm_base.as_ref().expect("xdg_wm_base").get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    toplevel.set_parent(Some(&parent.toplevel));
    let dialog = client
        .data
        .dialog_manager
        .as_ref()
        .expect("xdg_wm_dialog_v1")
        .get_xdg_dialog(&toplevel, &qh, ());
    dialog.set_modal();
    surface.commit();
    server.roundtrip(client);
    xdg.ack_configure(client.latest_configure(&xdg));
    let buffer = server.buffer(client, width, height);
    xdg.set_window_geometry(0, 0, width, height);
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, width, height);
    surface.commit();
    server.roundtrip(client);
    let server_surface = server.surface(client, &surface);
    let window = server.state.window_for_surface(&server_surface).expect("mapped modal dialog");
    (TestWindow { surface, xdg, toplevel, server_surface, window, buffer }, dialog)
}

#[test]
fn dialog_global_is_advertised() {
    let mut server = TestServer::new();
    let client = server.connect();
    assert!(client.data.registry_interfaces.iter().any(|name| name == "xdg_wm_dialog_v1"));
    assert!(client.data.dialog_manager.is_some());
}

#[test]
fn modal_dialog_centres_on_parent_even_without_smart_placement() {
    let mut server = TestServer::new();
    server.state.config.smart_placement = false;
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    server.state.space.map_element(parent.window.clone(), (30, 40), false);

    // A plain transient keeps the configured (non-smart) placement.
    let plain = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));
    let plain_location = server.state.space.element_location(&plain.window).unwrap();
    assert_ne!(plain_location, (100, 100).into());

    let (modal, _dialog) = modal_dialog(&mut server, &mut client, &parent, 180, 120);
    let geometry = server.state.space.element_geometry(&modal.window).unwrap();
    assert_eq!(geometry.loc, (100, 100).into());
    assert_eq!(server.state.space.element_location(&parent.window), Some((30, 40).into()));
}

#[test]
fn modal_dialog_takes_activation_and_clicks_meant_for_its_parent() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    server.state.space.map_element(parent.window.clone(), (30, 40), false);
    let (modal, dialog) = modal_dialog(&mut server, &mut client, &parent, 180, 120);
    assert_eq!(server.state.focused_window(), Some(modal.window.clone()));
    assert_eq!(server.state.modal_target(&parent.window), modal.window);

    // Activation (Alt+Tab, xdg-activation, directional focus) is redirected.
    let other = server.window(&mut client, 200, 150);
    assert_eq!(server.state.focused_window(), Some(other.window.clone()));
    server.state.activate_window(&parent.window);
    server.roundtrip(&mut client);
    assert_eq!(server.state.focused_window(), Some(modal.window.clone()));
    assert_eq!(client.data.keyboard_focus, Some(modal.surface.clone()));

    // A click on a visible part of the parent focuses the dialog too.
    server.state.activate_window(&other.window);
    let location = server.state.space.element_location(&parent.window).unwrap();
    server.state.space.map_element(other.window.clone(), (600, 450), false);
    let point = (f64::from(location.x) + 5.0, f64::from(location.y) + 5.0);
    let hit = server.state.hit_test(point.into()).expect("parent under pointer").0;
    assert!(matches!(&hit, Hit::Window(window) if *window == parent.window));
    server.state.focus_on_press(&hit);
    assert_eq!(server.state.focused_window(), Some(modal.window.clone()));

    // Once the hint is withdrawn the parent is an ordinary window again.
    dialog.unset_modal();
    server.roundtrip(&mut client);
    server.state.activate_window(&parent.window);
    assert_eq!(server.state.focused_window(), Some(parent.window.clone()));
}

#[test]
fn dialog_that_becomes_modal_takes_focus_from_its_parent() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));
    server.state.activate_window(&parent.window);
    assert_eq!(server.state.focused_window(), Some(parent.window.clone()));

    let qh = client.queue.handle();
    let dialog = client
        .data
        .dialog_manager
        .as_ref()
        .expect("xdg_wm_dialog_v1")
        .get_xdg_dialog(&child.toplevel, &qh, ());
    dialog.set_modal();
    server.roundtrip(&mut client);
    assert_eq!(server.state.focused_window(), Some(child.window.clone()));

    // Destroying the dialog object withdraws the hint.
    dialog.destroy();
    server.roundtrip(&mut client);
    server.state.activate_window(&parent.window);
    assert_eq!(server.state.focused_window(), Some(parent.window));
}

#[test]
fn blocked_parent_gets_no_clicks_or_touches_until_the_hint_is_withdrawn() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    server.state.space.map_element(parent.window.clone(), (30, 40), false);
    let (modal, dialog) = modal_dialog(&mut server, &mut client, &parent, 180, 120);
    let other = server.window(&mut client, 200, 150);
    server.state.space.map_element(other.window.clone(), (600, 450), false);
    assert_eq!(server.state.focused_window(), Some(other.window.clone()));
    client.data.pointer_buttons.clear();

    // The click lands on the parent outside the dialog. It raises and
    // focuses the dialog but no button event reaches the client.
    click(&mut server, &mut client, (35.0, 45.0));
    assert_eq!(server.state.focused_window(), Some(modal.window.clone()));
    assert!(client.data.pointer_buttons.is_empty());
    assert!(server.state.modal_blocked_buttons.is_empty());
    assert!(!server.state.seat.get_pointer().unwrap().is_grabbed());
    // Pointer focus itself still follows the cursor onto the parent.
    let entered = client.data.pointer_events.iter().rev().find_map(|event| match event {
        wl_pointer::Event::Enter { surface, .. } => Some(surface.clone()),
        _ => None,
    });
    assert_eq!(entered, Some(parent.surface.clone()));

    // A tap is withheld the same way.
    server.state.activate_window(&other.window);
    let slot = Some(0).into();
    server.state.on_touch_down(slot, (35.0, 45.0).into(), 4);
    server.state.on_touch_up(slot, 5);
    server.state.on_touch_frame();
    server.roundtrip(&mut client);
    assert_eq!(server.state.focused_window(), Some(modal.window.clone()));
    assert_eq!(touch_downs_on(&client, &parent.surface), 0);

    // Without the hint the parent receives its clicks and taps again.
    dialog.unset_modal();
    server.roundtrip(&mut client);
    click(&mut server, &mut client, (35.0, 45.0));
    assert_eq!(server.state.focused_window(), Some(parent.window.clone()));
    assert_eq!(
        button_states(&client),
        [WEnum::Value(wl_pointer::ButtonState::Pressed), WEnum::Value(wl_pointer::ButtonState::Released)]
    );
    server.state.on_touch_down(slot, (35.0, 45.0).into(), 6);
    server.state.on_touch_up(slot, 7);
    server.state.on_touch_frame();
    server.roundtrip(&mut client);
    assert_eq!(touch_downs_on(&client, &parent.surface), 1);
}

#[test]
fn press_held_when_the_dialog_turns_modal_still_gets_its_release() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    server.state.space.map_element(parent.window.clone(), (30, 40), false);
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));
    server.state.space.map_element(child.window.clone(), (600, 450), false);
    server.state.activate_window(&parent.window);
    client.data.pointer_buttons.clear();

    server.state.on_pointer_motion((35.0, 45.0).into(), 1);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
    let qh = client.queue.handle();
    let dialog = client
        .data
        .dialog_manager
        .as_ref()
        .expect("xdg_wm_dialog_v1")
        .get_xdg_dialog(&child.toplevel, &qh, ());
    dialog.set_modal();
    server.roundtrip(&mut client);
    assert_eq!(server.state.focused_window(), Some(child.window.clone()));

    // The press began before the parent was blocked, so its release is
    // delivered and the client is not left with a held button.
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 3);
    server.roundtrip(&mut client);
    let pressed_and_released =
        [WEnum::Value(wl_pointer::ButtonState::Pressed), WEnum::Value(wl_pointer::ButtonState::Released)];
    assert_eq!(button_states(&client), pressed_and_released);
    assert!(!server.state.seat.get_pointer().unwrap().is_grabbed());

    // A new press on the now blocked parent is withheld with its release.
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 4);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 5);
    server.roundtrip(&mut client);
    assert_eq!(button_states(&client), pressed_and_released);
    assert!(server.state.modal_blocked_buttons.is_empty());
}
