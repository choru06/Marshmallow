// SPDX-License-Identifier: GPL-3.0-or-later
//! Multi-output routing, window rescue, output removal and output actions.
use smithay::utils::{Logical, Point};

use crate::{
    backend::headless,
    config::Action,
    handlers::output_power::PowerMode,
    test_support::{TestClient, TestServer, TestWindow},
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

/// RGBA of one pixel in a 640-pixel-wide secondary capture.
fn second_pixel(pixels: &[u8], x: usize, y: usize) -> [u8; 4] {
    let i = (y * 640 + x) * 4;
    [pixels[i], pixels[i + 1], pixels[i + 2], pixels[i + 3]]
}

#[test]
fn zoom_magnifies_the_secondary_output_under_the_pointer_and_leaves_the_primary_alone() {
    let mut server = two_outputs();
    server.state.config.window_animation_ms = 0;
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    let red_buffer = server.buffer_color(&client, 200, 150, 0xffff_0000);
    window.surface.attach(Some(&red_buffer), 0, 0);
    window.surface.damage_buffer(0, 0, 200, 150);
    window.surface.commit();
    server.roundtrip(&mut client);
    // Output-local 200..400 x 100..250 on the 640x480 display at x = 800.
    place(&mut server, &window, 1000, 100);
    // The pointer sits on the window's centre, output-local (300, 175).
    server.pointer_motion((1100.0, 175.0).into());
    let red = [255, 0, 0, 255];
    // Away from the cursor: outside the window at 100%, inside it at 200%.
    let samples = [(130, 175), (300, 60), (440, 290)];

    let primary_plain = server.screenshot_pixels();
    let second_plain = server.virtual_screenshot_pixels(0);
    assert_eq!(second_pixel(&second_plain, 380, 230), red, "the window is on the second output");
    for (x, y) in samples {
        assert_ne!(second_pixel(&second_plain, x, y), red, "({x},{y}) is outside the window at 100%");
    }

    server.state.zoom_factor = 2.0;
    let second = server.state.extra_outputs[0].output.clone();
    assert!(server.state.zoom_scene_on(&second).is_some());
    assert!(server.state.zoom_scene_on(&server.state.output).is_none());
    let second_zoomed = server.virtual_screenshot_pixels(0);
    for (x, y) in samples {
        assert_eq!(second_pixel(&second_zoomed, x, y), red, "({x},{y}) is magnified window content");
    }
    assert_eq!(server.screenshot_pixels(), primary_plain, "the primary output is not magnified");

    // The pointer leaves: the second output is drawn at 100% again.
    server.pointer_motion((400.0, 300.0).into());
    let second_left = server.virtual_screenshot_pixels(0);
    for (x, y) in samples {
        assert_ne!(second_pixel(&second_left, x, y), red, "({x},{y}) is back at 100%");
    }
    assert!(server.state.zoom_scene_on(&server.state.output).is_some(), "the zoom moved to the primary");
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
    // Snap Assist is offered on the output the window snapped on.
    assert!(server.state.can_offer_snap_assist());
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

/// `main` takes the left 70% of the usable area, `tools` the top of the
/// remaining 30%.
fn custom_zones(server: &mut TestServer) -> (crate::wm::geometry::SnapSide, crate::wm::geometry::SnapSide) {
    use crate::wm::geometry::{SnapSide, SnapZone};
    let main = SnapZone::new([0, 0, 7000, 10000]).expect("main zone");
    let tools = SnapZone::new([7000, 0, 10000, 5000]).expect("tools zone");
    server.state.config.drag_snap_zones = true;
    server.state.config.snap_zones.insert("main".into(), main);
    server.state.config.snap_zones.insert("tools".into(), tools);
    (SnapSide::Zone(main), SnapSide::Zone(tools))
}

fn shift(server: &mut TestServer, pressed: bool) {
    use smithay::backend::input::KeyState;
    let state = if pressed { KeyState::Pressed } else { KeyState::Released };
    server.state.on_key((42 + 8u32).into(), state, 0);
}

/// Start a compositor move of `window`, grabbed at (100, 100).
fn start_move(server: &mut TestServer, client: &mut crate::test_support::TestClient, window: &TestWindow) {
    let serial = server.pointer_press(&window.server_surface, 0x110);
    window.toplevel._move(client.data.seat.as_ref().expect("seat"), serial.into());
    server.roundtrip(client);
}

#[test]
fn single_output_shift_drag_and_keyboard_zones_are_unchanged() {
    use smithay::utils::Rectangle;
    let mut server = TestServer::new();
    let mut client = server.connect();
    let primary = server.state.output.clone();
    let (main, tools) = custom_zones(&mut server);
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 50, 50);
    start_move(&mut server, &mut client, &window);

    server.pointer_motion((200.0, 300.0).into());
    shift(&mut server, true);
    let zone = Rectangle::new((0, 0).into(), (560, 600).into());
    assert_eq!(server.state.drag_snap_candidate(&window.window), Some((main, zone)));
    assert_eq!(server.state.snap_preview_rect(), Some(zone));
    server.pointer_release(0x110);
    shift(&mut server, false);
    assert!(server.state.is_snapped(&window.window));
    assert_eq!(location(&server, &window), zone.loc);
    assert_eq!(pending_size(&window), Some(zone.size));
    assert_eq!(server.state.snap_output_of(&window.window), primary);

    server.state.run_action(Action::Snap(tools));
    let zone = Rectangle::new((560, 0).into(), (240, 300).into());
    assert_eq!(snap_target(&server, &window, &primary, tools), zone);
    assert_eq!(location(&server, &window), zone.loc);
    assert_eq!(pending_size(&window), Some(zone.size));
}

/// The region a Snap Assist offer fills next to a left snap on `output`.
fn assist_right_target(server: &TestServer, output: &smithay::output::Output) -> smithay::utils::Rectangle<i32, Logical> {
    use crate::wm::geometry::{snap_rect, SizeLimits, SnapSide};
    snap_rect(server.state.output_usable_area(output), SnapSide::Right, SizeLimits::default()).expect("right half")
}

#[test]
fn snap_assist_on_a_secondary_output_offers_cards_there_and_snaps_the_pick_there() {
    use crate::wm::geometry::SnapSide;
    use smithay::backend::input::ButtonState;
    const LEFT: u32 = 0x110;
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let primary = server.state.output.clone();
    let elsewhere = server.window(&mut client, 200, 150);
    let candidate = server.window(&mut client, 200, 150);
    let anchor = server.window(&mut client, 200, 150);
    place(&mut server, &elsewhere, 100, 300);
    place(&mut server, &candidate, 850, 300);
    place(&mut server, &anchor, 1000, 100);
    server.state.activate_window(&anchor.window);
    server.state.snap_window(&anchor.window, SnapSide::Left);
    assert_eq!(server.state.snap_output_of(&anchor.window), extra);

    server.state.next_snap_assist();
    let target = assist_right_target(&server, &extra);
    assert_eq!(target, smithay::utils::Rectangle::new((1120, 0).into(), (320, 480).into()));
    let (source, offered) = server.state.snap_assist_preview().expect("offer on the snap output");
    assert_eq!(source, window_rect(&server, &candidate));
    assert_eq!(offered, target);
    // A window that only shows on the primary output is not offered here.
    server.state.next_snap_assist();
    assert_eq!(server.state.snap_assist_preview(), Some((source, target)));

    // The outlines and cards are drawn on the snap output only.
    assert!(server.state.snap_assist_scene_on(&primary).is_none());
    let (_, _, cards) = server.state.snap_assist_scene_on(&extra).expect("cards on the snap output");
    assert_eq!(cards.len(), 1);
    assert_eq!(cards[0].choice.window, candidate.window);
    assert!(contained(target, cards[0].rect), "{:?}", cards[0].rect);
    let card = cards[0].rect;
    let pixels = server.virtual_screenshot_pixels(0);
    assert_eq!(pixels.len(), 640 * 480 * 4);
    let pixel = |x: i32, y: i32| -> [u8; 4] {
        let offset = ((y * 640 + (x - 800)) * 4) as usize;
        pixels[offset..offset + 4].try_into().unwrap()
    };
    assert_eq!(pixel(target.loc.x + 2, 80), [255, 255, 255, 255], "target outline");
    assert_eq!(pixel(source.loc.x + 2, source.loc.y + 20), [255, 184, 51, 255], "candidate outline");
    let center = (card.loc.x + card.size.w / 2, card.loc.y + card.size.h / 2);
    assert!(pixel(center.0, center.1)[0] > 200, "white client buffer is visible inside the card");
    assert!(pixel(center.0, card.loc.y + 40)[0] < 90, "the rest of the card has a dark backing");

    // Clicking the card snaps the candidate into the rest of that output.
    server.state.on_pointer_motion((f64::from(center.0), f64::from(center.1)).into(), 1);
    server.state.on_pointer_button(LEFT, ButtonState::Pressed, 2);
    server.state.on_pointer_button(LEFT, ButtonState::Released, 3);
    assert!(server.state.snap_assist.is_none());
    assert!(server.state.is_snapped(&candidate.window));
    assert_eq!(server.state.snap_output_of(&candidate.window), extra);
    let placed = snap_target(&server, &candidate, &extra, SnapSide::Right);
    assert_eq!(location(&server, &candidate), placed.loc);
    assert_eq!(pending_size(&candidate), Some(placed.size));
    assert_eq!(server.state.focused_window().as_ref(), Some(&candidate.window));
    assert!(!server.state.is_snapped(&elsewhere.window));
    assert_eq!(location(&server, &elsewhere), (100, 300).into());
}

#[test]
fn snap_assist_moves_a_straddling_pick_onto_the_snap_output_and_keeps_outputs_apart() {
    use crate::wm::geometry::SnapSide;
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let primary = server.state.output.clone();
    let on_primary = server.window(&mut client, 200, 150);
    let straddling = server.window(&mut client, 200, 150);
    let anchor = server.window(&mut client, 200, 150);
    place(&mut server, &on_primary, 100, 300);
    // Mostly on the primary output, but partly shown on the other one.
    place(&mut server, &straddling, 700, 300);
    place(&mut server, &anchor, 1000, 100);
    server.state.activate_window(&anchor.window);
    server.state.snap_window(&anchor.window, SnapSide::Left);

    server.state.next_snap_assist();
    let (source, target) = server.state.snap_assist_preview().expect("straddling window is offered");
    assert_eq!(source, window_rect(&server, &straddling));
    assert_eq!(target, assist_right_target(&server, &extra));
    server.state.next_snap_assist();
    assert_eq!(server.state.snap_assist_preview(), Some((source, target)));
    server.state.accept_snap_assist();
    assert!(server.state.is_snapped(&straddling.window));
    assert_eq!(server.state.snap_output_of(&straddling.window), extra);
    let placed = snap_target(&server, &straddling, &extra, SnapSide::Right);
    assert_eq!(location(&server, &straddling), placed.loc);
    assert_eq!(pending_size(&straddling), Some(placed.size));
    assert_eq!(server.state.window_output(&straddling.window), extra);

    // Snaps on the other output do not take room on the primary output,
    // and the primary output keeps its chooser to itself.
    let primary_anchor = server.window(&mut client, 200, 150);
    place(&mut server, &primary_anchor, 300, 100);
    server.state.activate_window(&primary_anchor.window);
    server.state.snap_window(&primary_anchor.window, SnapSide::Left);
    assert_eq!(server.state.snap_output_of(&primary_anchor.window), primary);
    server.state.next_snap_assist();
    let (source, target) = server.state.snap_assist_preview().expect("offer on the primary output");
    assert_eq!(source, window_rect(&server, &on_primary));
    assert_eq!(target, assist_right_target(&server, &primary));
    assert!(server.state.snap_assist_scene_on(&primary).is_some());
    assert!(server.state.snap_assist_scene_on(&extra).is_none());
    server.state.accept_snap_assist();
    assert!(server.state.is_snapped(&on_primary.window));
    assert_eq!(server.state.snap_output_of(&on_primary.window), primary);
    let placed = snap_target(&server, &on_primary, &primary, SnapSide::Right);
    assert_eq!(location(&server, &on_primary), placed.loc);
}

#[test]
fn snap_assist_ends_when_its_output_goes_away() {
    use crate::wm::geometry::SnapSide;
    let mut server = two_outputs();
    let mut client = server.connect();
    let candidate = server.window(&mut client, 200, 150);
    let anchor = server.window(&mut client, 200, 150);
    place(&mut server, &candidate, 1200, 300);
    place(&mut server, &anchor, 1000, 100);
    server.state.activate_window(&anchor.window);
    server.state.snap_window(&anchor.window, SnapSide::Left);
    server.state.next_snap_assist();
    assert!(server.state.snap_assist_preview().is_some());

    server.state.retire_extra_output(0);
    assert!(server.state.snap_assist.is_none());
    assert!(server.state.snap_assist_preview().is_none());
    assert!(server.state.snap_assist_scene_on(&server.state.output).is_none());
    server.state.accept_snap_assist();
    assert!(!server.state.is_snapped(&candidate.window));
}

/// Expected auto-tiles of `windows` on `output`, in layout order.
fn auto_tiles(
    server: &TestServer,
    output: &smithay::output::Output,
    windows: &[&TestWindow],
) -> Vec<smithay::utils::Rectangle<i32, Logical>> {
    let limits: Vec<_> = windows.iter().map(|window| crate::shell::window_frame_limits(&window.window)).collect();
    let sides = crate::wm::geometry::auto_tile_plan(server.state.output_usable_area(output), &limits)
        .expect("tiles fit");
    windows.iter().zip(sides).map(|(window, side)| snap_target(server, window, output, side)).collect()
}

fn assert_tiled(server: &TestServer, windows: &[&TestWindow], tiles: &[smithay::utils::Rectangle<i32, Logical>]) {
    assert_eq!(windows.len(), tiles.len());
    for (window, tile) in windows.iter().zip(tiles) {
        assert_eq!(location(server, window), tile.loc);
        assert_eq!(pending_size(window), Some(tile.size));
    }
}

/// Two 160x120 windows on the primary output and one on the other output,
/// auto-tiled.
fn auto_tiled_on_two_outputs(server: &mut TestServer, client: &mut crate::test_support::TestClient)
    -> (TestWindow, TestWindow, TestWindow)
{
    let first = server.window(client, 160, 120);
    let second = server.window(client, 160, 120);
    let third = server.window(client, 160, 120);
    place(server, &first, 100, 100);
    place(server, &second, 300, 100);
    place(server, &third, 1000, 100);
    server.state.toggle_auto_layout();
    server.state.refresh_auto_layout();
    (first, second, third)
}

#[test]
fn auto_tiling_with_one_output_divides_the_primary_output() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 160, 120);
    let second = server.window(&mut client, 160, 120);
    server.state.toggle_auto_layout();
    server.state.refresh_auto_layout();
    assert_eq!(location(&server, &first), (0, 0).into());
    assert_eq!(pending_size(&first), Some((400, 600).into()));
    assert_eq!(location(&server, &second), (400, 0).into());
    assert_eq!(pending_size(&second), Some((400, 600).into()));
    let primary = server.state.output.clone();
    assert_eq!(server.state.snap_output_of(&first.window), primary);
    assert_eq!(server.state.snap_output_of(&second.window), primary);
}

