// SPDX-License-Identifier: GPL-3.0-or-later
//! Multi-output routing, window rescue, output removal and output actions.
use smithay::utils::{Logical, Point};

use crate::{
    backend::headless,
    config::Action,
    handlers::output_power::PowerMode,
    test_support::{TestServer, TestWindow},
};

fn two_outputs() -> TestServer {
    let mut server = TestServer::new();
    let extra = headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)])
        .expect("second output");
    server.state.add_extra_outputs(extra);
    server
}

fn place(server: &mut TestServer, window: &TestWindow, x: i32, y: i32) {
    server.state.space.map_element(window.window.clone(), (x, y), false);
}

fn location(server: &TestServer, window: &TestWindow) -> Point<i32, Logical> {
    server.state.space.element_location(&window.window).expect("mapped window")
}

#[test]
fn output_routing_respects_boundary_and_rejects_points_outside_all_outputs() {
    let server = two_outputs();
    assert_eq!(server.state.output_at((799.0, 10.0).into()), Some(&server.state.output));
    assert_eq!(server.state.output_at((800.0, 10.0).into()), Some(&server.state.extra_outputs[0].output));
    assert!(server.state.output_at((1440.0, 10.0).into()).is_none());
    assert!(server.state.output_at((800.0, 480.0).into()).is_none());
}

#[test]
fn rescue_leaves_reachable_windows_and_recovers_offscreen_ones() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let reachable = server.window(&mut client, 200, 150);
    let stranded = server.window(&mut client, 200, 150);
    place(&mut server, &reachable, 900, 50);
    place(&mut server, &stranded, 5000, 4000);
    server.state.rescue_offscreen_windows();
    assert_eq!(location(&server, &reachable), (900, 50).into());
    let rescued = location(&server, &stranded);
    let rect = server.state.space.element_geometry(&stranded.window).unwrap();
    let inside = server.state.space.outputs()
        .filter_map(|output| server.state.space.output_geometry(output))
        .any(|output| output.intersection(rect).is_some_and(|o| o.size.w >= 64 && o.size.h >= 32));
    assert!(inside, "rescued window at {rescued:?} must overlap an output");
    // Nearest output wins: far right/bottom lands on the right-hand output.
    assert!(rescued.x >= 800, "{rescued:?}");
}

#[test]
fn removing_an_output_notifies_protocols_and_rescues_its_windows() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 1000, 100);
    let extra = server.state.extra_outputs[0].output.clone();
    let name = extra.name();
    server.state.output_power.set_mode(&name, PowerMode::Off);
    server.state.gamma_control.set_output_gamma_size(&name, 256);
    assert!(server.state.output_power.is_off(&name));
    assert_eq!(server.state.gamma_control.gamma_size(&name), Some(256));

    server.state.handle_output_removed(&extra);

    assert!(!server.state.output_power.is_off(&name));
    assert_eq!(server.state.gamma_control.gamma_size(&name), None);
    assert!(server.state.space.output_geometry(&extra).is_none());
    let primary = server.state.output_geometry();
    let rect = server.state.space.element_geometry(&window.window).unwrap();
    assert!(primary.intersection(rect).is_some_and(|o| o.size.w >= 64 && o.size.h >= 32),
        "window at {rect:?} must be back on {primary:?}");
}

#[test]
fn a_window_only_inhibits_idle_while_visible_on_a_powered_display() {
    use smithay::wayland::idle_inhibit::IdleInhibitHandler;
    let mut server = two_outputs();
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    let name = extra_output(&server).name();
    place(&mut server, &window, 920, 100);
    server.state.inhibit(window.server_surface.clone());
    assert!(server.state.idle_notifier_state.is_inhibited());
    server.state.output_power.set_mode(&name, PowerMode::Off);
    server.state.refresh_idle_inhibition();
    assert!(!server.state.idle_notifier_state.is_inhibited());
    place(&mut server, &window, 700, 100);
    server.state.refresh_idle_inhibition();
    assert!(server.state.idle_notifier_state.is_inhibited(), "partly visible on primary");
    place(&mut server, &window, 1800, 100);
    server.state.refresh_idle_inhibition();
    assert!(!server.state.idle_notifier_state.is_inhibited());
}

#[test]
fn focus_output_cycles_pointer_and_focus_between_outputs() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let first = server.window(&mut client, 200, 150);
    let second = server.window(&mut client, 200, 150);
    place(&mut server, &first, 100, 100);
    place(&mut server, &second, 900, 100);
    server.state.activate_window(&first.window);
    server.pointer_motion((150.0, 150.0).into());

    server.state.focus_output(true);
    let pointer = server.state.seat.get_pointer().unwrap().current_location();
    assert!(pointer.x >= 800.0, "{pointer:?}");
    assert_eq!(server.state.focused_window().as_ref(), Some(&second.window));

    server.state.focus_output(true);
    let pointer = server.state.seat.get_pointer().unwrap().current_location();
    assert!(pointer.x < 800.0, "{pointer:?}");
    assert_eq!(server.state.focused_window().as_ref(), Some(&first.window));

    server.state.focus_output(false);
    assert_eq!(server.state.focused_window().as_ref(), Some(&second.window));
}

#[test]
fn output_actions_are_noops_with_a_single_output() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 100, 100);
    server.state.activate_window(&window.window);
    server.state.run_action(Action::FocusOutput { next: true });
    server.state.run_action(Action::MoveToOutput { next: true });
    assert_eq!(location(&server, &window), (100, 100).into());
}

