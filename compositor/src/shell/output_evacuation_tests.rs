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
    assert!(server.state.switch_workspace(1));
    assert_eq!(location(&server, &hidden), (300, 240).into());
    assert_eq!(location(&server, &panel_window), (45, 35).into());

    let external = extras[0].output.clone();
    server.state.add_extra_outputs(extras);
    server.state.return_to_output(&external);
    assert_eq!(location(&server, &hidden), (1020, 180).into());
    assert_eq!(location(&server, &panel_window), (45, 35).into());
    assert!(server.state.switch_workspace(2));
    assert_eq!(location(&server, &visible), (1500, 100).into());
    assert_eq!(location(&server, &minimized), (1020, 180).into());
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
