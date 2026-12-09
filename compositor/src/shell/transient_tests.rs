// SPDX-License-Identifier: GPL-3.0-or-later
//! Live xdg parent requests, not fabricated parent metadata.

use crate::test_support::{TestClient, TestServer};
use wayland_client::protocol::{wl_buffer::WlBuffer, wl_surface::WlSurface};
use wayland_protocols_wlr::layer_shell::v1::client::{
    zwlr_layer_shell_v1::Layer,
    zwlr_layer_surface_v1::{Anchor, KeyboardInteractivity, ZwlrLayerSurfaceV1},
};

struct TestLayer {
    surface: WlSurface,
    role: ZwlrLayerSurfaceV1,
    _buffer: WlBuffer,
}

fn colored_layer(
    server: &mut TestServer,
    client: &mut TestClient,
    kind: Layer,
    color: u32,
) -> TestLayer {
    let qh = client.queue.handle();
    let surface = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_surface(&qh, ());
    let role = client.data.layer_shell.as_ref().unwrap().get_layer_surface(
        &surface,
        None,
        kind,
        "transient-layering-test".into(),
        &qh,
        (),
    );
    role.set_size(0, 80);
    role.set_anchor(Anchor::Top | Anchor::Left | Anchor::Right);
    surface.commit();
    server.roundtrip(client);
    let (_, serial, width, height) = client
        .data
        .layer_configures
        .iter()
        .rev()
        .find(|(candidate, _, _, _)| candidate == &role)
        .unwrap();
    let (serial, width, height) = (*serial, *width as i32, *height as i32);
    role.ack_configure(serial);
    let buffer = server.buffer_color(client, width, height, color);
    surface.attach(Some(&buffer), 0, 0);
    surface.commit();
    server.roundtrip(client);
    TestLayer {
        surface,
        role,
        _buffer: buffer,
    }
}

#[test]
fn fullscreen_dialog_and_parent_render_and_hit_above_top_layer_below_overlay() {
    let mut server = TestServer::new();
    // Inspect stable scene colors rather than the entering-window transition.
    server.state.config.window_animation_ms = 0;
    let mut client = server.connect();
    let _top = colored_layer(&mut server, &mut client, Layer::Top, 0xff00_00ff);
    let parent = server.window(&mut client, 800, 600);
    parent.toplevel.set_fullscreen(None);
    server.roundtrip(&mut client);
    parent
        .xdg
        .ack_configure(client.latest_configure(&parent.xdg));
    let red = server.buffer_color(&client, 800, 600, 0xffff_0000);
    parent.surface.attach(Some(&red), 0, 0);
    parent.surface.damage_buffer(0, 0, 800, 600);
    parent.surface.commit();
    server.roundtrip(&mut client);
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));
    let green = server.buffer_color(&client, 180, 120, 0xff00_ff00);
    child.surface.attach(Some(&green), 0, 0);
    child.surface.damage_buffer(0, 0, 180, 120);
    child.surface.commit();
    server.roundtrip(&mut client);
    server
        .state
        .space
        .map_element(child.window.clone(), (10, 10), false);

    assert_eq!(
        server.state.top_fullscreen_window(),
        Some(parent.window.clone())
    );
    assert_eq!(
        server.state.hit_test((20.0, 20.0).into()).unwrap().1,
        child.server_surface
    );
    assert_eq!(
        server.state.hit_test((500.0, 20.0).into()).unwrap().1,
        parent.server_surface
    );
    let pixels = server.screenshot_pixels();
    let dialog_pixel = (20 * 800 + 20) * 4;
    let parent_pixel = (20 * 800 + 500) * 4;
    assert_eq!(&pixels[dialog_pixel..dialog_pixel + 4], &[0, 255, 0, 255]);
    assert_eq!(&pixels[parent_pixel..parent_pixel + 4], &[255, 0, 0, 255]);

    let overlay = colored_layer(&mut server, &mut client, Layer::Overlay, 0xffff_ff00);
    assert_eq!(
        server.state.hit_test((20.0, 20.0).into()).unwrap().1,
        server.surface(&client, &overlay.surface)
    );
    let pixels = server.screenshot_pixels();
    assert_eq!(&pixels[dialog_pixel..dialog_pixel + 4], &[255, 255, 0, 255]);
}