#[test]
fn move_focused_to_output_relocates_the_window_and_back() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 100, 100);
    server.state.activate_window(&window.window);
    server.pointer_motion((150.0, 150.0).into());

    server.state.run_action(Action::MoveToOutput { next: true });
    assert_eq!(location(&server, &window), (900, 100).into());
    let pointer = server.state.seat.get_pointer().unwrap().current_location();
    assert_eq!((pointer.x, pointer.y), (950.0, 150.0));

    server.state.run_action(Action::MoveToOutput { next: false });
    assert_eq!(location(&server, &window), (100, 100).into());
}

fn extra_output(server: &TestServer) -> smithay::output::Output {
    server.state.extra_outputs[0].output.clone()
}

fn window_rect(server: &TestServer, window: &TestWindow) -> smithay::utils::Rectangle<i32, Logical> {
    server.state.space.element_geometry(&window.window).expect("mapped window")
}

fn contained(outer: smithay::utils::Rectangle<i32, Logical>, inner: smithay::utils::Rectangle<i32, Logical>) -> bool {
    inner.loc.x >= outer.loc.x && inner.loc.y >= outer.loc.y
        && inner.loc.x + inner.size.w <= outer.loc.x + outer.size.w
        && inner.loc.y + inner.size.h <= outer.loc.y + outer.size.h
}

#[test]
fn window_output_follows_the_larger_overlap_and_hidden_location() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    let extra = extra_output(&server);
    // 120 of 200 pixels on the right-hand output.
    place(&mut server, &window, 720, 100);
    assert_eq!(server.state.window_output(&window.window), extra);
    assert_eq!(server.state.window_output_geometry(&window.window), server.state.output_rect(&extra));
    // An even split goes to the output that holds the window's centre.
    place(&mut server, &window, 700, 100);
    assert_eq!(server.state.window_output(&window.window), extra);
    place(&mut server, &window, 699, 100);
    assert_eq!(server.state.window_output(&window.window), server.state.output);
    place(&mut server, &window, 640, 100);
    assert_eq!(server.state.window_output(&window.window), server.state.output);
    // Entirely off screen: the nearest output owns it.
    place(&mut server, &window, 3000, 100);
    assert_eq!(server.state.window_output(&window.window), extra);
    place(&mut server, &window, -3000, 100);
    assert_eq!(server.state.window_output(&window.window), server.state.output);
}

#[test]
fn new_window_opens_on_the_output_under_the_pointer() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    server.pointer_motion((1000.0, 100.0).into());
    let window = server.window(&mut client, 200, 150);
    let rect = window_rect(&server, &window);
    let usable = server.state.output_usable_area(&extra);
    assert!(contained(usable, rect), "window {rect:?} must open inside {usable:?}");
    assert_eq!(server.state.window_output(&window.window), extra);
    // Centred on that output, as it would be on the primary output.
    assert_eq!(rect.loc, (usable.loc.x + (usable.size.w - 200) / 2, usable.loc.y + (usable.size.h - 150) / 2).into());
    // The client was told it may not grow beyond the narrower output.
    let bounds = window.window.toplevel().unwrap().with_pending_state(|state| state.bounds).expect("bounds");
    assert!(bounds.w <= 640 && bounds.h <= 480, "{bounds:?}");

    server.pointer_motion((100.0, 100.0).into());
    let primary = server.window(&mut client, 200, 150);
    assert_eq!(server.state.window_output(&primary.window), server.state.output);
    assert!(contained(server.state.usable_area(), window_rect(&server, &primary)));
}

#[test]
fn new_window_follows_focus_when_the_pointer_is_off_screen() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let first = server.window(&mut client, 200, 150);
    place(&mut server, &first, 1000, 100);
    server.state.activate_window(&first.window);
    server.pointer_motion((-500.0, -500.0).into());
    let second = server.window(&mut client, 200, 150);
    assert_eq!(server.state.window_output(&second.window), extra);
    assert!(contained(server.state.output_usable_area(&extra), window_rect(&server, &second)));
}

#[test]
fn dialog_opens_on_its_parent_output() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    server.pointer_motion((1000.0, 100.0).into());
    let parent = server.window(&mut client, 300, 200);
    assert_eq!(server.state.window_output(&parent.window), extra);
    server.pointer_motion((100.0, 100.0).into());
    let toplevel = parent.toplevel.clone();
    let dialog = server.window_with_parent(&mut client, 120, 80, Some(&toplevel));
    assert_eq!(server.state.window_output(&dialog.window), extra);
    assert!(contained(server.state.output_usable_area(&extra), window_rect(&server, &dialog)));
}

#[test]
fn maximize_before_first_map_uses_the_new_window_output() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    server.pointer_motion((1000.0, 100.0).into());
    let qh = client.queue.handle();
    let surface = client.data.compositor.as_ref().expect("wl_compositor").create_surface(&qh, ());
    let xdg = client.data.wm_base.as_ref().expect("xdg_wm_base").get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    toplevel.set_maximized();
    surface.commit();
    server.roundtrip(&mut client);
    let usable = server.state.output_usable_area(&extra);
    assert_eq!(client.latest_toplevel_size(&toplevel), Some((usable.size.w, usable.size.h)));
    xdg.ack_configure(client.latest_configure(&xdg));
    // The pointer moving away before the first buffer does not move the window.
    server.pointer_motion((100.0, 100.0).into());
    let buffer = server.buffer(&client, usable.size.w, usable.size.h);
    xdg.set_window_geometry(0, 0, usable.size.w, usable.size.h);
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, usable.size.w, usable.size.h);
    surface.commit();
    server.roundtrip(&mut client);
    let server_surface = server.surface(&client, &surface);
    let window = server.state.window_for_surface(&server_surface).expect("mapped window");
    assert_eq!(server.state.space.element_location(&window), Some(usable.loc));
    assert_eq!(server.state.window_output(&window), extra);
}

