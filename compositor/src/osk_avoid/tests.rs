// SPDX-License-Identifier: GPL-3.0-or-later
//! On-screen keyboard avoidance with real clients and real layer surfaces.
use smithay::{
    output::Output,
    utils::{Logical, Point},
};
use wayland_client::{
    protocol::{wl_output::WlOutput, wl_surface::WlSurface},
    Proxy,
};
use wayland_protocols_wlr::layer_shell::v1::client::{
    zwlr_layer_shell_v1::Layer,
    zwlr_layer_surface_v1::{Anchor, KeyboardInteractivity, ZwlrLayerSurfaceV1},
};

use super::remembered;
use crate::{
    backend::headless,
    test_support::{TestClient, TestServer, TestWindow},
};

/// Namespace of the Marshmallow shell keyboard.
const KEYBOARD: &str = "marshmallow-touch-keyboard";

/// A layer surface stretched along one horizontal edge of its output.
struct Panel {
    root: WlSurface,
    layer: ZwlrLayerSurfaceV1,
    edge: Anchor,
}

fn panel(shell: &TestClient, output: Option<&WlOutput>, namespace: &str, level: Layer, edge: Anchor) -> Panel {
    let qh = shell.queue.handle();
    let root = shell.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let layer = shell.data.layer_shell.as_ref().unwrap().get_layer_surface(
        &root, output, level, namespace.into(), &qh, (),
    );
    Panel { root, layer, edge }
}

/// A bottom overlay like the shell keyboard, on the client's first output.
fn keyboard(shell: &TestClient, namespace: &str) -> Panel {
    panel(shell, shell.data.output.as_ref(), namespace, Layer::Overlay, Anchor::Bottom)
}

/// Show the panel `height` px tall with a matching exclusive zone, or change
/// the height of a panel that is already shown. A hidden surface starts from
/// scratch, so every property is sent each time.
fn show(server: &mut TestServer, shell: &mut TestClient, panel: &Panel, height: u32) {
    panel.layer.set_size(0, height);
    panel.layer.set_anchor(panel.edge | Anchor::Left | Anchor::Right);
    panel.layer.set_exclusive_zone(height as i32);
    panel.layer.set_keyboard_interactivity(KeyboardInteractivity::None);
    let seen = shell.data.layer_configures.len();
    panel.root.commit();
    server.roundtrip(shell);
    let configure = shell.data.layer_configures[seen..].iter().rev()
        .find(|(role, ..)| role == &panel.layer)
        .map(|(_, serial, width, height)| (*serial, *width as i32, *height as i32));
    // The same size again needs no new buffer.
    if let Some((serial, width, height)) = configure {
        panel.layer.ack_configure(serial);
        let buffer = server.buffer(shell, width, height);
        panel.root.attach(Some(&buffer), 0, 0);
        panel.root.damage_buffer(0, 0, width, height);
        panel.root.commit();
        server.roundtrip(shell);
    }
}

fn hide(server: &mut TestServer, shell: &mut TestClient, panel: &Panel) {
    panel.root.attach(None, 0, 0);
    panel.root.commit();
    server.roundtrip(shell);
}

fn place(server: &mut TestServer, window: &TestWindow, x: i32, y: i32) {
    server.state.space.map_element(window.window.clone(), (x, y), false);
}

fn location(server: &TestServer, window: &TestWindow) -> Point<i32, Logical> {
    server.state.space.element_location(&window.window).expect("mapped window")
}

/// One focused 300x200 window whose lower 140 px a 240 px keyboard would hide.
fn window_low_on_screen(server: &mut TestServer, app: &mut TestClient) -> TestWindow {
    let window = server.window(app, 300, 200);
    place(server, &window, 100, 300);
    assert_eq!(server.state.focused_window().as_ref(), Some(&window.window));
    window
}

fn output_proxy(server: &TestServer, shell: &TestClient, output: &Output) -> WlOutput {
    shell.data.outputs.iter().find(|proxy| {
        let resource = shell.server_client.object_from_protocol_id(
            &server.state.display_handle, proxy.id().protocol_id(),
        ).unwrap();
        Output::from_resource(&resource).as_ref() == Some(output)
    }).expect("bound output").clone()
}

#[test]
fn keyboard_lifts_the_focused_floating_window_by_the_hidden_height_and_puts_it_back() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = window_low_on_screen(&mut server, &mut app);
    let mut shell = server.connect();
    let keys = keyboard(&shell, KEYBOARD);

    show(&mut server, &mut shell, &keys, 240);
    assert_eq!(server.state.usable_area().size.h, 360);
    // Bottom edge at 500, keyboard top at 360: up by exactly 140.
    assert_eq!(location(&server, &window), (100, 160).into());
    assert_eq!(remembered(&window.window).map(|lift| lift.original), Some((100, 300)));
    assert_eq!(server.state.focused_window().as_ref(), Some(&window.window));

    hide(&mut server, &mut shell, &keys);
    assert_eq!(server.state.usable_area().size.h, 600);
    assert_eq!(location(&server, &window), (100, 300).into());
    assert!(remembered(&window.window).is_none());

    // The next appearance starts over from the same place.
    show(&mut server, &mut shell, &keys, 240);
    assert_eq!(location(&server, &window), (100, 160).into());
    hide(&mut server, &mut shell, &keys);
    assert_eq!(location(&server, &window), (100, 300).into());
}

