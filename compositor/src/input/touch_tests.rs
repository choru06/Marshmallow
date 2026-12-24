// SPDX-License-Identifier: GPL-3.0-or-later
//! Regression tests enter through the production backend dispatcher and observe
//! real wl_touch events; no compositor input state is changed by the fixture.

use std::path::PathBuf;

use smithay::backend::input::{
    AbsolutePositionEvent, Device, DeviceCapability, Event, InputBackend, InputEvent,
    TouchCancelEvent, TouchDownEvent, TouchEvent, TouchFrameEvent, TouchMotionEvent,
    TouchSlot, TouchUpEvent, UnusedEvent, PointerMotionAbsoluteEvent,
};
use wayland_client::protocol::{wl_buffer::WlBuffer, wl_surface::WlSurface, wl_touch};
use wayland_protocols_wlr::layer_shell::v1::client::{
    zwlr_layer_shell_v1::Layer,
    zwlr_layer_surface_v1::{Anchor, ZwlrLayerSurfaceV1},
};

use smithay::utils::{Logical, Point};

use crate::{test_support::{TestClient, TestServer}, wm::geometry::SnapSide};

#[path = "touch_window_tests.rs"]
mod window_grabs;

struct TestLayer {
    surface: WlSurface,
    _role: ZwlrLayerSurfaceV1,
    _buffer: WlBuffer,
}

fn layer(server: &mut TestServer, client: &mut TestClient, kind: Layer) -> TestLayer {
    let qh = client.queue.handle();
    let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let role = client.data.layer_shell.as_ref().unwrap()
        .get_layer_surface(&surface, None, kind, "touch-lifecycle-test".into(), &qh, ());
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
    surface.damage_buffer(0, 0, width, height);
    surface.commit();
    server.roundtrip(client);
    TestLayer { surface, _role: role, _buffer: buffer }
}

fn send(server: &mut TestServer, event: InputEvent<TouchBackend>) {
    server.state.process_input_event(event);
}

fn sample(slot: u32, x: f64, y: f64, time: u32) -> TouchSample {
    TouchSample { slot: Some(slot).into(), x, y, time, device: TouchDevice("test-touch") }
}

fn frame(server: &mut TestServer) {
    send(server, InputEvent::TouchFrame { event: sample(0, 0.0, 0.0, 20) });
}

#[test]
fn native_absolute_pointer_matches_touch_coordinates_for_every_output_transform() {
    use smithay::utils::Transform;
    use crate::output_config::{apply_output_configs, OutputConfig};
    let mut server = TestServer::new();
    for scale in [1.0, 1.25, 2.0] {
        for transform in [Transform::Normal, Transform::_90, Transform::_180, Transform::_270,
            Transform::Flipped, Transform::Flipped90, Transform::Flipped180, Transform::Flipped270] {
            server.state.config.outputs = vec![OutputConfig {
                name: server.state.output.name(),
                scale: Some(scale),
                transform: Some(transform),
                position: Some((-120, 80)),
                mode: None,
                adaptive_sync: None,
            }];
            apply_output_configs(&mut server.state);
            assert_eq!(server.state.output.current_transform(), transform);
            let output = server.state.output_geometry();
            let event = sample(0, 160.0, 420.0, 1);
            let expected = server.state.map_direct_input::<TouchBackend, _>(&event);
            // An asymmetric interior point distinguishes all nonidentity
            // transforms from the previous unrotated pointer mapping.
            let unrotated = event.position_transformed(output.size) + output.loc.to_f64();
            if transform != Transform::Normal { assert_ne!(expected, unrotated); }
            send(&mut server, InputEvent::PointerMotionAbsolute { event });
            let pointer = server.state.seat.get_pointer().unwrap();
            assert_eq!(pointer.current_location(), expected, "{transform:?} scale={scale}");
        }
    }
}

#[test]
fn passive_mouse_focus_does_not_steal_active_touch_contact() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let first = server.window(&mut app, 240, 180);
    let second = server.window(&mut app, 240, 180);
    server.state.space.map_element(first.window.clone(), (60, 80), true);
    server.state.space.map_element(second.window.clone(), (410, 80), true);
    server.state.activate_window(&first.window);
    server.state.config.focus_follows_mouse = true;
    send(&mut server, InputEvent::TouchDown { event: sample(0, 120.0, 140.0, 1) });
    frame(&mut server);
    assert!(server.state.touch_input.has_contacts());
    server.state.on_pointer_motion((470.0, 140.0).into(), 2);
    assert_eq!(server.state.focused_window().as_ref(), Some(&first.window));
    let pointer = server.state.seat.get_pointer().unwrap();
    assert_eq!(pointer.current_focus().as_ref(), Some(&second.server_surface));
    send(&mut server, InputEvent::TouchMotion { event: sample(0, 130.0, 150.0, 3) });
    send(&mut server, InputEvent::TouchUp { event: sample(0, 130.0, 150.0, 4) });
    frame(&mut server);
    server.roundtrip(&mut app);
    assert!(app.data.touch_events.iter().any(|event| matches!(event, wl_touch::Event::Up { .. })));
    assert!(!app.data.touch_events.iter().any(|event| matches!(event, wl_touch::Event::Cancel)));
    server.state.on_pointer_motion((471.0, 141.0).into(), 5);
    assert_eq!(server.state.focused_window().as_ref(), Some(&second.window));
}

#[test]
fn overview_minimize_uses_the_full_touch_target_without_leaking_to_the_client() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = server.window(&mut app, 240, 160);
    server.state.toggle_overview();
    let layout = server.state.overview.as_ref().unwrap().layout(server.state.output_geometry()).unwrap();
    let card = layout.cards[0].1;
    // This point was in the thumbnail, outside the old 32px button.
    let x = f64::from(card.loc.x + card.size.w - 104);
    let y = f64::from(card.loc.y + 6);
    send(&mut server, InputEvent::TouchDown { event: sample(0, x, y, 1) });
    frame(&mut server);
    assert!(!server.state.stack.is_minimized(&window.window), "must wait for release");
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 2) });
    frame(&mut server);
    server.roundtrip(&mut app);
    assert!(server.state.stack.is_minimized(&window.window));
    assert!(server.state.overview.is_some());
    assert!(app.data.touch_events.is_empty(), "compositor-owned action must not leak to the guest");

    // The same enlarged target restores the same window.
    send(&mut server, InputEvent::TouchDown { event: sample(0, x, y, 3) });
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 4) });
    frame(&mut server);
    server.roundtrip(&mut app);
    assert!(!server.state.stack.is_minimized(&window.window));
    assert!(app.data.touch_events.is_empty());
}

#[test]
fn invalid_owned_overview_touch_cannot_commit_a_stale_pick() {
    for owned in [false, true] {
        let mut server = TestServer::new();
        let mut app = server.connect();
        let window = server.window(&mut app, 240, 160);
        server.state.toggle_overview();
        let layout = server.state.overview.as_ref().unwrap().layout(server.state.output_geometry()).unwrap();
        let card = layout.cards[0].1;
        let x = f64::from(card.loc.x + card.size.w - 104);
        let y = f64::from(card.loc.y + 6);
        send(&mut server, InputEvent::TouchDown { event: sample(0, x, y, 1) });
        send(&mut server, InputEvent::TouchMotion { event: sample(if owned { 0 } else { 1 }, f64::NAN, y, 2) });
        // Returning to a valid position cannot resurrect a cancelled pick.
        send(&mut server, InputEvent::TouchMotion { event: sample(0, x, y, 3) });
        send(&mut server, InputEvent::TouchUp { event: sample(0, x, y, 4) });
        frame(&mut server);
        server.roundtrip(&mut app);
        assert_eq!(server.state.stack.is_minimized(&window.window), !owned);
        assert!(server.state.overview.is_some());
        assert!(app.data.touch_events.is_empty());
        if owned {
            send(&mut server, InputEvent::TouchDown { event: sample(0, x, y, 5) });
            send(&mut server, InputEvent::TouchUp { event: sample(0, x, y, 6) });
            assert!(server.state.stack.is_minimized(&window.window));
        }
    }
}

