// SPDX-License-Identifier: GPL-3.0-or-later
//! An output leaving the layout and coming back: the primary role moves to
//! the remaining output and windows, layer surfaces and the pointer follow.
//!
//! Headless layout: primary 800x600 at (0, 0), second output 640x480 at
//! (800, 0).
use smithay::{
    output::Output,
    utils::{Logical, Point, Rectangle, Size},
};

use crate::{
    backend::headless,
    test_support::{TestClient, TestServer, TestWindow},
};

fn two_outputs() -> TestServer {
    let mut server = TestServer::new();
    let extra = headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)])
        .expect("second output");
    server.state.add_extra_outputs(extra);
    server
}

fn extra_output(server: &TestServer) -> Output {
    server.state.extra_outputs[0].output.clone()
}

fn place(server: &mut TestServer, window: &TestWindow, x: i32, y: i32) {
    server.state.space.map_element(window.window.clone(), (x, y), false);
}

fn location(server: &TestServer, window: &TestWindow) -> Point<i32, Logical> {
    server.state.space.element_location(&window.window).expect("mapped window")
}

fn pending_size(window: &TestWindow) -> Option<Size<i32, Logical>> {
    window.window.toplevel().expect("toplevel").with_pending_state(|state| state.size)
}

fn accept_size(server: &mut TestServer, client: &mut TestClient, window: &TestWindow, width: i32, height: i32) {
    assert_eq!(pending_size(window), Some((width, height).into()));
    server.roundtrip(client);
    window.xdg.ack_configure(client.latest_configure(&window.xdg));
    window.xdg.set_window_geometry(0, 0, width, height);
    let buffer = server.buffer(client, width, height);
    window.surface.attach(Some(&buffer), 0, 0);
    window.surface.commit();
    server.roundtrip(client);
    assert_eq!(window.window.geometry().size, (width, height).into());
}

/// Take the primary output out of the layout the way an unplug or a
/// turned-off display does.
fn primary_leaves(server: &mut TestServer) {
    let primary = server.state.output.clone();
    server.state.take_output_out_of_layout(&primary);
    server.state.output_layout_changed();
}

fn primary_returns(server: &mut TestServer) {
    let primary = server.state.output.clone();
    server.state.return_output_to_layout(&primary);
    server.state.output_layout_changed();
}

#[test]
fn the_remaining_output_takes_the_primary_role_and_gives_it_back() {
    let mut server = two_outputs();
    let primary = server.state.output.clone();
    let extra = extra_output(&server);
    assert_eq!(server.state.layout_primary(), primary);

    primary_leaves(&mut server);
    assert!(server.state.space.output_geometry(&primary).is_none());
    assert_eq!(server.state.layout_primary(), extra);
    assert_eq!(server.state.output_geometry(), Rectangle::new((800, 0).into(), (640, 480).into()));
    assert_eq!(server.state.usable_area(), server.state.output_usable_area(&extra));

    primary_returns(&mut server);
    assert_eq!(server.state.layout_primary(), primary);
    assert_eq!(server.state.space.output_geometry(&primary), Some(Rectangle::new((0, 0).into(), (800, 600).into())));
    assert_eq!(server.state.output_geometry(), Rectangle::new((0, 0).into(), (800, 600).into()));
}

#[test]
fn windows_move_to_the_same_relative_spot_and_go_back_home() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 300, 200);

    primary_leaves(&mut server);
    // Centre (400, 275) is half way across and 11/24 down the primary, so it
    // lands at (1120, 220) on the 640x480 output.
    assert_eq!(location(&server, &window), (1020, 145).into());
    assert_eq!(server.state.window_output(&window.window), extra);

    primary_returns(&mut server);
    assert_eq!(location(&server, &window), (300, 200).into());
    assert_eq!(server.state.window_output(&window.window), server.state.output);
}

#[test]
fn a_window_too_big_for_the_remaining_output_shrinks_and_gets_its_size_back() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let window = server.window(&mut client, 700, 500);
    place(&mut server, &window, 50, 50);

    primary_leaves(&mut server);
    assert_eq!(location(&server, &window), (800, 0).into());
    assert_eq!(pending_size(&window), Some((640, 480).into()));

    primary_returns(&mut server);
    assert_eq!(location(&server, &window), (50, 50).into());
    assert_eq!(pending_size(&window), Some((700, 500).into()));
}