#[test]
fn auto_tiling_divides_each_output_on_its_own() {
    use crate::wm::focus::FocusDirection;
    let mut server = two_outputs();
    let mut client = server.connect();
    let primary = server.state.output.clone();
    let extra = extra_output(&server);
    let (first, second, third) = auto_tiled_on_two_outputs(&mut server, &mut client);

    // The primary output tiles exactly as it would alone.
    assert_eq!(location(&server, &first), (0, 0).into());
    assert_eq!(pending_size(&first), Some((400, 600).into()));
    assert_eq!(location(&server, &second), (400, 0).into());
    assert_eq!(pending_size(&second), Some((400, 600).into()));
    assert_eq!(server.state.snap_output_of(&first.window), primary);
    // The window on the other output fills that output's usable area.
    let usable = server.state.output_usable_area(&extra);
    assert_eq!(location(&server, &third), usable.loc);
    assert_eq!(pending_size(&third), Some(usable.size));
    assert_eq!(server.state.snap_output_of(&third.window), extra);
    assert_eq!(server.state.window_output(&third.window), extra);

    // A later pass keeps every tile where it is.
    server.state.output_layout_changed();
    server.state.refresh_auto_layout();
    assert_eq!(location(&server, &first), (0, 0).into());
    assert_eq!(location(&server, &second), (400, 0).into());
    assert_eq!(location(&server, &third), usable.loc);
    assert_eq!(pending_size(&third), Some(usable.size));

    // Tile swaps stay among the tiles of one output.
    server.state.activate_window(&first.window);
    assert!(server.state.can_swap_tile(FocusDirection::Right));
    server.state.activate_window(&third.window);
    assert!(!server.state.can_swap_tile(FocusDirection::Left));
}

#[test]
fn moving_an_auto_tile_to_another_output_retiles_both_outputs() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let primary = server.state.output.clone();
    let extra = extra_output(&server);
    let (first, second, third) = auto_tiled_on_two_outputs(&mut server, &mut client);
    server.state.activate_window(&second.window);
    server.pointer_motion((450.0, 50.0).into());

    server.state.run_action(Action::MoveToOutput { next: true });
    // The window left on the primary output fills it.
    assert_tiled(&server, &[&first], &auto_tiles(&server, &primary, &[&first]));
    assert_eq!(location(&server, &first), (0, 0).into());
    assert_eq!(pending_size(&first), Some((800, 600).into()));
    // The moved window joins the other output's tiling in layout order.
    let tiles = auto_tiles(&server, &extra, &[&second, &third]);
    assert_tiled(&server, &[&second, &third], &tiles);
    let usable = server.state.output_usable_area(&extra);
    assert!(tiles.iter().all(|tile| contained(usable, *tile)), "{tiles:?} inside {usable:?}");
    assert_eq!(server.state.window_output(&second.window), extra);
    assert_eq!(server.state.focused_window().as_ref(), Some(&second.window));
    let pointer = server.state.seat.get_pointer().unwrap().current_location();
    assert!(pointer.x >= 800.0, "the pointer follows the window: {pointer:?}");

    server.state.run_action(Action::MoveToOutput { next: false });
    assert_eq!(location(&server, &first), (0, 0).into());
    assert_eq!(pending_size(&first), Some((400, 600).into()));
    assert_eq!(location(&server, &second), (400, 0).into());
    assert_eq!(pending_size(&second), Some((400, 600).into()));
    assert_eq!(location(&server, &third), usable.loc);
    assert_eq!(pending_size(&third), Some(usable.size));
}

#[test]
fn removing_an_output_retiles_its_auto_tiles_on_the_remaining_output() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let primary = server.state.output.clone();
    let extra = extra_output(&server);
    let (first, second, third) = auto_tiled_on_two_outputs(&mut server, &mut client);

    server.state.handle_output_removed(&extra);
    server.state.refresh_auto_layout();
    let windows = [&first, &second, &third];
    assert_tiled(&server, &windows, &auto_tiles(&server, &primary, &windows));
    assert_eq!(server.state.window_output(&third.window), primary);
}

#[test]
fn auto_tiles_follow_their_output_out_of_the_layout_and_back() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let primary = server.state.output.clone();
    let extra = extra_output(&server);
    let (first, second, third) = auto_tiled_on_two_outputs(&mut server, &mut client);

    server.state.take_output_out_of_layout(&extra);
    server.state.output_layout_changed();
    server.state.refresh_auto_layout();
    let windows = [&first, &second, &third];
    assert_tiled(&server, &windows, &auto_tiles(&server, &primary, &windows));

    server.state.return_output_to_layout(&extra);
    server.state.output_layout_changed();
    server.state.refresh_auto_layout();
    assert_eq!(location(&server, &first), (0, 0).into());
    assert_eq!(pending_size(&first), Some((400, 600).into()));
    assert_eq!(location(&server, &second), (400, 0).into());
    assert_eq!(pending_size(&second), Some((400, 600).into()));
    let usable = server.state.output_usable_area(&extra);
    assert_eq!(location(&server, &third), usable.loc);
    assert_eq!(pending_size(&third), Some(usable.size));
}

/// Inner 12 px and outer 20 px tiling gaps.
fn gaps(server: &mut TestServer) {
    server.state.config.appearance.inner_gap = 12;
    server.state.config.appearance.outer_gap = 20;
}