#[test]
fn invalid_owned_snap_assist_touch_cannot_commit_a_stale_pick() {
    for owned in [false, true] {
        let mut server = TestServer::new();
        let mut app = server.connect();
        let candidate = server.window(&mut app, 240, 160);
        let anchor = server.window(&mut app, 240, 160);
        server.state.snap_window(&anchor.window, SnapSide::Left);
        server.state.next_snap_assist();
        send(&mut server, InputEvent::TouchDown { event: sample(0, 600.0, 300.0, 1) });
        assert!(server.state.assist_touch.active());
        send(&mut server, InputEvent::TouchMotion { event: sample(if owned { 0 } else { 1 }, 600.0, f64::INFINITY, 2) });
        send(&mut server, InputEvent::TouchMotion { event: sample(0, 600.0, 300.0, 3) });
        send(&mut server, InputEvent::TouchUp { event: sample(0, 600.0, 300.0, 4) });
        frame(&mut server);
        server.roundtrip(&mut app);
        assert_eq!(server.state.is_snapped(&candidate.window), !owned);
        assert!(!server.state.assist_touch.active());
        assert!(app.data.touch_events.is_empty());
    }
}

#[test]
fn invalid_client_motion_cancels_using_last_real_samples_and_drains_until_lift() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 800, 600);
    completed_contacts(&mut server, &mut client, &window.surface);
    send(&mut server, InputEvent::TouchMotion { event: sample(3, f64::NAN, 0.0, 21) });
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(!client.data.touch_events.iter().any(|event| matches!(event, wl_touch::Event::Cancel)));
    client.data.touch_events.clear();
    send(&mut server, InputEvent::TouchMotion { event: sample(0, f64::NAN, 0.0, 22) });
    server.roundtrip(&mut client);
    assert_last_samples_then_cancel(&client);
    client.data.touch_events.clear();
    send(&mut server, InputEvent::TouchMotion { event: sample(1, f64::INFINITY, 0.0, 23) });
    send(&mut server, InputEvent::TouchDown { event: sample(2, 300.0, 40.0, 24) });
    for slot in [0, 1, 2] {
        send(&mut server, InputEvent::TouchUp { event: sample(slot, 0.0, 0.0, 25) });
    }
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(!client.data.touch_events.iter().any(|event| matches!(event,
        wl_touch::Event::Down { .. } | wl_touch::Event::Up { .. } | wl_touch::Event::Cancel | wl_touch::Event::Motion { .. })));
    assert!(!server.state.touch_input.has_contacts());
    send(&mut server, InputEvent::TouchDown { event: sample(0, 100.0, 100.0, 26) });
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.iter().any(|event| matches!(event, wl_touch::Event::Down { .. })));
}

#[test]
fn malformed_new_down_drains_overview_until_every_contact_lifts() {
    for malformed_first in [false, true] {
        let mut server = TestServer::new();
        let mut app = server.connect();
        let window = server.window(&mut app, 240, 160);
        server.state.toggle_overview();
        let layout = server.state.overview.as_ref().unwrap().layout(server.state.output_geometry()).unwrap();
        let card = layout.cards[0].1;
        let x = f64::from(card.loc.x + card.size.w - 104);
        let y = f64::from(card.loc.y + 6);
        if malformed_first {
            send(&mut server, InputEvent::TouchDown { event: sample(1, f64::NAN, y, 1) });
            send(&mut server, InputEvent::TouchDown { event: sample(0, x, y, 2) });
        } else {
            send(&mut server, InputEvent::TouchDown { event: sample(0, x, y, 1) });
            send(&mut server, InputEvent::TouchDown { event: sample(1, f64::NAN, y, 2) });
        }
        send(&mut server, InputEvent::TouchUp { event: sample(0, x, y, 3) });
        send(&mut server, InputEvent::TouchDown { event: sample(2, x, y, 4) });
        send(&mut server, InputEvent::TouchUp { event: sample(1, x, y, 5) });
        send(&mut server, InputEvent::TouchUp { event: sample(2, x, y, 6) });
        assert!(!server.state.stack.is_minimized(&window.window));
        send(&mut server, InputEvent::TouchDown { event: sample(0, x, y, 7) });
        send(&mut server, InputEvent::TouchUp { event: sample(0, x, y, 8) });
        assert!(server.state.stack.is_minimized(&window.window));
        frame(&mut server);
        server.roundtrip(&mut app);
        assert!(app.data.touch_events.is_empty());
    }
}

#[test]
fn malformed_duplicate_down_does_not_cancel_overview_selection() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = server.window(&mut app, 240, 160);
    server.state.toggle_overview();
    let layout = server.state.overview.as_ref().unwrap().layout(server.state.output_geometry()).unwrap();
    let card = layout.cards[0].1;
    let x = f64::from(card.loc.x + card.size.w - 104);
    let y = f64::from(card.loc.y + 6);
    send(&mut server, InputEvent::TouchDown { event: sample(0, x, y, 1) });
    send(&mut server, InputEvent::TouchDown { event: sample(0, f64::NAN, y, 2) });
    send(&mut server, InputEvent::TouchUp { event: sample(0, x, y, 3) });
    assert!(server.state.stack.is_minimized(&window.window));
}

#[test]
fn malformed_new_down_cancels_client_touch_once_and_drains_later_contacts() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 800, 600);
    completed_contacts(&mut server, &mut client, &window.surface);
    send(&mut server, InputEvent::TouchDown { event: sample(2, f64::INFINITY, 40.0, 21) });
    server.roundtrip(&mut client);
    assert_last_samples_then_cancel(&client);
    client.data.touch_events.clear();
    for slot in [0, 1] {
        send(&mut server, InputEvent::TouchUp { event: sample(slot, 0.0, 0.0, 22) });
    }
    send(&mut server, InputEvent::TouchDown { event: sample(3, 300.0, 40.0, 23) });
    send(&mut server, InputEvent::TouchUp { event: sample(2, 0.0, 0.0, 24) });
    send(&mut server, InputEvent::TouchMotion { event: sample(3, 330.0, 50.0, 25) });
    send(&mut server, InputEvent::TouchUp { event: sample(3, 0.0, 0.0, 26) });
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.is_empty());
    assert!(!server.state.touch_input.has_contacts());
    send(&mut server, InputEvent::TouchDown { event: sample(0, 100.0, 100.0, 27) });
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.iter().any(|event| matches!(event, wl_touch::Event::Down { .. })));
}

#[test]
fn malformed_new_down_cancels_snap_assist_pick() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let candidate = server.window(&mut app, 240, 160);
    let anchor = server.window(&mut app, 240, 160);
    server.state.snap_window(&anchor.window, SnapSide::Left);
    server.state.next_snap_assist();
    send(&mut server, InputEvent::TouchDown { event: sample(0, 600.0, 300.0, 1) });
    assert!(server.state.assist_touch.active());
    send(&mut server, InputEvent::TouchDown { event: sample(1, 600.0, f64::NAN, 2) });
    send(&mut server, InputEvent::TouchUp { event: sample(0, 600.0, 300.0, 3) });
    send(&mut server, InputEvent::TouchUp { event: sample(1, 600.0, 300.0, 4) });
    assert!(!server.state.is_snapped(&candidate.window));
    assert!(!server.state.assist_touch.active());
    send(&mut server, InputEvent::TouchDown { event: sample(0, 600.0, 300.0, 5) });
    send(&mut server, InputEvent::TouchUp { event: sample(0, 600.0, 300.0, 6) });
    assert!(server.state.is_snapped(&candidate.window));
}

#[test]
fn overview_close_cancels_only_for_metadata_changes_on_the_pressed_window() {
    use crate::overview::card_controls;
    use smithay::backend::input::ButtonState;

    for touch in [false, true] {
        let mut server = TestServer::new();
        let mut app = server.connect();
        let peer = server.window(&mut app, 240, 160);
        let target = server.window(&mut app, 240, 160);
        server.state.toggle_overview();
        let view = server.state.overview.as_ref().unwrap();
        let layout = view.layout(server.state.output_geometry()).unwrap();
        let (_, card) = layout.cards.iter().find(|(index, _)| {
            view.entry(*index).is_some_and(|entry| entry.window == target.window)
        }).unwrap();
        let close = card_controls(*card).unwrap().close;
        let center = (close.loc.x + close.size.w / 2, close.loc.y + close.size.h / 2);
        let point = (f64::from(center.0), f64::from(center.1));
        let down = |server: &mut TestServer, time| {
            if touch {
                send(server, InputEvent::TouchDown { event: sample(0, point.0, point.1, time) });
                frame(server);
            } else {
                server.state.on_pointer_motion(point.into(), time);
                server.state.on_pointer_button(super::BTN_LEFT, ButtonState::Pressed, time);
            }
        };
        let up = |server: &mut TestServer, time| {
            if touch {
                send(server, InputEvent::TouchUp { event: sample(0, point.0, point.1, time) });
                frame(server);
            } else {
                server.state.on_pointer_button(super::BTN_LEFT, ButtonState::Released, time);
            }
        };

        down(&mut server, 1);
        up(&mut server, 2);
        server.roundtrip(&mut app);
        assert!(app.data.close_requests.is_empty(), "first click only arms close");
        down(&mut server, 3);
        target.toplevel.set_title("target renamed".into());
        server.roundtrip(&mut app);
        up(&mut server, 4);
        server.roundtrip(&mut app);
        assert!(app.data.close_requests.is_empty(), "target change must cancel the press");

        down(&mut server, 5);
        up(&mut server, 6);
        server.roundtrip(&mut app);
        assert!(app.data.close_requests.is_empty(), "target must be armed again");
        down(&mut server, 7);
        peer.toplevel.set_title("peer renamed".into());
        server.roundtrip(&mut app);
        up(&mut server, 8);
        server.roundtrip(&mut app);
        assert_eq!(app.data.close_requests, vec![target.toplevel]);
        assert!(app.data.touch_events.is_empty());
        assert!(app.data.pointer_buttons.is_empty());
    }
}

