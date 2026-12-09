// SPDX-License-Identifier: GPL-3.0-or-later
//! Popup interaction uses the same input authority and focus policy on every device.

use super::*;
use crate::test_support::{TestClient, TestServer, TestWindow};
use wayland_client::{protocol::{wl_pointer, wl_surface::WlSurface, wl_touch}, WEnum};
use wayland_protocols::xdg::shell::client::{
    xdg_popup::XdgPopup,
    xdg_positioner::{Anchor, Gravity},
    xdg_surface::XdgSurface,
};

struct Popup {
    surface: WlSurface,
    xdg: XdgSurface,
    role: XdgPopup,
}

fn popup(server: &mut TestServer, client: &mut TestClient, parent: &XdgSurface, serial: u32) -> Popup {
    let qh = client.queue.handle();
    let wm = client.data.wm_base.as_ref().unwrap();
    let positioner = wm.create_positioner(&qh, ());
    positioner.set_size(120, 80);
    positioner.set_anchor_rect(10, 10, 10, 10);
    positioner.set_anchor(Anchor::BottomRight);
    positioner.set_gravity(Gravity::BottomRight);
    let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = wm.get_xdg_surface(&surface, &qh, ());
    let role = xdg.get_popup(Some(parent), &positioner, &qh, ());
    role.grab(client.data.seat.as_ref().unwrap(), serial);
    positioner.destroy();
    surface.commit();
    server.roundtrip(client);
    xdg.ack_configure(client.latest_configure(&xdg));
    let buffer = server.buffer(client, 120, 80);
    xdg.set_window_geometry(0, 0, 120, 80);
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, 120, 80);
    surface.commit();
    server.roundtrip(client);
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&surface));
    Popup { surface, xdg, role }
}

fn pointer_popup(server: &mut TestServer, client: &mut TestClient, parent: &TestWindow) -> Popup {
    let geometry = server.state.space.element_geometry(&parent.window).unwrap();
    server.state.on_pointer_motion(geometry.loc.to_f64() + Point::from((10.0, 10.0)), 1);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
    server.roundtrip(client);
    let serial = client.data.pointer_buttons.last().unwrap().0;
    let popup = popup(server, client, &parent.xdg, serial);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 3);
    server.roundtrip(client);
    popup
}

fn token(server: &mut TestServer, client: &mut TestClient, serial: u32, surface: &WlSurface) -> String {
    let token = client.data.activation.as_ref().unwrap().get_activation_token(&client.queue.handle(), ());
    token.set_serial(serial, client.data.seat.as_ref().unwrap());
    token.set_surface(surface);
    token.commit();
    server.roundtrip(client);
    let value = client.data.activation_tokens.pop().unwrap();
    token.destroy();
    value
}

#[test]
fn touch_in_popup_authorizes_submenu_but_not_an_unrelated_activation() {
    let mut server = TestServer::new();
    let mut peer = server.connect();
    let target = server.window(&mut peer, 200, 100);
    server.state.space.map_element(target.window.clone(), (500, 100), false);
    let mut client = server.connect();
    let parent = server.window(&mut client, 300, 200);
    server.state.space.map_element(parent.window.clone(), (100, 100), false);
    let menu = pointer_popup(&mut server, &mut client, &parent);

    let slot = Some(0).into();
    server.state.on_touch_down(slot, (140.0, 140.0).into(), 4);
    server.state.on_touch_frame();
    server.roundtrip(&mut client);
    let serial = client.data.touch_events.iter().find_map(|event| match event {
        wl_touch::Event::Down { serial, surface, .. } if surface == &menu.surface => Some(*serial),
        _ => None,
    }).expect("touch press delivered to the popup");
    server.state.on_touch_up(slot, 5);
    server.state.on_touch_frame();
    let value = token(&mut server, &mut client, serial, &menu.surface);
    peer.data.activation.as_ref().unwrap().activate(value, &target.surface);
    server.roundtrip(&mut peer);
    server.roundtrip(&mut client);
    assert_eq!(server.state.focused_window().as_ref(), Some(&parent.window),
        "popup touch must not gain stronger authority than popup keys or clicks");
    assert!(client.data.dismissed_popups.is_empty());

    let submenu = popup(&mut server, &mut client, &menu.xdg, serial);
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&submenu.surface));
}

#[test]
fn outside_popup_click_focuses_its_target_and_keeps_the_release_paired() {
    let mut server = TestServer::new();
    let mut peer = server.connect();
    let target = server.window(&mut peer, 200, 160);
    server.state.space.map_element(target.window.clone(), (500, 100), false);
    let mut client = server.connect();
    let parent = server.window(&mut client, 300, 200);
    server.state.space.map_element(parent.window.clone(), (100, 100), false);
    let menu = pointer_popup(&mut server, &mut client, &parent);
    client.data.pointer_buttons.clear();
    peer.data.pointer_buttons.clear();

    server.state.on_pointer_motion((520.0, 120.0).into(), 4);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 5);
    server.roundtrip(&mut client);
    server.roundtrip(&mut peer);
    assert!(client.data.dismissed_popups.contains(&menu.role));
    assert_eq!(peer.data.keyboard_focus.as_ref(), Some(&target.surface));
    assert_eq!(server.state.focused_window().as_ref(), Some(&target.window));

    // Moving over the old root while held must not redirect the release.
    server.state.on_pointer_motion((110.0, 110.0).into(), 6);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 7);
    server.roundtrip(&mut client);
    server.roundtrip(&mut peer);
    let states: Vec<_> = peer.data.pointer_buttons.iter().map(|(_, _, state)| *state).collect();
    assert_eq!(states, [WEnum::Value(wl_pointer::ButtonState::Pressed), WEnum::Value(wl_pointer::ButtonState::Released)]);
    assert!(client.data.pointer_buttons.is_empty(), "popup dismissal must not split press ownership");
}

#[test]
fn outside_popup_click_also_dismisses_for_another_window_of_the_same_client() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let target = server.window(&mut client, 200, 160);
    server.state.space.map_element(target.window.clone(), (500, 100), false);
    let parent = server.window(&mut client, 300, 200);
    server.state.space.map_element(parent.window.clone(), (100, 100), false);
    let menu = pointer_popup(&mut server, &mut client, &parent);

    server.state.on_pointer_motion((520.0, 120.0).into(), 4);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 5);
    server.roundtrip(&mut client);
    assert!(client.data.dismissed_popups.contains(&menu.role));
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&target.surface));
    assert_eq!(server.state.focused_window().as_ref(), Some(&target.window));
}