#[test]
fn hidden_window_recovers_its_size_when_only_the_second_evacuation_shrinks_it() {
    let mut server = TestServer::new();
    let extras = headless::virtual_outputs(&server.state.output, &[((800, 600), 60_000), ((400, 300), 60_000)])
        .expect("two extra outputs");
    let middle = extras[0].output.clone();
    let smallest = extras[1].output.clone();
    server.state.add_extra_outputs(extras);
    let mut client = server.connect();
    let window = server.window(&mut client, 700, 500);
    place(&mut server, &window, 50, 50);
    assert!(server.state.switch_workspace(2));

    primary_leaves(&mut server);
    assert_eq!(server.state.window_output(&window.window), middle);
    server.state.take_output_out_of_layout(&middle);
    server.state.output_layout_changed();
    assert_eq!(server.state.window_output(&window.window), smallest);
    // The client takes the smaller configure while its workspace is hidden.
    accept_size(&mut server, &mut client, &window, 400, 300);

    primary_returns(&mut server);
    accept_size(&mut server, &mut client, &window, 700, 500);
    assert!(server.state.space.element_location(&window.window).is_none());
    assert!(server.state.switch_workspace(1));
    assert_eq!(location(&server, &window), (50, 50).into());
}

#[test]
fn panel_relight_after_the_last_external_unplug_recovers_visible_minimized_and_hidden_windows() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let panel_window = server.window(&mut client, 200, 120);
    place(&mut server, &panel_window, 45, 35);
    primary_leaves(&mut server);
    let hidden = server.window(&mut client, 200, 120);
    place(&mut server, &hidden, 1020, 180);
    assert!(server.state.switch_workspace(2));
    let minimized = server.window(&mut client, 200, 120);
    place(&mut server, &minimized, 1020, 180);
    server.state.minimize(&minimized.window);
    let visible = server.window(&mut client, 200, 120);
    place(&mut server, &visible, 1020, 180);
    server.pointer_motion((1120.0, 240.0).into());

    server.state.retire_extra_output(0);
    assert_eq!(server.state.space.outputs().count(), 0);
    primary_returns(&mut server);
    // The centre of the former external output maps to the centre of the panel.
    assert_eq!(location(&server, &visible), (300, 240).into());
    assert_eq!(server.state.seat.get_pointer().unwrap().current_location(), (400.0, 300.0).into());
    assert!(server.state.space.element_location(&minimized.window).is_none());
    assert!(server.state.space.element_location(&hidden.window).is_none());
    server.state.restore(&minimized.window);
    assert_eq!(location(&server, &minimized), (300, 240).into());

    // The user moves one window to another active display before its home returns.
    let mut extras = headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000); 2]).unwrap();
    let third = extras.pop().unwrap();
    let other = third.output.clone();
    server.state.add_extra_outputs(vec![third]);
    server.state.return_to_output(&other);
    place(&mut server, &visible, 1500, 100);
    server.state.reconcile_window_screens();
    // The panel shows its own first workspace again, with the window that
    // came home. The hidden external window waits for its display.
    assert_eq!(location(&server, &panel_window), (45, 35).into());
    assert!(server.state.space.element_location(&hidden.window).is_none());

    let external = extras[0].output.clone();
    server.state.add_extra_outputs(extras);
    server.state.return_to_output(&external);
    server.state.reconcile_window_screens();
    assert_eq!(location(&server, &panel_window), (45, 35).into());
    assert_eq!(location(&server, &visible), (1500, 100).into());
    // The external display still shows workspace 2, where the restored
    // window went back; its first workspace keeps the hidden window.
    assert_eq!(location(&server, &minimized), (1020, 180).into());
    assert!(server.state.space.element_location(&hidden.window).is_none());
    let screen = server.state.screen_of_output(&external);
    assert!(server.state.switch_workspace_on(screen, 1));
    assert_eq!(location(&server, &hidden), (1020, 180).into());
    assert_eq!(location(&server, &visible), (1500, 100).into());
}

#[test]
fn windows_that_are_mostly_on_another_output_stay_where_they_are() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let window = server.window(&mut client, 200, 150);
    // 50 pixels on the primary, 150 on the other output.
    place(&mut server, &window, 750, 100);

    primary_leaves(&mut server);
    assert_eq!(location(&server, &window), (750, 100).into());
    assert_eq!(server.state.window_output(&window.window), extra);

    primary_returns(&mut server);
    assert_eq!(location(&server, &window), (750, 100).into());
}

#[test]
fn a_minimized_window_moves_with_the_output_and_restores_there() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 300, 200);
    server.state.minimize(&window.window);
    assert!(server.state.space.element_location(&window.window).is_none());

    primary_leaves(&mut server);
    assert_eq!(server.state.window_output(&window.window), extra);

    server.state.restore(&window.window);
    assert_eq!(location(&server, &window), (1020, 145).into());
}