#[test]
fn overview_touch_contact_discards_previous_fractional_scroll() {
    use crate::overview::ScrollTarget;
    let mut server = TestServer::new();
    let mut app = server.connect();
    let _window = server.window(&mut app, 240, 160);
    server.state.toggle_overview();
    assert!(server.state.overview.is_some());
    let target = ScrollTarget::Selection;
    assert_eq!(server.state.overview_scroll.advance(target, false, 0.75, 10), 0);
    send(&mut server, InputEvent::TouchDown { event: sample(0, 50.0, 50.0, 20) });
    assert!(!server.state.overview_touches.is_empty());
    send(&mut server, InputEvent::TouchCancel { event: sample(0, 0.0, 0.0, 21) });
    assert!(server.state.overview.is_some());
    assert!(server.state.overview_touches.is_empty());
    assert_eq!(server.state.overview_scroll.advance(target, false, 0.5, 30), 0);
    assert_eq!(server.state.overview_scroll.advance(target, false, 0.5, 40), 1);
}

#[test]
fn overlay_owns_touch_over_card_and_chooser_accepts_only_after_the_stream_ends() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let candidate = server.window(&mut app, 240, 160);
    let anchor = server.window(&mut app, 240, 160);
    let mut shell = server.connect();
    let overlay = layer(&mut server, &mut shell, Layer::Overlay);
    server.state.snap_window(&anchor.window, SnapSide::Left);
    server.state.next_snap_assist();
    assert!(server.state.snap_assist_preview().is_some());

    // The top strip of the card is behind the overlay.
    send(&mut server, InputEvent::TouchDown { event: sample(0, 600.0, 40.0, 1) });
    frame(&mut server);
    server.roundtrip(&mut shell);
    assert!(shell.data.touch_events.iter().any(|event| matches!(event,
        wl_touch::Event::Down { surface, .. } if surface == &overlay.surface)));
    assert!(!server.state.assist_touch.active());

    overlay.surface.attach(None, 0, 0);
    overlay.surface.commit();
    server.roundtrip(&mut shell);
    assert!(shell.data.touch_events.iter().any(|event| matches!(event, wl_touch::Event::Cancel)));
    server.state.next_snap_assist();
    assert!(server.state.snap_assist_preview().is_none());
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 2) });

    server.state.next_snap_assist();
    send(&mut server, InputEvent::TouchDown { event: sample(0, 600.0, 300.0, 3) });
    frame(&mut server);
    assert!(server.state.assist_touch.active());
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 4) });
    frame(&mut server);
    server.roundtrip(&mut app);
    assert!(server.state.is_snapped(&candidate.window));
    assert!(server
        .state
        .can_snap_group_action(crate::config::SnapGroupAction::Minimize));
    assert!(app.data.touch_events.is_empty());
}

#[test]
fn snap_assist_ignores_motion_without_an_owned_touch_slot() {
    for owned_motion in [false, true] {
        let mut server = TestServer::new();
        let mut app = server.connect();
        let candidate = server.window(&mut app, 240, 160);
        let anchor = server.window(&mut app, 240, 160);
        server.state.snap_window(&anchor.window, SnapSide::Left);
        server.state.next_snap_assist();
        assert!(server.state.snap_assist_preview().is_some());

        send(&mut server, InputEvent::TouchDown { event: sample(0, 600.0, 300.0, 1) });
        assert!(server.state.assist_touch.active());
        // A motion from another slot with no down is not part of this
        // transaction. A real move outside the card still cancels selection.
        let slot = if owned_motion { 0 } else { 1 };
        send(&mut server, InputEvent::TouchMotion { event: sample(slot, 50.0, 50.0, 2) });
        frame(&mut server);
        send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 3) });
        frame(&mut server);
        server.roundtrip(&mut app);

        assert_eq!(server.state.is_snapped(&candidate.window), !owned_motion);
        assert!(!server.state.assist_touch.active());
        assert!(app.data.touch_events.is_empty());
    }
}

#[test]
fn lock_cancels_a_card_touch_and_its_release_cannot_select_after_unlock() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let candidate = server.window(&mut app, 240, 160);
    let anchor = server.window(&mut app, 240, 160);
    server.state.snap_window(&anchor.window, SnapSide::Left);
    server.state.next_snap_assist();
    send(&mut server, InputEvent::TouchDown { event: sample(0, 600.0, 300.0, 1) });
    assert!(server.state.assist_touch.active());

    let mut locker = server.connect();
    let lock = locker.data.lock_manager.as_ref().unwrap().lock(&locker.queue.handle(), ());
    server.roundtrip(&mut locker);
    server.state.render_frame();
    server.roundtrip(&mut locker);
    assert!(locker.data.locked);
    lock.unlock_and_destroy();
    server.roundtrip(&mut locker);

    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 2) });
    frame(&mut server);
    server.roundtrip(&mut app);
    assert!(!server.state.is_snapped(&candidate.window));
    assert!(!server.state.assist_touch.active());
    assert!(app.data.touch_events.is_empty());
}

#[test]
fn overview_cancels_snap_assist_touch_pick_and_reuses_the_slot() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let candidate = server.window(&mut app, 240, 160);
    let anchor = server.window(&mut app, 240, 160);
    server.state.snap_window(&anchor.window, SnapSide::Left);
    server.state.next_snap_assist();
    send(&mut server, InputEvent::TouchDown { event: sample(0, 600.0, 300.0, 1) });
    assert!(server.state.assist_touch.active());

    server.state.toggle_overview();
    assert!(server.state.overview.is_some());
    assert!(server.state.snap_assist.is_none());
    assert!(!server.state.assist_touch.active());
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 2) });
    assert!(server.state.overview.is_some());
    assert!(!server.state.is_snapped(&candidate.window));
    server.state.close_overview();
    frame(&mut server);
    server.roundtrip(&mut app);
    assert!(app.data.touch_events.is_empty());

    send(&mut server, InputEvent::TouchDown { event: sample(0, 50.0, 50.0, 3) });
    frame(&mut server);
    server.roundtrip(&mut app);
    assert!(app.data.touch_events.iter().any(|event| matches!(event,
        wl_touch::Event::Down { surface, .. } if surface == &anchor.surface)));
}

#[test]
fn live_profile_waits_for_a_snap_card_press_and_for_cancelled_physical_contacts() {
    use crate::zone_profile::Monitor;
    let mut server = TestServer::new();
    let mut app = server.connect();
    let candidate = server.window(&mut app, 240, 160);
    let anchor = server.window(&mut app, 240, 160);
    server.state.snap_window(&anchor.window, SnapSide::Left);
    server.state.next_snap_assist();
    send(&mut server, InputEvent::TouchDown { event: sample(0, 600.0, 300.0, 1) });
    assert!(server.state.assist_touch.active());
    let profile = "version = 1\n[snap_zones]\nnew = [0,0,7000,10000]\n";
    server.state.zone_profile_monitor = Some(Monitor::with_sample(profile));
    server.state.poll_zone_profile();
    assert!(server.state.config.snap_zones.is_empty(), "chooser press owns the boundary");
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 2) });
    server.state.poll_zone_profile();
    assert!(server.state.is_snapped(&candidate.window));
    assert!(server.state.config.snap_zones.contains_key("new"));

    // Cancel a real client gesture without releasing the physical contact.
    send(&mut server, InputEvent::TouchDown { event: sample(1, 50.0, 50.0, 3) });
    frame(&mut server);
    server.state.cancel_touch_stream();
    assert!(server.state.touch_input.has_contacts());
    server.state.zone_profile_monitor = Some(Monitor::with_sample(
        "version = 1\n[snap_zones]\nnext = [0,0,6000,10000]\n"));
    server.state.poll_zone_profile();
    assert!(server.state.config.snap_zones.contains_key("new"));
    send(&mut server, InputEvent::TouchUp { event: sample(1, 0.0, 0.0, 4) });
    server.state.poll_zone_profile();
    assert!(server.state.config.snap_zones.contains_key("next"));
}

