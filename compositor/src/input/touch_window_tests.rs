// SPDX-License-Identifier: GPL-3.0-or-later
//! Real xdg_toplevel requests authorized by backend-delivered wl_touch serials.

use super::*;
use crate::test_support::TestWindow;
use smithay::utils::Point;
use wayland_protocols::xdg::shell::client::xdg_toplevel::ResizeEdge;
use wayland_protocols::wp::pointer_constraints::zv1::client::zwp_pointer_constraints_v1::Lifetime;

fn placed_window(server: &mut TestServer, client: &mut TestClient) -> TestWindow {
    let window = server.window(client, 300, 200);
    server
        .state
        .space
        .map_element(window.window.clone(), (100, 100), true);
    window
}

fn down_serial(server: &mut TestServer, client: &mut TestClient, slot: u32, x: f64, y: f64) -> u32 {
    send(
        server,
        InputEvent::TouchDown {
            event: sample(slot, x, y, 1),
        },
    );
    frame(server);
    server.roundtrip(client);
    client
        .data
        .touch_events
        .iter()
        .rev()
        .find_map(|event| match event {
            wl_touch::Event::Down { serial, id, .. } if *id == slot as i32 => Some(*serial),
            _ => None,
        })
        .expect("touch down delivered to the window")
}

#[test]
fn touch_window_grabs_release_pointer_constraints_until_the_interaction_finishes() {
    for locked in [true, false] {
        for resize in [false, true] {
            let mut server = TestServer::new();
            let mut app = server.connect();
            let window = placed_window(&mut server, &mut app);
            let pointer_location = Point::from((150.0, 150.0));
            server.state.on_pointer_motion(pointer_location, 1);
            let manager = app.data.pointer_constraints.as_ref().unwrap();
            let pointer = app.data.pointer.as_ref().unwrap();
            let qh = app.queue.handle();
            let _locked = locked.then(|| manager.lock_pointer(
                &window.surface, pointer, None, Lifetime::Persistent, &qh, (),
            ));
            let _confined = (!locked).then(|| manager.confine_pointer(
                &window.surface, pointer, None, Lifetime::Persistent, &qh, (),
            ));
            server.roundtrip(&mut app);
            assert!(server.state.pointer_constrained());

            // Keep the mouse inside the same focused surface throughout the
            // touch interaction; geometry/focus loss must not mask the release.
            let serial = down_serial(&mut server, &mut app, 0, 120.0, 120.0);
            if resize {
                window.toplevel.resize(app.data.seat.as_ref().unwrap(), serial, ResizeEdge::Right);
            } else {
                window.toplevel._move(app.data.seat.as_ref().unwrap(), serial);
            }
            server.roundtrip(&mut app);
            assert!(server.state.touch_window_grab_active());
            assert!(!server.state.pointer_constrained(), "locked={locked}, resize={resize}");
            assert_eq!(server.state.seat.get_pointer().unwrap().current_location(), pointer_location);
            server.roundtrip(&mut app);
            assert!(!server.state.pointer_constrained(), "capture must stay suspended during the grab");
            let events: Vec<_> = if locked {
                app.data.locked_events.iter().map(|(_, active)| *active).collect()
            } else {
                app.data.confined_events.iter().map(|(_, active)| *active).collect()
            };
            assert_eq!(events, vec![true, false]);

            send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 2) });
            frame(&mut server);
            server.roundtrip(&mut app);
            assert!(!server.state.touch_window_grab_active());
            assert!(server.state.pointer_constrained(), "persistent capture resumes after the grab");
        }
    }
}

#[test]
fn client_touch_move_cancels_the_app_stream_and_moves_by_the_finger_delta() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = placed_window(&mut server, &mut app);
    let serial = down_serial(&mut server, &mut app, 0, 120.0, 120.0);
    window
        .toplevel
        ._move(app.data.seat.as_ref().unwrap(), serial);
    server.roundtrip(&mut app);
    assert_eq!(
        app.data
            .touch_events
            .iter()
            .filter(|event| matches!(event, wl_touch::Event::Cancel))
            .count(),
        1
    );
    app.data.touch_events.clear();

    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(0, 190.0, 160.0, 2),
        },
    );
    send(
        &mut server,
        InputEvent::TouchUp {
            event: sample(0, 0.0, 0.0, 3),
        },
    );
    frame(&mut server);
    server.roundtrip(&mut app);
    assert_eq!(
        server.state.space.element_location(&window.window),
        Some((170, 140).into())
    );
    assert!(
        app.data.touch_events.is_empty(),
        "the consumed gesture must not reach the client again"
    );
    assert!(!server.state.seat.get_touch().unwrap().is_grabbed());
    down_serial(&mut server, &mut app, 0, 190.0, 160.0);
}