#[test]
fn gapped_shift_drag_preview_is_the_drop_on_the_primary_output() {
    use smithay::utils::Rectangle;
    let mut server = TestServer::new();
    let mut client = server.connect();
    let primary = server.state.output.clone();
    let (main, _) = custom_zones(&mut server);
    gaps(&mut server);
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 50, 50);
    start_move(&mut server, &mut client, &window);

    server.pointer_motion((200.0, 300.0).into());
    shift(&mut server, true);
    // The 560x600 zone inset by the outer gap and half the inner gap.
    let landing = Rectangle::new((20, 20).into(), (526, 560).into());
    assert_eq!(snap_target(&server, &window, &primary, main), landing);
    assert_eq!(server.state.snap_preview_rect(), Some(landing));
    assert_eq!(server.state.drop_preview_scene(), Some((window.window.clone(), landing)));
    server.pointer_release(0x110);
    shift(&mut server, false);
    assert!(server.state.is_snapped(&window.window));
    assert_eq!(location(&server, &window), landing.loc);
    assert_eq!(pending_size(&window), Some(landing.size));
    assert_eq!(server.state.snap_preview_rect(), None);
}

#[test]
fn gapped_shift_drag_preview_is_the_drop_on_a_secondary_output() {
    use smithay::utils::Rectangle;
    let mut server = two_outputs();
    let extra = extra_output(&server);
    let primary = server.state.output.clone();
    let (main, _) = custom_zones(&mut server);
    gaps(&mut server);
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 50, 50);
    start_move(&mut server, &mut client, &window);
    server.pointer_motion((1000.0, 240.0).into());
    shift(&mut server, true);
    let landing = Rectangle::new((820, 20).into(), (414, 440).into());
    assert_eq!(snap_target(&server, &window, &extra, main), landing);
    assert_eq!(server.state.snap_preview_rect(), Some(landing));
    assert_eq!(server.state.drag_snap_scene_on(&extra), Some((window.window.clone(), landing)));
    assert_eq!(server.state.drag_snap_scene_on(&primary), None);
    server.pointer_release(0x110);
    shift(&mut server, false);
    assert!(server.state.is_snapped(&window.window));
    assert_eq!(location(&server, &window), landing.loc);
    assert_eq!(pending_size(&window), Some(landing.size));
    assert_eq!(server.state.snap_output_of(&window.window), extra);
}

#[test]
fn gapped_edge_drag_preview_is_the_drop_on_a_secondary_output() {
    use crate::wm::geometry::SnapSide;
    use smithay::utils::Rectangle;
    let mut server = two_outputs();
    let extra = extra_output(&server);
    gaps(&mut server);
    let mut client = server.connect();
    // Grabbed 350 px from its left edge, dropped with the pointer on the
    // secondary output's left edge.
    let edge = server.window(&mut client, 400, 150);
    place(&mut server, &edge, -250, 50);
    start_move(&mut server, &mut client, &edge);
    server.pointer_motion((1000.0, 240.0).into());
    server.pointer_motion((805.0, 240.0).into());
    let landing = Rectangle::new((820, 20).into(), (294, 440).into());
    assert_eq!(snap_target(&server, &edge, &extra, SnapSide::Left), landing);
    assert_eq!(server.state.snap_preview_rect(), Some(landing));
    assert_eq!(server.state.drag_snap_scene_on(&extra), Some((edge.window.clone(), landing)));
    server.pointer_release(0x110);
    assert!(server.state.is_snapped(&edge.window));
    assert_eq!(location(&server, &edge), landing.loc);
    assert_eq!(pending_size(&edge), Some(landing.size));
}

/// RGBA pixels of secondary output `index`, as a screencopy client reads them.
fn screencopy_pixels(server: &mut TestServer, index: usize) -> Vec<u8> {
    let output_index = index + 1;
    let mut cache = crate::backend::ScreencopyCapture::default();
    server.state.refresh_screencopy(output_index, false, &mut cache).expect("screencopy refresh");
    server.state.deliver_screencopy(output_index, &mut cache, crate::backend::ScreencopyDelivery::ReadBack)
        .expect("screencopy read-back");
    cache.pixels().and_then(|pixels| pixels.frame()).expect("screencopy frame").rgba.clone()
}

/// RGB at (`x`, `y`) of a 640 px wide RGBA frame.
fn rgb(pixels: &[u8], x: usize, y: usize) -> [u8; 3] {
    let at = (y * 640 + x) * 4;
    [pixels[at], pixels[at + 1], pixels[at + 2]]
}

#[test]
fn secondary_output_captures_include_the_drag_snap_preview() {
    use smithay::utils::Rectangle;
    const WHITE: [u8; 3] = [255, 255, 255];
    let mut server = two_outputs();
    custom_zones(&mut server);
    gaps(&mut server);
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    place(&mut server, &window, 50, 50);
    start_move(&mut server, &mut client, &window);
    server.pointer_motion((1000.0, 240.0).into());
    assert_eq!(server.state.snap_preview_rect(), None);
    let before = [server.virtual_screenshot_pixels(0), screencopy_pixels(&mut server, 0)];

    shift(&mut server, true);
    let landing = Rectangle::new((820, 20).into(), (414, 440).into());
    assert_eq!(server.state.snap_preview_rect(), Some(landing));
    let after = [server.virtual_screenshot_pixels(0), screencopy_pixels(&mut server, 0)];
    // The preview's white outline lies 2 px inside its black one, at the
    // gapped rectangle (20, 20) on the output, not at the bare zone's corner.
    for (name, before, after) in [("screenshot", &before[0], &after[0]), ("screencopy", &before[1], &after[1])] {
        assert_eq!(before.len(), 640 * 480 * 4, "{name}");
        assert_eq!(after.len(), 640 * 480 * 4, "{name}");
        assert_ne!(rgb(before, 22, 22), WHITE, "{name}: no preview before Shift");
        assert_eq!(rgb(after, 22, 22), WHITE, "{name}: preview outline");
        assert_eq!(rgb(after, 20, 20), [0, 0, 0], "{name}: preview border");
        assert_ne!(rgb(after, 2, 2), WHITE, "{name}: not at the bare zone");
    }
    server.pointer_release(0x110);
    shift(&mut server, false);
}

/// Two 160x120 windows on each output. The last window on the other output
/// is focused and the pointer is over that output, away from every window.
fn floating_on_two_outputs(server: &mut TestServer, client: &mut crate::test_support::TestClient)
    -> [TestWindow; 4]
{
    let first = server.window(client, 160, 120);
    let second = server.window(client, 160, 120);
    let third = server.window(client, 160, 120);
    let fourth = server.window(client, 160, 120);
    place(server, &first, 100, 100);
    place(server, &second, 300, 100);
    place(server, &third, 900, 100);
    place(server, &fourth, 1100, 200);
    server.state.activate_window(&fourth.window);
    server.pointer_motion((1000.0, 400.0).into());
    [first, second, third, fourth]
}

/// Expected tiles of `windows` on `output` for the given sides, in order.
fn tiles_for(
    server: &TestServer,
    output: &smithay::output::Output,
    windows: &[&TestWindow],
    sides: Vec<crate::wm::geometry::SnapSide>,
) -> Vec<smithay::utils::Rectangle<i32, Logical>> {
    assert_eq!(windows.len(), sides.len());
    windows.iter().zip(sides).map(|(window, side)| snap_target(server, window, output, side)).collect()
}

fn frame_limits(windows: &[&TestWindow]) -> Vec<crate::wm::geometry::SizeLimits> {
    windows.iter().map(|window| crate::shell::window_frame_limits(&window.window)).collect()
}

#[test]
fn arranging_lays_out_only_the_windows_of_the_focused_output() {
    use crate::wm::batch_layout::{assign_zones, BatchLayout};
    let mut server = two_outputs();
    let mut client = server.connect();
    let primary = server.state.output.clone();
    let extra = extra_output(&server);
    let [first, second, third, fourth] = floating_on_two_outputs(&mut server, &mut client);
    let primary_before = [window_rect(&server, &first), window_rect(&server, &second)];
    let primary_sizes = [pending_size(&first), pending_size(&second)];

    // The focused window leads, then the other window on that output.
    let windows = [&fourth, &third];
    let usable = server.state.output_usable_area(&extra);
    let sides = assign_zones(BatchLayout::Columns, usable, &frame_limits(&windows)).expect("zones fit");
    let tiles = tiles_for(&server, &extra, &windows, sides);
    assert!(server.state.batch_layout_plan(BatchLayout::Columns).is_some());
    server.state.arrange_windows(BatchLayout::Columns);
    assert_tiled(&server, &windows, &tiles);
    assert!(tiles.iter().all(|tile| contained(usable, *tile)), "{tiles:?} inside {usable:?}");
    assert_eq!(server.state.snap_output_of(&third.window), extra);
    assert_eq!(server.state.snap_output_of(&fourth.window), extra);
    // The primary output's windows are neither arranged nor moved.
    assert_eq!([window_rect(&server, &first), window_rect(&server, &second)], primary_before);
    assert_eq!([pending_size(&first), pending_size(&second)], primary_sizes);
    assert!(!server.state.is_snapped(&first.window));
    assert!(!server.state.is_snapped(&second.window));
    // Layout passes keep the arrangement on its output.
    server.state.output_layout_changed();
    assert_tiled(&server, &windows, &tiles);

    server.state.restore_arranged_windows();
    assert_eq!(location(&server, &third), (900, 100).into());
    assert_eq!(location(&server, &fourth), (1100, 200).into());

    // With the pointer over the primary output the arrangement lays out
    // its windows, topmost first, even though focus stays on the other
    // output; the other output's windows stay where they are.
    server.pointer_motion((400.0, 400.0).into());
    assert_eq!(server.state.focused_window().as_ref(), Some(&fourth.window));
    let windows = [&second, &first];
    let sides = assign_zones(BatchLayout::Columns, server.state.output_usable_area(&primary), &frame_limits(&windows))
        .expect("zones fit");
    let tiles = tiles_for(&server, &primary, &windows, sides);
    server.state.arrange_windows(BatchLayout::Columns);
    assert_tiled(&server, &windows, &tiles);
    assert_eq!(location(&server, &first), (400, 0).into());
    assert_eq!(location(&server, &second), (0, 0).into());
    assert_eq!(location(&server, &third), (900, 100).into());
    assert_eq!(location(&server, &fourth), (1100, 200).into());
    assert!(!server.state.is_snapped(&third.window));
    assert!(!server.state.is_snapped(&fourth.window));
}