#[test]
fn squeekboard_and_wvkbd_namespaces_count_as_keyboards() {
    for namespace in ["osk", "wvkbd"] {
        let mut server = TestServer::new();
        let mut app = server.connect();
        let window = window_low_on_screen(&mut server, &mut app);
        let mut shell = server.connect();
        let keys = keyboard(&shell, namespace);
        show(&mut server, &mut shell, &keys, 240);
        assert_eq!(location(&server, &window), (100, 160).into(), "{namespace}");
        hide(&mut server, &mut shell, &keys);
        assert_eq!(location(&server, &window), (100, 300).into(), "{namespace}");
    }
}

#[test]
fn a_window_that_stays_clear_of_the_keyboard_is_not_moved() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = server.window(&mut app, 300, 200);
    place(&mut server, &window, 100, 160);
    let mut shell = server.connect();
    let keys = keyboard(&shell, KEYBOARD);
    show(&mut server, &mut shell, &keys, 240);
    assert_eq!(location(&server, &window), (100, 160).into());
    assert!(remembered(&window.window).is_none());
}

#[test]
fn a_window_the_user_moved_meanwhile_stays_where_the_user_put_it() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = window_low_on_screen(&mut server, &mut app);
    let mut shell = server.connect();
    let keys = keyboard(&shell, KEYBOARD);
    show(&mut server, &mut shell, &keys, 240);
    assert_eq!(location(&server, &window), (100, 160).into());

    // The user drags it back down over the keys on purpose.
    place(&mut server, &window, 120, 280);
    // A keyboard that only redraws must not push it up again.
    keys.root.commit();
    server.roundtrip(&mut shell);
    assert_eq!(location(&server, &window), (120, 280).into());
    assert!(remembered(&window.window).is_none());

    hide(&mut server, &mut shell, &keys);
    assert_eq!(location(&server, &window), (120, 280).into());
}

#[test]
fn a_maximized_window_is_refitted_and_never_remembered() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = window_low_on_screen(&mut server, &mut app);
    server.state.set_maximized(&window.window, true);
    let mut shell = server.connect();
    let keys = keyboard(&shell, KEYBOARD);

    show(&mut server, &mut shell, &keys, 240);
    server.roundtrip(&mut app);
    assert_eq!(location(&server, &window), (0, 0).into());
    assert_eq!(app.latest_toplevel_size(&window.toplevel), Some((800, 360)));
    assert!(remembered(&window.window).is_none());

    hide(&mut server, &mut shell, &keys);
    server.roundtrip(&mut app);
    assert_eq!(location(&server, &window), (0, 0).into());
    assert_eq!(app.latest_toplevel_size(&window.toplevel), Some((800, 600)));
    // Its floating place is still the one from before the keyboard.
    server.state.set_maximized(&window.window, false);
    assert_eq!(location(&server, &window), (100, 300).into());
}

#[test]
fn a_bottom_panel_that_is_not_a_keyboard_lifts_nothing() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = window_low_on_screen(&mut server, &mut app);
    let mut shell = server.connect();
    let dock = panel(&shell, shell.data.output.as_ref(), "dock", Layer::Top, Anchor::Bottom);
    show(&mut server, &mut shell, &dock, 240);
    assert_eq!(server.state.usable_area().size.h, 360);
    assert_eq!(location(&server, &window), (100, 300).into());
    assert!(remembered(&window.window).is_none());
}

#[test]
fn a_window_taller_than_the_room_left_stops_at_the_top_of_the_usable_area() {
    let mut server = TestServer::new();
    let mut shell = server.connect();
    let bar = panel(&shell, shell.data.output.as_ref(), "panel", Layer::Top, Anchor::Top);
    show(&mut server, &mut shell, &bar, 30);
    let mut app = server.connect();
    let window = server.window(&mut app, 300, 400);
    place(&mut server, &window, 100, 150);
    let keys = keyboard(&shell, KEYBOARD);

    // 190 px are hidden, but only 120 px of room remain above the window.
    show(&mut server, &mut shell, &keys, 240);
    assert_eq!(server.state.usable_area().loc.y, 30);
    assert_eq!(location(&server, &window), (100, 30).into());

    hide(&mut server, &mut shell, &keys);
    assert_eq!(location(&server, &window), (100, 150).into());
}

#[test]
fn a_server_decorated_window_keeps_its_titlebar_inside_the_usable_area() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = server.ssd_window(&mut app, 300, 400);
    place(&mut server, &window, 100, 150);
    let mut shell = server.connect();
    let keys = keyboard(&shell, KEYBOARD);
    show(&mut server, &mut shell, &keys, 240);
    assert_eq!(location(&server, &window), (100, crate::ssd::TITLEBAR_HEIGHT).into());
    hide(&mut server, &mut shell, &keys);
    assert_eq!(location(&server, &window), (100, 150).into());
}