#[test]
fn released_touch_move_on_the_survivor_is_not_undone_on_replug() {
    use crate::backend::headless;

    let mut server = TestServer::new();
    let mut app = server.connect();
    let secondary = |server: &TestServer| {
        headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)]).unwrap()
    };
    server.state.add_extra_outputs(secondary(&server));
    let name = server.state.extra_outputs[0].output.name();
    let window = server.window(&mut app, 200, 150);
    server.state.space.map_element(window.window.clone(), (1100, 215), false);
    server.state.retire_extra_output(0);
    assert_eq!(server.state.space.outputs().count(), 1);
    let evacuated = server.state.space.element_location(&window.window).unwrap();
    let grip = evacuated + Point::from((50, 50));
    let serial = down_serial(&mut server, &mut app, 0, f64::from(grip.x), f64::from(grip.y));
    window.toplevel._move(app.data.seat.as_ref().unwrap(), serial);
    server.roundtrip(&mut app);
    assert!(server.state.touch_window_grab_active());

    let delta = Point::from((-60, -65));
    let dropped = grip + delta;
    send(&mut server, InputEvent::TouchMotion {
        event: sample(0, f64::from(dropped.x), f64::from(dropped.y), 2),
    });
    send(&mut server, InputEvent::TouchUp { event: sample(0, 0.0, 0.0, 3) });
    frame(&mut server);
    assert!(!server.state.touch_window_grab_active());
    let placed = evacuated + delta;
    assert_eq!(server.state.space.element_location(&window.window), Some(placed));

    let extras = secondary(&server);
    let returned = extras[0].output.clone();
    assert_eq!(returned.name(), name);
    server.state.add_extra_outputs(extras);
    server.state.return_to_output(&returned);
    server.state.output_layout_changed();
    assert_eq!(server.state.space.element_location(&window.window), Some(placed));
    assert_eq!(server.state.window_output(&window.window), server.state.output);
}

#[test]
fn touch_move_keeps_a_focused_parent_below_its_dialog_in_space() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let parent = placed_window(&mut server, &mut app);
    let dialog = server.window_with_parent(&mut app, 120, 80, Some(&parent.toplevel));
    server
        .state
        .space
        .map_element(dialog.window.clone(), (190, 160), false);
    let serial = down_serial(&mut server, &mut app, 0, 120.0, 120.0);
    parent
        .toplevel
        ._move(app.data.seat.as_ref().unwrap(), serial);
    server.roundtrip(&mut app);
    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(0, 160.0, 150.0, 2),
        },
    );
    frame(&mut server);
    server.roundtrip(&mut app);
    assert_eq!(server.state.focused_window(), Some(parent.window.clone()));
    assert_eq!(
        server.state.space.element_location(&parent.window),
        Some((140, 130).into())
    );
    assert_eq!(
        server
            .state
            .stack
            .visible_bottom_to_top()
            .cloned()
            .collect::<Vec<_>>(),
        [parent.window.clone(), dialog.window.clone()]
    );
    assert_eq!(
        server.state.space.elements().cloned().collect::<Vec<_>>(),
        [parent.window.clone(), dialog.window.clone()],
        "moving geometry must preserve transient stacking"
    );
    send(
        &mut server,
        InputEvent::TouchUp {
            event: sample(0, 0.0, 0.0, 3),
        },
    );
    frame(&mut server);
    server.roundtrip(&mut app);
    assert!(!server.state.seat.get_touch().unwrap().is_grabbed());
}

