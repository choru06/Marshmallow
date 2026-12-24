// SPDX-License-Identifier: GPL-3.0-or-later
//! xdg-dialog-v1 modal hints from a live client: a modal child owns its
//! parent's activation, opens centred on it, and minimizes, restores and
//! changes workspace or output together with it.

use smithay::desktop::Window;
use wayland_protocols::xdg::dialog::v1::client::xdg_dialog_v1::XdgDialogV1;

use super::Hit;
use crate::{
    backend::headless,
    config::Action,
    test_support::{TestClient, TestServer, TestWindow},
    wm::stack::WorkspaceTarget,
};

/// Map a child that declares itself modal before its first commit, as GTK 4
/// and Qt do.
fn modal_dialog(
    server: &mut TestServer,
    client: &mut TestClient,
    parent: &TestWindow,
    width: i32,
    height: i32,
) -> (TestWindow, XdgDialogV1) {
    let qh = client.queue.handle();
    let surface = client.data.compositor.as_ref().expect("wl_compositor").create_surface(&qh, ());
    let xdg = client.data.wm_base.as_ref().expect("xdg_wm_base").get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    toplevel.set_parent(Some(&parent.toplevel));
    let dialog = client
        .data
        .dialog_manager
        .as_ref()
        .expect("xdg_wm_dialog_v1")
        .get_xdg_dialog(&toplevel, &qh, ());
    dialog.set_modal();
    surface.commit();
    server.roundtrip(client);
    xdg.ack_configure(client.latest_configure(&xdg));
    let buffer = server.buffer(client, width, height);
    xdg.set_window_geometry(0, 0, width, height);
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, width, height);
    surface.commit();
    server.roundtrip(client);
    let server_surface = server.surface(client, &surface);
    let window = server.state.window_for_surface(&server_surface).expect("mapped modal dialog");
    (TestWindow { surface, xdg, toplevel, server_surface, window, buffer }, dialog)
}

#[test]
fn dialog_global_is_advertised() {
    let mut server = TestServer::new();
    let client = server.connect();
    assert!(client.data.registry_interfaces.iter().any(|name| name == "xdg_wm_dialog_v1"));
    assert!(client.data.dialog_manager.is_some());
}

#[test]
fn modal_dialog_centres_on_parent_even_without_smart_placement() {
    let mut server = TestServer::new();
    server.state.config.smart_placement = false;
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    server.state.space.map_element(parent.window.clone(), (30, 40), false);

    // A plain transient keeps the configured (non-smart) placement.
    let plain = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));
    let plain_location = server.state.space.element_location(&plain.window).unwrap();
    assert_ne!(plain_location, (100, 100).into());

    let (modal, _dialog) = modal_dialog(&mut server, &mut client, &parent, 180, 120);
    let geometry = server.state.space.element_geometry(&modal.window).unwrap();
    assert_eq!(geometry.loc, (100, 100).into());
    assert_eq!(server.state.space.element_location(&parent.window), Some((30, 40).into()));
}

#[test]
fn modal_dialog_takes_activation_and_clicks_meant_for_its_parent() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    server.state.space.map_element(parent.window.clone(), (30, 40), false);
    let (modal, dialog) = modal_dialog(&mut server, &mut client, &parent, 180, 120);
    assert_eq!(server.state.focused_window(), Some(modal.window.clone()));
    assert_eq!(server.state.modal_target(&parent.window), modal.window);

    // Activation (Alt+Tab, xdg-activation, directional focus) is redirected.
    let other = server.window(&mut client, 200, 150);
    assert_eq!(server.state.focused_window(), Some(other.window.clone()));
    server.state.activate_window(&parent.window);
    server.roundtrip(&mut client);
    assert_eq!(server.state.focused_window(), Some(modal.window.clone()));
    assert_eq!(client.data.keyboard_focus, Some(modal.surface.clone()));

    // A click on a visible part of the parent focuses the dialog too.
    server.state.activate_window(&other.window);
    let location = server.state.space.element_location(&parent.window).unwrap();
    server.state.space.map_element(other.window.clone(), (600, 450), false);
    let point = (f64::from(location.x) + 5.0, f64::from(location.y) + 5.0);
    let hit = server.state.hit_test(point.into()).expect("parent under pointer").0;
    assert!(matches!(&hit, Hit::Window(window) if *window == parent.window));
    server.state.focus_on_press(&hit);
    assert_eq!(server.state.focused_window(), Some(modal.window.clone()));

    // Once the hint is withdrawn the parent is an ordinary window again.
    dialog.unset_modal();
    server.roundtrip(&mut client);
    server.state.activate_window(&parent.window);
    assert_eq!(server.state.focused_window(), Some(parent.window.clone()));
}

#[test]
fn dialog_that_becomes_modal_takes_focus_from_its_parent() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let child = server.window_with_parent(&mut client, 180, 120, Some(&parent.toplevel));
    server.state.activate_window(&parent.window);
    assert_eq!(server.state.focused_window(), Some(parent.window.clone()));

    let qh = client.queue.handle();
    let dialog = client
        .data
        .dialog_manager
        .as_ref()
        .expect("xdg_wm_dialog_v1")
        .get_xdg_dialog(&child.toplevel, &qh, ());
    dialog.set_modal();
    server.roundtrip(&mut client);
    assert_eq!(server.state.focused_window(), Some(child.window.clone()));

    // Destroying the dialog object withdraws the hint.
    dialog.destroy();
    server.roundtrip(&mut client);
    server.state.activate_window(&parent.window);
    assert_eq!(server.state.focused_window(), Some(parent.window));
}