fn completed_contacts(server: &mut TestServer, client: &mut TestClient, target: &WlSurface) {
    assert!(client.data.touch.is_some(), "fixture must bind a real wl_touch resource");
    send(server, InputEvent::TouchDown { event: sample(0, 100.0, 12.0, 10) });
    send(server, InputEvent::TouchDown { event: sample(1, 200.0, 22.0, 11) });
    send(server, InputEvent::TouchMotion { event: sample(0, 140.0, 32.0, 12) });
    frame(server);
    server.roundtrip(client);
    let downs: Vec<_> = client.data.touch_events.iter().filter_map(|event| match event {
        wl_touch::Event::Down { surface, .. } => Some(surface),
        _ => None,
    }).collect();
    assert_eq!(downs, vec![target, target]);
    assert!(matches!(client.data.touch_events.last(), Some(wl_touch::Event::Frame)));
    client.data.touch_events.clear();
}

fn assert_last_samples_then_cancel(client: &TestClient) {
    let motions: Vec<_> = client.data.touch_events.iter().filter_map(|event| match event {
        wl_touch::Event::Motion { id, time, x, y } => Some((*id, *time, *x, *y)),
        _ => None,
    }).collect();
    assert_eq!(motions, vec![(0, 12, 140.0, 32.0), (1, 11, 200.0, 22.0)],
        "cancellation must use each contact's last real location and timestamp");
    assert_eq!(client.data.touch_events.iter().filter(|event|
        matches!(event, wl_touch::Event::Cancel)).count(), 1);
    assert!(matches!(client.data.touch_events.last(), Some(wl_touch::Event::Cancel)));
}

#[test]
fn layer_unmap_cancels_completed_touch_frame_and_drains_every_contact() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let fallback = layer(&mut server, &mut client, Layer::Top);
    let target = layer(&mut server, &mut client, Layer::Overlay);
    completed_contacts(&mut server, &mut client, &target.surface);

    target.surface.attach(None, 0, 0);
    target.surface.commit();
    server.roundtrip(&mut client);
    assert_last_samples_then_cancel(&client);
    assert!(!server.state.seat.get_touch().unwrap().is_grabbed());
    client.data.touch_events.clear();

    // No contact from this cancelled gesture may reach the newly exposed layer.
    send(&mut server, InputEvent::TouchMotion { event: sample(0, 160.0, 35.0, 30) });
    send(&mut server, InputEvent::TouchDown { event: sample(2, 300.0, 45.0, 31) });
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 32) });
    send(&mut server, InputEvent::TouchUp { event: sample(1, 0.0, 0.0, 33) });
    send(&mut server, InputEvent::TouchMotion { event: sample(2, 320.0, 46.0, 34) });
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.is_empty());
    send(&mut server, InputEvent::TouchUp { event: sample(2, 0.0, 0.0, 35) });
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.is_empty());

    send(&mut server, InputEvent::TouchDown { event: sample(0, 100.0, 10.0, 40) });
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.iter().any(|event| matches!(event,
        wl_touch::Event::Down { surface, id: 0, .. } if surface == &fallback.surface)));
}

#[test]
fn layer_surface_destruction_cancels_completed_touch_frame() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let mut other = server.connect();
    let target = layer(&mut server, &mut client, Layer::Overlay);
    completed_contacts(&mut server, &mut client, &target.surface);
    target.surface.destroy();
    server.roundtrip(&mut client);
    server.roundtrip(&mut other);
    assert!(matches!(client.data.touch_events.as_slice(), [wl_touch::Event::Cancel]));
    assert!(other.data.touch_events.is_empty());
    assert!(!server.state.seat.get_touch().unwrap().is_grabbed());
}

#[test]
fn device_cancel_cancels_completed_frame_and_allows_immediate_new_sequence() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let target = layer(&mut server, &mut client, Layer::Overlay);
    completed_contacts(&mut server, &mut client, &target.surface);
    send(&mut server, InputEvent::TouchCancel { event: sample(0, 0.0, 0.0, 25) });
    server.roundtrip(&mut client);
    assert_last_samples_then_cancel(&client);
    client.data.touch_events.clear();
    // Device cancellation ends all physical contacts: there need not be Up
    // events before the device reuses the same slot for its next gesture.
    send(&mut server, InputEvent::TouchDown { event: sample(0, 150.0, 15.0, 30) });
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.iter().any(|event| matches!(event,
        wl_touch::Event::Down { surface, id: 0, .. } if surface == &target.surface)));
}

#[test]
fn device_removal_cancels_completed_frame_and_allows_immediate_new_sequence() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let target = layer(&mut server, &mut client, Layer::Overlay);
    completed_contacts(&mut server, &mut client, &target.surface);
    send(&mut server, InputEvent::DeviceRemoved { device: TouchDevice("test-touch") });
    server.roundtrip(&mut client);
    assert_last_samples_then_cancel(&client);
    client.data.touch_events.clear();
    // Device removal ends all physical contacts: there need not be Up
    // events before the device reuses the same slot for its next gesture.
    send(&mut server, InputEvent::TouchDown { event: sample(0, 150.0, 15.0, 30) });
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.iter().any(|event| matches!(event,
        wl_touch::Event::Down { surface, id: 0, .. } if surface == &target.surface)));
}

#[test]
fn independent_devices_with_same_raw_slot_do_not_alias_and_removal_drains_survivor() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let target = layer(&mut server, &mut client, Layer::Overlay);
    let a = sample(0, 120.0, 20.0, 1);
    let b = TouchSample { device: TouchDevice("second-touch"), x: 180.0, ..a };
    send(&mut server, InputEvent::TouchDown { event: a });
    send(&mut server, InputEvent::TouchDown { event: b });
    frame(&mut server);
    server.roundtrip(&mut client);
    let ids: Vec<_> = client.data.touch_events.iter().filter_map(|event| match event {
        wl_touch::Event::Down { id, surface, .. } if surface == &target.surface => Some(*id),
        _ => None,
    }).collect();
    assert_eq!(ids, vec![0, 1]);
    client.data.touch_events.clear();
    send(&mut server, InputEvent::DeviceRemoved { device: TouchDevice("unrelated") });
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.is_empty());
    send(&mut server, InputEvent::DeviceRemoved { device: a.device });
    server.roundtrip(&mut client);
    assert!(matches!(client.data.touch_events.last(), Some(wl_touch::Event::Cancel)));
    client.data.touch_events.clear();
    send(&mut server, InputEvent::TouchMotion { event: b });
    send(&mut server, InputEvent::TouchDown { event: a });
    send(&mut server, InputEvent::TouchUp { event: b });
    send(&mut server, InputEvent::TouchUp { event: a });
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.is_empty());
    send(&mut server, InputEvent::TouchDown { event: a });
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.iter().any(|event| matches!(event, wl_touch::Event::Down { id: 0, .. })));
}

#[test]
fn pending_up_is_framed_before_cancel_and_never_leaks_afterwards() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let target = layer(&mut server, &mut client, Layer::Overlay);
    completed_contacts(&mut server, &mut client, &target.surface);
    send(&mut server, InputEvent::TouchUp { event: sample(1, 0.0, 0.0, 21) });
    target.surface.attach(None, 0, 0);
    target.surface.commit();
    server.roundtrip(&mut client);
    let events = &client.data.touch_events;
    assert!(matches!(events.first(), Some(wl_touch::Event::Up { id: 1, .. })));
    assert!(matches!(events.get(1), Some(wl_touch::Event::Frame)));
    assert!(matches!(events.last(), Some(wl_touch::Event::Cancel)));
    client.data.touch_events.clear();
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 30) });
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.is_empty());
}

