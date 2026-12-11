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