fn pending_size(window: &TestWindow) -> Option<smithay::utils::Size<i32, Logical>> {
    window.window.toplevel().expect("toplevel").with_pending_state(|state| state.size)
}

fn snap_target(
    server: &TestServer,
    window: &TestWindow,
    output: &smithay::output::Output,
    side: crate::wm::geometry::SnapSide,
) -> smithay::utils::Rectangle<i32, Logical> {
    let appearance = &server.state.config.appearance;
    let rect = crate::wm::geometry::snap_rect_with_gaps(
        server.state.output_usable_area(output),
        side,
        crate::shell::window_frame_limits(&window.window),
        appearance.inner_gap,
        appearance.outer_gap,
    )
    .expect("snap fits");
    crate::shell::ssd_client_rect(&window.window, rect, false)
}

#[test]
fn maximize_uses_the_window_output_and_restores_there() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 1000, 100);
    server.state.activate_window(&window.window);

    server.state.set_maximized(&window.window, true);
    let usable = server.state.output_usable_area(&extra);
    assert_eq!(location(&server, &window), usable.loc);
    assert_eq!(pending_size(&window), Some(usable.size));
    // A layout pass keeps it maximized on the same output.
    server.state.output_layout_changed();
    assert_eq!(location(&server, &window), usable.loc);
    assert_eq!(pending_size(&window), Some(usable.size));

    server.state.set_maximized(&window.window, false);
    assert_eq!(location(&server, &window), (1000, 100).into());
}

#[test]
fn fullscreen_uses_the_window_output_or_the_requested_one() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let primary = server.state.output.clone();
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 1000, 100);
    server.state.activate_window(&window.window);

    server.state.set_fullscreen(&window.window, true);
    let output = server.state.output_rect(&extra);
    assert_eq!(location(&server, &window), output.loc);
    assert_eq!(pending_size(&window), Some(output.size));
    // Only the output it covers treats it as fullscreen.
    assert_eq!(server.state.fullscreen_window_on(&extra), Some(window.window.clone()));
    assert_eq!(server.state.fullscreen_window_on(&primary), None);

    // A fullscreen client may move itself to another output.
    server.state.set_fullscreen_on(&window.window, true, Some(&primary));
    let output = server.state.output_rect(&primary);
    assert_eq!(location(&server, &window), output.loc);
    assert_eq!(pending_size(&window), Some(output.size));
    assert_eq!(server.state.fullscreen_window_on(&primary), Some(window.window.clone()));
    assert_eq!(server.state.fullscreen_window_on(&extra), None);

    server.state.set_fullscreen(&window.window, false);
    assert_eq!(location(&server, &window), (1000, 100).into());
    assert_eq!(server.state.fullscreen_window_on(&primary), None);
}

#[test]
fn fullscreen_request_on_a_named_output_moves_a_floating_window() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 100, 100);
    server.state.activate_window(&window.window);
    server.state.set_fullscreen_on(&window.window, true, Some(&extra));
    let output = server.state.output_rect(&extra);
    assert_eq!(location(&server, &window), output.loc);
    assert_eq!(pending_size(&window), Some(output.size));
    server.state.set_fullscreen(&window.window, false);
    assert_eq!(location(&server, &window), (100, 100).into());
}

#[test]
fn keyboard_snap_tiles_on_the_window_output() {
    use crate::wm::geometry::SnapSide;
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let primary = server.state.output.clone();
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 1000, 100);
    server.state.activate_window(&window.window);

    server.state.snap_window(&window.window, SnapSide::Left);
    let target = snap_target(&server, &window, &extra, SnapSide::Left);
    assert!(server.state.is_snapped(&window.window));
    assert_eq!(location(&server, &window), target.loc);
    assert_eq!(pending_size(&window), Some(target.size));
    // The chooser is only offered on the primary output.
    assert!(!server.state.can_offer_snap_assist());
    // Layout passes keep the snap on its output.
    server.state.output_layout_changed();
    assert_eq!(location(&server, &window), target.loc);
    assert_eq!(pending_size(&window), Some(target.size));

    // Snapping a window on the primary output is unchanged.
    let other = server.window(&mut client, 200, 150);
    place(&mut server, &other, 100, 100);
    server.state.activate_window(&other.window);
    server.state.snap_window(&other.window, SnapSide::Right);
    let target = snap_target(&server, &other, &primary, SnapSide::Right);
    assert_eq!(location(&server, &other), target.loc);
    assert_eq!(pending_size(&other), Some(target.size));
}

#[test]
fn keyboard_presets_use_the_window_output() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 1000, 100);
    server.state.activate_window(&window.window);
    for anchor in [
        crate::wm::geometry::FloatingAnchor::TopLeft,
        crate::wm::geometry::FloatingAnchor::BottomRight,
    ] {
        let (_, origin) = server.state.floating_anchor_target(anchor).expect("anchor target");
        let rect = smithay::utils::Rectangle::new(origin, (200, 150).into());
        assert!(contained(server.state.output_usable_area(&extra), rect), "{anchor:?} {rect:?}");
    }
}