#[test]
fn a_maximized_window_fills_the_remaining_output() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 100, 100);
    server.state.activate_window(&window.window);
    server.state.set_maximized(&window.window, true);

    primary_leaves(&mut server);
    let usable = server.state.output_usable_area(&extra);
    assert_eq!(location(&server, &window), usable.loc);
    assert_eq!(pending_size(&window), Some(usable.size));
}

#[test]
fn the_pointer_moves_to_the_same_relative_spot() {
    let mut server = two_outputs();
    server.pointer_motion((100.0, 150.0).into());

    primary_leaves(&mut server);
    let pointer = server.state.seat.get_pointer().expect("pointer").current_location();
    // 1/8 across and 1/4 down the primary is (880, 120) on the other output.
    assert_eq!(pointer, (880.0, 120.0).into());
}

#[test]
fn a_pointer_on_the_remaining_output_stays_put() {
    let mut server = two_outputs();
    server.pointer_motion((1000.0, 200.0).into());

    primary_leaves(&mut server);
    let pointer = server.state.seat.get_pointer().expect("pointer").current_location();
    assert_eq!(pointer, (1000.0, 200.0).into());
}

mod window_grabs {
    use super::*;
    use smithay::{
        backend::input::ButtonState::{Pressed, Released},
        input::pointer::CursorImageStatus,
        reexports::wayland_protocols::xdg::shell::server::xdg_toplevel,
    };
    use wayland_protocols::xdg::shell::client::xdg_toplevel::ResizeEdge;

    const LEFT: u32 = 0x110;
    const RIGHT: u32 = 0x111;

    fn press(server: &mut TestServer, client: &mut TestClient, x: f64, y: f64) -> u32 {
        server.state.on_pointer_motion((x, y).into(), 1);
        server.state.on_pointer_button(LEFT, Pressed, 2);
        server.roundtrip(client);
        let [(serial, LEFT, _)] = client.data.pointer_buttons[..] else { panic!("expected a fresh press") };
        client.data.pointer_buttons.clear();
        serial
    }

    fn resizing(window: &TestWindow) -> bool {
        window.window.toplevel().unwrap().with_pending_state(|state|
            state.states.contains(xdg_toplevel::State::Resizing))
    }