#[test]
fn tiling_the_workspace_tiles_only_the_focused_output() {
    use crate::wm::geometry::{tile_plan, TileMode};
    let mut server = two_outputs();
    let mut client = server.connect();
    let primary = server.state.output.clone();
    let extra = extra_output(&server);
    let [first, second, third, fourth] = floating_on_two_outputs(&mut server, &mut client);
    let primary_before = [window_rect(&server, &first), window_rect(&server, &second)];

    let windows = [&fourth, &third];
    let usable = server.state.output_usable_area(&extra);
    let sides = tile_plan(usable, &frame_limits(&windows), TileMode::Balanced).expect("tiles fit");
    let extra_tiles = tiles_for(&server, &extra, &windows, sides);
    assert!(server.state.workspace_tile_targets(TileMode::Balanced).is_some());
    server.state.tile_workspace(TileMode::Balanced);
    assert_tiled(&server, &windows, &extra_tiles);
    assert!(extra_tiles.iter().all(|tile| contained(usable, *tile)), "{extra_tiles:?} inside {usable:?}");
    assert_eq!(server.state.snap_output_of(&fourth.window), extra);
    assert_eq!([window_rect(&server, &first), window_rect(&server, &second)], primary_before);
    assert!(!server.state.is_snapped(&first.window));
    assert!(!server.state.is_snapped(&second.window));

    // Tiling the primary output leaves the other output's tiles in place.
    server.pointer_motion((400.0, 400.0).into());
    server.state.activate_window(&second.window);
    let windows = [&second, &first];
    let sides = tile_plan(server.state.output_usable_area(&primary), &frame_limits(&windows), TileMode::Balanced)
        .expect("tiles fit");
    let primary_tiles = tiles_for(&server, &primary, &windows, sides);
    server.state.tile_workspace(TileMode::Balanced);
    assert_tiled(&server, &windows, &primary_tiles);
    assert_eq!(location(&server, &second), (0, 0).into());
    assert_eq!(pending_size(&second), Some((400, 600).into()));
    assert_eq!(server.state.snap_output_of(&second.window), primary);
    assert_tiled(&server, &[&fourth, &third], &extra_tiles);
}

#[test]
fn arrangements_with_one_output_divide_the_primary_output() {
    use crate::wm::{batch_layout::BatchLayout, geometry::TileMode};
    let mut server = TestServer::new();
    let mut client = server.connect();
    let primary = server.state.output.clone();
    let first = server.window(&mut client, 160, 120);
    let second = server.window(&mut client, 160, 120);
    place(&mut server, &first, 100, 100);
    place(&mut server, &second, 300, 100);
    server.state.activate_window(&second.window);

    server.state.arrange_windows(BatchLayout::Rows);
    assert_eq!(location(&server, &second), (0, 0).into());
    assert_eq!(pending_size(&second), Some((800, 300).into()));
    assert_eq!(location(&server, &first), (0, 300).into());
    assert_eq!(pending_size(&first), Some((800, 300).into()));
    assert_eq!(server.state.snap_output_of(&first.window), primary);
    server.state.restore_arranged_windows();
    assert_eq!(location(&server, &first), (100, 100).into());
    assert_eq!(location(&server, &second), (300, 100).into());

    server.state.tile_workspace(TileMode::Balanced);
    assert_eq!(location(&server, &second), (0, 0).into());
    assert_eq!(pending_size(&second), Some((400, 600).into()));
    assert_eq!(location(&server, &first), (400, 0).into());
    assert_eq!(pending_size(&first), Some((400, 600).into()));
    assert_eq!(server.state.snap_output_of(&second.window), primary);
}

/// Two windows on each output: `a`, `b` on the primary, `c`, `d` on the
/// second output.
fn isolation_windows(server: &mut TestServer, client: &mut TestClient) -> [TestWindow; 4] {
    let windows = [(100, 100), (300, 200), (900, 100), (1000, 200)].map(|(x, y)| {
        let window = server.window(&mut *client, 200, 150);
        place(&mut *server, &window, x, y);
        window
    });
    assert_eq!(server.state.window_output(&windows[2].window), extra_output(server));
    windows
}

fn hidden(server: &TestServer, window: &TestWindow) -> bool {
    server.state.stack.is_minimized(&window.window) && server.state.space.element_location(&window.window).is_none()
}

#[test]
fn focus_isolation_on_the_primary_hides_only_primary_windows() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let [a, b, c, d] = isolation_windows(&mut server, &mut client);
    server.state.activate_window(&a.window);
    assert!(server.state.can_toggle_focus_isolation());

    server.state.run_action(Action::ToggleFocusIsolation);
    assert!(hidden(&server, &b));
    assert_eq!(location(&server, &a), (100, 100).into());
    assert_eq!(location(&server, &c), (900, 100).into());
    assert_eq!(location(&server, &d), (1000, 200).into());
    assert_eq!(server.state.focused_window().as_ref(), Some(&a.window));

    server.state.run_action(Action::ToggleFocusIsolation);
    assert_eq!(location(&server, &b), (300, 200).into());
    assert_eq!(location(&server, &d), (1000, 200).into());
    assert_eq!(server.state.focused_window().as_ref(), Some(&a.window));
}

#[test]
fn focus_isolation_on_the_second_output_hides_only_its_windows() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let [a, b, c, d] = isolation_windows(&mut server, &mut client);
    server.state.activate_window(&c.window);

    server.state.run_action(Action::ToggleFocusIsolation);
    assert!(hidden(&server, &d));
    assert_eq!(location(&server, &a), (100, 100).into());
    assert_eq!(location(&server, &b), (300, 200).into());
    assert_eq!(location(&server, &c), (900, 100).into());
    assert_eq!(server.state.focused_window().as_ref(), Some(&c.window));

    server.state.run_action(Action::ToggleFocusIsolation);
    assert_eq!(location(&server, &d), (1000, 200).into());
    assert_eq!(server.state.window_output(&d.window), extra_output(&server));
    assert_eq!(location(&server, &a), (100, 100).into());
}

#[test]
fn focus_isolation_uses_the_secondary_screens_own_active_workspace() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let primary = server.window(&mut client, 200, 150);
    place(&mut server, &primary, 100, 100);
    let extra = extra_output(&server);
    let screen = server.state.screen_of_output(&extra);
    assert!(server.state.switch_workspace_on(screen, 2));
    server.pointer_motion((1000.0, 200.0).into());
    let keep = server.window(&mut client, 200, 150);
    let other = server.window(&mut client, 200, 150);
    server.state.activate_window(&keep.window);
    assert_eq!(server.state.stack.workspace_of(&keep.window), Some(2));
    assert_eq!(server.state.stack.active_workspace(), 1);
    server.state.toggle_focus_isolation();
    assert!(hidden(&server, &other));
    assert_eq!(location(&server, &primary), (100, 100).into());
    server.state.toggle_focus_isolation();
    assert!(server.state.stack.is_visible(&other.window));
    assert_eq!(server.state.window_output(&other.window), extra);
}

#[test]
fn focus_isolation_needs_another_window_on_the_focused_output() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let a = server.window(&mut client, 200, 150);
    let c = server.window(&mut client, 200, 150);
    place(&mut server, &a, 100, 100);
    place(&mut server, &c, 900, 100);
    server.state.activate_window(&a.window);
    // The only other window is on the other output: nothing to isolate.
    assert!(!server.state.can_toggle_focus_isolation());
    server.state.toggle_focus_isolation();
    assert_eq!(location(&server, &c), (900, 100).into());
}

#[test]
fn focus_isolation_restores_each_output_batch_to_its_own_positions() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let [a, b, c, d] = isolation_windows(&mut server, &mut client);
    server.state.activate_window(&a.window);
    server.state.toggle_focus_isolation();
    server.state.activate_window(&c.window);
    server.state.toggle_focus_isolation();
    assert!(hidden(&server, &b));
    assert!(hidden(&server, &d));

    // Restoring the primary leaves the second output isolated.
    server.state.activate_window(&a.window);
    server.state.toggle_focus_isolation();
    assert_eq!(location(&server, &b), (300, 200).into());
    assert!(hidden(&server, &d));

    // The second batch comes back on its own output, not the primary.
    server.state.activate_window(&c.window);
    server.state.toggle_focus_isolation();
    assert_eq!(location(&server, &d), (1000, 200).into());
    assert_eq!(location(&server, &c), (900, 100).into());
    assert_eq!(location(&server, &a), (100, 100).into());
    assert_eq!(location(&server, &b), (300, 200).into());
}

#[test]
fn focus_isolation_batch_follows_its_output_away_and_back() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let [a, b, c, d] = isolation_windows(&mut server, &mut client);
    server.state.activate_window(&c.window);
    server.state.toggle_focus_isolation();
    assert!(hidden(&server, &d));

    server.state.take_output_out_of_layout(&extra);
    server.state.output_layout_changed();
    // The hidden batch moved with its output and stays hidden.
    assert!(hidden(&server, &d));
    assert_eq!(server.state.window_output(&d.window), server.state.output);
    assert_eq!(location(&server, &a), (100, 100).into());
    assert_eq!(location(&server, &b), (300, 200).into());

    server.state.return_output_to_layout(&extra);
    server.state.output_layout_changed();
    assert!(hidden(&server, &d));
    assert_eq!(server.state.window_output(&d.window), extra);
    server.state.activate_window(&c.window);
    server.state.toggle_focus_isolation();
    assert_eq!(location(&server, &c), (900, 100).into());
    assert_eq!(location(&server, &d), (1000, 200).into());
    assert_eq!(location(&server, &a), (100, 100).into());
}

#[test]
fn focus_isolation_batch_of_a_removed_output_restores_on_the_remaining_one() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let [a, b, c, d] = isolation_windows(&mut server, &mut client);
    server.state.activate_window(&c.window);
    server.state.toggle_focus_isolation();

    server.state.take_output_out_of_layout(&extra);
    server.state.output_layout_changed();
    server.state.activate_window(&c.window);
    assert!(server.state.can_toggle_focus_isolation());
    server.state.toggle_focus_isolation();
    // The restore brings back the hidden window, onto the remaining output,
    // and does not isolate the windows that were already there.
    assert!(!server.state.stack.is_minimized(&d.window));
    let primary = server.state.output_geometry();
    assert!(contained(primary, window_rect(&server, &d)), "{:?}", window_rect(&server, &d));
    assert_eq!(location(&server, &a), (100, 100).into());
    assert_eq!(location(&server, &b), (300, 200).into());
}