#[test]
fn dragging_onto_another_output_edge_snaps_on_that_output() {
    use crate::wm::geometry::SnapSide;
    const LEFT: u32 = 0x110;
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let window = server.window(&mut client, 400, 150);
    // The press below grabs the window 350 px from its left edge.
    place(&mut server, &window, -250, 50);
    let serial = server.pointer_press(&window.server_surface, LEFT);
    window.toplevel._move(client.data.seat.as_ref().expect("seat"), serial.into());
    server.roundtrip(&mut client);

    // The window can follow the pointer onto the other output.
    server.pointer_motion((1000.0, 240.0).into());
    assert_eq!(server.state.window_output(&window.window), extra);

    // Most of the window is back over the primary output, but the pointer
    // is on the other output's left edge, so the snap lands there.
    server.pointer_motion((805.0, 240.0).into());
    let target = snap_target(&server, &window, &extra, SnapSide::Left);
    assert_eq!(server.state.snap_preview_rect().map(|rect| rect.loc), Some(target.loc));
    server.pointer_release(LEFT);
    assert!(server.state.is_snapped(&window.window));
    assert_eq!(location(&server, &window), target.loc);
    assert_eq!(pending_size(&window), Some(target.size));
}

mod layer_output {
    use smithay::{
        desktop::{layer_map_for_output, WindowSurfaceType},
        output::Output,
        reexports::wayland_server::protocol::wl_surface::WlSurface as ServerSurface,
    };
    use wayland_client::{protocol::{wl_output::WlOutput, wl_surface::WlSurface}, Proxy};
    use wayland_protocols_wlr::layer_shell::v1::client::{
        zwlr_layer_shell_v1::Layer,
        zwlr_layer_surface_v1::{Anchor, KeyboardInteractivity, ZwlrLayerSurfaceV1},
    };

    use super::{extra_output, headless, two_outputs};
    use crate::test_support::{TestClient, TestServer};

    fn output_proxy(server: &TestServer, shell: &TestClient, output: &Output) -> WlOutput {
        shell.data.outputs.iter().find(|proxy| {
            let resource = shell.server_client.object_from_protocol_id(
                &server.state.display_handle, proxy.id().protocol_id(),
            ).unwrap();
            Output::from_resource(&resource).as_ref() == Some(output)
        }).expect("bound output").clone()
    }

    fn replug_extra(server: &mut TestServer) -> Output {
        let extras = headless::virtual_outputs(&server.state.output, &[((720, 500), 60_000)]).unwrap();
        let output = extras[0].output.clone();
        server.state.add_extra_outputs(extras);
        server.state.return_to_output(&output);
        server.state.output_layout_changed();
        output
    }

    fn panel(
        server: &mut TestServer, shell: &mut TestClient, output: Option<&WlOutput>,
        interactivity: KeyboardInteractivity,
    ) -> (WlSurface, ZwlrLayerSurfaceV1) {
        let qh = shell.queue.handle();
        let root = shell.data.compositor.as_ref().unwrap().create_surface(&qh, ());
        let layer = shell.data.layer_shell.as_ref().unwrap().get_layer_surface(
            &root, output, Layer::Top, "panel".into(), &qh, (),
        );
        layer.set_size(0, 30);
        layer.set_anchor(Anchor::Top | Anchor::Left | Anchor::Right);
        layer.set_exclusive_zone(30);
        layer.set_keyboard_interactivity(interactivity);
        root.commit();
        server.roundtrip(shell);
        (root, layer)
    }

    fn map_panel(
        server: &mut TestServer, shell: &mut TestClient, root: &WlSurface, layer: &ZwlrLayerSurfaceV1,
    ) -> ServerSurface {
        let (_, serial, width, height) = shell.data.layer_configures.iter().rev()
            .find(|(role, ..)| role == layer).expect("panel configure");
        layer.ack_configure(*serial);
        let buffer = server.buffer(shell, *width as i32, *height as i32);
        root.attach(Some(&buffer), 0, 0);
        root.commit();
        server.roundtrip(shell);
        server.surface(shell, root)
    }

    fn map_layer_without_output(server: &mut TestServer) -> Vec<Output> {
        let mut shell = server.connect();
        let (root, layer) = panel(server, &mut shell, None, KeyboardInteractivity::None);
        let server_root = map_panel(server, &mut shell, &root, &layer);
        let mut outputs = vec![server.state.output.clone()];
        outputs.extend(server.state.extra_outputs.iter().map(|extra| extra.output.clone()));
        outputs
            .into_iter()
            .filter(|output| {
                layer_map_for_output(output)
                    .layer_for_surface(&server_root, WindowSurfaceType::TOPLEVEL)
                    .is_some()
            })
            .collect()
    }

    #[test]
    fn secondary_panel_inhibits_idle_only_while_its_output_is_active() {
        use smithay::wayland::idle_inhibit::IdleInhibitHandler;
        let mut server = two_outputs();
        let extra = extra_output(&server);
        let mut shell = server.connect();
        let proxy = output_proxy(&server, &shell, &extra);
        let (root, layer) = panel(&mut server, &mut shell, Some(&proxy), KeyboardInteractivity::None);
        let surface = map_panel(&mut server, &mut shell, &root, &layer);
        server.state.inhibit(surface.clone());
        assert!(server.state.idle_notifier_state.is_inhibited());
        server.state.retire_extra_output(0);
        server.state.refresh_idle_inhibition();
        assert!(!server.state.idle_notifier_state.is_inhibited());
        replug_extra(&mut server);
        server.state.refresh_idle_inhibition();
        assert!(server.state.idle_notifier_state.is_inhibited());
        server.state.uninhibit(surface);
        assert!(!server.state.idle_notifier_state.is_inhibited());
    }