#[test]
fn extra_fingers_cannot_move_or_refocus_a_touch_drag_and_are_drained_after_release() {
    let mut server = TestServer::new();
    let mut other = server.connect();
    let peer = server.window(&mut other, 200, 180);
    server
        .state
        .space
        .map_element(peer.window.clone(), (500, 100), false);
    let mut app = server.connect();
    let window = placed_window(&mut server, &mut app);
    let serial = down_serial(&mut server, &mut app, 0, 120.0, 120.0);
    window
        .toplevel
        ._move(app.data.seat.as_ref().unwrap(), serial);
    server.roundtrip(&mut app);
    app.data.touch_events.clear();

    send(
        &mut server,
        InputEvent::TouchDown {
            event: sample(1, 550.0, 130.0, 2),
        },
    );
    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(1, 650.0, 160.0, 3),
        },
    );
    frame(&mut server);
    assert_eq!(server.state.focused_window(), Some(window.window.clone()));
    assert_eq!(
        server.state.space.element_location(&window.window),
        Some((100, 100).into())
    );
    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(0, 170.0, 150.0, 4),
        },
    );
    send(
        &mut server,
        InputEvent::TouchUp {
            event: sample(0, 0.0, 0.0, 5),
        },
    );
    send(
        &mut server,
        InputEvent::TouchDown {
            event: sample(2, 550.0, 140.0, 6),
        },
    );
    send(
        &mut server,
        InputEvent::TouchUp {
            event: sample(1, 0.0, 0.0, 7),
        },
    );
    send(
        &mut server,
        InputEvent::TouchUp {
            event: sample(2, 0.0, 0.0, 8),
        },
    );
    frame(&mut server);
    server.roundtrip(&mut other);
    server.roundtrip(&mut app);
    assert_eq!(
        server.state.space.element_location(&window.window),
        Some((150, 130).into())
    );
    assert!(other.data.touch_events.is_empty());
    assert!(app.data.touch_events.is_empty());
    down_serial(&mut server, &mut other, 0, 550.0, 140.0);
}

#[test]
fn touch_left_resize_honors_minimum_size_and_anchors_the_final_buffer_commit() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = placed_window(&mut server, &mut app);
    window.toplevel.set_min_size(220, 120);
    window.surface.commit();
    server.roundtrip(&mut app);
    let serial = down_serial(&mut server, &mut app, 0, 110.0, 130.0);
    window
        .toplevel
        .resize(app.data.seat.as_ref().unwrap(), serial, ResizeEdge::Left);
    server.roundtrip(&mut app);
    assert!(window
        .window
        .toplevel()
        .unwrap()
        .with_pending_state(|state| {
            state.states.contains(
        smithay::reexports::wayland_protocols::xdg::shell::server::xdg_toplevel::State::Resizing)
        }));
    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(0, 280.0, 130.0, 2),
        },
    );
    send(
        &mut server,
        InputEvent::TouchUp {
            event: sample(0, 0.0, 0.0, 3),
        },
    );
    server.roundtrip(&mut app);
    assert_eq!(app.latest_toplevel_size(&window.toplevel), Some((220, 200)));
    let final_serial = app.latest_configure(&window.xdg);
    // An old buffer commit must not consume the final left-edge anchor.
    window.surface.commit();
    server.roundtrip(&mut app);
    let buffer = server.buffer(&app, 220, 200);
    window.xdg.ack_configure(final_serial);
    window.xdg.set_window_geometry(0, 0, 220, 200);
    window.surface.attach(Some(&buffer), 0, 0);
    window.surface.commit();
    server.roundtrip(&mut app);
    let geometry = server.state.space.element_geometry(&window.window).unwrap();
    assert_eq!(geometry.loc, Point::from((180, 100)));
    assert_eq!(geometry.size, (220, 200).into());
    assert!(!window
        .window
        .toplevel()
        .unwrap()
        .with_pending_state(|state| {
            state.states.contains(
        smithay::reexports::wayland_protocols::xdg::shell::server::xdg_toplevel::State::Resizing)
        }));
}