#[test]
fn host_focus_loss_cancels_touch_and_releases_slots_for_the_next_gesture() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 800, 600);
    completed_contacts(&mut server, &mut client, &window.surface);
    server.state.recover_host_input(&[], &[], 25);
    server.roundtrip(&mut client);
    assert_last_samples_then_cancel(&client);
    assert!(!server.state.touch_input.has_contacts());
    assert!(!server.state.seat.get_touch().unwrap().is_grabbed());
    client.data.touch_events.clear();
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 26) });
    send(&mut server, InputEvent::TouchUp { event: sample(1, 0.0, 0.0, 27) });
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.is_empty());
    send(&mut server, InputEvent::TouchDown { event: sample(0, 100.0, 100.0, 28) });
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.iter().any(|event| matches!(event,
        wl_touch::Event::Down { surface, id: 0, .. } if surface == &window.surface)));
}

#[test]
fn minimizing_touch_owner_cancels_stream_and_drains_before_retargeting() {
    let mut server = TestServer::new();
    let mut other = server.connect();
    let fallback = server.window(&mut other, 800, 600);
    let mut client = server.connect();
    let owner = server.window(&mut client, 800, 600);
    completed_contacts(&mut server, &mut client, &owner.surface);

    server.state.minimize(&owner.window);
    server.roundtrip(&mut client);
    assert_last_samples_then_cancel(&client);
    assert!(!server.state.seat.get_touch().unwrap().is_grabbed());
    assert!(server.state.touch_input.has_contacts());
    client.data.touch_events.clear();

    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(0, 300.0, 100.0, 26),
        },
    );
    send(
        &mut server,
        InputEvent::TouchDown {
            event: sample(2, 300.0, 100.0, 27),
        },
    );
    for slot in 0..3 {
        send(
            &mut server,
            InputEvent::TouchUp {
                event: sample(slot, 0.0, 0.0, 28),
            },
        );
    }
    frame(&mut server);
    server.roundtrip(&mut client);
    server.roundtrip(&mut other);
    assert!(client.data.touch_events.is_empty());
    assert!(other.data.touch_events.is_empty());
    assert!(!server.state.touch_input.has_contacts());

    send(
        &mut server,
        InputEvent::TouchDown {
            event: sample(0, 100.0, 100.0, 29),
        },
    );
    frame(&mut server);
    server.roundtrip(&mut other);
    assert!(other.data.touch_events.iter().any(|event| matches!(event,
        wl_touch::Event::Down { surface, id: 0, .. } if surface == &fallback.surface)));
}

#[test]
fn workspace_switch_move_and_show_desktop_cancel_hidden_touch_owner() {
    for action in 0..3 {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let owner = server.window(&mut client, 800, 600);
        completed_contacts(&mut server, &mut client, &owner.surface);
        match action {
            0 => assert!(server.state.switch_workspace(2)),
            1 => assert!(server.state.move_window_to_workspace(&owner.window, 2)),
            _ => server.state.toggle_desktop(),
        }
        server.roundtrip(&mut client);
        assert_last_samples_then_cancel(&client);
        assert!(server.state.space.element_location(&owner.window).is_none());
        assert!(!server.state.seat.get_touch().unwrap().is_grabbed());
        assert!(server.state.touch_input.has_contacts());
        client.data.touch_events.clear();
        for slot in 0..2 {
            send(
                &mut server,
                InputEvent::TouchUp {
                    event: sample(slot, 0.0, 0.0, 26),
                },
            );
        }
        frame(&mut server);
        server.roundtrip(&mut client);
        assert!(client.data.touch_events.is_empty());
        assert!(!server.state.touch_input.has_contacts());
    }
}

#[test]
fn hiding_unrelated_window_of_same_client_does_not_cancel_touch() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let unrelated = server.window(&mut client, 200, 100);
    let owner = server.window(&mut client, 800, 600);
    completed_contacts(&mut server, &mut client, &owner.surface);
    server.state.minimize(&unrelated.window);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.is_empty());
    assert!(server.state.seat.get_touch().unwrap().is_grabbed());
    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(0, 160.0, 40.0, 30),
        },
    );
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.iter().any(|event| matches!(
        event,
        wl_touch::Event::Motion {
            id: 0,
            time: 30,
            ..
        }
    )));
    assert!(!client
        .data
        .touch_events
        .iter()
        .any(|event| matches!(event, wl_touch::Event::Cancel)));
}

#[test]
fn focus_isolation_cancels_touch_on_the_hidden_peer() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let keep = server.window(&mut client, 200, 100);
    let owner = server.window(&mut client, 800, 600);
    completed_contacts(&mut server, &mut client, &owner.surface);

    server.state.activate_window(&keep.window);
    server.state.toggle_focus_isolation();
    server.roundtrip(&mut client);
    assert_last_samples_then_cancel(&client);
    assert!(server.state.space.element_location(&owner.window).is_none());
    assert!(server.state.space.element_location(&keep.window).is_some());
    assert_eq!(server.state.focused_window().as_ref(), Some(&keep.window));
}

#[test]
fn workspace_move_and_follow_keeps_touch_on_the_visible_window() {
    use crate::wm::stack::WorkspaceTarget;

    let mut server = TestServer::new();
    let mut client = server.connect();
    let owner = server.window(&mut client, 800, 600);
    completed_contacts(&mut server, &mut client, &owner.surface);

    server
        .state
        .navigate_workspace(WorkspaceTarget::Number(2), true);
    server.roundtrip(&mut client);
    assert_eq!(server.state.stack.active_workspace(), 2);
    assert_eq!(server.state.stack.workspace_of(&owner.window), Some(2));
    assert!(server.state.space.element_location(&owner.window).is_some());
    assert!(client.data.touch_events.is_empty());

    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(0, 160.0, 40.0, 30),
        },
    );
    frame(&mut server);
    server.roundtrip(&mut client);
    assert!(client.data.touch_events.iter().any(|event| matches!(
        event,
        wl_touch::Event::Motion {
            id: 0,
            time: 30,
            ..
        }
    )));
}

#[test]
fn null_buffer_unmap_cancels_touch_while_surface_is_alive() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let owner = server.window(&mut client, 800, 600);
    completed_contacts(&mut server, &mut client, &owner.surface);
    owner.surface.attach(None, 0, 0);
    owner.surface.commit();
    server.roundtrip(&mut client);
    assert_last_samples_then_cancel(&client);
    assert!(server.state.space.element_location(&owner.window).is_none());
    assert!(!server.state.seat.get_touch().unwrap().is_grabbed());
}

#[test]
fn hiding_parent_cancels_touch_grab_owned_by_its_subsurface() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let owner = server.window(&mut client, 800, 600);
    let qh = client.queue.handle();
    let child = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_surface(&qh, ());
    let _subsurface =
        client
            .data
            .subcompositor
            .as_ref()
            .unwrap()
            .get_subsurface(&child, &owner.surface, &qh, ());
    let buffer = server.buffer(&client, 300, 100);
    child.attach(Some(&buffer), 0, 0);
    child.damage_buffer(0, 0, 300, 100);
    child.commit();
    owner.surface.commit();
    server.roundtrip(&mut client);
    completed_contacts(&mut server, &mut client, &child);
    server.state.minimize(&owner.window);
    server.roundtrip(&mut client);
    assert_last_samples_then_cancel(&client);
    assert!(!server.state.seat.get_touch().unwrap().is_grabbed());
}

#[test]
fn destroying_only_the_toplevel_role_cancels_touch_once() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let owner = server.window(&mut client, 800, 600);
    completed_contacts(&mut server, &mut client, &owner.surface);

    owner.toplevel.destroy();
    server.roundtrip(&mut client);
    assert!(matches!(
        client.data.touch_events.as_slice(),
        [wl_touch::Event::Cancel]
    ));
    assert!(server.state.space.element_location(&owner.window).is_none());
    assert!(!server.state.seat.get_touch().unwrap().is_grabbed());
    assert!(server.state.touch_input.has_contacts());

    owner.xdg.destroy();
    owner.surface.destroy();
    server.roundtrip(&mut client);
    assert!(matches!(
        client.data.touch_events.as_slice(),
        [wl_touch::Event::Cancel]
    ));
}

