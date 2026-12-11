// SPDX-License-Identifier: GPL-3.0-or-later
//! Real protocol requests and production input routing, without a GPU.

use super::*;
use crate::test_support::{TestClient, TestServer, TestWindow};
use wayland_client::protocol::wl_pointer;
use wayland_protocols::wp::pointer_constraints::zv1::client::{
    zwp_locked_pointer_v1::ZwpLockedPointerV1, zwp_pointer_constraints_v1::Lifetime,
};

fn position(server: &TestServer, window: &TestWindow, x: f64, y: f64) -> Point<f64, Logical> {
    server
        .state
        .space
        .element_location(&window.window)
        .unwrap()
        .to_f64()
        + Point::from((x, y))
}

fn lock(
    server: &mut TestServer,
    client: &mut TestClient,
    window: &TestWindow,
    lifetime: Lifetime,
) -> ZwpLockedPointerV1 {
    assert!(
        client.data.pointer_constraints.is_some(),
        "the compositor must implement pointer constraints"
    );
    let object = client
        .data
        .pointer_constraints
        .as_ref()
        .unwrap()
        .lock_pointer(
            &window.surface,
            client.data.pointer.as_ref().unwrap(),
            None,
            lifetime,
            &client.queue.handle(),
            (),
        );
    server.roundtrip(client);
    object
}

#[test]
fn pointer_lock_keeps_absolute_position_and_delivers_raw_relative_motion() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let start = position(&server, &window, 100.0, 80.0);
    server.state.on_pointer_motion(start, 1);
    let _relative = client
        .data
        .relative_pointer
        .as_ref()
        .unwrap()
        .get_relative_pointer(
            client.data.pointer.as_ref().unwrap(),
            &client.queue.handle(),
            (),
        );
    let object = lock(&mut server, &mut client, &window, Lifetime::Persistent);
    assert_eq!(client.data.locked_events, vec![(object, true)]);
    client.data.pointer_events.clear();
    server.state.on_relative_pointer_motion(
        RelativeMotionEvent {
            delta: (200.0, -60.0).into(),
            delta_unaccel: (180.0, -55.0).into(),
            utime: 2000,
        },
        2,
    );
    server.state.on_pointer_motion((799.0, 1.0).into(), 3);
    server.roundtrip(&mut client);
    assert_eq!(
        server.state.seat.get_pointer().unwrap().current_location(),
        start
    );
    assert_eq!(
        client.data.relative_motion,
        vec![(200.0, -60.0, 180.0, -55.0)]
    );
    assert!(!client
        .data
        .pointer_events
        .iter()
        .any(|event| matches!(event, wl_pointer::Event::Motion { .. })));
    server
        .state
        .on_pointer_button(BTN_LEFT, ButtonState::Pressed, 4);
    server
        .state
        .on_pointer_button(BTN_LEFT, ButtonState::Released, 5);
    server.roundtrip(&mut client);
    assert_eq!(
        client.data.pointer_buttons.len(),
        2,
        "locking must not eat application buttons"
    );
}

#[test]
fn confinement_stops_at_holes_even_when_the_motion_ends_inside_another_island() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let origin = position(&server, &window, 0.0, 0.0);
    server
        .state
        .on_pointer_motion(origin + Point::from((30.0, 80.0)), 1);
    let qh = client.queue.handle();
    let region = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_region(&qh, ());
    region.add(10, 10, 200, 180);
    region.subtract(80, 10, 40, 180);
    assert!(client.data.pointer_constraints.is_some());
    let object = client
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
    assert_eq!(client.data.confined_events, vec![(object, true)]);
    server
        .state
        .on_pointer_motion(origin + Point::from((160.0, 100.0)), 2);
    let local = server.state.seat.get_pointer().unwrap().current_location() - origin;
    assert!(
        (79.0..80.0).contains(&local.x),
        "must stop before the subtracted strip, got {local:?}"
    );
    assert!(
        (87.0..88.0).contains(&local.y),
        "must follow the motion segment to its first boundary"
    );
    server
        .state
        .on_pointer_motion(origin + Point::from((-10.0, 100.0)), 3);
    let local = server.state.seat.get_pointer().unwrap().current_location() - origin;
    assert!(
        (10.0..11.0).contains(&local.x),
        "left boundary stays in the half-open region"
    );
}