#[test]
fn a_fullscreen_window_on_another_output_does_not_block_arranging() {
    use crate::wm::{
        batch_layout::{assign_zones, BatchLayout},
        geometry::TileMode,
    };
    let mut server = two_outputs();
    let mut client = server.connect();
    let primary = server.state.output.clone();
    let extra = extra_output(&server);
    let [first, second, third, _fourth] = floating_on_two_outputs(&mut server, &mut client);
    // The fullscreen window on the other output is the topmost window of the
    // workspace and keeps keyboard focus; the pointer is over the primary output.
    server.state.activate_window(&third.window);
    server.state.set_fullscreen(&third.window, true);
    server.state.activate_window(&third.window);
    server.pointer_motion((400.0, 400.0).into());
    assert_eq!(server.state.top_fullscreen_window(), Some(third.window.clone()));
    assert_eq!(server.state.fullscreen_window_on(&extra), Some(third.window.clone()));
    assert_eq!(server.state.fullscreen_window_on(&primary), None);
    let fullscreen = server.state.output_rect(&extra);

    let windows = [&second, &first];
    let sides = assign_zones(BatchLayout::Columns, server.state.output_usable_area(&primary), &frame_limits(&windows))
        .expect("zones fit");
    let tiles = tiles_for(&server, &primary, &windows, sides);
    assert!(server.state.batch_layout_plan(BatchLayout::Columns).is_some());
    server.state.arrange_windows(BatchLayout::Columns);
    assert_tiled(&server, &windows, &tiles);
    assert!(server.state.can_restore_arranged_windows());
    server.state.restore_arranged_windows();
    assert_eq!(location(&server, &first), (100, 100).into());
    assert_eq!(location(&server, &second), (300, 100).into());

    assert!(server.state.workspace_tile_targets(TileMode::Balanced).is_some());
    server.state.tile_workspace(TileMode::Balanced);
    assert_eq!(location(&server, &second), (0, 0).into());
    assert_eq!(pending_size(&second), Some((400, 600).into()));
    assert_eq!(location(&server, &first), (400, 0).into());
    assert_eq!(pending_size(&first), Some((400, 600).into()));
    assert!(server.state.can_restore_snapped());
    server.state.restore_snapped_workspace();
    assert_eq!(location(&server, &first), (100, 100).into());
    assert_eq!(location(&server, &second), (300, 100).into());

    // The fullscreen window and its focus are left alone.
    assert_eq!(location(&server, &third), fullscreen.loc);
    assert_eq!(pending_size(&third), Some(fullscreen.size));
    assert_eq!(server.state.fullscreen_window_on(&extra), Some(third.window.clone()));
    assert_eq!(server.state.focused_window().as_ref(), Some(&third.window));
}

#[test]
fn a_fullscreen_window_on_the_focused_output_blocks_arranging_and_restoring() {
    use crate::wm::{
        batch_layout::{assign_zones, BatchLayout},
        geometry::TileMode,
    };
    let mut server = two_outputs();
    let mut client = server.connect();
    let extra = extra_output(&server);
    let [_first, _second, third, fourth] = floating_on_two_outputs(&mut server, &mut client);
    let windows = [&fourth, &third];
    let sides = assign_zones(BatchLayout::Columns, server.state.output_usable_area(&extra), &frame_limits(&windows))
        .expect("zones fit");
    let tiles = tiles_for(&server, &extra, &windows, sides);
    server.state.arrange_windows(BatchLayout::Columns);
    assert_tiled(&server, &windows, &tiles);

    let fifth = server.window(&mut client, 160, 120);
    place(&mut server, &fifth, 950, 300);
    server.state.activate_window(&fifth.window);
    server.state.set_fullscreen(&fifth.window, true);
    server.state.activate_window(&fifth.window);
    server.pointer_motion((1000.0, 400.0).into());
    assert_eq!(server.state.fullscreen_window_on(&extra), Some(fifth.window.clone()));

    assert!(server.state.batch_layout_plan(BatchLayout::Rows).is_none());
    assert!(server.state.workspace_tile_targets(TileMode::Balanced).is_none());
    assert!(!server.state.can_restore_arranged_windows());
    assert!(!server.state.can_restore_snapped());
    server.state.arrange_windows(BatchLayout::Rows);
    server.state.tile_workspace(TileMode::Balanced);
    server.state.restore_arranged_windows();
    server.state.restore_snapped_workspace();
    assert_tiled(&server, &windows, &tiles);
    let fullscreen = server.state.output_rect(&extra);
    assert_eq!(location(&server, &fifth), fullscreen.loc);
    assert_eq!(pending_size(&fifth), Some(fullscreen.size));

    // The primary output can still be arranged meanwhile.
    server.pointer_motion((400.0, 400.0).into());
    assert!(server.state.batch_layout_plan(BatchLayout::Rows).is_some());
    assert!(server.state.workspace_tile_targets(TileMode::Balanced).is_some());

    // Leaving fullscreen lets the arrangement be restored again.
    server.pointer_motion((1000.0, 400.0).into());
    server.state.set_fullscreen(&fifth.window, false);
    assert_eq!(server.state.fullscreen_window_on(&extra), None);
    assert!(server.state.can_restore_arranged_windows());
    server.state.restore_arranged_windows();
    assert_eq!(location(&server, &third), (900, 100).into());
    assert_eq!(location(&server, &fourth), (1100, 200).into());
}

#[test]
fn a_fullscreen_window_with_one_output_still_blocks_arranging_and_restoring() {
    use crate::wm::{batch_layout::BatchLayout, geometry::TileMode};
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 160, 120);
    let second = server.window(&mut client, 160, 120);
    place(&mut server, &first, 100, 100);
    place(&mut server, &second, 300, 100);
    server.state.activate_window(&second.window);
    server.state.arrange_windows(BatchLayout::Rows);
    assert_eq!(location(&server, &second), (0, 0).into());
    assert_eq!(location(&server, &first), (0, 300).into());

    let third = server.window(&mut client, 160, 120);
    place(&mut server, &third, 200, 200);
    server.state.activate_window(&third.window);
    server.state.set_fullscreen(&third.window, true);
    server.state.activate_window(&third.window);
    assert_eq!(server.state.top_fullscreen_window(), Some(third.window.clone()));
    assert!(server.state.batch_layout_plan(BatchLayout::Rows).is_none());
    assert!(server.state.workspace_tile_targets(TileMode::Balanced).is_none());
    assert!(!server.state.can_restore_arranged_windows());
    assert!(!server.state.can_restore_snapped());
    server.state.restore_arranged_windows();
    server.state.restore_snapped_workspace();
    assert_eq!(location(&server, &second), (0, 0).into());
    assert_eq!(location(&server, &first), (0, 300).into());
}

#[test]
fn restoring_on_one_output_leaves_the_other_outputs_arrangement_in_place() {
    use crate::wm::{
        batch_layout::{assign_zones, BatchLayout},
        geometry::{tile_plan, TileMode},
    };
    let mut server = two_outputs();
    let mut client = server.connect();
    let primary = server.state.output.clone();
    let extra = extra_output(&server);
    let [first, second, third, fourth] = floating_on_two_outputs(&mut server, &mut client);
    let extra_windows = [&fourth, &third];
    let primary_windows = [&second, &first];

    // Batch layouts on both outputs; restoring one keeps the other.
    let sides = assign_zones(BatchLayout::Columns, server.state.output_usable_area(&extra), &frame_limits(&extra_windows))
        .expect("zones fit");
    let extra_tiles = tiles_for(&server, &extra, &extra_windows, sides);
    server.state.arrange_windows(BatchLayout::Columns);
    server.pointer_motion((400.0, 400.0).into());
    let sides = assign_zones(BatchLayout::Rows, server.state.output_usable_area(&primary), &frame_limits(&primary_windows))
        .expect("zones fit");
    let primary_tiles = tiles_for(&server, &primary, &primary_windows, sides);
    server.state.arrange_windows(BatchLayout::Rows);
    assert_tiled(&server, &primary_windows, &primary_tiles);
    assert_tiled(&server, &extra_windows, &extra_tiles);

    assert!(server.state.can_restore_arranged_windows());
    server.state.restore_arranged_windows();
    assert_eq!(location(&server, &first), (100, 100).into());
    assert_eq!(location(&server, &second), (300, 100).into());
    assert_tiled(&server, &extra_windows, &extra_tiles);
    assert!(server.state.is_snapped(&third.window));
    assert!(server.state.is_snapped(&fourth.window));
    // Nothing is left to restore on this output.
    assert!(!server.state.can_restore_arranged_windows());
    server.pointer_motion((1000.0, 400.0).into());
    assert!(server.state.can_restore_arranged_windows());
    server.state.restore_arranged_windows();
    assert_eq!(location(&server, &third), (900, 100).into());
    assert_eq!(location(&server, &fourth), (1100, 200).into());

    // Tiling both outputs; restoring snapped windows on one keeps the other.
    let sides = tile_plan(server.state.output_usable_area(&extra), &frame_limits(&extra_windows), TileMode::Balanced)
        .expect("tiles fit");
    let extra_tiles = tiles_for(&server, &extra, &extra_windows, sides);
    server.state.tile_workspace(TileMode::Balanced);
    server.pointer_motion((400.0, 400.0).into());
    server.state.tile_workspace(TileMode::Balanced);
    assert_eq!(location(&server, &second), (0, 0).into());
    assert_eq!(location(&server, &first), (400, 0).into());
    assert_tiled(&server, &extra_windows, &extra_tiles);

    assert!(server.state.can_restore_snapped());
    server.state.restore_snapped_workspace();
    assert_eq!(location(&server, &first), (100, 100).into());
    assert_eq!(location(&server, &second), (300, 100).into());
    assert_tiled(&server, &extra_windows, &extra_tiles);
    assert_eq!(server.state.snap_output_of(&third.window), extra);
    assert!(!server.state.can_restore_snapped());
    server.pointer_motion((1000.0, 400.0).into());
    assert!(server.state.can_restore_snapped());
    server.state.restore_snapped_workspace();
    assert_eq!(location(&server, &third), (900, 100).into());
    assert_eq!(location(&server, &fourth), (1100, 200).into());
}