#[test]
fn window_destruction_cancels_touch_and_drains_until_device_cancel() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let mut other = server.connect();
    let fallback = layer(&mut server, &mut other, Layer::Bottom);
    let window = server.window(&mut client, 800, 600);
    assert_eq!(server.state.space.element_location(&window.window), Some((0, 0).into()));
    completed_contacts(&mut server, &mut client, &window.surface);
    window.toplevel.destroy();
    window.xdg.destroy();
    window.surface.destroy();
    server.roundtrip(&mut client);
    assert!(matches!(client.data.touch_events.as_slice(), [wl_touch::Event::Cancel]));
    assert!(!server.state.seat.get_touch().unwrap().is_grabbed());

    send(&mut server, InputEvent::TouchDown { event: sample(2, 300.0, 45.0, 29) });
    frame(&mut server);
    server.roundtrip(&mut other);
    assert!(other.data.touch_events.is_empty());
    send(&mut server, InputEvent::TouchCancel { event: sample(0, 0.0, 0.0, 30) });
    server.roundtrip(&mut client);
    assert!(matches!(client.data.touch_events.as_slice(), [wl_touch::Event::Cancel]));

    send(&mut server, InputEvent::TouchDown { event: sample(0, 100.0, 10.0, 40) });
    frame(&mut server);
    server.roundtrip(&mut other);
    assert!(other.data.touch_events.iter().any(|event| matches!(event,
        wl_touch::Event::Down { surface, id: 0, .. } if surface == &fallback.surface)));
}

#[test]
fn session_lock_and_unlock_cancel_touch_without_crossing_client_boundaries() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let target = layer(&mut server, &mut app, Layer::Overlay);
    completed_contacts(&mut server, &mut app, &target.surface);
    let mut locker = server.connect();
    let qh = locker.queue.handle();
    let lock = locker.data.lock_manager.as_ref().unwrap().lock(&qh, ());
    server.roundtrip(&mut locker);
    server.roundtrip(&mut app);
    assert_last_samples_then_cancel(&app);
    app.data.touch_events.clear();

    // Use the actual rendered lock acknowledgement, not a fabricated lock state.
    server.state.render_frame();
    server.roundtrip(&mut locker);
    assert!(locker.data.locked);
    let surface = locker.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let role = lock.get_lock_surface(&surface, locker.data.output.as_ref().unwrap(), &qh, ());
    server.roundtrip(&mut locker);
    let (_, serial, width, height) = locker.data.lock_configures.last().unwrap();
    let (serial, width, height) = (*serial, *width as i32, *height as i32);
    role.ack_configure(serial);
    let buffer = server.buffer(&locker, width, height);
    surface.attach(Some(&buffer), 0, 0);
    surface.commit();
    server.roundtrip(&mut locker);

    send(&mut server, InputEvent::TouchMotion { event: sample(0, 160.0, 35.0, 30) });
    send(&mut server, InputEvent::TouchDown { event: sample(2, 300.0, 45.0, 31) });
    frame(&mut server);
    server.roundtrip(&mut locker);
    server.roundtrip(&mut app);
    assert!(app.data.touch_events.is_empty());
    assert!(locker.data.touch_events.is_empty(), "held contacts cannot begin a lock-screen gesture");
    for slot in 0..3 {
        send(&mut server, InputEvent::TouchUp { event: sample(slot, 0.0, 0.0, 35) });
    }
    frame(&mut server);
    server.roundtrip(&mut locker);
    completed_contacts(&mut server, &mut locker, &surface);

    lock.unlock_and_destroy();
    server.roundtrip(&mut locker);
    server.roundtrip(&mut app);
    assert_last_samples_then_cancel(&locker);
    locker.data.touch_events.clear();
    send(&mut server, InputEvent::TouchMotion { event: sample(0, 170.0, 40.0, 40) });
    frame(&mut server);
    server.roundtrip(&mut locker);
    server.roundtrip(&mut app);
    assert!(locker.data.touch_events.is_empty());
    assert!(app.data.touch_events.is_empty(), "unlock must not leak held contacts to applications");
    for slot in 0..2 {
        send(&mut server, InputEvent::TouchUp { event: sample(slot, 0.0, 0.0, 45) });
    }
    send(&mut server, InputEvent::TouchDown { event: sample(0, 100.0, 10.0, 50) });
    frame(&mut server);
    server.roundtrip(&mut app);
    assert!(app.data.touch_events.iter().any(|event| matches!(event,
        wl_touch::Event::Down { surface, id: 0, .. } if surface == &target.surface)));
}

fn second_output(server: &mut TestServer) -> smithay::output::Output {
    let extra = crate::backend::headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)]).unwrap();
    let output = extra[0].output.clone();
    server.state.add_extra_outputs(extra);
    output
}

fn map_touch_to(server: &mut TestServer, output: &str) {
    server.state.config.input_devices = vec![crate::input_mapping::InputDeviceRule {
        name: "test touch device".into(), map_to_output: Some(output.into()), input: Default::default(),
    }];
    send(server, InputEvent::DeviceAdded { device: TouchDevice("test-touch") });
}

#[test]
fn mapped_panel_edge_cannot_focus_the_adjacent_output() {
    use smithay::utils::Transform;
    let mut server = TestServer::new();
    let other = second_output(&mut server);
    let panel = server.state.output.clone();
    panel.change_current_state(None, Some(Transform::Flipped), None, None);
    map_touch_to(&mut server, &panel.name());
    let mut app = server.connect();
    let target = server.window(&mut app, 200, 180);
    let neighbor = server.window(&mut app, 200, 180);
    // An explicit, full-sized wl_region is tested at rounded integer
    // coordinates by Smithay. Merely subtracting an epsilon drops the tap.
    let region = app.data.compositor.as_ref().unwrap().create_region(&app.queue.handle(), ());
    region.add(0, 0, 200, 180);
    target.surface.set_input_region(Some(&region));
    region.destroy();
    target.surface.commit();
    server.roundtrip(&mut app);
    server.state.space.map_element(target.window.clone(), (600, 100), true);
    server.state.space.map_element(neighbor.window.clone(), (800, 100), true);
    assert_eq!(server.state.output_at((800.0, 140.0).into()), Some(&other));

    // A physical x=0 on a flipped panel is its last column, not x=0
    // on the next screen. Exercise dispatch and the actual wl_touch target.
    let mapped_x = |x| server.state.map_direct_input::<TouchBackend, _>(&sample(0, x, 140.0, 1)).x;
    assert_eq!(mapped_x(0.75), 799.25, "preserve interior subpixel precision");
    assert_eq!(mapped_x(801.0), -1.0, "do not pull an outside sample onto the panel");
    let edge = sample(0, 0.0, 140.0, 1);
    send(&mut server, InputEvent::TouchDown { event: edge });
    frame(&mut server);
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 2) });
    frame(&mut server);
    server.roundtrip(&mut app);
    assert_eq!(touch_down_at(&app, &neighbor.surface), None);
    assert_eq!(touch_down_at(&app, &target.surface), Some((200.0 - (0.5 + 1.0 / 256.0), 40.0)));
    assert_eq!(server.state.focused_window().as_ref(), Some(&target.window));

    send(&mut server, InputEvent::PointerMotionAbsolute { event: edge });
    let pointer = server.state.seat.get_pointer().unwrap();
    assert_eq!(server.state.output_at(pointer.current_location()), Some(&panel));
    assert_eq!(pointer.current_focus().as_ref(), Some(&target.server_surface));
}