#[test]
fn constraint_region_is_double_buffered_and_empty_commit_releases_confinement() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let origin = position(&server, &window, 0.0, 0.0);
    server
        .state
        .on_pointer_motion(origin + Point::from((40.0, 40.0)), 1);
    let qh = client.queue.handle();
    let region = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_region(&qh, ());
    region.add(0, 0, 100, 100);
    assert!(client.data.pointer_constraints.is_some());
    let object = client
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
    server.roundtrip(&mut client);
    let empty = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_region(&qh, ());
    object.set_region(Some(&empty));
    server.roundtrip(&mut client);
    server
        .state
        .on_pointer_motion(origin + Point::from((150.0, 40.0)), 2);
    assert!(
        server
            .state
            .seat
            .get_pointer()
            .unwrap()
            .current_location()
            .x
            < origin.x + 100.0
    );
    assert_eq!(client.data.confined_events, vec![(object.clone(), true)]);
    window.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(client.data.confined_events.last(), Some(&(object, false)));
    server
        .state
        .on_pointer_motion(origin + Point::from((150.0, 40.0)), 3);
    assert_eq!(
        server.state.seat.get_pointer().unwrap().current_location(),
        origin + Point::from((150.0, 40.0))
    );
}

#[test]
fn background_window_cannot_activate_a_constraint_by_pointer_hover_alone() {
    let mut server = TestServer::new();
    let mut first = server.connect();
    let a = server.window(&mut first, 200, 150);
    let mut second = server.connect();
    let b = server.window(&mut second, 200, 150);
    server
        .state
        .space
        .map_element(a.window.clone(), (20, 20), false);
    server
        .state
        .space
        .map_element(b.window.clone(), (400, 300), false);
    server.state.on_pointer_motion((50.0, 50.0).into(), 1);
    let object = lock(&mut server, &mut first, &a, Lifetime::Persistent);
    assert!(first.data.locked_events.is_empty());
    server
        .state
        .on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
    server
        .state
        .on_pointer_button(BTN_LEFT, ButtonState::Released, 3);
    server.roundtrip(&mut first);
    assert_eq!(first.data.locked_events, vec![(object, true)]);
}

#[test]
fn host_focus_loss_releases_lock_and_does_not_immediately_reactivate_it() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let start = position(&server, &window, 40.0, 40.0);
    server.state.on_pointer_motion(start, 1);
    let object = lock(&mut server, &mut client, &window, Lifetime::Persistent);
    server.state.recover_host_input(&[], &[], 2);
    server.roundtrip(&mut client);
    server.state.refresh_workspace_pointer();
    server.roundtrip(&mut client);
    assert_eq!(
        client.data.locked_events,
        vec![(object.clone(), true), (object, false)]
    );
    server
        .state
        .on_pointer_motion(start + Point::from((20.0, 0.0)), 3);
    assert_eq!(
        server.state.seat.get_pointer().unwrap().current_location(),
        start + Point::from((20.0, 0.0))
    );
}

#[test]
fn hidden_window_releases_constraint_and_oneshot_does_not_reactivate() {
    for lifetime in [Lifetime::Oneshot, Lifetime::Persistent] {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let start = position(&server, &window, 40.0, 40.0);
        server.state.on_pointer_motion(start, 1);
        let object = lock(&mut server, &mut client, &window, lifetime);
        server.state.minimize(&window.window);
        server.roundtrip(&mut client);
        assert_eq!(
            client.data.locked_events,
            vec![(object.clone(), true), (object.clone(), false)]
        );
        server.state.restore(&window.window);
        server.state.on_pointer_motion(start, 2);
        server.roundtrip(&mut client);
        let expected = if lifetime == Lifetime::Persistent {
            3
        } else {
            2
        };
        assert_eq!(client.data.locked_events.len(), expected);
    }
}