#[test]
fn touch_move_restores_a_snapped_window_and_can_drop_it_on_another_edge() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = placed_window(&mut server, &mut app);
    server.state.config.drag_snap = true;
    server.state.snap_window(&window.window, SnapSide::Left);
    server.roundtrip(&mut app);
    let serial = down_serial(&mut server, &mut app, 0, 100.0, 100.0);
    window
        .toplevel
        ._move(app.data.seat.as_ref().unwrap(), serial);
    server.roundtrip(&mut app);
    assert!(!server.state.is_snapped(&window.window));
    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(0, 799.0, 300.0, 2),
        },
    );
    assert!(server.state.snap_preview_rect().is_some());
    send(
        &mut server,
        InputEvent::TouchUp {
            event: sample(0, 0.0, 0.0, 3),
        },
    );
    server.roundtrip(&mut app);
    assert!(server.state.is_snapped(&window.window));
    assert_eq!(
        server.state.space.element_location(&window.window),
        Some((400, 0).into())
    );
    assert_eq!(app.latest_toplevel_size(&window.toplevel), Some((400, 600)));
}

#[test]
fn released_touch_serial_cannot_start_a_move_while_another_finger_is_still_down() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = placed_window(&mut server, &mut app);
    let serial = down_serial(&mut server, &mut app, 0, 120.0, 120.0);
    down_serial(&mut server, &mut app, 1, 140.0, 140.0);
    send(
        &mut server,
        InputEvent::TouchUp {
            event: sample(0, 0.0, 0.0, 2),
        },
    );
    frame(&mut server);
    window
        .toplevel
        ._move(app.data.seat.as_ref().unwrap(), serial);
    server.roundtrip(&mut app);
    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(1, 250.0, 200.0, 3),
        },
    );
    assert_eq!(
        server.state.space.element_location(&window.window),
        Some((100, 100).into())
    );
    assert!(!app
        .data
        .touch_events
        .iter()
        .any(|event| matches!(event, wl_touch::Event::Cancel)));
}

#[test]
fn touch_serial_is_bound_to_the_toplevel_tree_and_cannot_be_reused_after_takeover() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let peer = server.window(&mut app, 200, 160);
    server
        .state
        .space
        .map_element(peer.window.clone(), (500, 100), false);
    let window = placed_window(&mut server, &mut app);
    let serial = down_serial(&mut server, &mut app, 0, 120.0, 120.0);
    // Keep the wrong requested window focused to exercise surface ownership.
    server.state.activate_window(&peer.window);
    peer.toplevel._move(app.data.seat.as_ref().unwrap(), serial);
    server.roundtrip(&mut app);
    assert!(server.state.drag_snap.is_none());
    server.state.activate_window(&window.window);
    window
        .toplevel
        ._move(app.data.seat.as_ref().unwrap(), serial);
    server.roundtrip(&mut app);
    window
        .toplevel
        .resize(app.data.seat.as_ref().unwrap(), serial, ResizeEdge::Right);
    server.roundtrip(&mut app);
    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(0, 170.0, 160.0, 2),
        },
    );
    assert_eq!(
        server.state.space.element_location(&window.window),
        Some((150, 140).into())
    );
    assert_eq!(
        server
            .state
            .space
            .element_geometry(&window.window)
            .unwrap()
            .size,
        (300, 200).into()
    );
}

#[test]
fn hiding_or_destroying_touch_drag_target_never_remaps_it_or_leaks_releases() {
    for destroy in [false, true] {
        let mut server = TestServer::new();
        let mut app = server.connect();
        let window = placed_window(&mut server, &mut app);
        let serial = down_serial(&mut server, &mut app, 0, 120.0, 120.0);
        window
            .toplevel
            ._move(app.data.seat.as_ref().unwrap(), serial);
        server.roundtrip(&mut app);
        app.data.touch_events.clear();
        if destroy {
            window.toplevel.destroy();
            window.xdg.destroy();
            window.surface.destroy();
            server.roundtrip(&mut app);
        } else {
            server.state.minimize(&window.window);
        }
        send(
            &mut server,
            InputEvent::TouchMotion {
                event: sample(0, 300.0, 200.0, 2),
            },
        );
        send(
            &mut server,
            InputEvent::TouchDown {
                event: sample(1, 300.0, 200.0, 3),
            },
        );
        send(
            &mut server,
            InputEvent::TouchUp {
                event: sample(0, 0.0, 0.0, 4),
            },
        );
        send(
            &mut server,
            InputEvent::TouchUp {
                event: sample(1, 0.0, 0.0, 5),
            },
        );
        frame(&mut server);
        server.roundtrip(&mut app);
        assert!(server
            .state
            .space
            .element_location(&window.window)
            .is_none());
        assert!(server.state.drag_snap.is_none());
        assert!(app.data.touch_events.is_empty());
    }
}