    #[test]
    fn pending_panel_scale_tracks_its_output_even_before_the_first_buffer() {
        use smithay::output::Scale;
        let mut server = two_outputs();
        let extra = extra_output(&server);
        extra.change_current_state(None, None, Some(Scale::Fractional(1.25)), None);
        let mut shell = server.connect();
        let qh = shell.queue.handle();
        let root = shell.data.compositor.as_ref().unwrap().create_surface(&qh, ());
        let _scale = shell.watch_scale(&root);
        let proxy = output_proxy(&server, &shell, &extra);
        let layer = shell.data.layer_shell.as_ref().unwrap().get_layer_surface(
            &root, Some(&proxy), Layer::Top, "panel".into(), &qh, (),
        );
        layer.set_size(0, 30);
        layer.set_anchor(Anchor::Top | Anchor::Left | Anchor::Right);
        root.commit();
        server.roundtrip(&mut shell);
        assert_eq!(shell.last_scale(&root), Some(150));
        assert_eq!(shell.data.layer_configures.last().unwrap().2, 512);
        extra.change_current_state(None, None, Some(Scale::Integer(2)), None);
        server.state.output_layout_changed();
        server.roundtrip(&mut shell);
        assert_eq!(shell.last_scale(&root), Some(240));
        assert_eq!(shell.data.layer_configures.last().unwrap().2, 320);
        map_panel(&mut server, &mut shell, &root, &layer);
    }

    #[test]
    fn a_layer_surface_without_an_output_opens_under_the_pointer() {
        let mut server = two_outputs();
        let extra = server.state.extra_outputs[0].output.clone();
        server.pointer_motion((1000.0, 200.0).into());
        assert_eq!(map_layer_without_output(&mut server), vec![extra]);
    }

    #[test]
    fn a_layer_surface_without_an_output_stays_on_the_primary_output_by_default() {
        let mut server = two_outputs();
        let primary = server.state.output.clone();
        server.pointer_motion((100.0, 100.0).into());
        assert_eq!(map_layer_without_output(&mut server), vec![primary]);
    }

    #[test]
    fn a_layer_surface_without_an_output_follows_the_focused_window_when_the_pointer_is_off_screen() {
        let mut server = two_outputs();
        let extra = server.state.extra_outputs[0].output.clone();
        let mut client = server.connect();
        let window = server.window(&mut client, 200, 150);
        super::place(&mut server, &window, 1000, 100);
        server.state.activate_window(&window.window);
        server.pointer_motion((-500.0, -500.0).into());
        assert_eq!(server.state.focused_window().as_ref(), Some(&window.window));
        assert_eq!(map_layer_without_output(&mut server), vec![extra]);
    }

    #[test]
    fn disabled_panel_releases_its_zone_and_does_not_reclaim_on_demand_focus() {
        let mut server = two_outputs();
        let extra = extra_output(&server);
        let mut app = server.connect();
        let window = server.window(&mut app, 200, 150);
        let mut shell = server.connect();
        let proxy = output_proxy(&server, &shell, &extra);
        let (root, layer) = panel(&mut server, &mut shell, Some(&proxy), KeyboardInteractivity::OnDemand);
        let surface = map_panel(&mut server, &mut shell, &root, &layer);
        let hit = server.state.hit_test((900.0, 10.0).into()).unwrap().0;
        server.state.focus_on_press(&hit);
        let keyboard = server.state.seat.get_keyboard().unwrap();
        assert_eq!(keyboard.current_focus(), Some(surface.clone()));
        assert_eq!(server.state.output_usable_area(&extra).size.h, 450);

        server.state.take_output_out_of_layout(&extra);
        server.state.output_layout_changed();
        assert_eq!(keyboard.current_focus(), Some(window.server_surface.clone()));
        assert_eq!(layer_map_for_output(&extra).layers().count(), 0);
        assert_eq!(server.state.output_usable_area(&extra), Default::default());
        assert_eq!(server.state.usable_area().size.h, 600);
        layer.set_exclusive_zone(45);
        root.commit();
        server.roundtrip(&mut shell);
        assert_eq!(layer_map_for_output(&extra).layers().count(), 0);

        server.state.return_output_to_layout(&extra);
        server.state.output_layout_changed();
        assert_eq!(server.state.output_usable_area(&extra).size.h, 435);
        assert_eq!(keyboard.current_focus(), Some(window.server_surface));
        assert!(server.state.surface_geometry(&surface).is_some());
    }

    #[test]
    fn a_buffer_detached_while_disabled_is_not_restored_with_the_output() {
        let mut server = two_outputs();
        let extra = extra_output(&server);
        let mut shell = server.connect();
        let proxy = output_proxy(&server, &shell, &extra);
        server.state.take_output_out_of_layout(&extra);
        server.state.output_layout_changed();
        let (root, layer) = panel(&mut server, &mut shell, Some(&proxy), KeyboardInteractivity::Exclusive);
        let surface = map_panel(&mut server, &mut shell, &root, &layer);
        assert_eq!(layer_map_for_output(&extra).layers().count(), 0);
        assert_eq!(shell.data.keyboard_focus, None);
        root.attach(None, 0, 0);
        root.commit();
        server.roundtrip(&mut shell);
        server.state.return_output_to_layout(&extra);
        server.state.output_layout_changed();
        server.roundtrip(&mut shell);
        assert_eq!(server.state.surface_geometry(&surface), None);
        assert_eq!(server.state.output_usable_area(&extra).size.h, 480);
        assert_eq!(shell.data.keyboard_focus, None);
    }

