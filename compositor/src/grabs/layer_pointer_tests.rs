// SPDX-License-Identifier: GPL-3.0-or-later
//! Keep released buttons paired with their original gesture when a surface dies.

use super::*;
use crate::test_support::{TestClient, TestServer};
use smithay::{backend::input::ButtonState, utils::SERIAL_COUNTER};
use wayland_client::{protocol::{wl_buffer::WlBuffer, wl_pointer, wl_surface}, WEnum};
use wayland_protocols::xdg::shell::client::xdg_toplevel::ResizeEdge;
use wayland_protocols_wlr::layer_shell::v1::client::{
    zwlr_layer_shell_v1::Layer,
    zwlr_layer_surface_v1::{Anchor, ZwlrLayerSurfaceV1},
};

const LEFT: u32 = 0x110;
const RIGHT: u32 = 0x111;
const MIDDLE: u32 = 0x112;

struct TestLayer {
    surface: wl_surface::WlSurface,
    _role: ZwlrLayerSurfaceV1,
    _buffer: WlBuffer,
}

fn layer(server: &mut TestServer, client: &mut TestClient, kind: Layer) -> TestLayer {
    let qh = client.queue.handle();
    let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let role = client.data.layer_shell.as_ref().unwrap()
        .get_layer_surface(&surface, None, kind, "pointer-lifecycle-test".into(), &qh, ());
    role.set_size(0, 80);
    role.set_anchor(Anchor::Top | Anchor::Left | Anchor::Right);
    surface.commit();
    server.roundtrip(client);
    let (_, serial, width, height) = client.data.layer_configures.iter().rev()
        .find(|(candidate, _, _, _)| candidate == &role).unwrap();
    let (serial, width, height) = (*serial, *width as i32, *height as i32);
    role.ack_configure(serial);
    let buffer = server.buffer(client, width, height);
    surface.attach(Some(&buffer), 0, 0);
    surface.commit();
    server.roundtrip(client);
    TestLayer { surface, _role: role, _buffer: buffer }
}

fn motion(server: &mut TestServer, location: Point<f64, Logical>) {
    let pointer = server.state.seat.get_pointer().unwrap();
    let focus = server.state.hit_test(location).map(|(_, surface, origin)| (surface, origin));
    pointer.motion(&mut server.state, focus, &MotionEvent {
        location, serial: SERIAL_COUNTER.next_serial(), time: 10,
    });
    pointer.frame(&mut server.state);
}

fn button(server: &mut TestServer, button: u32, state: ButtonState) -> Serial {
    let pointer = server.state.seat.get_pointer().unwrap();
    let serial = SERIAL_COUNTER.next_serial();
    pointer.button(&mut server.state, &ButtonEvent { button, state, serial, time: 20 });
    pointer.frame(&mut server.state);
    serial
}

fn buttons(client: &TestClient) -> Vec<(u32, WEnum<wl_pointer::ButtonState>)> {
    client.data.pointer_buttons.iter().map(|(_, button, state)| (*button, *state)).collect()
}