#[test]
fn lock_cancels_touch_resize_and_the_old_contact_cannot_resume_after_unlock() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = placed_window(&mut server, &mut app);
    let serial = down_serial(&mut server, &mut app, 0, 120.0, 120.0);
    window
        .toplevel
        .resize(app.data.seat.as_ref().unwrap(), serial, ResizeEdge::Right);
    server.roundtrip(&mut app);
    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(0, 160.0, 120.0, 2),
        },
    );
    server.roundtrip(&mut app);
    assert_eq!(app.latest_toplevel_size(&window.toplevel), Some((340, 200)));
    let mut locker = server.connect();
    let lock = locker
        .data
        .lock_manager
        .as_ref()
        .unwrap()
        .lock(&locker.queue.handle(), ());
    server.roundtrip(&mut locker);
    server.state.render_frame();
    server.roundtrip(&mut locker);
    assert!(locker.data.locked);
    lock.unlock_and_destroy();
    server.roundtrip(&mut locker);
    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(0, 250.0, 120.0, 3),
        },
    );
    send(
        &mut server,
        InputEvent::TouchUp {
            event: sample(0, 0.0, 0.0, 4),
        },
    );
    frame(&mut server);
    server.roundtrip(&mut app);
    assert_eq!(app.latest_toplevel_size(&window.toplevel), Some((340, 200)));
    assert!(!window
        .window
        .toplevel()
        .unwrap()
        .with_pending_state(|state| {
            state.states.contains(
        smithay::reexports::wayland_protocols::xdg::shell::server::xdg_toplevel::State::Resizing)
        }));
}

#[test]
fn subsurface_touch_can_move_its_own_toplevel() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = placed_window(&mut server, &mut app);
    let qh = app.queue.handle();
    let child = app
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_surface(&qh, ());
    let role =
        app.data
            .subcompositor
            .as_ref()
            .unwrap()
            .get_subsurface(&child, &window.surface, &qh, ());
    role.set_position(10, 10);
    let buffer = server.buffer(&app, 60, 40);
    child.attach(Some(&buffer), 0, 0);
    child.commit();
    window.surface.commit();
    server.roundtrip(&mut app);
    let serial = down_serial(&mut server, &mut app, 0, 120.0, 120.0);
    assert!(app.data.touch_events.iter().any(|event| matches!(event,
        wl_touch::Event::Down { surface, .. } if surface == &child)));
    window
        .toplevel
        ._move(app.data.seat.as_ref().unwrap(), serial);
    server.roundtrip(&mut app);
    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(0, 180.0, 160.0, 2),
        },
    );
    send(
        &mut server,
        InputEvent::TouchUp {
            event: sample(0, 0.0, 0.0, 3),
        },
    );
    assert_eq!(
        server.state.space.element_location(&window.window),
        Some((160, 140).into())
    );
}

#[test]
fn another_client_cannot_borrow_a_touch_serial_even_after_taking_keyboard_focus() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = placed_window(&mut server, &mut app);
    let serial = down_serial(&mut server, &mut app, 0, 120.0, 120.0);
    let mut other = server.connect();
    let peer = server.window(&mut other, 200, 180);
    server
        .state
        .space
        .map_element(peer.window.clone(), (500, 100), false);
    peer.toplevel
        ._move(other.data.seat.as_ref().unwrap(), serial);
    peer.toplevel
        .resize(other.data.seat.as_ref().unwrap(), serial, ResizeEdge::Right);
    server.roundtrip(&mut other);
    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(0, 180.0, 160.0, 2),
        },
    );
    send(
        &mut server,
        InputEvent::TouchUp {
            event: sample(0, 0.0, 0.0, 3),
        },
    );
    frame(&mut server);
    server.roundtrip(&mut app);
    assert!(server.state.drag_snap.is_none());
    assert_eq!(
        server.state.space.element_location(&peer.window),
        Some((500, 100).into())
    );
    assert_eq!(
        server.state.space.element_location(&window.window),
        Some((100, 100).into())
    );
    assert!(!app
        .data
        .touch_events
        .iter()
        .any(|event| matches!(event, wl_touch::Event::Cancel)));
}