    fn secondary_returns(server: &mut TestServer, previous: &Output) -> Output {
        let extra = headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)])
            .expect("replacement output");
        let output = extra[0].output.clone();
        assert_eq!(output.name(), previous.name());
        assert_ne!(&output, previous);
        server.state.add_extra_outputs(extra);
        server.state.return_to_output(&output);
        server.state.output_layout_changed();
        output
    }

    fn begin_move(server: &mut TestServer, client: &mut TestClient, window: &TestWindow) -> Point<f64, Logical> {
        let grip = (location(server, window) + Point::from((50, 50))).to_f64();
        let serial = press(server, client, grip.x, grip.y);
        window.toplevel._move(client.data.seat.as_ref().unwrap(), serial);
        server.roundtrip(client);
        assert!(server.state.drag_snap.as_ref().is_some_and(|drag| drag.window == window.window));
        grip
    }

    #[test]
    fn released_drag_on_the_survivor_stays_put_while_an_untouched_window_goes_home() {
        let mut server = two_outputs();
        let mut client = server.connect();
        let home = extra_output(&server);
        let moved = server.window(&mut client, 200, 150);
        let untouched = server.window(&mut client, 200, 150);
        place(&mut server, &moved, 1100, 215);
        place(&mut server, &untouched, 875, 45);

        server.state.retire_extra_output(0);
        assert_eq!(server.state.space.outputs().count(), 1);
        let evacuated = location(&server, &moved);
        let grip = begin_move(&mut server, &mut client, &moved);
        let delta = Point::from((-60, -65));
        server.state.on_pointer_motion(grip + delta.to_f64(), 3);
        server.state.on_pointer_button(LEFT, Released, 4);
        let new_location = location(&server, &moved);
        assert_eq!(new_location, evacuated + delta);
        assert_eq!(server.state.window_output(&moved.window), server.state.output);

        let reopened = secondary_returns(&mut server, &home);
        assert_eq!(location(&server, &untouched), (875, 45).into());
        assert_eq!(server.state.window_output(&untouched.window), reopened);
        assert_eq!(location(&server, &moved), new_location, "replug must not undo a completed drag");
        assert_eq!(server.state.window_output(&moved.window), server.state.output);
    }

    #[test]
    fn stationary_returned_or_cancelled_move_keeps_the_evacuated_window_home() {
        for ending in ["stationary", "returned", "cancelled"] {
            let mut server = two_outputs();
            let mut client = server.connect();
            let home = extra_output(&server);
            let window = server.window(&mut client, 200, 150);
            place(&mut server, &window, 1100, 215);
            server.state.retire_extra_output(0);
            let original_survivor_location = location(&server, &window);
            let grip = begin_move(&mut server, &mut client, &window);
            if ending != "stationary" {
                server.state.on_pointer_motion(grip + Point::from((-60.0, -65.0)), 3);
                assert_ne!(location(&server, &window), original_survivor_location);
            }
            if ending == "returned" {
                server.state.on_pointer_motion(grip, 4);
                assert_eq!(location(&server, &window), original_survivor_location);
            }
            if ending == "cancelled" {
                server.state.recover_host_input(&[], &[LEFT], 5);
            } else {
                server.state.on_pointer_button(LEFT, Released, 5);
            }
            assert!(server.state.drag_snap.is_none());
            secondary_returns(&mut server, &home);
            assert_eq!(location(&server, &window), (1100, 215).into(), "{ending}");
        }
    }

    #[test]
    fn automatic_refit_on_the_survivor_does_not_replace_the_evacuated_window_home() {
        use crate::output_config::{apply_output_configs, OutputConfig};

        let mut server = two_outputs();
        let mut client = server.connect();
        let home = extra_output(&server);
        let window = server.window(&mut client, 200, 150);
        place(&mut server, &window, 1200, 300);
        server.state.retire_extra_output(0);
        let evacuated = location(&server, &window);

        server.state.config.outputs = vec![OutputConfig {
            name: server.state.output.name(), scale: Some(2.0), transform: None,
            position: None, mode: None, adaptive_sync: None,
        }];
        assert!(apply_output_configs(&mut server.state));
        assert_eq!(server.state.output.current_scale().fractional_scale(), 2.0);
        assert_ne!(location(&server, &window), evacuated);

        secondary_returns(&mut server, &home);
        assert_eq!(location(&server, &window), (1200, 300).into());
    }

    #[test]
    fn losing_the_snap_edge_drains_the_drag_until_the_last_button_and_allows_a_fresh_move() {
        let mut server = two_outputs();
        let mut client = server.connect();
        let window = server.window(&mut client, 400, 150);
        place(&mut server, &window, 400, 100);
        let serial = press(&mut server, &mut client, 750.0, 150.0);
        server.state.cursor_status = CursorImageStatus::Hidden;
        window.toplevel._move(client.data.seat.as_ref().unwrap(), serial);
        server.roundtrip(&mut client);
        // The window stays mostly on the primary. Only the pointer and
        // the snap preview are on the output about to disappear.
        server.state.on_pointer_motion((805.0, 150.0).into(), 3);
        assert_eq!(location(&server, &window), (455, 100).into());
        assert!(server.state.snap_preview_rect().is_some());
        server.state.retire_extra_output(0);
        let pointer = server.state.seat.get_pointer().unwrap();
        assert_eq!(location(&server, &window), (455, 100).into(), "warp must not drag the window");
        assert!(server.state.drag_snap.is_none());
        assert_eq!(server.state.compositor_cursor_override, None);
        assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::default_named(),
            "the empty desktop must not inherit the previous client's hidden cursor");
        server.state.on_pointer_button(RIGHT, Pressed, 4);
        server.state.on_pointer_button(LEFT, Released, 5);
        assert!(pointer.is_grabbed());
        assert!(pointer.current_focus().is_none());
        server.state.on_pointer_motion((600.0, 150.0).into(), 6);
        server.state.on_pointer_button(RIGHT, Released, 7);
        server.roundtrip(&mut client);
        assert!(!pointer.is_grabbed());
        assert_eq!(pointer.current_focus().as_ref(), Some(&window.server_surface));
        assert!(client.data.pointer_buttons.is_empty());
        assert!(!server.state.is_snapped(&window.window));
        assert_eq!(location(&server, &window), (455, 100).into());

        let serial = press(&mut server, &mut client, 600.0, 150.0);
        window.toplevel._move(client.data.seat.as_ref().unwrap(), serial);
        server.roundtrip(&mut client);
        server.state.on_pointer_motion((620.0, 160.0).into(), 8);
        server.state.on_pointer_button(LEFT, Released, 9);
        assert_eq!(location(&server, &window), (475, 110).into());
    }

    #[test]
    fn losing_the_resize_edge_does_not_resize_a_window_on_the_surviving_output() {
        let mut server = two_outputs();
        let mut client = server.connect();
        let window = server.window(&mut client, 200, 150);
        place(&mut server, &window, 620, 100);
        let serial = press(&mut server, &mut client, 819.0, 150.0);
        window.toplevel.resize(client.data.seat.as_ref().unwrap(), serial, ResizeEdge::Right);
        server.roundtrip(&mut client);
        server.state.on_pointer_motion((839.0, 150.0).into(), 3);
        accept_size(&mut server, &mut client, &window, 220, 150);
        assert!(resizing(&window));

        server.state.retire_extra_output(0);
        assert_eq!(pending_size(&window), Some((220, 150).into()));
        assert!(!resizing(&window));
        assert_eq!(server.state.compositor_cursor_override, None);
        server.state.on_pointer_motion((700.0, 150.0).into(), 4);
        server.state.on_pointer_button(LEFT, Released, 5);
        server.roundtrip(&mut client);
        assert_eq!(pending_size(&window), Some((220, 150).into()));
        assert!(client.data.pointer_buttons.is_empty());
        assert!(!server.state.seat.get_pointer().unwrap().is_grabbed());

        let serial = press(&mut server, &mut client, 621.0, 150.0);
        window.toplevel.resize(client.data.seat.as_ref().unwrap(), serial, ResizeEdge::Left);
        server.roundtrip(&mut client);
        server.state.on_pointer_motion((651.0, 150.0).into(), 6);
        server.state.on_pointer_button(LEFT, Released, 7);
        accept_size(&mut server, &mut client, &window, 190, 150);
        assert_eq!(location(&server, &window), (650, 100).into());
    }

    #[test]
    fn moving_the_resize_owner_cancels_an_uncommitted_size_even_when_the_pointer_stays() {
        let mut server = two_outputs();
        let mut client = server.connect();
        let window = server.window(&mut client, 400, 150);
        place(&mut server, &window, 780, 100);
        let serial = press(&mut server, &mut client, 781.0, 150.0);
        window.toplevel.resize(client.data.seat.as_ref().unwrap(), serial, ResizeEdge::Left);
        server.roundtrip(&mut client);
        server.state.on_pointer_motion((300.0, 150.0).into(), 3);
        assert_eq!(pending_size(&window), Some((881, 150).into()));
        server.roundtrip(&mut client);
        let old_configure = client.latest_configure(&window.xdg);
        server.state.retire_extra_output(0);
        assert_eq!(pending_size(&window), Some((400, 150).into()));
        assert!(!resizing(&window));
        assert_eq!(server.state.compositor_cursor_override, None);
        let relocated = location(&server, &window);
        server.state.on_pointer_button(LEFT, Released, 4);
        // A client can have drawn the pre-unplug buffer before seeing the cancellation.
        let buffer = server.buffer(&client, 881, 150);
        window.xdg.ack_configure(old_configure);
        window.xdg.set_window_geometry(0, 0, 881, 150);
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.commit();
        server.roundtrip(&mut client);
        assert_eq!(location(&server, &window), relocated);
        accept_size(&mut server, &mut client, &window, 400, 150);
        assert_eq!(location(&server, &window), relocated);
    }

    #[test]
    fn a_pressed_titlebar_does_not_turn_the_warp_into_a_drag() {
        let mut server = two_outputs();
        let mut client = server.connect();
        let window = server.ssd_window(&mut client, 300, 200);
        place(&mut server, &window, 300, 200);
        server.state.on_pointer_motion((450.0, 184.0).into(), 1);
        server.state.on_pointer_button(LEFT, Pressed, 2);
        assert!(server.state.ssd_pending_move.is_some());
        primary_leaves(&mut server);
        assert!(server.state.drag_snap.is_none());
        assert_eq!(server.state.compositor_cursor_override, None);
        let relocated = location(&server, &window);
        server.state.on_pointer_motion((800.0, 200.0).into(), 3);
        server.state.on_pointer_button(LEFT, Released, 4);
        server.roundtrip(&mut client);
        assert_eq!(location(&server, &window), relocated);
        assert!(client.data.pointer_buttons.is_empty());
        assert!(!server.state.seat.get_pointer().unwrap().is_grabbed());
    }

    #[test]
    fn unplugging_the_only_primary_cancels_a_drag_without_moving_the_desktop() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 200, 120);
        place(&mut server, &window, 200, 180);
        let serial = press(&mut server, &mut client, 300.0, 240.0);
        window.toplevel._move(client.data.seat.as_ref().unwrap(), serial);
        server.roundtrip(&mut client);
        assert!(server.state.drag_snap.is_some());
        server.state.primary_display_lost();
        assert!(server.state.space.output_geometry(&server.state.output).is_some());
        assert!(server.state.drag_snap.is_none());
        assert_eq!(server.state.compositor_cursor_override, None);
        server.state.primary_display_returned();
        server.state.on_pointer_motion((550.0, 270.0).into(), 3);
        server.state.on_pointer_button(LEFT, Released, 4);
        server.roundtrip(&mut client);
        assert_eq!(location(&server, &window), (200, 180).into());
        assert!(client.data.pointer_buttons.is_empty());
        assert!(!server.state.seat.get_pointer().unwrap().is_grabbed());
    }

    #[test]
    fn losing_the_last_output_cancels_before_the_panel_returns() {
        let mut server = two_outputs();
        primary_leaves(&mut server);
        let mut client = server.connect();
        let window = server.window(&mut client, 200, 120);
        place(&mut server, &window, 1020, 180);
        let serial = press(&mut server, &mut client, 1120.0, 240.0);
        window.toplevel._move(client.data.seat.as_ref().unwrap(), serial);
        server.roundtrip(&mut client);
        assert!(server.state.drag_snap.is_some());
        server.state.retire_extra_output(0);
        assert!(server.state.drag_snap.is_none());
        assert_eq!(server.state.compositor_cursor_override, None);
        primary_returns(&mut server);
        server.state.on_pointer_button(LEFT, Released, 3);
        assert_eq!(location(&server, &window), (300, 240).into());
        assert!(!server.state.seat.get_pointer().unwrap().is_grabbed());
    }

    #[test]
    fn removing_an_unrelated_output_keeps_the_current_move_and_resize_live() {
        for resize in [false, true] {
            let mut server = two_outputs();
            let mut client = server.connect();
            let window = server.window(&mut client, 200, 150);
            place(&mut server, &window, 1000, 100);
            let serial = press(&mut server, &mut client, 1199.0, 150.0);
            let seat = client.data.seat.as_ref().unwrap();
            if resize {
                window.toplevel.resize(seat, serial, ResizeEdge::Right);
            } else {
                window.toplevel._move(seat, serial);
            }
            server.roundtrip(&mut client);
            primary_leaves(&mut server);
            assert!(server.state.compositor_cursor_override.is_some());
            server.state.on_pointer_motion((1239.0, 150.0).into(), 3);
            server.state.on_pointer_button(LEFT, Released, 4);
            if resize {
                assert_eq!(pending_size(&window), Some((240, 150).into()));
            } else {
                assert_eq!(location(&server, &window), (1040, 100).into());
            }
        }
    }
}