#[test]
fn lock_hint_is_applied_only_after_client_unlock_and_cannot_leave_the_surface() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let start = position(&server, &window, 40.0, 40.0);
    server.state.on_pointer_motion(start, 1);
    let object = lock(&mut server, &mut client, &window, Lifetime::Persistent);
    object.set_cursor_position_hint(125.5, 70.25);
    window.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(
        server.state.seat.get_pointer().unwrap().current_location(),
        start
    );
    object.destroy();
    server.roundtrip(&mut client);
    assert_eq!(
        server.state.seat.get_pointer().unwrap().current_location(),
        position(&server, &window, 125.5, 70.25)
    );
    let object = lock(&mut server, &mut client, &window, Lifetime::Persistent);
    let previous = server.state.seat.get_pointer().unwrap().current_location();
    object.set_cursor_position_hint(-1.0, 9999.0);
    window.surface.commit();
    object.destroy();
    server.roundtrip(&mut client);
    assert_eq!(
        server.state.seat.get_pointer().unwrap().current_location(),
        previous
    );
}

#[test]
fn confinement_input_region_edge_keeps_focus_and_remains_active() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let qh = client.queue.handle();
    let region = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_region(&qh, ());
    region.add(0, 0, 300, 200);
    region.subtract(80, 0, 40, 200);
    window.surface.set_input_region(Some(&region));
    window.surface.commit();
    server.roundtrip(&mut client);
    let origin = position(&server, &window, 0.0, 0.0);
    server
        .state
        .on_pointer_motion(origin + Point::from((40.0, 40.0)), 1);
    let object = client
        .data
        .pointer_constraints
        .as_ref()
        .unwrap()
        .confine_pointer(
            &window.surface,
            client.data.pointer.as_ref().unwrap(),
            None,
            Lifetime::Persistent,
            &qh,
            (),
        );
    server.roundtrip(&mut client);
    server
        .state
        .on_pointer_motion(origin + Point::from((200.0, 40.0)), 2);
    server.roundtrip(&mut client);
    let local = server.state.seat.get_pointer().unwrap().current_location() - origin;
    assert!((79.0..80.0).contains(&local.x));
    assert_eq!(
        client.data.confined_events,
        vec![(object, true)],
        "a legal fractional edge must not drop confinement"
    );
    assert_eq!(
        server
            .state
            .seat
            .get_pointer()
            .unwrap()
            .current_focus()
            .as_ref(),
        Some(&window.server_surface)
    );
    server
        .state
        .on_pointer_motion(origin + Point::from((50.0, 50.0)), 3);
    assert_eq!(
        server.state.seat.get_pointer().unwrap().current_location(),
        origin + Point::from((50.0, 50.0))
    );
}

#[test]
fn reserved_super_escape_releases_capture_even_when_default_bindings_are_removed() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let start = position(&server, &window, 40.0, 40.0);
    server.state.on_pointer_motion(start, 1);
    let object = lock(&mut server, &mut client, &window, Lifetime::Persistent);
    server.state.config.bindings.clear();
    server.state.on_key(
        smithay::input::keyboard::Keycode::new(133),
        KeyState::Pressed,
        2,
    );
    server.state.on_key(
        smithay::input::keyboard::Keycode::new(9),
        KeyState::Pressed,
        3,
    );
    server.state.on_key(
        smithay::input::keyboard::Keycode::new(9),
        KeyState::Released,
        4,
    );
    server.state.on_key(
        smithay::input::keyboard::Keycode::new(133),
        KeyState::Released,
        5,
    );
    server.roundtrip(&mut client);
    assert_eq!(
        client.data.locked_events,
        vec![(object.clone(), true), (object, false)]
    );
    assert!(
        !client
            .data
            .keyboard_keys
            .iter()
            .any(|(_, key, _)| *key == 1),
        "consumed Escape release must not leak"
    );
    server
        .state
        .on_pointer_motion(start + Point::from((20.0, 0.0)), 6);
    assert_eq!(
        server.state.seat.get_pointer().unwrap().current_location(),
        start + Point::from((20.0, 0.0))
    );
}