#[test]
fn pointer_request_cannot_replace_an_active_touch_move() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = placed_window(&mut server, &mut app);
    let serial = down_serial(&mut server, &mut app, 0, 120.0, 120.0);
    window
        .toplevel
        ._move(app.data.seat.as_ref().unwrap(), serial);
    server.roundtrip(&mut app);
    let pointer_serial = server.pointer_press(&window.server_surface, 0x110);
    window.toplevel.resize(
        app.data.seat.as_ref().unwrap(),
        pointer_serial.into(),
        ResizeEdge::Right,
    );
    server.roundtrip(&mut app);
    server.pointer_motion((300.0, 200.0).into());
    assert_eq!(
        server.state.space.element_location(&window.window),
        Some((100, 100).into())
    );
    assert_eq!(
        server
            .state
            .space
            .element_geometry(&window.window)
            .unwrap()
            .size,
        (300, 200).into()
    );
    server.pointer_release(0x110);
    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(0, 180.0, 160.0, 2),
        },
    );
    send(
        &mut server,
        InputEvent::TouchUp {
            event: sample(0, 0.0, 0.0, 3),
        },
    );
    assert_eq!(
        server.state.space.element_location(&window.window),
        Some((160, 140).into())
    );
}

#[test]
fn touch_request_cannot_replace_an_active_pointer_move() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = placed_window(&mut server, &mut app);
    let serial = server.pointer_press(&window.server_surface, 0x110);
    window
        .toplevel
        ._move(app.data.seat.as_ref().unwrap(), serial.into());
    server.roundtrip(&mut app);
    let touch_serial = down_serial(&mut server, &mut app, 0, 120.0, 120.0);
    window.toplevel.resize(
        app.data.seat.as_ref().unwrap(),
        touch_serial,
        ResizeEdge::Right,
    );
    server.roundtrip(&mut app);
    send(
        &mut server,
        InputEvent::TouchMotion {
            event: sample(0, 180.0, 160.0, 2),
        },
    );
    send(
        &mut server,
        InputEvent::TouchUp {
            event: sample(0, 0.0, 0.0, 3),
        },
    );
    assert_eq!(
        server.state.space.element_location(&window.window),
        Some((100, 100).into())
    );
    server.pointer_motion((160.0, 140.0).into());
    server.pointer_release(0x110);
    assert_eq!(
        server.state.space.element_location(&window.window),
        Some((160, 140).into())
    );
    assert_eq!(
        server
            .state
            .space
            .element_geometry(&window.window)
            .unwrap()
            .size,
        (300, 200).into()
    );
    assert!(!app
        .data
        .touch_events
        .iter()
        .any(|event| matches!(event, wl_touch::Event::Cancel)));
}

#[test]
fn nested_touch_adapter_frames_each_host_sample_at_the_mapped_coordinates() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = placed_window(&mut server, &mut app);
    // A physical backend has already converted host pixels to output coordinates.
    server.state.process_nested_input_event::<TouchBackend>(
        InputEvent::TouchDown {
            event: sample(0, 700.0, 500.0, 1),
        },
        Some((130.0, 150.0).into()),
    );
    server.roundtrip(&mut app);
    assert!(matches!(app.data.touch_events.as_slice(), [
        wl_touch::Event::Down { surface, x, y, .. }, wl_touch::Event::Frame,
    ] if surface == &window.surface && *x == 30.0 && *y == 50.0));
    app.data.touch_events.clear();
    server.state.process_nested_input_event::<TouchBackend>(
        InputEvent::TouchMotion {
            event: sample(0, 700.0, 500.0, 2),
        },
        Some((180.0, 160.0).into()),
    );
    server.state.process_nested_input_event::<TouchBackend>(
        InputEvent::TouchUp {
            event: sample(0, 0.0, 0.0, 3),
        },
        None,
    );
    server.roundtrip(&mut app);
    assert!(matches!(app.data.touch_events.as_slice(), [
        wl_touch::Event::Motion { x, y, .. }, wl_touch::Event::Frame,
        wl_touch::Event::Up { .. }, wl_touch::Event::Frame,
    ] if *x == 80.0 && *y == 60.0));
}