#[test]
fn turning_the_primary_display_off_needs_a_native_session() {
    let mut server = two_outputs();
    let primary = server.state.output.clone();
    assert!(server.state.set_output_enabled(&primary, true).is_ok());
    assert!(server.state.set_output_enabled(&primary, false).is_err());
    assert_eq!(server.state.layout_primary(), primary);
}

mod layer_surfaces {
    use smithay::{
        desktop::{layer_map_for_output, WindowSurfaceType},
        output::Output,
        reexports::wayland_server::protocol::wl_surface::WlSurface,
    };
    use wayland_client::{protocol::wl_output::WlOutput, Proxy};
    use wayland_protocols_wlr::layer_shell::v1::client::{
        zwlr_layer_shell_v1::Layer, zwlr_layer_surface_v1::KeyboardInteractivity,
    };

    use super::{extra_output, primary_leaves, primary_returns, two_outputs};
    use crate::test_support::{TestClient, TestServer};

    fn map_layer(
        server: &mut TestServer, shell: &mut TestClient, output: Option<&WlOutput>,
        interactivity: KeyboardInteractivity,
    ) -> WlSurface {
        let qh = shell.queue.handle();
        let root = shell.data.compositor.as_ref().unwrap().create_surface(&qh, ());
        let layer = shell.data.layer_shell.as_ref().unwrap().get_layer_surface(
            &root, output, Layer::Top, "panel".into(), &qh, (),
        );
        layer.set_size(100, 30);
        layer.set_keyboard_interactivity(interactivity);
        root.commit();
        server.roundtrip(shell);
        let (_, serial, width, height) = shell.data.layer_configures.last().unwrap();
        layer.ack_configure(*serial);
        let buffer = server.buffer(shell, *width as i32, *height as i32);
        root.attach(Some(&buffer), 0, 0);
        root.commit();
        server.roundtrip(shell);
        server.surface(shell, &root)
    }