/// Whether both windows are shown and `lower` is stacked below `upper`.
fn stacked_below(server: &TestServer, lower: &Window, upper: &Window) -> bool {
    let order: Vec<_> = server.state.stack.visible_bottom_to_top().collect();
    let position = |window: &Window| order.iter().position(|candidate| *candidate == window);
    matches!((position(lower), position(upper)), (Some(lower), Some(upper)) if lower < upper)
}

#[test]
fn minimizing_a_parent_or_its_modal_dialog_hides_and_restores_the_group() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let plain = server.window_with_parent(&mut client, 150, 100, Some(&parent.toplevel));
    let (modal, _dialog) = modal_dialog(&mut server, &mut client, &parent, 180, 120);
    let (nested, _nested_dialog) = modal_dialog(&mut server, &mut client, &modal, 120, 90);
    assert_eq!(server.state.focused_window(), Some(nested.window.clone()));

    // Minimizing the blocked parent takes the nested modal chain along.
    server.state.minimize(&parent.window);
    for window in [&parent.window, &modal.window, &nested.window] {
        assert!(server.state.stack.is_minimized(window));
        assert!(server.state.space.element_location(window).is_none());
    }
    // An ordinary transient child is not part of the group.
    assert!(server.state.stack.is_visible(&plain.window));
    assert_eq!(server.state.stack.last_minimized(), Some(&parent.window));

    // Restoring brings the whole group back with the innermost dialog focused.
    server.state.run_action(Action::RestoreMinimized);
    server.roundtrip(&mut client);
    assert!(stacked_below(&server, &parent.window, &modal.window));
    assert!(stacked_below(&server, &modal.window, &nested.window));
    assert_eq!(server.state.focused_window(), Some(nested.window.clone()));
    assert_eq!(client.data.keyboard_focus, Some(nested.surface.clone()));

    // Minimizing a dialog on its own hides its blocked parents too.
    server.state.minimize(&nested.window);
    for window in [&parent.window, &modal.window, &nested.window] {
        assert!(server.state.stack.is_minimized(window));
    }
    // Activating the parent restores the group and focuses the dialog.
    server.state.activate_window(&parent.window);
    server.roundtrip(&mut client);
    for window in [&parent.window, &modal.window, &nested.window] {
        assert!(server.state.stack.is_visible(window));
    }
    assert!(stacked_below(&server, &parent.window, &nested.window));
    assert_eq!(client.data.keyboard_focus, Some(nested.surface.clone()));
}

#[test]
fn moving_a_modal_dialog_or_its_parent_to_another_workspace_moves_the_group() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    let plain = server.window_with_parent(&mut client, 150, 100, Some(&parent.toplevel));
    let (modal, _dialog) = modal_dialog(&mut server, &mut client, &parent, 180, 120);
    assert_eq!(server.state.focused_window(), Some(modal.window.clone()));

    // Super+Shift+2 acts on the focused dialog and takes its parent along.
    server.state.run_action(Action::MoveToWorkspace(2));
    for window in [&parent.window, &modal.window] {
        assert_eq!(server.state.stack.workspace_of(window), Some(2));
        assert!(server.state.space.element_location(window).is_none());
    }
    // An ordinary transient child stays where it is.
    assert_eq!(server.state.stack.workspace_of(&plain.window), Some(1));
    assert!(server.state.space.element_location(&plain.window).is_some());

    assert!(server.state.switch_workspace(2));
    assert!(stacked_below(&server, &parent.window, &modal.window));
    assert_eq!(server.state.focused_window(), Some(modal.window.clone()));

    // Moving the blocked parent (Overview, window-workspace clients) also
    // moves its dialog.
    assert!(server.state.move_window_to_workspace(&parent.window, 3));
    assert_eq!(server.state.stack.workspace_of(&modal.window), Some(3));
    assert!(server.state.space.element_location(&modal.window).is_none());

    // Move and follow carries the group and keeps the dialog on top.
    assert!(server.state.switch_workspace(3));
    server.state.navigate_workspace(WorkspaceTarget::Number(4), true);
    assert_eq!(server.state.stack.active_workspace(), 4);
    for window in [&parent.window, &modal.window] {
        assert_eq!(server.state.stack.workspace_of(window), Some(4));
        assert!(server.state.space.element_location(window).is_some());
    }
    assert!(stacked_below(&server, &parent.window, &modal.window));
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_focus, Some(modal.surface.clone()));
}

#[test]
fn moving_a_modal_dialog_to_another_output_keeps_it_centred_on_its_parent() {
    let mut server = TestServer::new();
    let extra = headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)])
        .expect("second output");
    server.state.add_extra_outputs(extra);
    let mut client = server.connect();
    let parent = server.window(&mut client, 320, 240);
    server.state.space.map_element(parent.window.clone(), (30, 40), false);
    let (modal, _dialog) = modal_dialog(&mut server, &mut client, &parent, 180, 120);
    assert_eq!(server.state.focused_window(), Some(modal.window.clone()));
    let location = |server: &TestServer, window: &TestWindow| {
        server.state.space.element_location(&window.window).expect("mapped window")
    };
    let (parent_before, modal_before) = (location(&server, &parent), location(&server, &modal));

    server.state.run_action(Action::MoveToOutput { next: true });
    let (parent_after, modal_after) = (location(&server, &parent), location(&server, &modal));
    assert_ne!(modal_after, modal_before);
    assert_eq!(modal_after - parent_after, modal_before - parent_before);
    let second = server.state.extra_outputs[0].output.clone();
    assert_eq!(server.state.window_output(&parent.window), second);
    assert_eq!(server.state.window_output(&modal.window), second);
}