#[test]
fn host_absolute_deltas_use_host_history_instead_of_the_frozen_guest_cursor() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let start = position(&server, &window, 40.0, 40.0);
    server.state.on_host_pointer_motion(start, 1, 1000);
    let _relative = client
        .data
        .relative_pointer
        .as_ref()
        .unwrap()
        .get_relative_pointer(
            client.data.pointer.as_ref().unwrap(),
            &client.queue.handle(),
            (),
        );
    let _lock = lock(&mut server, &mut client, &window, Lifetime::Persistent);
    server
        .state
        .on_host_pointer_motion(start + Point::from((10.0, 5.0)), 2, 2000);
    server
        .state
        .on_host_pointer_motion(start + Point::from((15.0, 3.0)), 3, 3000);
    server.roundtrip(&mut client);
    assert_eq!(
        client.data.relative_motion,
        vec![(10.0, 5.0, 10.0, 5.0), (5.0, -2.0, 5.0, -2.0)]
    );
    assert_eq!(
        server.state.seat.get_pointer().unwrap().current_location(),
        start
    );
}

#[test]
fn large_diagonal_motion_keeps_its_direction_when_confinement_precedes_output_clamping() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let origin = position(&server, &window, 0.0, 0.0);
    server
        .state
        .on_pointer_motion(origin + Point::from((40.0, 40.0)), 1);
    let qh = client.queue.handle();
    let region = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_region(&qh, ());
    region.add(0, 0, 100, 200);
    let _object = client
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
    server.roundtrip(&mut client);
    server.state.on_relative_pointer_motion(
        RelativeMotionEvent {
            delta: (10_000.0, 100.0).into(),
            delta_unaccel: (10_000.0, 100.0).into(),
            utime: 2000,
        },
        2,
    );
    let local = server.state.seat.get_pointer().unwrap().current_location() - origin;
    assert!((99.0..100.0).contains(&local.x));
    assert!(
        (local.y - 40.6).abs() < 0.01,
        "first exit follows the original 100:1 vector: {local:?}"
    );
}

#[test]
fn confinement_intersects_the_visible_output_without_losing_focus_at_its_edge() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    server
        .state
        .space
        .map_element(window.window.clone(), (700, 200), false);
    server.state.on_pointer_motion((740.0, 240.0).into(), 1);
    let object = client
        .data
        .pointer_constraints
        .as_ref()
        .unwrap()
        .confine_pointer(
            &window.surface,
            client.data.pointer.as_ref().unwrap(),
            None,
            Lifetime::Persistent,
            &client.queue.handle(),
            (),
        );
    server.roundtrip(&mut client);
    server.state.on_pointer_motion((900.0, 260.0).into(), 2);
    server.roundtrip(&mut client);
    let actual = server.state.seat.get_pointer().unwrap().current_location();
    assert!(
        (799.0..800.0).contains(&actual.x),
        "capture cannot leave the visible output: {actual:?}"
    );
    assert!(
        (actual.y - 247.5).abs() < 0.01,
        "output clipping preserves the original motion direction"
    );
    assert_eq!(client.data.confined_events, vec![(object, true)]);
}