    fn outputs_showing(server: &TestServer, surface: &WlSurface) -> Vec<Output> {
        let mut outputs = vec![server.state.output.clone()];
        outputs.extend(server.state.extra_outputs.iter().map(|extra| extra.output.clone()));
        outputs
            .into_iter()
            .filter(|output| {
                layer_map_for_output(output)
                    .layer_for_surface(surface, WindowSurfaceType::TOPLEVEL)
                    .is_some()
            })
            .collect()
    }

    #[test]
    fn a_layer_surface_without_an_output_follows_the_primary_role_and_returns() {
        let mut server = two_outputs();
        let primary = server.state.output.clone();
        let extra = extra_output(&server);
        server.pointer_motion((100.0, 100.0).into());
        let mut shell = server.connect();
        let surface = map_layer(&mut server, &mut shell, None, KeyboardInteractivity::None);
        assert_eq!(outputs_showing(&server, &surface), vec![primary.clone()]);

        primary_leaves(&mut server);
        assert_eq!(outputs_showing(&server, &surface), vec![extra]);

        primary_returns(&mut server);
        assert_eq!(outputs_showing(&server, &surface), vec![primary]);
    }

    #[test]
    fn secondary_retirement_preserves_surviving_panel_clicks_and_document_input() {
        use smithay::backend::input::{ButtonState, KeyState};
        use wayland_client::{protocol::{wl_keyboard, wl_pointer}, WEnum};
        use crate::backend::headless;

        let mut server = two_outputs();
        let mut app = server.connect();
        let window = server.window(&mut app, 200, 120);
        super::place(&mut server, &window, 900, 60);
        server.state.reconcile_window_screens();
        let primary = server.state.output.clone();
        let secondary = extra_output(&server);
        assert_eq!(server.state.window_output(&window.window), secondary);

        // Like ScreenShell's per-screen panels, name the output explicitly.
        // Use separate clients so a click on the wrong panel cannot pass.
        let panel = |server: &mut TestServer, output: &Output| {
            let mut shell = server.connect();
            let proxy = shell.data.outputs.iter().find(|p| {
                let resource = shell.server_client.object_from_protocol_id(
                    &server.state.display_handle, p.id().protocol_id(),
                ).expect("output");
                Output::from_resource(&resource).as_ref() == Some(output)
            }).expect("named output").clone();
            map_layer(server, &mut shell, Some(&proxy), KeyboardInteractivity::None);
            shell
        };
        let mut survivor = panel(&mut server, &primary);
        let mut departing = panel(&mut server, &secondary);
        let centre = |output: &Output| {
            let mode = output.current_mode().expect("mode");
            (output.current_location() + mode.size.to_logical(1) / 2).to_f64()
        };
        // No pointer motion or focus repairs after the connector changes.
        server.state.on_pointer_motion(centre(&secondary), 1);
        let mut click_and_type = |server: &mut TestServer, output: &Output, step: u32| {
            let t = 2 + step * 4;
            let key = 30 + step; // distinct evdev code per phase
            assert_eq!(server.state.window_output(&window.window), *output);
            assert_eq!(server.state.seat.get_pointer().unwrap().current_location(),
                centre(if step == 0 { &secondary } else { &primary }));
            server.state.on_pointer_button(0x110, ButtonState::Pressed, t);
            server.state.on_pointer_button(0x110, ButtonState::Released, t + 1);
            server.roundtrip(&mut survivor);
            server.roundtrip(&mut departing);
            server.roundtrip(&mut app);
            let (expected, other) = if step == 0 { (&mut departing, &survivor) } else { (&mut survivor, &departing) };
            assert_eq!(expected.data.pointer_buttons.drain(..).map(|(_, code, state)| (code, state)).collect::<Vec<_>>(),
                [(0x110, WEnum::Value(wl_pointer::ButtonState::Pressed)), (0x110, WEnum::Value(wl_pointer::ButtonState::Released))]);
            assert!(other.data.pointer_buttons.is_empty() && app.data.pointer_buttons.is_empty());
            assert_eq!(app.data.keyboard_focus.as_ref(), Some(&window.surface));
            server.state.on_key((key + 8).into(), KeyState::Pressed, t + 2);
            server.state.on_key((key + 8).into(), KeyState::Released, t + 3);
            server.roundtrip(&mut app);
            assert_eq!(app.data.keyboard_keys.len(), (step as usize + 1) * 2);
            assert_eq!(app.data.keyboard_keys.iter().rev().take(2).map(|(_, code, state)| (*code, *state)).collect::<Vec<_>>(),
                [(key, WEnum::Value(wl_keyboard::KeyState::Released)), (key, WEnum::Value(wl_keyboard::KeyState::Pressed))]);
        };
        click_and_type(&mut server, &secondary, 0);
        server.state.retire_extra_output(0);
        click_and_type(&mut server, &primary, 1);
        let extras = headless::virtual_outputs(&primary, &[((640, 480), 60_000)]).unwrap();
        let replacement = extras[0].output.clone();
        assert_ne!(replacement, secondary);
        assert_eq!(replacement.name(), secondary.name());
        server.state.add_extra_outputs(extras);
        server.state.return_to_output(&replacement);
        server.state.output_layout_changed();
        click_and_type(&mut server, &replacement, 2);
    }