#[test]
fn exclusive_layer_and_session_lock_override_explicit_parent_focus() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let parent = server.window(&mut app, 320, 240);
    let _child = server.window_with_parent(&mut app, 180, 120, Some(&parent.toplevel));
    server.state.activate_window(&parent.window);
    let mut shell = server.connect();
    let layer = colored_layer(&mut server, &mut shell, Layer::Top, 0xff00_00ff);
    layer
        .role
        .set_keyboard_interactivity(KeyboardInteractivity::Exclusive);
    layer.surface.commit();
    server.roundtrip(&mut shell);
    assert_eq!(shell.data.keyboard_focus, Some(layer.surface.clone()));
    assert!(server.state.focused_window().is_none());

    layer
        .role
        .set_keyboard_interactivity(KeyboardInteractivity::None);
    layer.surface.commit();
    server.roundtrip(&mut shell);
    server.roundtrip(&mut app);
    assert_eq!(app.data.keyboard_focus, Some(parent.surface.clone()));

    let lock = shell
        .data
        .lock_manager
        .as_ref()
        .unwrap()
        .lock(&shell.queue.handle(), ());
    server.roundtrip(&mut shell);
    server.roundtrip(&mut app);
    assert!(app.data.keyboard_focus.is_none());
    server.state.render_frame();
    server.roundtrip(&mut shell);
    lock.unlock_and_destroy();
    server.roundtrip(&mut shell);
    server.roundtrip(&mut app);
    assert_eq!(app.data.keyboard_focus, Some(parent.surface));
}

#[test]
fn focusing_nonmodal_parent_preserves_dialog_stacking_and_keyboard_target() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));

    server.state.activate_window(&parent.window);
    server.state.update_focus();
    server.roundtrip(&mut client);

    assert_eq!(server.state.stack.top_visible(), Some(&child.window));
    assert_eq!(server.state.focused_window(), Some(parent.window));
    assert_eq!(client.data.keyboard_focus, Some(parent.surface));
}

#[test]
fn a_new_dialog_and_unrelated_activation_supersede_explicit_parent_focus() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let _child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));
    server.state.activate_window(&parent.window);
    let next = server.window_with_parent(&mut client, 160, 100, Some(&parent.toplevel));
    assert_eq!(server.state.focused_window(), Some(next.window.clone()));

    let other = server.window(&mut client, 200, 150);
    assert_eq!(server.state.focused_window(), Some(other.window.clone()));
    server.state.activate_window(&parent.window);
    server.state.activate_window(&other.window);
    server.state.minimize(&other.window);
    assert_eq!(server.state.focused_window(), Some(next.window));
}

#[test]
fn closing_or_minimizing_explicitly_focused_parent_does_not_strand_keyboard() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));
    server.state.activate_window(&parent.window);
    server.state.minimize(&parent.window);
    assert_eq!(server.state.focused_window(), Some(child.window.clone()));
    server.state.restore(&parent.window);
    assert_eq!(server.state.focused_window(), Some(parent.window.clone()));

    parent.toplevel.destroy();
    parent.xdg.destroy();
    parent.surface.destroy();
    server.roundtrip(&mut client);
    assert_eq!(server.state.focused_window(), Some(child.window));
    assert_eq!(client.data.keyboard_focus, Some(child.surface));
}

#[test]
fn activating_parent_keeps_dialogs_above_it_in_stack_and_space() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));
    let other = server.window(&mut client, 200, 150);

    server.state.activate_window(&parent.window);

    let expected = [other.window, parent.window, child.window];
    assert_eq!(
        server
            .state
            .stack
            .visible_bottom_to_top()
            .cloned()
            .collect::<Vec<_>>(),
        expected
    );
    assert_eq!(
        server.state.space.elements().cloned().collect::<Vec<_>>(),
        expected
    );
}

#[test]
fn activating_dialog_raises_its_parent_with_it() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));
    let other = server.window(&mut client, 200, 150);

    server.state.activate_window(&child.window);

    assert_eq!(
        server.state.space.elements().cloned().collect::<Vec<_>>(),
        [other.window, parent.window, child.window]
    );
}

#[test]
fn mapped_parent_changes_are_applied_without_a_surface_commit() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let child = server.window(&mut client, 180, 120);
    let other = server.window(&mut client, 200, 150);
    let parent = server.window(&mut client, 320, 240);
    let original = server.state.space.element_geometry(&child.window);

    child.toplevel.set_parent(Some(&parent.toplevel));
    server.roundtrip(&mut client);

    assert_eq!(
        server.state.space.elements().cloned().collect::<Vec<_>>(),
        [other.window, parent.window, child.window.clone()]
    );
    assert_eq!(
        server.state.space.element_geometry(&child.window),
        original,
        "changing parent must not silently move an already placed window"
    );
}