fn layer_disappears_while_buttons_are_held(destroy: bool) {
    let mut server = TestServer::new();
    let mut exposed = server.connect();
    let fallback = layer(&mut server, &mut exposed, Layer::Top);
    let mut owner = server.connect();
    let target = layer(&mut server, &mut owner, Layer::Overlay);
    assert!(owner.data.pointer.is_some() && exposed.data.pointer.is_some());
    motion(&mut server, (100.0, 12.0).into());
    button(&mut server, LEFT, ButtonState::Pressed);
    button(&mut server, RIGHT, ButtonState::Pressed);
    server.roundtrip(&mut owner);
    server.roundtrip(&mut exposed);
    assert_eq!(buttons(&owner), vec![
        (LEFT, WEnum::Value(wl_pointer::ButtonState::Pressed)),
        (RIGHT, WEnum::Value(wl_pointer::ButtonState::Pressed)),
    ]);
    assert!(exposed.data.pointer_buttons.is_empty());
    owner.data.pointer_buttons.clear();
    owner.data.pointer_events.clear();
    exposed.data.pointer_events.clear();

    if destroy {
        target.surface.destroy();
    } else {
        target.surface.attach(None, 0, 0);
        target.surface.commit();
    }
    server.roundtrip(&mut owner);
    server.roundtrip(&mut exposed);
    let pointer = server.state.seat.get_pointer().unwrap();
    assert!(pointer.is_grabbed());
    assert!(pointer.grab_start_data().unwrap().focus.is_none(),
        "a destroyed focus must not make Smithay discard the drain grab");
    assert!(pointer.current_focus().is_none());

    motion(&mut server, (200.0, 25.0).into());
    button(&mut server, MIDDLE, ButtonState::Pressed);
    button(&mut server, LEFT, ButtonState::Released);
    motion(&mut server, (240.0, 35.0).into());
    button(&mut server, RIGHT, ButtonState::Released);
    server.roundtrip(&mut owner);
    server.roundtrip(&mut exposed);
    assert!(pointer.is_grabbed(), "a button pressed during draining must also be released");
    assert!(pointer.current_focus().is_none());
    assert!(owner.data.pointer_buttons.is_empty());
    assert!(exposed.data.pointer_events.is_empty(), "no enter, motion, or orphan button may leak");

    button(&mut server, MIDDLE, ButtonState::Released);
    server.roundtrip(&mut exposed);
    assert!(!pointer.is_grabbed());
    assert_eq!(pointer.current_focus(), Some(server.surface(&exposed, &fallback.surface)));
    assert!(exposed.data.pointer_buttons.is_empty());
    assert!(exposed.data.pointer_events.iter().any(|event| matches!(event,
        wl_pointer::Event::Enter { surface, surface_x, surface_y, .. }
            if surface == &fallback.surface && *surface_x == 240.0 && *surface_y == 35.0)));
    button(&mut server, LEFT, ButtonState::Pressed);
    button(&mut server, LEFT, ButtonState::Released);
    server.roundtrip(&mut exposed);
    server.roundtrip(&mut owner);
    assert_eq!(buttons(&exposed), vec![
        (LEFT, WEnum::Value(wl_pointer::ButtonState::Pressed)),
        (LEFT, WEnum::Value(wl_pointer::ButtonState::Released)),
    ]);
    assert!(owner.data.pointer_buttons.is_empty());
}

#[test]
fn layer_unmap_drains_held_and_new_buttons_before_focusing_another_client() {
    layer_disappears_while_buttons_are_held(false);
}

#[test]
fn layer_surface_destruction_preserves_the_button_drain_until_every_release() {
    layer_disappears_while_buttons_are_held(true);
}

#[test]
fn destroying_a_window_during_move_or_resize_does_not_leak_the_release() {
    for resize in [false, true] {
        let mut server = TestServer::new();
        let mut exposed = server.connect();
        let fallback = server.window(&mut exposed, 800, 600);
        let mut owner = server.connect();
        let target = server.window(&mut owner, 300, 200);
        let origin = server.state.space.element_location(&target.window).unwrap().to_f64();
        motion(&mut server, origin + Point::from((100.0, 50.0)));
        let serial = button(&mut server, LEFT, ButtonState::Pressed);
        if resize {
            target.toplevel.resize(owner.data.seat.as_ref().unwrap(), serial.into(), ResizeEdge::Left);
        } else {
            target.toplevel._move(owner.data.seat.as_ref().unwrap(), serial.into());
        }
        server.roundtrip(&mut owner);
        let pointer = server.state.seat.get_pointer().unwrap();
        assert!(pointer.with_grab(|_, grab| if resize {
            grab.is::<ResizeGrab>()
        } else {
            grab.is::<MoveGrab>()
        }).unwrap_or(false));
        assert_eq!(buttons(&owner), vec![(LEFT, WEnum::Value(wl_pointer::ButtonState::Pressed))]);
        owner.data.pointer_buttons.clear();
        target.toplevel.destroy();
        target.xdg.destroy();
        target.surface.destroy();
        server.roundtrip(&mut owner);
        motion(&mut server, (100.0, 100.0).into());
        assert!(pointer.is_grabbed(), "destroying a compositor grab's owner must not auto-drop it");
        assert!(pointer.current_focus().is_none());
        button(&mut server, LEFT, ButtonState::Released);
        server.roundtrip(&mut exposed);
        assert!(exposed.data.pointer_buttons.is_empty());
        assert_eq!(pointer.current_focus(), Some(fallback.server_surface));
        button(&mut server, LEFT, ButtonState::Pressed);
        button(&mut server, LEFT, ButtonState::Released);
        server.roundtrip(&mut exposed);
        assert_eq!(buttons(&exposed), vec![
            (LEFT, WEnum::Value(wl_pointer::ButtonState::Pressed)),
            (LEFT, WEnum::Value(wl_pointer::ButtonState::Released)),
        ]);
    }
}