    #[test]
    fn exclusive_layer_loses_and_regains_keyboard_focus_with_its_output() {
        let mut server = two_outputs();
        let mut app = server.connect();
        let window = server.window(&mut app, 200, 150);
        super::place(&mut server, &window, 1000, 100);
        server.pointer_motion((1100.0, 175.0).into());

        let mut shell = server.connect();
        let primary = shell.data.outputs.iter().find(|proxy| {
            let resource = shell.server_client.object_from_protocol_id(
                &server.state.display_handle, proxy.id().protocol_id(),
            ).expect("server output");
            Output::from_resource(&resource).as_ref() == Some(&server.state.output)
        }).expect("primary wl_output").clone();
        let layer = map_layer(&mut server, &mut shell, Some(&primary), KeyboardInteractivity::Exclusive);
        let keyboard = server.state.seat.get_keyboard().expect("seat keyboard");
        assert_eq!(keyboard.current_focus().as_ref(), Some(&layer));

        server.state.primary_display_lost();
        assert_eq!(keyboard.current_focus().as_ref(), Some(&window.server_surface),
            "the window on the remaining output must receive keyboard input");

        server.state.primary_display_returned();
        assert_eq!(keyboard.current_focus().as_ref(), Some(&layer),
            "the exclusive layer must regain focus without another surface commit");
    }
}