#[test]
fn touch_and_absolute_pointer_follow_map_to_output_with_its_transform_and_scale() {
    use smithay::utils::Transform;
    use crate::output_config::{apply_output_configs, OutputConfig};
    let mut server = TestServer::new();
    let output = second_output(&mut server);
    map_touch_to(&mut server, &output.name());
    for scale in [1.0, 1.5, 2.0] {
        for transform in [Transform::Normal, Transform::_90, Transform::_180, Transform::_270,
            Transform::Flipped, Transform::Flipped90, Transform::Flipped180, Transform::Flipped270] {
            server.state.config.outputs = vec![OutputConfig {
                name: output.name(), scale: Some(scale), transform: Some(transform),
                position: Some((800, 0)), mode: None, adaptive_sync: None,
            }];
            apply_output_configs(&mut server.state);
            let bounds = server.state.space.output_geometry(&output).unwrap();
            assert_eq!(output.current_transform(), transform);
            // Native panel corners land on the mapped output's corners, never
            // on the primary output that keeps its own 800x600 at the origin.
            let corners: Vec<_> = [(0.0, 0.0), (800.0, 0.0), (0.0, 600.0), (800.0, 600.0)].iter()
                .map(|(x, y)| server.state.map_direct_input::<TouchBackend, _>(&sample(0, *x, *y, 1)))
                .collect();
            let min_x = corners.iter().map(|p| p.x).fold(f64::INFINITY, f64::min);
            let max_x = corners.iter().map(|p| p.x).fold(f64::NEG_INFINITY, f64::max);
            let min_y = corners.iter().map(|p| p.y).fold(f64::INFINITY, f64::min);
            let max_y = corners.iter().map(|p| p.y).fold(f64::NEG_INFINITY, f64::max);
            let label = format!("{transform:?} scale={scale}");
            assert!((min_x - f64::from(bounds.loc.x)).abs() < 1e-6, "{label}");
            assert!((min_y - f64::from(bounds.loc.y)).abs() < 1e-6, "{label}");
            assert_eq!(max_x, f64::from(bounds.loc.x + bounds.size.w) - (0.5 + 1.0 / 256.0), "{label}");
            assert_eq!(max_y, f64::from(bounds.loc.y + bounds.size.h) - (0.5 + 1.0 / 256.0), "{label}");
            assert!(corners.iter().all(|point| server.state.output_at(*point) == Some(&output)), "{label}");
            if transform == Transform::Normal {
                assert_eq!(corners[0], bounds.loc.to_f64(), "{label}");
            }
            let event = sample(0, 160.0, 420.0, 2);
            let expected = server.state.map_direct_input::<TouchBackend, _>(&event);
            assert!(server.state.output_at(expected).is_some_and(|hit| hit == &output), "{label}");
            send(&mut server, InputEvent::PointerMotionAbsolute { event });
            assert_eq!(server.state.seat.get_pointer().unwrap().current_location(), expected, "{label}");
        }
    }
}

#[test]
fn touch_mapping_falls_back_while_its_output_is_off_and_returns_with_it() {
    let mut server = TestServer::new();
    let output = second_output(&mut server);
    map_touch_to(&mut server, &output.name());
    let event = sample(0, 400.0, 300.0, 1);
    let on_second = server.state.map_direct_input::<TouchBackend, _>(&event);
    assert!(server.state.output_at(on_second).is_some_and(|hit| hit == &output));
    server.state.space.unmap_output(&output);
    let fallback = server.state.map_direct_input::<TouchBackend, _>(&event);
    assert_eq!(fallback, Point::<f64, Logical>::from((400.0, 300.0)), "turned off: the primary output takes the device");
    server.state.space.map_output(&output, output.current_location());
    assert_eq!(server.state.map_direct_input::<TouchBackend, _>(&event), on_second, "the mapping comes back with the output");
    // A removed device forgets what it was; a new one starts unmapped.
    send(&mut server, InputEvent::DeviceRemoved { device: TouchDevice("test-touch") });
    assert_eq!(server.state.map_direct_input::<TouchBackend, _>(&event), Point::<f64, Logical>::from((400.0, 300.0)));
}

#[test]
fn held_touch_is_cancelled_when_its_output_goes_away_and_the_next_contact_uses_the_fallback() {
    let mut server = TestServer::new();
    let output = second_output(&mut server);
    map_touch_to(&mut server, &output.name());
    let mut app = server.connect();
    let target = server.window(&mut app, 300, 200);
    server.state.space.map_element(target.window.clone(), (900, 100), true);
    let primary = server.window(&mut app, 300, 200);
    server.state.space.map_element(primary.window.clone(), (100, 100), false);
    // Output-local (110, 160), inside the window at (900, 100), at panel scale 800x600.
    send(&mut server, InputEvent::TouchDown { event: sample(0, 137.5, 200.0, 1) });
    frame(&mut server);
    server.roundtrip(&mut app);
    let down = app.data.touch_events.iter().find_map(|event| match event {
        wl_touch::Event::Down { surface, time, x, y, .. } if surface == &target.surface => Some((*time, *x, *y)),
        _ => None,
    }).expect("down on the window of the mapped output");
    app.data.touch_events.clear();

    server.state.space.unmap_output(&output);
    send(&mut server, InputEvent::TouchMotion { event: sample(0, 140.0, 80.0, 2) });
    frame(&mut server);
    server.roundtrip(&mut app);
    // Cancellation replays the contact's last real sample (the down); the new
    // sample, now placed on the primary output, is never sent.
    let motions: Vec<_> = app.data.touch_events.iter().filter_map(|event| match event {
        wl_touch::Event::Motion { time, x, y, .. } => Some((*time, *x, *y)),
        _ => None,
    }).collect();
    assert!(motions.iter().all(|motion| *motion == down), "a stroke must not continue on another output: {motions:?}");
    assert!(matches!(app.data.touch_events.last(), Some(wl_touch::Event::Cancel)));
    app.data.touch_events.clear();

    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 3) });
    send(&mut server, InputEvent::TouchDown { event: sample(0, 200.0, 200.0, 4) });
    frame(&mut server);
    server.roundtrip(&mut app);
    assert!(app.data.touch_events.iter().any(|event| matches!(event,
        wl_touch::Event::Down { surface, .. } if surface == &primary.surface)));
}

#[test]
fn output_change_before_touch_up_cancels_even_without_motion_or_layout_notification() {
    let mut server = TestServer::new();
    second_output(&mut server);
    let mut client = server.connect();
    let window = server.window(&mut client, 800, 600);
    server.state.space.map_element(window.window.clone(), (0, 0), true);
    completed_contacts(&mut server, &mut client, &window.surface);

    // The first event after losing the display can be a coordinate-less Up.
    server.state.space.unmap_output(&server.state.output);
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 21) });
    send(&mut server, InputEvent::TouchUp { event: sample(1, 0.0, 0.0, 22) });
    frame(&mut server);
    server.roundtrip(&mut client);
    assert_last_samples_then_cancel(&client);
    assert!(!client.data.touch_events.iter().any(|e| matches!(e, wl_touch::Event::Up { .. })));
}

#[test]
fn output_change_cancels_stationary_touch_once_and_drains_until_every_lift() {
    use smithay::{output::{Mode, Scale}, utils::Transform};
    for change in ["rotation", "scale", "mode", "origin"] {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 800, 600);
        completed_contacts(&mut server, &mut client, &window.surface);
        let output = server.state.output.clone();
        // Rotation and fractional scale can change without changing rounded bounds.
        match change {
            "rotation" => output.change_current_state(None, Some(Transform::_180), None, None),
            "scale" => output.change_current_state(None, None, Some(Scale::Fractional(1.0001)), None),
            "mode" => output.change_current_state(Some(Mode { size: (1024, 768).into(), refresh: 60_000 }), None, None, None),
            _ => server.state.space.map_output(&output, (10, 20)),
        }
        server.state.output_layout_changed();
        server.state.output_layout_changed();
        server.roundtrip(&mut client);
        assert_last_samples_then_cancel(&client);
        client.data.touch_events.clear();

        send(&mut server, InputEvent::TouchMotion { event: sample(1, 230.0, 45.0, 21) });
        send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 22) });
        send(&mut server, InputEvent::TouchDown { event: sample(0, 400.0, 300.0, 23) });
        for slot in [1, 0] {
            send(&mut server, InputEvent::TouchUp { event: sample(slot, 0.0, 0.0, 24) });
        }
        frame(&mut server);
        server.roundtrip(&mut client);
        assert!(client.data.touch_events.is_empty(), "{change}: {:?}", client.data.touch_events);
        send(&mut server, InputEvent::TouchDown { event: sample(0, 400.0, 300.0, 25) });
        frame(&mut server);
        server.roundtrip(&mut client);
        assert!(client.data.touch_events.iter().any(|event| matches!(event,
            wl_touch::Event::Down { surface, .. } if surface == &window.surface)), "{change}");
    }
}

#[test]
fn output_change_on_unrelated_display_preserves_touch_until_release() {
    let mut server = TestServer::new();
    let other = second_output(&mut server);
    let mut client = server.connect();
    let window = server.window(&mut client, 800, 600);
    server.state.space.map_element(window.window.clone(), (0, 0), true);
    completed_contacts(&mut server, &mut client, &window.surface);
    other.change_current_state(None, Some(smithay::utils::Transform::_180), None, None);
    server.state.output_layout_changed();
    for slot in [0, 1] {
        send(&mut server, InputEvent::TouchUp { event: sample(slot, 0.0, 0.0, 21) });
    }
    frame(&mut server);
    server.roundtrip(&mut client);
    assert_eq!(client.data.touch_events.iter().filter(|e| matches!(e, wl_touch::Event::Up { .. })).count(), 2);
    assert!(!client.data.touch_events.iter().any(|e| matches!(e, wl_touch::Event::Cancel)));
}