    #[test]
    fn exclusive_panels_keep_buffer_mapping_order_across_disable_and_restore() {
        let mut server = two_outputs();
        let extra = extra_output(&server);
        let mut shell = server.connect();
        let proxy = output_proxy(&server, &shell, &extra);
        let (first, a) = panel(&mut server, &mut shell, Some(&proxy), KeyboardInteractivity::Exclusive);
        let (second, b) = panel(&mut server, &mut shell, Some(&proxy), KeyboardInteractivity::Exclusive);
        map_panel(&mut server, &mut shell, &second, &b);
        map_panel(&mut server, &mut shell, &first, &a);
        assert_eq!(shell.data.keyboard_focus.as_ref(), Some(&first));
        server.state.take_output_out_of_layout(&extra);
        server.state.output_layout_changed();
        server.state.return_output_to_layout(&extra);
        server.state.output_layout_changed();
        server.roundtrip(&mut shell);
        assert_eq!(shell.data.keyboard_focus, Some(first));
        assert_eq!(server.state.output_usable_area(&extra).size.h, 420);
    }

    #[test]
    fn named_panel_follows_the_same_connector_to_a_new_output_object() {
        let mut server = two_outputs();
        let extra = extra_output(&server);
        let mut shell = server.connect();
        let proxy = output_proxy(&server, &shell, &extra);
        let (root, layer) = panel(&mut server, &mut shell, Some(&proxy), KeyboardInteractivity::Exclusive);
        let surface = map_panel(&mut server, &mut shell, &root, &layer);
        server.state.retire_extra_output(0);
        server.roundtrip(&mut shell);
        assert_eq!(shell.data.keyboard_focus, None);
        assert_eq!(server.state.usable_area().size.h, 600);

        let replacement = replug_extra(&mut server);
        assert_ne!(extra, replacement);
        assert_eq!(extra.name(), replacement.name());
        server.roundtrip(&mut shell);
        assert_eq!(server.state.output_usable_area(&replacement).size.h, 470);
        assert_eq!(server.state.surface_geometry(&surface).unwrap().loc.x, 800);
        assert_eq!(shell.data.keyboard_focus, Some(root));
        assert_eq!(shell.data.layer_configures.last().unwrap().2, 720);
        assert_eq!(layer_map_for_output(&extra).layers().count(), 0);
    }

    #[test]
    fn a_retired_output_resource_cannot_redirect_an_exclusive_panel_to_the_primary() {
        let mut server = two_outputs();
        let mut shell = server.connect();
        let proxy = output_proxy(&server, &shell, &extra_output(&server));
        server.state.retire_extra_output(0);
        panel(&mut server, &mut shell, Some(&proxy), KeyboardInteractivity::Exclusive);
        assert!(shell.data.layer_configures.is_empty());
        assert_eq!(server.state.usable_area().size.h, 600);
        assert_eq!(shell.data.keyboard_focus, None);
    }

    #[test]
    fn last_output_loss_suspends_keyboard_and_restores_unnamed_panel_on_relight() {
        let mut server = two_outputs();
        server.state.primary_display_lost();
        let extra = extra_output(&server);
        let mut shell = server.connect();
        let (root, layer) = panel(&mut server, &mut shell, None, KeyboardInteractivity::Exclusive);
        let surface = map_panel(&mut server, &mut shell, &root, &layer);
        assert_eq!(shell.data.keyboard_focus.as_ref(), Some(&root));

        server.state.retire_extra_output(0);
        assert!(server.state.seat.get_keyboard().unwrap().current_focus().is_none());
        server.roundtrip(&mut shell);
        assert_eq!(shell.data.keyboard_focus, None);
        assert_eq!(layer_map_for_output(&extra).layers().count(), 0);
        assert_eq!(server.state.usable_area(), Default::default());
        server.state.primary_display_returned();
        server.roundtrip(&mut shell);
        assert_eq!(shell.data.keyboard_focus, Some(root));
        assert_eq!(server.state.usable_area().size.h, 570);
        let replacement = replug_extra(&mut server);
        assert_eq!(server.state.output_usable_area(&replacement).size.h, 470);
        assert_eq!(server.state.usable_area().size.h, 600);
        assert_eq!(server.state.surface_geometry(&surface).unwrap().loc.x, 800);
    }

    #[test]
    fn unnamed_panel_created_while_dark_uses_first_available_display() {
        let mut server = two_outputs();
        let mut shell = server.connect();
        server.state.primary_display_lost();
        server.state.retire_extra_output(0);
        assert_eq!(server.state.space.outputs().count(), 0);
        let (root, layer) = panel(&mut server, &mut shell, None, KeyboardInteractivity::Exclusive);
        let surface = map_panel(&mut server, &mut shell, &root, &layer);
        assert_eq!(shell.data.keyboard_focus, None);

        let replacement = replug_extra(&mut server);
        server.roundtrip(&mut shell);
        assert_eq!(shell.data.keyboard_focus, Some(root));
        assert_eq!(server.state.output_usable_area(&replacement).size.h, 470);
        server.state.primary_display_returned();
        assert_eq!(server.state.surface_geometry(&surface).unwrap().loc.x, 800);
        assert_eq!(server.state.usable_area().size.h, 600);
    }

    #[test]
    fn pending_unnamed_panel_is_reconfigured_before_its_first_buffer() {
        let mut server = two_outputs();
        let mut shell = server.connect();
        server.pointer_motion((100.0, 100.0).into());
        let (root, layer) = panel(&mut server, &mut shell, None, KeyboardInteractivity::None);
        assert_eq!(shell.data.layer_configures.last().unwrap().2, 800);
        server.state.primary_display_lost();
        server.roundtrip(&mut shell);
        assert_eq!(shell.data.layer_configures.last().unwrap().2, 640);
        assert_eq!(server.state.usable_area().size.h, 480);
        map_panel(&mut server, &mut shell, &root, &layer);
        assert_eq!(server.state.usable_area().size.h, 450);
    }
}