/// Four 160x120 windows auto-tiled two to an output. Their layout order
/// alternates between the outputs (primary, other, primary, other), so the
/// workspace's layout order runs across both outputs. Returned in layout
/// order.
fn interleaved_auto_tiles(server: &mut TestServer, client: &mut crate::test_support::TestClient)
    -> (TestWindow, TestWindow, TestWindow, TestWindow)
{
    let first = server.window(client, 160, 120);
    let other_first = server.window(client, 160, 120);
    let second = server.window(client, 160, 120);
    let other_second = server.window(client, 160, 120);
    place(server, &first, 100, 100);
    place(server, &other_first, 900, 100);
    place(server, &second, 300, 100);
    place(server, &other_second, 1100, 100);
    server.state.toggle_auto_layout();
    server.state.refresh_auto_layout();
    (first, other_first, second, other_second)
}

#[test]
fn tile_focus_with_one_output_stops_at_the_ends() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 160, 120);
    let second = server.window(&mut client, 160, 120);
    server.state.toggle_auto_layout();
    server.state.refresh_auto_layout();

    server.state.activate_window(&first.window);
    assert_eq!(server.state.ordered_tile_focus_target(false), None);
    assert_eq!(server.state.ordered_tile_focus_target(true), Some(second.window.clone()));
    server.state.activate_window(&second.window);
    assert_eq!(server.state.ordered_tile_focus_target(true), None);
    assert_eq!(server.state.ordered_tile_focus_target(false), Some(first.window.clone()));
}

#[test]
fn next_tile_focus_stays_on_the_focused_output() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let primary = server.state.output.clone();
    let extra = extra_output(&server);
    let (first, other_first, second, other_second) = interleaved_auto_tiles(&mut server, &mut client);
    assert_eq!(server.state.snap_output_of(&first.window), primary);
    assert_eq!(server.state.snap_output_of(&second.window), primary);
    assert_eq!(server.state.snap_output_of(&other_first.window), extra);
    assert_eq!(server.state.snap_output_of(&other_second.window), extra);
    assert_eq!(server.state.stack.layout_candidates(), Some(vec![
        first.window.clone(), other_first.window.clone(), second.window.clone(), other_second.window.clone(),
    ]));

    // The next tile of the second output is on the second output, not the
    // primary output's tile between them in the layout order.
    server.state.activate_window(&other_first.window);
    assert_eq!(server.state.ordered_tile_focus_target(true), Some(other_second.window.clone()));
    server.state.run_action(Action::FocusTile { next: true });
    assert_eq!(server.state.focused_window().as_ref(), Some(&other_second.window));
    server.state.activate_window(&other_second.window);
    assert_eq!(server.state.ordered_tile_focus_target(false), Some(other_first.window.clone()));

    // The primary output steps among its own tiles the same way.
    server.state.activate_window(&first.window);
    assert_eq!(server.state.ordered_tile_focus_target(true), Some(second.window.clone()));
    server.state.activate_window(&second.window);
    assert_eq!(server.state.ordered_tile_focus_target(false), Some(first.window.clone()));
}

#[test]
fn tile_focus_stops_at_the_ends_of_its_output() {
    let mut server = two_outputs();
    let mut client = server.connect();
    let (first, other_first, second, other_second) = interleaved_auto_tiles(&mut server, &mut client);

    // Ordered focus stops at the ends as it does with one output; it never
    // carries on into the other output's tiles.
    server.state.activate_window(&other_first.window);
    assert_eq!(server.state.ordered_tile_focus_target(false), None);
    server.state.activate_window(&other_second.window);
    assert_eq!(server.state.ordered_tile_focus_target(true), None);
    server.state.activate_window(&first.window);
    assert_eq!(server.state.ordered_tile_focus_target(false), None);
    server.state.activate_window(&second.window);
    assert_eq!(server.state.ordered_tile_focus_target(true), None);
    server.state.run_action(Action::FocusTile { next: true });
    assert_eq!(server.state.focused_window().as_ref(), Some(&second.window));
}

