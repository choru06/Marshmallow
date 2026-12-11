// SPDX-License-Identifier: GPL-3.0-or-later
//! Check the cursor's visible position through real confinement and rendering.

use super::*;
use crate::test_support::TestServer;
use smithay::input::pointer::{CursorIcon, CursorImageStatus};
use wayland_protocols::wp::pointer_constraints::zv1::client::zwp_pointer_constraints_v1::Lifetime;

fn patch_has_ink(pixels: &[u8], point: Point<f64, Logical>) -> bool {
    let (x, y) = (point.x.round() as usize, point.y.round() as usize);
    ((y - 3)..=(y + 3)).any(|py| {
        ((x - 3)..=(x + 3)).any(|px| {
            let offset = (py * 800 + px) * 4;
            pixels[offset..offset + 3]
                .iter()
                .any(|channel| *channel < 200)
        })
    })
}

#[test]
fn move_grab_renders_override_in_headless_and_restores_client_request() {
    let mut server = TestServer::new();
    server.state.config.window_animation_ms = 0;
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    server.state.space.map_element(window.window.clone(), (0, 0), false);
    let serial = server.pointer_press(&window.server_surface, 0x110);
    server.state.cursor_status = CursorImageStatus::Named(CursorIcon::Text);
    let before = server.screenshot_pixels();
    window.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
    server.roundtrip(&mut client);
    assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::Grabbing));
    let grabbed = server.screenshot_pixels();
    assert_ne!(grabbed, before, "headless output must paint the compositor grab cursor");
    server.pointer_release(0x110);
    assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::Text));
    assert_eq!(server.screenshot_pixels(), before, "release restores the original scene and cursor");
}

#[test]
fn confined_named_cursor_renders_at_guest_position_and_pointer_lock_hides_it() {
    let mut server = TestServer::new();
    // Inspect stable scene colors rather than the entering-window transition.
    server.state.config.window_animation_ms = 0;
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    server
        .state
        .space
        .map_element(window.window.clone(), (200, 200), false);
    let origin = server
        .state
        .space
        .element_location(&window.window)
        .unwrap()
        .to_f64();
    server
        .state
        .on_pointer_motion(origin + Point::from((40.0, 40.0)), 1);
    server.state.cursor_status = CursorImageStatus::Named(CursorIcon::Crosshair);
    let qh = client.queue.handle();
    let region = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_region(&qh, ());
    region.add(20, 20, 60, 100);
    let confined = client
        .data
        .pointer_constraints
        .as_ref()
        .unwrap()
        .confine_pointer(
            &window.surface,
            client.data.pointer.as_ref().unwrap(),
            Some(&region),
            Lifetime::Persistent,
            &qh,
            (),
        );
    region.destroy();
    server.roundtrip(&mut client);
    assert!(server.state.pointer_constrained());
    server.state.needs_redraw = false;
    let attempted = origin + Point::from((200.0, 40.0));
    server.state.on_pointer_motion(attempted, 2);
    let actual = server.state.seat.get_pointer().unwrap().current_location();
    assert!(
        (79.0..80.0).contains(&(actual.x - origin.x)),
        "expected confinement near the right edge: {actual:?}"
    );
    let redraw_requested = server.state.needs_redraw;
    let pixels = server.screenshot_pixels();
    assert!(
        patch_has_ink(&pixels, actual),
        "named cursor must follow the confined guest position"
    );
    assert!(
        !patch_has_ink(&pixels, attempted),
        "host position must not be painted as the guest cursor"
    );
    assert!(
        redraw_requested,
        "moving a confined named cursor must schedule a frame"
    );

    server.state.cursor_status = CursorImageStatus::Hidden;
    assert!(
        !patch_has_ink(&server.screenshot_pixels(), actual),
        "Hidden must suppress the software cursor"
    );
    // A real client cursor keeps its own pixels and hotspot under confinement.
    // Place its white pixels above the white test window, on the dark desktop.
    let cursor = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_surface(&qh, ());
    let serial = client
        .data
        .pointer_events
        .iter()
        .rev()
        .find_map(|event| match event {
            wayland_client::protocol::wl_pointer::Event::Enter { serial, .. } => Some(*serial),
            _ => None,
        })
        .unwrap();
    client
        .data
        .pointer
        .as_ref()
        .unwrap()
        .set_cursor(serial, Some(&cursor), 0, 80);
    let buffer = server.buffer(&client, 16, 16);
    cursor.attach(Some(&buffer), 0, 0);
    cursor.damage_buffer(0, 0, 16, 16);
    cursor.commit();
    server.roundtrip(&mut client);
    let client_cursor_point = actual + Point::from((8.0, -72.0));
    assert!(
        !patch_has_ink(&server.screenshot_pixels(), client_cursor_point),
        "confinement must preserve the client's cursor surface and hotspot"
    );
    assert!(
        !patch_has_ink(&server.screenshot_pixels(), actual),
        "a client cursor surface must replace the software named cursor"
    );
    confined.destroy();
    server.roundtrip(&mut client);
    let _locked = client
        .data
        .pointer_constraints
        .as_ref()
        .unwrap()
        .lock_pointer(
            &window.surface,
            client.data.pointer.as_ref().unwrap(),
            None,
            Lifetime::Persistent,
            &qh,
            (),
        );
    server.roundtrip(&mut client);
    assert!(server.state.pointer_locked());
    assert!(
        patch_has_ink(&server.screenshot_pixels(), client_cursor_point),
        "pointer lock must also hide a client cursor surface"
    );
    assert!(
        matches!(server.state.cursor_status, CursorImageStatus::Surface(_)),
        "locking must preserve the client's requested cursor surface"
    );
    server.state.cursor_status = CursorImageStatus::Named(CursorIcon::Crosshair);
    assert!(
        !patch_has_ink(&server.screenshot_pixels(), actual),
        "pointer lock must hide the named software cursor"
    );
    assert!(
        matches!(
            server.state.cursor_status,
            CursorImageStatus::Named(CursorIcon::Crosshair)
        ),
        "locking must preserve the requested image for unlock"
    );
}