/// A window filled with one colour at a fixed layout position. The buffer is
/// returned so it outlives the test's captures.
fn solid_window(server: &mut TestServer, client: &mut TestClient, at: (i32, i32), size: (i32, i32), argb: u32)
    -> (crate::test_support::TestWindow, WlBuffer) {
    let window = server.window(client, size.0, size.1);
    let buffer = server.buffer_color(client, size.0, size.1, argb);
    window.surface.attach(Some(&buffer), 0, 0);
    window.surface.damage_buffer(0, 0, size.0, size.1);
    window.surface.commit();
    server.roundtrip(client);
    server.state.space.map_element(window.window.clone(), at, false);
    (window, buffer)
}

fn touch_down_at(client: &TestClient, surface: &WlSurface) -> Option<(f64, f64)> {
    client.data.touch_events.iter().find_map(|event| match event {
        wl_touch::Event::Down { surface: target, x, y, .. } if target == surface => Some((*x, *y)),
        _ => None,
    })
}

#[test]
fn touch_on_a_zoomed_output_hits_the_window_drawn_under_the_finger() {
    let mut server = TestServer::new();
    server.state.config.window_animation_ms = 0;
    let mut app = server.connect();
    // At 100% screen (100, 100) shows the blue decoy. At 200% around the
    // pointer (400, 300) it shows scene (250, 200), inside the green target.
    let (decoy, _decoy_buffer) = solid_window(&mut server, &mut app, (20, 20), (160, 120), 0xff00_00ff);
    let (target, _target_buffer) = solid_window(&mut server, &mut app, (220, 170), (120, 80), 0xff00_ff00);
    server.pointer_motion((400.0, 300.0).into());
    let pixel = |pixels: &[u8], x: usize, y: usize| {
        let i = (y * 800 + x) * 4;
        [pixels[i], pixels[i + 1], pixels[i + 2], pixels[i + 3]]
    };
    let (blue, green) = ([0, 0, 255, 255], [0, 255, 0, 255]);

    assert_eq!(pixel(&server.screenshot_pixels(), 100, 100), blue);
    send(&mut server, InputEvent::TouchDown { event: sample(0, 100.0, 100.0, 1) });
    frame(&mut server);
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 2) });
    frame(&mut server);
    server.roundtrip(&mut app);
    assert_eq!(touch_down_at(&app, &decoy.surface), Some((80.0, 80.0)), "100% input is unchanged");
    app.data.touch_events.clear();

    server.state.zoom_factor = 2.0;
    assert_eq!(pixel(&server.screenshot_pixels(), 100, 100), green, "the target is drawn under the finger");
    send(&mut server, InputEvent::TouchDown { event: sample(0, 100.0, 100.0, 3) });
    frame(&mut server);
    // Motion uses the same inverse: screen (140, 120) shows scene (270, 210).
    send(&mut server, InputEvent::TouchMotion { event: sample(0, 140.0, 120.0, 4) });
    frame(&mut server);
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 5) });
    frame(&mut server);
    server.roundtrip(&mut app);
    assert_eq!(touch_down_at(&app, &target.surface), Some((30.0, 30.0)), "the tap hits the magnified target");
    assert!(touch_down_at(&app, &decoy.surface).is_none(), "nothing reaches the window drawn there at 100%");
    assert!(app.data.touch_events.iter().any(|event| matches!(event,
        wl_touch::Event::Motion { x, y, .. } if (*x, *y) == (50.0, 40.0))));
    // Touch maps coordinates only; the pointer remains the focal point.
    let (_, focus) = server.state.zoom_scene_on(&server.state.output).expect("still zoomed");
    assert_eq!((focus.x, focus.y), (400.0, 300.0));
}

#[test]
fn touch_follows_the_zoom_to_the_output_under_the_pointer_and_nowhere_else() {
    let mut server = TestServer::new();
    let output = second_output(&mut server);
    map_touch_to(&mut server, &output.name());
    let mut app = server.connect();
    let target = server.window(&mut app, 300, 200);
    server.state.space.map_element(target.window.clone(), (900, 100), true);
    server.state.zoom_factor = 2.0;
    // The pointer magnifies the primary output: the touch panel's output is
    // drawn at 100%, so output-local (110, 160) is global (910, 160).
    server.pointer_motion((400.0, 300.0).into());
    assert!(server.state.zoom_scene_on(&output).is_none());
    send(&mut server, InputEvent::TouchDown { event: sample(0, 137.5, 200.0, 1) });
    frame(&mut server);
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 2) });
    frame(&mut server);
    server.roundtrip(&mut app);
    assert_eq!(touch_down_at(&app, &target.surface), Some((10.0, 60.0)), "an unzoomed output maps as before");
    app.data.touch_events.clear();

    // With the pointer at output-local (300, 350) the same spot shows scene
    // (300 + (110 - 300) / 2, 350 + (160 - 350) / 2) = (205, 255), i.e.
    // global (1005, 255): surface-local (105, 155).
    server.pointer_motion((1100.0, 350.0).into());
    assert!(server.state.zoom_scene_on(&output).is_some());
    send(&mut server, InputEvent::TouchDown { event: sample(0, 137.5, 200.0, 3) });
    frame(&mut server);
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 4) });
    frame(&mut server);
    server.roundtrip(&mut app);
    assert_eq!(touch_down_at(&app, &target.surface), Some((105.0, 155.0)), "the zoomed output maps through the zoom");
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
struct TouchDevice(&'static str);

impl Device for TouchDevice {
    fn id(&self) -> String { self.0.into() }
    fn name(&self) -> String { "test touch device".into() }
    fn has_capability(&self, capability: DeviceCapability) -> bool { capability == DeviceCapability::Touch }
    fn usb_id(&self) -> Option<(u32, u32)> { None }
    fn syspath(&self) -> Option<PathBuf> { None }
}

#[derive(Clone, Copy, Debug)]
struct TouchSample { slot: TouchSlot, x: f64, y: f64, time: u32, device: TouchDevice }

impl Event<TouchBackend> for TouchSample {
    fn time(&self) -> u64 { u64::from(self.time) * 1000 }
    fn device(&self) -> TouchDevice { self.device }
}
impl TouchEvent<TouchBackend> for TouchSample {
    fn slot(&self) -> TouchSlot { self.slot }
}
impl AbsolutePositionEvent<TouchBackend> for TouchSample {
    fn x(&self) -> f64 { self.x }
    fn y(&self) -> f64 { self.y }
    fn x_transformed(&self, width: i32) -> f64 { self.x * f64::from(width) / 800.0 }
    fn y_transformed(&self, height: i32) -> f64 { self.y * f64::from(height) / 600.0 }
}
impl PointerMotionAbsoluteEvent<TouchBackend> for TouchSample {}
impl TouchDownEvent<TouchBackend> for TouchSample {}
impl TouchMotionEvent<TouchBackend> for TouchSample {}
impl TouchUpEvent<TouchBackend> for TouchSample {}
impl TouchCancelEvent<TouchBackend> for TouchSample {}
impl TouchFrameEvent<TouchBackend> for TouchSample {}

struct TouchBackend;

impl InputBackend for TouchBackend {
    type Device = TouchDevice;
    type KeyboardKeyEvent = UnusedEvent;
    type PointerAxisEvent = UnusedEvent;
    type PointerButtonEvent = UnusedEvent;
    type PointerMotionEvent = UnusedEvent;
    type PointerMotionAbsoluteEvent = TouchSample;
    type GestureSwipeBeginEvent = UnusedEvent;
    type GestureSwipeUpdateEvent = UnusedEvent;
    type GestureSwipeEndEvent = UnusedEvent;
    type GesturePinchBeginEvent = UnusedEvent;
    type GesturePinchUpdateEvent = UnusedEvent;
    type GesturePinchEndEvent = UnusedEvent;
    type GestureHoldBeginEvent = UnusedEvent;
    type GestureHoldEndEvent = UnusedEvent;
    type TouchDownEvent = TouchSample;
    type TouchUpEvent = TouchSample;
    type TouchMotionEvent = TouchSample;
    type TouchCancelEvent = TouchSample;
    type TouchFrameEvent = TouchSample;
    type TabletToolAxisEvent = UnusedEvent;
    type TabletToolProximityEvent = UnusedEvent;
    type TabletToolTipEvent = UnusedEvent;
    type TabletToolButtonEvent = UnusedEvent;
    type SwitchToggleEvent = UnusedEvent;
    type SpecialEvent = UnusedEvent;
}