#[test]
fn swapping_tiles_only_swaps_within_an_output() {
    use crate::wm::focus::FocusDirection;
    let mut server = two_outputs();
    server.state.config.window_animation_ms = 0;
    let mut client = server.connect();
    let (first, other_first, second, other_second) = interleaved_auto_tiles(&mut server, &mut client);
    let first_rect = (location(&server, &first), pending_size(&first));
    let second_rect = (location(&server, &second), pending_size(&second));
    let other_first_rect = (location(&server, &other_first), pending_size(&other_first));
    let other_second_rect = (location(&server, &other_second), pending_size(&other_second));

    // The primary output's right-hand tile has no neighbor to its right, even
    // though the other output is there.
    server.state.activate_window(&second.window);
    assert!(!server.state.can_swap_tile(FocusDirection::Right));
    // The other output's left-hand tile does not swap with the primary output.
    server.state.activate_window(&other_first.window);
    assert!(!server.state.can_swap_tile(FocusDirection::Left));

    // Swapping on the other output exchanges only its own two tiles.
    assert!(server.state.can_swap_tile(FocusDirection::Right));
    server.state.swap_tile(FocusDirection::Right);
    assert_eq!(server.state.stack.layout_candidates(), Some(vec![
        first.window.clone(), other_second.window.clone(), second.window.clone(), other_first.window.clone(),
    ]));
    assert_eq!((location(&server, &other_first), pending_size(&other_first)), other_second_rect);
    assert_eq!((location(&server, &other_second), pending_size(&other_second)), other_first_rect);
    assert_eq!((location(&server, &first), pending_size(&first)), first_rect);
    assert_eq!((location(&server, &second), pending_size(&second)), second_rect);
    assert_eq!(server.state.focused_window().as_ref(), Some(&other_first.window));

    // A later pass keeps the swapped tiles on their output.
    server.state.request_auto_layout();
    server.state.refresh_auto_layout();
    assert_eq!((location(&server, &other_first), pending_size(&other_first)), other_second_rect);
    assert_eq!((location(&server, &other_second), pending_size(&other_second)), other_first_rect);
    assert_eq!((location(&server, &first), pending_size(&first)), first_rect);
    assert_eq!((location(&server, &second), pending_size(&second)), second_rect);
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
    fn snap_assist_on_a_secondary_output_leaves_its_panel_zone_out() {
        use crate::wm::geometry::SnapSide;
        let mut server = two_outputs();
        let extra = extra_output(&server);
        let mut shell = server.connect();
        let proxy = output_proxy(&server, &shell, &extra);
        let (root, layer) = panel(&mut server, &mut shell, Some(&proxy), KeyboardInteractivity::None);
        map_panel(&mut server, &mut shell, &root, &layer);
        let usable = server.state.output_usable_area(&extra);
        assert_eq!(usable, smithay::utils::Rectangle::new((800, 30).into(), (640, 450).into()));
        assert_eq!(server.state.usable_area().size.h, 600, "the primary output has no panel");

        let mut client = server.connect();
        let candidate = server.window(&mut client, 200, 150);
        let anchor = server.window(&mut client, 200, 150);
        server.state.space.map_element(candidate.window.clone(), (1200, 250), false);
        server.state.space.map_element(anchor.window.clone(), (1000, 100), false);
        server.state.activate_window(&anchor.window);
        server.state.snap_window(&anchor.window, SnapSide::Left);
        server.state.next_snap_assist();
        let (_, target) = server.state.snap_assist_preview().expect("offer below the panel");
        assert_eq!(target, smithay::utils::Rectangle::new((1120, 30).into(), (320, 450).into()));
        server.state.accept_snap_assist();
        assert!(server.state.is_snapped(&candidate.window));
        let placed = server.state.space.element_geometry(&candidate.window).expect("mapped");
        assert!(placed.loc.y >= 30 && placed.loc.x >= 1120, "{placed:?}");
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

    /// A 30 px panel on the secondary output leaves (800, 30) 640x450.
    fn secondary_panel(server: &mut TestServer) -> (TestClient, Output) {
        let extra = extra_output(server);
        let mut shell = server.connect();
        let proxy = output_proxy(server, &shell, &extra);
        let (root, layer) = panel(server, &mut shell, Some(&proxy), KeyboardInteractivity::None);
        map_panel(server, &mut shell, &root, &layer);
        assert_eq!(
            server.state.output_usable_area(&extra),
            smithay::utils::Rectangle::new((800, 30).into(), (640, 450).into()),
        );
        (shell, extra)
    }

    #[test]
    fn shift_drag_zone_on_a_secondary_output_uses_its_usable_area() {
        use smithay::utils::Rectangle;
        let mut server = two_outputs();
        let (_shell, extra) = secondary_panel(&mut server);
        let primary = server.state.output.clone();
        let (main, _) = super::custom_zones(&mut server);
        let mut client = server.connect();
        let window = server.window(&mut client, 200, 150);
        super::place(&mut server, &window, 50, 50);
        super::start_move(&mut server, &mut client, &window);

        // Pointer on the secondary output, left of its 70% boundary.
        server.pointer_motion((1000.0, 240.0).into());
        super::shift(&mut server, true);
        let zone = Rectangle::new((800, 30).into(), (448, 450).into());
        assert_eq!(server.state.drag_snap_candidate(&window.window), Some((main, zone)));
        assert_eq!(server.state.snap_preview_rect(), Some(zone));
        // The secondary output draws the preview, the primary does not.
        assert_eq!(server.state.drag_snap_scene_on(&extra), Some((window.window.clone(), zone)));
        assert_eq!(server.state.drag_snap_scene_on(&primary), None);

        server.pointer_release(0x110);
        super::shift(&mut server, false);
        assert!(server.state.is_snapped(&window.window));
        assert_eq!(super::snap_target(&server, &window, &extra, main), zone);
        assert_eq!(super::location(&server, &window), zone.loc);
        assert_eq!(super::pending_size(&window), Some(zone.size));
        assert_eq!(server.state.snap_output_of(&window.window), extra);
        assert_eq!(server.state.drag_snap_scene_on(&extra), None);
        // A layout pass keeps the zone on the secondary output.
        server.state.output_layout_changed();
        assert_eq!(super::location(&server, &window), zone.loc);
        assert_eq!(super::pending_size(&window), Some(zone.size));
    }

    #[test]
    fn keyboard_zone_uses_the_focused_window_output() {
        use smithay::utils::Rectangle;
        let mut server = two_outputs();
        let (_shell, extra) = secondary_panel(&mut server);
        let primary = server.state.output.clone();
        let (_, tools) = super::custom_zones(&mut server);
        let mut client = server.connect();
        let window = server.window(&mut client, 200, 150);
        super::place(&mut server, &window, 1000, 100);
        server.state.activate_window(&window.window);

        server.state.run_action(crate::config::Action::Snap(tools));
        let zone = Rectangle::new((1248, 30).into(), (192, 225).into());
        assert!(server.state.is_snapped(&window.window));
        assert_eq!(super::snap_target(&server, &window, &extra, tools), zone);
        assert_eq!(super::location(&server, &window), zone.loc);
        assert_eq!(super::pending_size(&window), Some(zone.size));
        assert_eq!(server.state.snap_output_of(&window.window), extra);

        // The same zone for a window on the primary output divides the primary.
        let other = server.window(&mut client, 200, 150);
        super::place(&mut server, &other, 100, 100);
        server.state.activate_window(&other.window);
        server.state.run_action(crate::config::Action::Snap(tools));
        let zone = Rectangle::new((560, 0).into(), (240, 300).into());
        assert_eq!(super::snap_target(&server, &other, &primary, tools), zone);
        assert_eq!(super::location(&server, &other), zone.loc);
        assert_eq!(super::pending_size(&other), Some(zone.size));
        // The first window stays in its zone on the secondary output.
        assert_eq!(super::location(&server, &window), (1248, 30).into());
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

/// The OSD and the Alt+Tab HUD show on the output under the pointer.
mod overlays {
    use std::time::{Duration, Instant};

    use smithay::{backend::input::KeyState, input::keyboard::Keycode};

    use super::{extra_output, place, two_outputs};
    use crate::{
        osd::{OsdKind, FADE_MS, HOLD_MS},
        test_support::TestServer,
    };

    const ALT: u32 = 64; // KEY_LEFTALT + 8
    const TAB: u32 = 23; // KEY_TAB + 8

    /// RGBA pixels of the first secondary output, as `capture_virtual` writes them.
    fn extra_pixels(server: &mut TestServer, name: &str) -> Vec<u8> {
        let path = std::env::temp_dir()
            .join(format!("mm-overlay-{}-{name}.png", std::process::id()));
        let _ = std::fs::remove_file(&path);
        server.state.capture_virtual(0, &path);
        let file = std::fs::File::open(&path).expect("virtual capture PNG");
        let mut reader = png::Decoder::new(file).read_info().expect("capture header");
        let mut pixels = vec![0; reader.output_buffer_size()];
        let frame = reader.next_frame(&mut pixels).expect("capture pixels");
        assert_eq!(frame.color_type, png::ColorType::Rgba);
        assert_eq!((frame.width, frame.height), (640, 480));
        pixels.truncate(frame.buffer_size());
        let _ = std::fs::remove_file(&path);
        pixels
    }

    /// Pixels that differ inside `x` by `y` of a `width`-pixel-wide RGBA image.
    fn count_diff(a: &[u8], b: &[u8], x: std::ops::Range<usize>, y: std::ops::Range<usize>, width: usize) -> usize {
        y.flat_map(|row| x.clone().map(move |col| (row * width + col) * 4))
            .filter(|&i| a[i..i + 4] != b[i..i + 4])
            .count()
    }

    /// Restart the hold so slow renders in between cannot let the OSD fade.
    fn keep_visible(server: &mut TestServer) {
        server.state.osd.as_mut().expect("visible OSD").started = Instant::now();
    }

    fn expire_osd(server: &mut TestServer) {
        server.state.osd.as_mut().expect("visible OSD").started =
            Instant::now() - Duration::from_millis(HOLD_MS + FADE_MS + 50);
        server.state.advance_osd();
        assert!(server.state.osd.is_none());
    }

    #[test]
    fn osd_shows_on_the_pointer_output_only_and_does_not_jump_while_visible() {
        let mut server = two_outputs();
        let primary = server.state.output.clone();
        let extra = extra_output(&server);
        server.pointer_motion((1000.0, 200.0).into());
        let primary_before = server.screenshot_pixels();
        let extra_before = extra_pixels(&mut server, "osd-before");

        server.state.show_osd(OsdKind::Zoom(150));
        assert_eq!(server.state.osd_host(), Some(extra.clone()));
        assert_eq!(server.state.osd_area_on(&extra), Some(server.state.output_usable_area(&extra)));
        assert_eq!(server.state.osd_area_on(&primary), None, "the primary scene has no OSD");
        assert_eq!(server.screenshot_pixels(), primary_before, "the primary output draws nothing");
        keep_visible(&mut server);
        let extra_shown = extra_pixels(&mut server, "osd-shown");
        // Bottom centre of the 640x480 output, inside the capsule.
        let pill_top = 480 - crate::osd::BOTTOM_GAP as usize - crate::osd::HEIGHT as usize;
        let inside = count_diff(&extra_before, &extra_shown, 260..380, pill_top + 8..pill_top + 34, 640);
        assert!(inside > 1000, "the capsule is drawn at the secondary output's bottom centre: {inside}");
        assert_eq!(count_diff(&extra_before, &extra_shown, 0..640, 0..200, 640), 0,
            "nothing is drawn away from the capsule");

        // A replacing OSD stays where the visible one is.
        keep_visible(&mut server);
        server.pointer_motion((100.0, 100.0).into());
        server.state.show_osd(OsdKind::Zoom(200));
        assert_eq!(server.state.osd_host(), Some(extra.clone()), "a visible OSD does not jump");
        assert_eq!(server.state.osd_area_on(&primary), None);

        // Once it is gone, the next one appears under the pointer again.
        expire_osd(&mut server);
        assert_eq!(server.state.osd_host(), None);
        server.state.show_osd(OsdKind::Reload);
        assert_eq!(server.state.osd_host(), Some(primary.clone()));
        assert_eq!(server.state.osd_area_on(&primary), Some(server.state.usable_area()));
        assert_eq!(server.state.osd_area_on(&extra), None);
        // The pointer moved, so compare only the bottom half, where the capsule was.
        let extra_back = extra_pixels(&mut server, "osd-back");
        assert_eq!(count_diff(&extra_before, &extra_back, 0..640, 300..480, 640), 0,
            "the secondary output draws nothing");
    }

    #[test]
    fn switcher_hud_opens_on_the_pointer_output_only() {
        let mut server = two_outputs();
        server.state.config.window_animation_ms = 0;
        let mut client = server.connect();
        let primary = server.state.output.clone();
        let extra = extra_output(&server);
        let first = server.window(&mut client, 100, 80);
        let second = server.window(&mut client, 100, 80);
        place(&mut server, &first, 20, 20);
        place(&mut server, &second, 60, 60);
        server.state.activate_window(&second.window);
        server.pointer_motion((1000.0, 200.0).into());
        let primary_before = server.screenshot_pixels();
        let extra_before = extra_pixels(&mut server, "hud-before");

        server.state.on_key(Keycode::new(ALT), KeyState::Pressed, 1);
        server.state.on_key(Keycode::new(TAB), KeyState::Pressed, 2);
        server.state.on_key(Keycode::new(TAB), KeyState::Released, 3);
        assert!(server.state.switcher.is_some(), "Alt+Tab opens the HUD");
        assert_eq!(server.state.switcher_host(), Some(extra.clone()));
        assert!(server.state.switcher_on(&extra));
        assert!(!server.state.switcher_on(&primary), "the primary scene has no HUD");
        let primary_shown = server.screenshot_pixels();
        assert_eq!(count_diff(&primary_before, &primary_shown, 200..600, 200..400, 800), 0,
            "the primary output does not draw the HUD at its centre");
        let extra_shown = extra_pixels(&mut server, "hud-shown");
        assert!(count_diff(&extra_before, &extra_shown, 200..440, 180..300, 640) > 1000,
            "the HUD is drawn at the secondary output's centre");

        // Stepping with the pointer elsewhere keeps the HUD where it opened.
        server.pointer_motion((100.0, 100.0).into());
        server.state.on_key(Keycode::new(TAB), KeyState::Pressed, 4);
        server.state.on_key(Keycode::new(TAB), KeyState::Released, 5);
        assert!(server.state.switcher_on(&extra), "an open HUD does not jump");
        server.state.on_key(Keycode::new(ALT), KeyState::Released, 6);
        assert!(server.state.switcher.is_none());
        assert_eq!(server.state.switcher_host(), None);
        assert!(!server.state.switcher_on(&extra));

        // The next HUD follows the pointer to the primary output.
        server.state.on_key(Keycode::new(ALT), KeyState::Pressed, 7);
        server.state.on_key(Keycode::new(TAB), KeyState::Pressed, 8);
        server.state.on_key(Keycode::new(TAB), KeyState::Released, 9);
        assert_eq!(server.state.switcher_host(), Some(primary.clone()));
        assert!(server.state.switcher_on(&primary));
        assert!(!server.state.switcher_on(&extra));
        server.state.on_key(Keycode::new(ALT), KeyState::Released, 10);
    }

    #[test]
    fn a_single_output_keeps_both_overlays() {
        let mut server = TestServer::new();
        server.state.config.window_animation_ms = 0;
        let mut client = server.connect();
        let primary = server.state.output.clone();
        let _first = server.window(&mut client, 100, 80);
        let _second = server.window(&mut client, 100, 80);
        for (round, pointer) in [(400.0, 300.0), (-50.0, -50.0)].into_iter().enumerate() {
            let time = 10 * round as u32;
            server.pointer_motion(pointer.into());
            server.state.show_osd(OsdKind::Reload);
            assert_eq!(server.state.osd_host(), Some(primary.clone()), "pointer at {pointer:?}");
            assert_eq!(server.state.osd_area_on(&primary), Some(server.state.usable_area()));
            expire_osd(&mut server);
            server.state.on_key(Keycode::new(ALT), KeyState::Pressed, time + 1);
            server.state.on_key(Keycode::new(TAB), KeyState::Pressed, time + 2);
            server.state.on_key(Keycode::new(TAB), KeyState::Released, time + 3);
            assert_eq!(server.state.switcher_host(), Some(primary.clone()), "pointer at {pointer:?}");
            assert!(server.state.switcher_on(&primary));
            server.state.on_key(Keycode::new(ALT), KeyState::Released, time + 4);
        }
    }

    #[test]
    fn overlays_move_to_the_primary_role_when_their_output_goes_away() {
        let mut server = two_outputs();
        let primary = server.state.output.clone();
        let extra = extra_output(&server);
        server.pointer_motion((1000.0, 200.0).into());
        server.state.show_osd(OsdKind::Reload);
        assert_eq!(server.state.osd_host(), Some(extra.clone()));

        server.state.handle_output_removed(&extra);
        assert_eq!(server.state.osd_host(), Some(primary.clone()), "the OSD falls back to the primary output");
        assert_eq!(server.state.osd_area_on(&primary), Some(server.state.usable_area()));
        assert_eq!(server.state.osd_area_on(&extra), None);
        keep_visible(&mut server);
        let shown = server.screenshot_pixels();
        server.state.osd = None;
        let hidden = server.screenshot_pixels();
        let pill_top = 600 - crate::osd::BOTTOM_GAP as usize - crate::osd::HEIGHT as usize;
        assert!(count_diff(&hidden, &shown, 340..460, pill_top + 8..pill_top + 34, 800) > 1000,
            "the primary output now draws the capsule");
    }

    #[test]
    fn an_overlay_stays_on_the_output_that_took_over_when_its_own_comes_back() {
        let mut server = two_outputs();
        let primary = server.state.output.clone();
        let extra = extra_output(&server);
        server.pointer_motion((100.0, 100.0).into());
        server.state.show_osd(OsdKind::Reload);
        assert_eq!(server.state.osd_host(), Some(primary.clone()));

        server.state.take_output_out_of_layout(&primary);
        server.state.output_layout_changed();
        assert_eq!(server.state.osd_host(), Some(extra.clone()), "the output with the primary role shows it");
        assert!(server.state.osd_area_on(&extra).is_some());

        server.state.return_output_to_layout(&primary);
        server.state.output_layout_changed();
        assert_eq!(server.state.osd_host(), Some(extra.clone()), "a visible OSD does not jump back");
        assert_eq!(server.state.osd_area_on(&primary), None);
    }
}

/// Each output has its own scrolling layout over the windows on it. With
/// two columns a tile is 400 wide on the 800-wide primary output and 320
/// wide on the 640-wide second output at (800, 0).
mod scrolling_layout {
    use super::{extra_output, location, pending_size, place, two_outputs};
    use crate::{
        shell::is_offscreen_tile,
        test_support::{TestServer, TestWindow},
    };

    fn tile_x(server: &TestServer, window: &TestWindow) -> i32 {
        location(server, window).x
    }

    #[test]
    fn a_second_output_scrolls_its_own_strip_without_moving_the_primary_one() {
        let mut server = two_outputs();
        let mut client = server.connect();
        let a = server.window(&mut client, 200, 150);
        let b = server.window(&mut client, 200, 150);
        let c = server.window(&mut client, 200, 150);
        let d = server.window(&mut client, 200, 150);
        let e = server.window(&mut client, 200, 150);
        place(&mut server, &a, 100, 100);
        place(&mut server, &b, 300, 100);
        place(&mut server, &c, 850, 100);
        place(&mut server, &d, 900, 150);
        place(&mut server, &e, 950, 200);
        let primary = server.state.output.clone();
        let extra = extra_output(&server);
        server.state.activate_window(&a.window);
        server.state.toggle_strip();
        server.state.refresh_auto_layout();

        // The primary strip holds only the primary output's windows.
        assert_eq!((tile_x(&server, &a), tile_x(&server, &b)), (0, 400));
        assert!(!is_offscreen_tile(&a.window) && !is_offscreen_tile(&b.window));
        // The second strip keeps its last used tile (e) in view; c is parked
        // left of it, over the primary output, yet stays in its own strip.
        assert_eq!((tile_x(&server, &c), tile_x(&server, &d), tile_x(&server, &e)), (480, 800, 1120));
        assert!(is_offscreen_tile(&c.window));
        assert_eq!(location(&server, &d).y, 0);
        assert_eq!(pending_size(&d).map(|size| size.w), Some(320));
        assert_eq!(server.state.window_output(&c.window), extra);
        assert_eq!(server.state.window_output(&a.window), primary);
        assert_eq!(server.state.viewport_output(), primary);
        let strips = server.state.secondary_strips();
        let area = server.state.output_usable_area(&extra);
        assert_eq!(strips.len(), 3);
        assert!(strips.iter().all(|(window, strip_area, _)| *strip_area == area
            && [&c.window, &d.window, &e.window].contains(&window)));

        // Scroll the second strip back to its first tile.
        server.state.activate_window(&d.window);
        assert_eq!(server.state.window_screen(&c.window), server.state.known_screen_of_output(&extra),
            "a parked tile stays on the screen of its strip");
        assert_eq!(server.state.viewport_output(), extra);
        server.state.focus_tile(false);
        assert_eq!(server.state.focused_window().as_ref(), Some(&c.window));
        assert_eq!((tile_x(&server, &c), tile_x(&server, &d), tile_x(&server, &e)), (800, 1120, 1440));
        assert!(is_offscreen_tile(&e.window) && !is_offscreen_tile(&c.window));
        assert_eq!((tile_x(&server, &a), tile_x(&server, &b)), (0, 400));
        // Only the second strip slides.
        assert_eq!(server.state.viewport_offset_on(&primary), 0);
        assert_eq!(server.state.viewport_offset_on(&extra), server.state.viewport_offset());

        // Ordered focus stops at the edge of the second strip instead of
        // jumping into the primary one.
        assert!(server.state.ordered_tile_focus_target(false).is_none());
    }

    #[test]
    fn moving_a_tile_to_another_output_moves_it_between_strips() {
        let mut server = two_outputs();
        server.state.config.viewport_animation_ms = 0;
        let mut client = server.connect();
        let a = server.window(&mut client, 200, 150);
        let b = server.window(&mut client, 200, 150);
        let c = server.window(&mut client, 200, 150);
        place(&mut server, &a, 100, 100);
        place(&mut server, &b, 300, 100);
        place(&mut server, &c, 900, 100);
        let primary = server.state.output.clone();
        let extra = extra_output(&server);
        server.state.activate_window(&b.window);
        server.state.toggle_strip();
        server.state.refresh_auto_layout();
        assert_eq!((tile_x(&server, &a), tile_x(&server, &b), tile_x(&server, &c)), (0, 400, 800));

        server.state.move_focused_to_output(true);
        assert_eq!(server.state.window_output(&b.window), extra);
        assert_eq!(server.state.focused_window().as_ref(), Some(&b.window));
        assert_eq!((tile_x(&server, &b), tile_x(&server, &c)), (800, 1120));
        assert_eq!(pending_size(&b).map(|size| size.w), Some(320));
        assert_eq!(tile_x(&server, &a), 0);
        assert!(!is_offscreen_tile(&b.window) && !is_offscreen_tile(&c.window));

        server.state.move_focused_to_output(true);
        assert_eq!(server.state.window_output(&b.window), primary);
        assert_eq!((tile_x(&server, &a), tile_x(&server, &b), tile_x(&server, &c)), (0, 400, 800));
        assert_eq!(pending_size(&b).map(|size| size.w), Some(400));
    }

    #[test]
    fn a_strip_of_a_leaving_output_joins_the_remaining_one_and_goes_back() {
        let mut server = two_outputs();
        server.state.config.viewport_animation_ms = 0;
        let mut client = server.connect();
        let a = server.window(&mut client, 200, 150);
        let c = server.window(&mut client, 200, 150);
        let d = server.window(&mut client, 200, 150);
        place(&mut server, &a, 100, 100);
        place(&mut server, &c, 850, 100);
        place(&mut server, &d, 900, 150);
        let primary = server.state.output.clone();
        let extra = extra_output(&server);
        server.state.activate_window(&a.window);
        server.state.toggle_strip();
        server.state.refresh_auto_layout();
        assert_eq!((tile_x(&server, &c), tile_x(&server, &d)), (800, 1120));

        server.state.take_output_out_of_layout(&extra);
        server.state.output_layout_changed();
        server.state.refresh_auto_layout();
        for window in [&a, &c, &d] {
            assert_eq!(server.state.window_output(&window.window), primary);
        }
        assert_eq!((tile_x(&server, &a), tile_x(&server, &c)), (0, 400));
        assert!(server.state.secondary_strips().is_empty());

        server.state.return_output_to_layout(&extra);
        server.state.output_layout_changed();
        server.state.refresh_auto_layout();
        assert_eq!(server.state.window_output(&c.window), extra);
        assert_eq!(server.state.window_output(&d.window), extra);
        assert_eq!(server.state.window_output(&a.window), primary);
        assert_eq!((tile_x(&server, &a), tile_x(&server, &c), tile_x(&server, &d)), (0, 800, 1120));
    }

    #[test]
    fn a_single_output_keeps_one_strip() {
        let mut server = TestServer::new();
        server.state.config.viewport_animation_ms = 0;
        let mut client = server.connect();
        let a = server.window(&mut client, 200, 150);
        let b = server.window(&mut client, 200, 150);
        let c = server.window(&mut client, 200, 150);
        let primary = server.state.output.clone();
        server.state.activate_window(&c.window);
        server.state.toggle_strip();
        server.state.refresh_auto_layout();
        assert_eq!((tile_x(&server, &a), tile_x(&server, &b), tile_x(&server, &c)), (-400, 0, 400));
        assert!(is_offscreen_tile(&a.window));
        assert_eq!(server.state.window_output(&a.window), primary);
        assert_eq!(server.state.viewport_output(), primary);
        assert!(server.state.secondary_strips().is_empty());
        assert_eq!(server.state.viewport_offset_on(&primary), server.state.viewport_offset());

        server.state.move_focused_to_output(true);
        assert_eq!((tile_x(&server, &a), tile_x(&server, &b), tile_x(&server, &c)), (-400, 0, 400));
        server.state.focus_tile(false);
        server.state.focus_tile(false);
        assert_eq!(server.state.focused_window().as_ref(), Some(&a.window));
        assert_eq!((tile_x(&server, &a), tile_x(&server, &b), tile_x(&server, &c)), (0, 400, 800));
    }
}