/// Open the Overview with the pointer at `pointer` and return the output it chose.
fn open_overview_at(server: &mut TestServer, pointer: (f64, f64)) -> smithay::output::Output {
    server.pointer_motion(pointer.into());
    server.state.toggle_overview();
    assert!(server.state.overview.is_some(), "overview opens with the pointer at {pointer:?}");
    server.state.overview_output.clone().expect("overview output")
}

#[test]
fn overview_opens_on_the_secondary_output_under_the_pointer() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let left = server.window(&mut client, 200, 150);
    let right = server.window(&mut client, 200, 150);
    place(&mut server, &left, 100, 100);
    place(&mut server, &right, 900, 100);
    let extra = extra_output(&server);
    let area = server.state.space.output_geometry(&extra).unwrap();

    assert_eq!(open_overview_at(&mut server, (1000.0, 300.0)), extra);
    assert!(server.state.shows_overview(&extra));
    assert!(!server.state.shows_overview(&server.state.output));
    assert_eq!(server.state.overview_area(), area);

    // Cards and hit-testing use the secondary output's geometry.
    let layout = server.state.overview.as_ref().unwrap().layout(area).unwrap();
    assert_eq!(layout.cards.len(), 2);
    for (_, card) in &layout.cards {
        assert_eq!(area.intersection(*card), Some(*card), "card {card:?} lies on {area:?}");
    }
    let (index, card) = layout.cards[0];
    let chosen = server.state.overview.as_ref().unwrap().entry(index).unwrap().window.clone();
    let point = card.loc.to_f64() + Point::<f64, Logical>::from((20.0, 20.0));
    assert_eq!(server.state.overview_hit(point), crate::overview::Hit::Window(index));
    let same_spot_on_primary = point - Point::<f64, Logical>::from((f64::from(area.loc.x), 0.0));
    assert_eq!(server.state.overview_hit(same_spot_on_primary), crate::overview::Hit::Dismiss);

    // Directional keyboard navigation follows the same card rows.
    let selected = server.state.overview.as_ref().unwrap().selected;
    let right = layout.cards.iter().find(|(_, other)| other.loc.x > layout.cards[selected].1.loc.x)
        .map(|(index, _)| *index).expect("a card to the right");
    server.state.navigate_overview(crate::overview::Direction::Right);
    assert_eq!(server.state.overview.as_ref().unwrap().selected, right);
    server.state.navigate_overview(crate::overview::Direction::Left);
    assert_eq!(server.state.overview.as_ref().unwrap().selected, selected);

    // A click on the card activates its window and closes the Overview.
    server.state.on_pointer_motion(point, 2);
    server.state.on_pointer_button(0x110, smithay::backend::input::ButtonState::Pressed, 3);
    server.state.on_pointer_button(0x110, smithay::backend::input::ButtonState::Released, 4);
    assert!(server.state.overview.is_none());
    assert_eq!(server.state.focused_window().as_ref(), Some(&chosen));
}

#[test]
fn overview_exit_transition_stays_on_the_output_it_opened_on() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 900, 100);
    let extra = extra_output(&server);
    open_overview_at(&mut server, (1000.0, 300.0));
    // Moving the pointer to the primary output does not move the Overview.
    server.pointer_motion((100.0, 100.0).into());
    server.state.validate_overview();
    assert!(server.state.shows_overview(&extra));
    server.state.cancel_overview_or_search();
    assert!(server.state.overview.is_none());
    assert!(server.state.overview_exit.is_some());
    server.state.validate_overview();
    assert!(server.state.overview_exit.is_some(), "the exit matches its own output");
    assert!(server.state.shows_overview(&extra));
}

#[test]
fn overview_on_the_secondary_output_leaves_the_primary_desktop_unchanged() {
    let mut server = two_outputs();
    server.state.config.overview_animations = false;
    server.state.config.window_animation_ms = 0;
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 100, 100);
    server.pointer_motion((1000.0, 300.0).into());
    server.screenshot_pixels();
    let desktop = server.screenshot_pixels();

    open_overview_at(&mut server, (1000.0, 300.0));
    assert!(server.screenshot_pixels() == desktop, "the primary output keeps its desktop");
    server.state.close_overview();

    // Control: opened on the primary output, the gallery replaces it there.
    assert_eq!(open_overview_at(&mut server, (400.0, 300.0)), server.state.output);
    assert!(server.screenshot_pixels() != desktop, "the primary output shows the gallery");
}

#[test]
fn overview_closes_when_its_output_leaves_the_layout() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 900, 100);
    let extra = extra_output(&server);
    open_overview_at(&mut server, (1000.0, 300.0));
    server.state.space.unmap_output(&extra);
    server.state.validate_overview();
    assert!(server.state.overview.is_none());

    // The ordinary removal path closes it as well.
    let mut server = two_outputs();
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 900, 100);
    let extra = extra_output(&server);
    open_overview_at(&mut server, (1000.0, 300.0));
    server.state.handle_output_removed(&extra);
    assert!(server.state.overview.is_none());
    assert!(server.state.overview_exit.is_none());
}

#[test]
fn overview_uses_the_primary_output_when_the_pointer_is_there_or_nowhere() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let _window = server.window(&mut client, 200, 150);
    let primary = server.state.output.clone();
    assert_eq!(open_overview_at(&mut server, (400.0, 300.0)), primary);
    assert_eq!(server.state.overview_area(), server.state.output_geometry());
    server.state.close_overview();
    // Outside every output the Overview falls back to the primary role.
    assert_eq!(open_overview_at(&mut server, (5000.0, 5000.0)), primary);
    server.state.close_overview();

    let mut single = TestServer::new();
    let mut client = single.connect();
    let _window = single.window(&mut client, 200, 150);
    let output = single.state.output.clone();
    assert_eq!(open_overview_at(&mut single, (400.0, 300.0)), output);
    assert_eq!(single.state.overview_area(), single.state.output_geometry());
    let layout = single.state.overview.as_ref().unwrap().layout(single.state.output_geometry()).unwrap();
    let point = layout.cards[0].1.loc.to_f64() + Point::<f64, Logical>::from((20.0, 20.0));
    assert_eq!(single.state.overview_hit(point), crate::overview::Hit::Window(layout.cards[0].0));
}