#[test]
fn the_window_follows_a_keyboard_that_changes_height() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = window_low_on_screen(&mut server, &mut app);
    let mut shell = server.connect();
    let keys = keyboard(&shell, KEYBOARD);
    show(&mut server, &mut shell, &keys, 240);
    assert_eq!(location(&server, &window), (100, 160).into());

    // Taller (a suggestion row): measured from the original place, not stacked.
    show(&mut server, &mut shell, &keys, 300);
    assert_eq!(location(&server, &window), (100, 100).into());
    assert_eq!(remembered(&window.window).map(|lift| lift.original), Some((100, 300)));

    // Shrunk below the window's original bottom edge: nothing is hidden any more.
    show(&mut server, &mut shell, &keys, 80);
    assert_eq!(location(&server, &window), (100, 300).into());
    assert!(remembered(&window.window).is_none());

    hide(&mut server, &mut shell, &keys);
    assert_eq!(location(&server, &window), (100, 300).into());
}

#[test]
fn focus_moving_to_another_window_swaps_which_one_is_lifted() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let first = server.window(&mut app, 300, 200);
    let second = server.window(&mut app, 200, 150);
    place(&mut server, &first, 60, 300);
    place(&mut server, &second, 500, 250);
    server.state.activate_window(&first.window);
    assert_eq!(server.state.focused_window().as_ref(), Some(&first.window));
    let mut shell = server.connect();
    let keys = keyboard(&shell, KEYBOARD);

    // Only the focused window moves.
    show(&mut server, &mut shell, &keys, 240);
    assert_eq!(location(&server, &first), (60, 160).into());
    assert_eq!(location(&server, &second), (500, 250).into());

    // The other window takes focus: the first goes back, the second rises by its hidden 40 px.
    server.state.activate_window(&second.window);
    assert_eq!(server.state.focused_window().as_ref(), Some(&second.window));
    assert_eq!(location(&server, &first), (60, 300).into());
    assert!(remembered(&first.window).is_none());
    assert_eq!(location(&server, &second), (500, 210).into());

    hide(&mut server, &mut shell, &keys);
    assert_eq!(location(&server, &first), (60, 300).into());
    assert_eq!(location(&server, &second), (500, 250).into());
}

#[test]
fn maximizing_or_minimizing_a_lifted_window_drops_its_old_place() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = window_low_on_screen(&mut server, &mut app);
    let mut shell = server.connect();
    let keys = keyboard(&shell, KEYBOARD);
    show(&mut server, &mut shell, &keys, 240);
    assert_eq!(location(&server, &window), (100, 160).into());

    server.state.set_maximized(&window.window, true);
    assert!(remembered(&window.window).is_none());
    server.state.set_maximized(&window.window, false);
    assert_eq!(location(&server, &window), (100, 160).into());
    hide(&mut server, &mut shell, &keys);
    assert_eq!(location(&server, &window), (100, 160).into());

    place(&mut server, &window, 100, 300);
    show(&mut server, &mut shell, &keys, 240);
    assert_eq!(location(&server, &window), (100, 160).into());
    server.state.minimize(&window.window);
    assert!(remembered(&window.window).is_none());
    server.state.restore(&window.window);
    assert_eq!(location(&server, &window), (100, 160).into());
    hide(&mut server, &mut shell, &keys);
    assert_eq!(location(&server, &window), (100, 160).into());
}

#[test]
fn a_keyboard_on_another_output_lifts_nothing() {
    let mut server = TestServer::new();
    let extra = headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)])
        .expect("second output");
    server.state.add_extra_outputs(extra);
    let mut app = server.connect();
    let on_primary = server.window(&mut app, 300, 200);
    // Mostly on the second output, with its left edge over the primary's keyboard.
    let straddling = server.window(&mut app, 400, 200);
    place(&mut server, &on_primary, 100, 300);
    place(&mut server, &straddling, 700, 300);
    assert_eq!(server.state.focused_window().as_ref(), Some(&straddling.window));
    let mut shell = server.connect();
    let primary = server.state.output.clone();
    let proxy = output_proxy(&server, &shell, &primary);
    let keys = panel(&shell, Some(&proxy), KEYBOARD, Layer::Overlay, Anchor::Bottom);

    show(&mut server, &mut shell, &keys, 240);
    assert_eq!(location(&server, &straddling), (700, 300).into());
    assert!(remembered(&straddling.window).is_none());
    assert_eq!(location(&server, &on_primary), (100, 300).into());

    // The window on the keyboard's own output is lifted once it has focus.
    server.state.activate_window(&on_primary.window);
    assert_eq!(location(&server, &on_primary), (100, 160).into());
    assert_eq!(location(&server, &straddling), (700, 300).into());
}