#[test]
fn clearing_parent_allows_independent_activation() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));

    child.toplevel.set_parent(None);
    server.roundtrip(&mut client);
    server.state.activate_window(&parent.window);

    assert_eq!(
        server.state.space.elements().cloned().collect::<Vec<_>>(),
        [child.window, parent.window]
    );
}

#[test]
fn unmapping_parent_reparents_nested_dialog_and_remapping_does_not_reattach_it() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let root = server.window(&mut client, 360, 280);
    let parent = server.window_with_parent(&mut client, 260, 200, Some(&root.toplevel));
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));

    parent.surface.attach(None, 0, 0);
    parent.surface.commit();
    server.roundtrip(&mut client);

    assert_eq!(
        child.window.toplevel().unwrap().parent(),
        Some(root.server_surface.clone())
    );
    assert!(parent.window.toplevel().unwrap().parent().is_none());
    server.state.activate_window(&root.window);
    assert_eq!(
        server.state.space.elements().cloned().collect::<Vec<_>>(),
        [root.window.clone(), child.window.clone()]
    );

    parent.surface.commit();
    server.roundtrip(&mut client);
    parent
        .xdg
        .ack_configure(client.latest_configure(&parent.xdg));
    parent.surface.attach(Some(&parent.buffer), 0, 0);
    parent.surface.damage_buffer(0, 0, 260, 200);
    parent.surface.commit();
    server.roundtrip(&mut client);
    server.state.activate_window(&parent.window);

    assert_eq!(
        child.window.toplevel().unwrap().parent(),
        Some(root.server_surface)
    );
    assert_eq!(server.state.stack.top_visible(), Some(&parent.window));
}

#[test]
fn selecting_an_unmapped_parent_is_equivalent_to_clearing_parent() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let child = server.window(&mut client, 180, 120);
    parent.surface.attach(None, 0, 0);
    parent.surface.commit();
    server.roundtrip(&mut client);

    child.toplevel.set_parent(Some(&parent.toplevel));
    server.roundtrip(&mut client);

    assert!(child.window.toplevel().unwrap().parent().is_none());
    assert!(server.state.stack.contains(&child.window));
    assert!(!server.state.stack.contains(&parent.window));
}

#[test]
fn destroying_parent_detaches_surviving_dialog() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));

    parent.toplevel.destroy();
    parent.xdg.destroy();
    parent.surface.destroy();
    server.roundtrip(&mut client);

    assert!(child.window.toplevel().unwrap().parent().is_none());
    assert_eq!(
        server.state.space.elements().cloned().collect::<Vec<_>>(),
        [child.window]
    );
}

#[test]
fn closing_background_parent_reparents_visible_dialog_without_z_order_drift() {
    for destroy in [false, true] {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let root = server.window(&mut client, 360, 280);
        let parent = server.window_with_parent(&mut client, 260, 200, Some(&root.toplevel));
        let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));
        assert!(server.state.move_window_to_workspace(&parent.window, 2));
        server.state.activate_window(&root.window);
        assert_eq!(
            server.state.space.elements().cloned().collect::<Vec<_>>(),
            [child.window.clone(), root.window.clone()]
        );

        if destroy {
            parent.toplevel.destroy();
            parent.xdg.destroy();
            parent.surface.destroy();
        } else {
            parent.surface.attach(None, 0, 0);
            parent.surface.commit();
        }
        server.roundtrip(&mut client);

        assert_eq!(
            child.window.toplevel().unwrap().parent(),
            Some(root.server_surface)
        );
        let expected = [root.window.clone(), child.window];
        assert_eq!(
            server
                .state
                .stack
                .visible_bottom_to_top()
                .cloned()
                .collect::<Vec<_>>(),
            expected
        );
        assert_eq!(
            server.state.space.elements().cloned().collect::<Vec<_>>(),
            expected
        );
        assert_eq!(server.state.focused_window(), Some(root.window));
    }
}

#[test]
fn transient_parent_does_not_move_a_background_window_or_restore_minimized_parent() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    server.state.minimize(&parent.window);
    assert!(server.state.switch_workspace(2));
    let child = server.window(&mut client, 180, 120);

    child.toplevel.set_parent(Some(&parent.toplevel));
    server.roundtrip(&mut client);

    assert_eq!(server.state.stack.workspace_of(&child.window), Some(2));
    assert_eq!(server.state.stack.workspace_of(&parent.window), Some(1));
    assert!(server.state.stack.is_minimized(&parent.window));
    assert_eq!(server.state.stack.active_workspace(), 2);
    assert_eq!(
        server.state.space.elements().cloned().collect::<Vec<_>>(),
        [child.window]
    );
}