fn primary_scanout(window: &TestWindow) -> Option<Output> {
    use smithay::{desktop::utils::surface_primary_scanout_output, wayland::compositor::with_states};
    let surface = &window.server_surface;
    with_states(surface, |data| surface_primary_scanout_output(surface, data))
}

#[test]
fn a_retired_but_referenced_output_cannot_keep_frames_after_evacuation() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    // Output-management head resources can outlive their global. Keep the
    // object alive, with the same visible area and refresh on both displays.
    let retired = extra_output(&server);
    place(&mut server, &window, 1020, 165);
    server.state.render_frame();
    server.state.render_virtual(0);
    assert_eq!(primary_scanout(&window).as_ref(), Some(&retired));

    server.state.retire_extra_output(0);
    assert_eq!(server.state.window_output(&window.window), server.state.output);
    let buffer = server.buffer_color(&client, 200, 150, 0xff_63_b4_7c);
    window.surface.frame(&client.queue.handle(), 1);
    window.surface.attach(Some(&buffer), 0, 0);
    window.surface.damage_buffer(0, 0, 200, 150);
    window.surface.commit();
    server.roundtrip(&mut client);
    assert!(client.data.overlay_frames.is_empty());
    server.state.render_frame();
    server.roundtrip(&mut client);
    assert_eq!(primary_scanout(&window).as_ref(), Some(&server.state.output));
    assert_eq!(client.data.overlay_frames, [1]);

    let extras = headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)]).unwrap();
    let replacement = extras[0].output.clone();
    assert_eq!(replacement.name(), retired.name());
    assert_ne!(replacement, retired);
    server.state.add_extra_outputs(extras);
    server.state.return_to_output(&replacement);
    server.state.render_frame();
    server.state.render_virtual(0);
    assert_eq!(primary_scanout(&window), Some(replacement));
}

#[test]
fn a_window_split_evenly_across_live_outputs_keeps_its_primary() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 700, 165);
    server.state.render_frame();
    assert_eq!(primary_scanout(&window).as_ref(), Some(&server.state.output));
    server.state.render_virtual(0);
    assert_eq!(primary_scanout(&window).as_ref(), Some(&server.state.output));
}