#[test]
fn combined_region_budget_rejects_capture_and_releases_an_over_budget_commit() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let qh = client.queue.handle();
    let input = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_region(&qh, ());
    for _ in 0..512 {
        input.add(0, 0, 300, 200);
    }
    window.surface.set_input_region(Some(&input));
    window.surface.commit();
    server.roundtrip(&mut client);
    let start = position(&server, &window, 40.0, 40.0);
    server.state.on_pointer_motion(start, 1);
    let large = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_region(&qh, ());
    for _ in 0..513 {
        large.add(0, 0, 300, 200);
    }
    let object = client
        .data
        .pointer_constraints
        .as_ref()
        .unwrap()
        .confine_pointer(
            &window.surface,
            client.data.pointer.as_ref().unwrap(),
            Some(&large),
            Lifetime::Persistent,
            &qh,
            (),
        );
    server.roundtrip(&mut client);
    assert!(
        client.data.confined_events.is_empty(),
        "combined input and constraint complexity is bounded"
    );
    let supported = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_region(&qh, ());
    for _ in 0..512 {
        supported.add(0, 0, 300, 200);
    }
    object.set_region(Some(&supported));
    window.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(client.data.confined_events, vec![(object.clone(), true)]);
    object.set_region(Some(&large));
    window.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(
        client.data.confined_events,
        vec![(object.clone(), true), (object, false)]
    );
    assert!(!server.state.pointer_constrained());
}

#[test]
fn session_lock_takes_input_ownership_from_a_pointer_locked_application() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let start = position(&server, &window, 40.0, 40.0);
    server.state.on_pointer_motion(start, 1);
    let object = lock(&mut server, &mut client, &window, Lifetime::Persistent);
    let mut locker = server.connect();
    let _session_lock = locker
        .data
        .lock_manager
        .as_ref()
        .unwrap()
        .lock(&locker.queue.handle(), ());
    server.roundtrip(&mut locker);
    server.roundtrip(&mut client);
    assert!(!server.state.pointer_constrained());
    assert!(server.state.lock.is_locked());
    assert_eq!(
        client.data.locked_events,
        vec![(object.clone(), true), (object, false)]
    );
    client.data.pointer_buttons.clear();
    server
        .state
        .on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
    server
        .state
        .on_pointer_button(BTN_LEFT, ButtonState::Released, 3);
    server.roundtrip(&mut client);
    assert!(
        client.data.pointer_buttons.is_empty(),
        "locked desktop must not receive lock-screen clicks"
    );
}

#[test]
fn malformed_relative_samples_leave_free_and_locked_pointer_unchanged() {
    for locked in [false, true] {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let start = position(&server, &window, 100.0, 80.0);
        server.state.on_pointer_motion(start, 1);
        let _relative = client.data.relative_pointer.as_ref().unwrap()
            .get_relative_pointer(client.data.pointer.as_ref().unwrap(), &client.queue.handle(), ());
        let _lock = locked.then(|| lock(&mut server, &mut client, &window, Lifetime::Persistent));
        server.roundtrip(&mut client);
        client.data.pointer_events.clear();
        client.data.relative_motion.clear();

        for bad in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY, 9_000_000.0, -9_000_000.0, f64::MAX] {
            for axis in 0..4 {
                let mut sample = [2.0, -1.0, 1.5, -0.5];
                sample[axis] = bad;
                server.state.on_relative_pointer_motion(RelativeMotionEvent {
                    delta: (sample[0], sample[1]).into(),
                    delta_unaccel: (sample[2], sample[3]).into(),
                    utime: 2000,
                }, 2);
            }
        }
        server.roundtrip(&mut client);
        assert_eq!(server.state.seat.get_pointer().unwrap().current_location(), start);
        assert!(client.data.relative_motion.is_empty());
        assert!(!client.data.pointer_events.iter()
            .any(|event| matches!(event, wl_pointer::Event::Motion { .. })));

        // The next valid sample must still be delivered without distortion.
        server.state.on_relative_pointer_motion(RelativeMotionEvent {
            delta: (2.0, -1.0).into(),
            delta_unaccel: (1.5, -0.5).into(),
            utime: 3000,
        }, 3);
        server.roundtrip(&mut client);
        assert_eq!(client.data.relative_motion, vec![(2.0, -1.0, 1.5, -0.5)]);
        let expected = if locked { start } else { start + Point::from((2.0, -1.0)) };
        assert_eq!(server.state.seat.get_pointer().unwrap().current_location(), expected);
    }
}