/// Restart the open Overview's entry animation as if it began `ago` earlier.
fn rewind_overview_entry(server: &mut TestServer, ago: std::time::Duration) {
    let started = std::time::Instant::now().checked_sub(ago).expect("a past instant");
    server.state.overview.as_mut().expect("open overview").start_entry_reveal(true, started);
}

#[test]
fn overview_animates_on_the_secondary_output_without_the_primary() {
    use std::time::Duration;

    let mut server = two_outputs();
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 900, 100);
    let extra = extra_output(&server);
    assert_eq!(open_overview_at(&mut server, (1000.0, 300.0)), extra);
    assert!(server.state.overview.as_ref().unwrap().entering);
    assert!(server.state.drives_overview_animation(&extra));
    assert!(!server.state.drives_overview_animation(&server.state.output));

    // A primary frame leaves the secondary output's animation alone.
    rewind_overview_entry(&mut server, Duration::from_millis(60));
    server.state.render_frame();
    let view = server.state.overview.as_ref().unwrap();
    assert!(view.entering);
    assert_eq!(view.reveal, 0.0, "the primary does not advance the secondary's animation");
    assert!(server.state.extra_outputs[0].dirty, "opening schedules the secondary output");
    server.state.needs_redraw = false;
    server.state.primary_dirty = false;

    // A secondary frame advances it and asks for the next frame there only.
    rewind_overview_entry(&mut server, Duration::from_millis(60));
    server.state.render_virtual(0);
    let view = server.state.overview.as_ref().unwrap();
    assert!(view.entering);
    assert!(view.reveal > 0.0 && view.reveal < 1.0, "reveal {}", view.reveal);
    assert!(server.state.extra_outputs[0].dirty, "the secondary output stays dirty while it animates");
    assert!(!server.state.needs_redraw && !server.state.primary_dirty, "the primary is not woken");

    // Rendering only the secondary output finishes the entry animation, and
    // its frame requests stop with it.
    rewind_overview_entry(&mut server, Duration::from_secs(1));
    server.state.render_virtual(0);
    let view = server.state.overview.as_ref().unwrap();
    assert!(!view.entering);
    assert_eq!(view.reveal, 1.0);
    assert!(!server.state.extra_outputs[0].dirty, "no frame is requested after the animation");
    assert!(!server.state.needs_redraw && !server.state.primary_dirty);

    // The exit transition also runs to completion on the secondary output alone.
    server.state.cancel_overview_or_search();
    assert!(server.state.overview.is_none());
    assert!(server.state.overview_exit.is_some());
    server.state.fanout_redraw();
    server.state.primary_dirty = false;
    for _ in 0..200 {
        if !server.state.extra_outputs[0].dirty { break; }
        server.state.render_virtual(0);
        std::thread::sleep(Duration::from_millis(5));
    }
    assert!(server.state.overview_exit.is_none(), "the exit transition finishes");
    assert!(!server.state.extra_outputs[0].dirty);
    assert!(!server.state.primary_dirty);
}

#[test]
fn overview_on_the_primary_output_still_animates_in_primary_frames() {
    use std::time::Duration;

    let mut server = two_outputs();
    let mut client = server.connect();
    let _window = server.window(&mut client, 200, 150);
    let primary = server.state.output.clone();
    assert_eq!(open_overview_at(&mut server, (400.0, 300.0)), primary);
    assert!(server.state.drives_overview_animation(&primary));
    assert!(!server.state.drives_overview_animation(&extra_output(&server)));
    server.state.fanout_redraw();
    server.state.needs_redraw = false;

    // A secondary frame neither advances the animation nor keeps asking for frames.
    rewind_overview_entry(&mut server, Duration::from_millis(60));
    server.state.render_virtual(0);
    assert_eq!(server.state.overview.as_ref().unwrap().reveal, 0.0);
    assert!(!server.state.extra_outputs[0].dirty);
    assert!(!server.state.needs_redraw);

    // A primary frame advances it and requests the next frame, as before.
    rewind_overview_entry(&mut server, Duration::from_millis(60));
    server.state.render_frame();
    let view = server.state.overview.as_ref().unwrap();
    assert!(view.entering);
    assert!(view.reveal > 0.0 && view.reveal < 1.0, "reveal {}", view.reveal);
    assert!(server.state.needs_redraw, "the primary keeps requesting frames while it animates");

    rewind_overview_entry(&mut server, Duration::from_secs(1));
    server.state.render_frame();
    let view = server.state.overview.as_ref().unwrap();
    assert!(!view.entering);
    assert_eq!(view.reveal, 1.0);
    assert!(!server.state.needs_redraw, "no frame is requested after the animation");

    // A single output drives its own Overview, opened or not.
    let mut single = TestServer::new();
    let mut client = single.connect();
    let _window = single.window(&mut client, 200, 150);
    let output = single.state.output.clone();
    assert!(single.state.drives_overview_animation(&output));
    assert_eq!(open_overview_at(&mut single, (400.0, 300.0)), output);
    assert!(single.state.drives_overview_animation(&output));
}
