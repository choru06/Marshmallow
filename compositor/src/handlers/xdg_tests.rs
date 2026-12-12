// SPDX-License-Identifier: GPL-3.0-or-later
//! Real protocol regressions for popup placement, authority, and grab cleanup.

use smithay::{backend::input::KeyState, input::keyboard::Keycode, output::Mode};
use wayland_client::protocol::wl_surface::WlSurface;
use wayland_protocols::xdg::shell::client::{
    xdg_popup::XdgPopup,
    xdg_positioner::{Anchor, ConstraintAdjustment, Gravity},
    xdg_surface::XdgSurface,
};
use wayland_protocols_wlr::layer_shell::v1::client::{
    zwlr_layer_shell_v1::Layer,
    zwlr_layer_surface_v1::Anchor as LayerAnchor,
};

use crate::test_support::{TestClient, TestServer};

const BTN_LEFT: u32 = 0x110;

#[test]
fn ssd_maximize_and_fullscreen_reserve_only_visible_chrome() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.ssd_window(&mut client, 200, 150);
    server.state.set_maximized(&window.window, true);
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.element_location(&window.window), Some((0, 32).into()));
    assert_eq!(client.latest_toplevel_size(&window.toplevel), Some((800, 568)));

    server.state.set_fullscreen(&window.window, true);
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.element_location(&window.window), Some((0, 0).into()));
    assert_eq!(client.latest_toplevel_size(&window.toplevel), Some((800, 600)));
    assert!(!crate::ssd::window_has_ssd(&window.window, true));

    server.state.set_fullscreen(&window.window, false);
    server.roundtrip(&mut client);
    let origin = server.state.space.element_location(&window.window).unwrap();
    assert!(origin.y >= 32, "restored titlebar must remain reachable");
}

#[test]
fn ssd_initial_floating_titlebar_stays_inside_work_area() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.ssd_window(&mut client, 800, 600);
    assert_eq!(server.state.space.element_location(&window.window).unwrap().y, 32);
}

#[test]
fn ssd_auto_tiles_and_viewport_reserve_titlebar_per_window() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.ssd_window(&mut client, 160, 120);
    let second = server.ssd_window(&mut client, 160, 120);
    server.state.toggle_auto_layout();
    server.state.refresh_auto_layout();
    server.roundtrip(&mut client);
    for window in [&first, &second] {
        assert_eq!(server.state.space.element_location(&window.window).unwrap().y, 32);
        assert_eq!(client.latest_toplevel_size(&window.toplevel), Some((400, 568)));
    }
    server.state.disable_auto_layout();
    server.state.toggle_viewport();
    server.state.refresh_auto_layout();
    server.roundtrip(&mut client);
    for window in [&first, &second] {
        assert_eq!(server.state.space.element_location(&window.window).unwrap().y, 32);
        assert_eq!(client.latest_toplevel_size(&window.toplevel), Some((400, 568)));
    }
}

#[test]
fn ssd_mode_change_repositions_only_after_acknowledged_commit() {
    use crate::focus_ring::DecorationPreference;
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.ssd_window(&mut client, 200, 150);
    server.state.set_maximized(&window.window, true);
    server.roundtrip(&mut client);
    let before = server.state.space.element_location(&window.window);
    // The client asked for server-side decorations, so only a forced mode flips it.
    server.state.config.appearance.decoration_mode = DecorationPreference::ForceClient;
    server.state.refresh_decoration_modes();
    server.roundtrip(&mut client);
    assert!(crate::ssd::window_has_ssd(&window.window, false));
    assert_eq!(server.state.space.element_location(&window.window), before);
    window.xdg.ack_configure(client.latest_configure(&window.xdg));
    window.surface.commit();
    server.roundtrip(&mut client);
    assert!(!crate::ssd::window_has_ssd(&window.window, false));
    assert_eq!(server.state.space.element_location(&window.window), Some((0, 0).into()));
    assert_eq!(client.latest_toplevel_size(&window.toplevel), Some((800, 600)));
}

#[test]
fn client_side_maximize_retains_exact_original_geometry() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.decorated_window(&mut client, 200, 150,
        wayland_protocols::xdg::decoration::zv1::client::zxdg_toplevel_decoration_v1::Mode::ClientSide);
    assert!(!crate::ssd::window_has_ssd(&window.window, false));
    assert_eq!(server.state.space.element_location(&window.window), Some((300, 225).into()));
    server.state.set_maximized(&window.window, true);
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.element_location(&window.window), Some((0, 0).into()));
    assert_eq!(client.latest_toplevel_size(&window.toplevel), Some((800, 600)));
    server.state.set_fullscreen(&window.window, true);
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.element_location(&window.window), Some((0, 0).into()));
    assert_eq!(client.latest_toplevel_size(&window.toplevel), Some((800, 600)));
}

#[test]
fn ssd_chrome_occludes_clients_and_respects_window_stacking() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let lower = server.window(&mut client, 400, 300);
    let upper = server.ssd_window(&mut client, 200, 150);
    server.state.space.map_element(lower.window.clone(), (100, 100), false);
    server.state.space.map_element(upper.window.clone(), (100, 132), false);
    let point = (200.0, 116.0).into();
    let (window, hit) = server.state.ssd_hit_test(point).expect("titlebar owns input");
    assert_eq!(window, upper.window);
    assert_eq!(hit, crate::ssd::SsdHit::Titlebar);
    assert!(server.state.hit_test(point).is_none(), "chrome blocks touch and axis delivery to the client below");

    server.state.activate_window(&lower.window);
    assert!(server.state.ssd_hit_test(point).is_none());
    assert!(matches!(server.state.hit_test(point), Some((crate::shell::Hit::Window(window), _, _)) if window == lower.window));
}

#[test]
fn ssd_popup_above_titlebar_keeps_its_input() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.ssd_window(&mut client, 300, 200);
    server.state.space.map_element(window.window.clone(), (100, 132), false);
    let qh = client.queue.handle();
    let positioner = client.data.wm_base.as_ref().unwrap().create_positioner(&qh, ());
    positioner.set_size(120, 80);
    positioner.set_anchor_rect(100, 0, 1, 1);
    positioner.set_anchor(Anchor::TopLeft);
    positioner.set_gravity(Gravity::TopRight);
    let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = client.data.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let role = xdg.get_popup(Some(&window.xdg), &positioner, &qh, ());
    positioner.destroy();
    surface.commit();
    server.roundtrip(&mut client);
    let menu = Popup { surface, xdg, role };
    map_popup(&mut server, &mut client, &menu);
    let point = (220.0, 116.0).into();
    assert!(server.state.ssd_hit_test(point).is_none(), "popup owns the titlebar pixels it covers");
    assert_eq!(server.state.hit_test(point).unwrap().1, server.surface(&client, &menu.surface));
}

#[test]
fn ssd_maximize_respects_an_exclusive_top_panel() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let qh = client.queue.handle();
    let panel = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let layer = client.data.layer_shell.as_ref().unwrap().get_layer_surface(
        &panel, client.data.output.as_ref(), Layer::Top, "ssd-panel".into(), &qh, (),
    );
    layer.set_size(0, 40);
    layer.set_anchor(LayerAnchor::Top | LayerAnchor::Left | LayerAnchor::Right);
    layer.set_exclusive_zone(40);
    panel.commit();
    server.roundtrip(&mut client);
    let (_, serial, width, height) = client.data.layer_configures.last().unwrap();
    layer.ack_configure(*serial);
    let buffer = server.buffer(&client, *width as i32, *height as i32);
    panel.attach(Some(&buffer), 0, 0);
    panel.commit();
    server.roundtrip(&mut client);
    let window = server.ssd_window(&mut client, 200, 150);
    server.state.set_maximized(&window.window, true);
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.element_location(&window.window), Some((0, 72).into()));
    assert_eq!(client.latest_toplevel_size(&window.toplevel), Some((800, 528)));

    // Panel input still wins even if another SSD titlebar is moved beneath it.
    server.state.space.map_element(window.window.clone(), (0, 32), false);
    assert!(server.state.ssd_hit_test((200.0, 16.0).into()).is_none());
    assert!(matches!(server.state.hit_test((200.0, 16.0).into()), Some((crate::shell::Hit::Layer(_), _, _))));
}

#[test]
fn ssd_fullscreen_tree_preserves_dialog_titlebar_input() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.ssd_window(&mut client, 300, 200);
    server.state.set_fullscreen(&parent.window, true);
    let dialog = server.ssd_window(&mut client, 200, 150);
    dialog.toplevel.set_parent(Some(&parent.toplevel));
    server.roundtrip(&mut client);
    server.state.space.map_element(dialog.window.clone(), (100, 132), false);
    assert!(!crate::ssd::window_has_ssd(&parent.window, true));
    let (window, hit) = server.state.ssd_hit_test((200.0, 116.0).into()).expect("fullscreen dialog titlebar");
    assert_eq!(window, dialog.window);
    assert_eq!(hit, crate::ssd::SsdHit::Titlebar);
}

#[test]
fn ssd_snap_custom_zone_and_batch_rows_reserve_each_titlebar() {
    use crate::wm::{batch_layout::BatchLayout, geometry::{SnapSide, SnapZone}};
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.ssd_window(&mut client, 160, 120);
    let second = server.ssd_window(&mut client, 160, 120);
    server.state.snap_window(&second.window, SnapSide::Bottom);
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.element_location(&second.window), Some((0, 332).into()));
    assert_eq!(client.latest_toplevel_size(&second.toplevel), Some((800, 268)));
    server.state.unsnap_window(&second.window);
    let custom = SnapSide::Zone(SnapZone::new([2500, 2500, 7500, 7500]).unwrap());
    server.state.snap_window(&second.window, custom);
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.element_location(&second.window), Some((200, 182).into()));
    assert_eq!(client.latest_toplevel_size(&second.toplevel), Some((400, 268)));
    server.state.unsnap_window(&second.window);
    server.state.arrange_windows(BatchLayout::Rows);
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.element_location(&second.window), Some((0, 32).into()));
    assert_eq!(server.state.space.element_location(&first.window), Some((0, 332).into()));
    assert_eq!(client.latest_toplevel_size(&first.toplevel), Some((800, 268)));
    assert_eq!(client.latest_toplevel_size(&second.toplevel), Some((800, 268)));
}

#[test]
fn ssd_client_minimum_height_prevents_impossible_snap() {
    use crate::wm::geometry::SnapSide;
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.ssd_window(&mut client, 200, 150);
    // A 300px tile cannot fit 280px of content plus 32px of titlebar.
    window.toplevel.set_min_size(0, 280);
    window.surface.commit();
    server.roundtrip(&mut client);
    let origin = server.state.space.element_location(&window.window);
    server.state.snap_window(&window.window, SnapSide::Top);
    assert!(!server.state.is_snapped(&window.window));
    assert_eq!(server.state.space.element_location(&window.window), origin);
}

#[test]
fn ssd_viewport_hit_testing_uses_visible_offsets_and_clips_parked_tiles() {
    let mut server = TestServer::new();
    server.state.config.viewport_animation_ms = 0;
    let mut client = server.connect();
    let first = server.ssd_window(&mut client, 160, 120);
    let _second = server.ssd_window(&mut client, 160, 120);
    let third = server.ssd_window(&mut client, 160, 120);
    let fourth = server.ssd_window(&mut client, 160, 120);
    server.state.toggle_viewport();
    server.state.refresh_auto_layout();
    assert!(server.state.space.element_location(&first.window).unwrap().x < 0);
    assert_eq!(server.state.ssd_hit_test((16.0, 16.0).into()).unwrap().0, third.window);
    assert_eq!(server.state.ssd_hit_test((416.0, 16.0).into()).unwrap().0, fourth.window);
    server.state.viewport_slide = crate::wm::animation::ViewportSlide::new(100, 200);
    assert_eq!(server.state.ssd_hit_test((116.0, 16.0).into()).unwrap().0, third.window);
    assert_eq!(server.state.ssd_hit_test((516.0, 16.0).into()).unwrap().0, fourth.window);
    assert!(server.state.ssd_hit_test((-16.0, 16.0).into()).is_none());
}

#[test]
fn ssd_snap_assist_uses_frame_hints_and_frame_preview_geometry() {
    use crate::wm::geometry::SnapSide;
    let mut server = TestServer::new();
    let mut client = server.connect();
    let candidate = server.ssd_window(&mut client, 160, 120);
    server.state.space.map_element(candidate.window.clone(), (200, 140), false);
    // 568px of content accepts a 600px frame, including its titlebar.
    candidate.toplevel.set_max_size(0, 568);
    candidate.surface.commit();
    server.roundtrip(&mut client);
    let anchor = server.ssd_window(&mut client, 160, 120);
    server.state.snap_window(&anchor.window, SnapSide::Left);
    server.state.next_snap_assist();
    let (source, target) = server.state.snap_assist_preview().expect("SSD candidate fits the right frame");
    assert_eq!(source.loc, (200, 108).into());
    assert_eq!(source.size, (160, 152).into());
    assert_eq!(target.loc, (400, 0).into());
    assert_eq!(target.size, (400, 600).into());
    server.state.accept_snap_assist();
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.element_location(&candidate.window), Some((400, 32).into()));
    assert_eq!(client.latest_toplevel_size(&candidate.toplevel), Some((400, 568)));
}

#[test]
fn ssd_manual_group_uses_frame_limits_before_restoring_members() {
    use crate::{config::SnapGroupAction, wm::geometry::SnapSide};
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.ssd_window(&mut client, 160, 120);
    let second = server.ssd_window(&mut client, 160, 120);
    for window in [&first, &second] {
        window.toplevel.set_max_size(0, 568);
        window.surface.commit();
    }
    server.roundtrip(&mut client);
    server.state.snap_window(&first.window, SnapSide::Left);
    server.state.snap_window(&second.window, SnapSide::Right);
    assert!(server.state.can_snap_group_action(SnapGroupAction::Create));
    server.state.snap_group_action(SnapGroupAction::Create);
    assert_eq!(server.state.snap_groups.group_of(&first.window).unwrap().members.len(), 2);
    server.state.snap_group_action(SnapGroupAction::Minimize);
    assert!(server.state.stack.is_minimized(&first.window));
    assert!(server.state.stack.is_minimized(&second.window));
    server.state.snap_group_action(SnapGroupAction::Restore);
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.element_location(&first.window), Some((0, 32).into()));
    assert_eq!(server.state.space.element_location(&second.window), Some((400, 32).into()));
    assert_eq!(client.latest_toplevel_size(&first.toplevel), Some((400, 568)));
    assert_eq!(client.latest_toplevel_size(&second.toplevel), Some((400, 568)));
}

#[test]
fn ssd_output_rescue_recovers_an_invisible_titlebar_above_visible_content() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.ssd_window(&mut client, 200, 150);
    server.state.space.map_element(window.window.clone(), (100, 0), false);
    server.state.rescue_offscreen_windows();
    assert_eq!(server.state.space.element_location(&window.window), Some((100, 32).into()));
    server.state.space.map_element(window.window.clone(), (5000, -5000), false);
    server.state.rescue_offscreen_windows();
    assert_eq!(server.state.space.element_location(&window.window), Some((600, 32).into()));
}

#[test]
fn ssd_output_move_keeps_titlebar_and_its_pointer_inside_target_output() {
    let mut server = TestServer::new();
    let extra = crate::backend::headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)]).unwrap();
    extra[0].output.change_current_state(None, None, None, Some((800, 100).into()));
    server.state.add_extra_outputs(extra);
    let mut client = server.connect();
    let window = server.ssd_window(&mut client, 200, 150);
    server.state.space.map_element(window.window.clone(), (100, 32), false);
    server.pointer_motion((200.0, 16.0).into());
    server.state.move_focused_to_output(true);
    assert_eq!(server.state.space.element_location(&window.window), Some((900, 132).into()));
    assert_eq!(server.state.seat.get_pointer().unwrap().current_location(), (1000.0, 116.0).into());
    server.state.move_focused_to_output(false);
    assert_eq!(server.state.space.element_location(&window.window), Some((100, 32).into()));
    assert_eq!(server.state.seat.get_pointer().unwrap().current_location(), (200.0, 16.0).into());
}

#[test]
fn ssd_to_csd_before_first_buffer_releases_reserved_maximized_height() {
    use crate::focus_ring::DecorationPreference;
    use wayland_protocols::xdg::decoration::zv1::client::zxdg_toplevel_decoration_v1::Mode;
    let mut server = TestServer::new();
    server.state.config.appearance.decoration_mode = DecorationPreference::Server;
    let mut client = server.connect();
    let qh = client.queue.handle();
    let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = client.data.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    let decoration = client.data.decoration_manager.as_ref().unwrap()
        .get_toplevel_decoration(&toplevel, &qh, ());
    decoration.set_mode(Mode::ServerSide);
    toplevel.set_maximized();
    surface.commit();
    server.roundtrip(&mut client);
    xdg.ack_configure(client.latest_configure(&xdg));
    surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(client.latest_toplevel_size(&toplevel), Some((800, 568)));

    server.state.config.appearance.decoration_mode = DecorationPreference::ForceClient;
    server.state.refresh_decoration_modes();
    server.roundtrip(&mut client);
    xdg.ack_configure(client.latest_configure(&xdg));
    surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(client.latest_toplevel_size(&toplevel), Some((800, 600)));
    xdg.ack_configure(client.latest_configure(&xdg));
    let buffer = server.buffer(&client, 800, 600);
    xdg.set_window_geometry(0, 0, 800, 600);
    surface.attach(Some(&buffer), 0, 0);
    surface.commit();
    server.roundtrip(&mut client);
    let window = server.state.window_for_surface(&server.surface(&client, &surface)).unwrap();
    assert!(!crate::ssd::window_has_ssd(&window, false));
    assert_eq!(server.state.space.element_location(&window), Some((0, 0).into()));
}

#[test]
fn ssd_maximize_requests_during_fullscreen_do_not_move_the_client() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.ssd_window(&mut client, 200, 150);
    server.state.set_fullscreen(&window.window, true);
    server.state.set_maximized(&window.window, true);
    server.state.set_maximized(&window.window, false);
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.element_location(&window.window), Some((0, 0).into()));
    assert_eq!(client.latest_toplevel_size(&window.toplevel), Some((800, 600)));
    assert!(crate::shell::window_is_fullscreen(&window.window));
    server.state.set_maximized(&window.window, true);
    server.state.set_fullscreen(&window.window, false);
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.element_location(&window.window), Some((0, 32).into()));
    assert_eq!(client.latest_toplevel_size(&window.toplevel), Some((800, 568)));
}

#[test]
fn ssd_committed_mode_change_keeps_secondary_output_placement() {
    use crate::focus_ring::DecorationPreference;
    let mut server = TestServer::new();
    let extra = crate::backend::headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)]).unwrap();
    server.state.add_extra_outputs(extra);
    let mut client = server.connect();
    let window = server.ssd_window(&mut client, 200, 150);
    server.state.space.map_element(window.window.clone(), (900, 132), false);
    server.state.config.appearance.decoration_mode = DecorationPreference::ForceClient;
    server.state.refresh_decoration_modes();
    server.roundtrip(&mut client);
    window.xdg.ack_configure(client.latest_configure(&window.xdg));
    window.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.element_location(&window.window), Some((900, 100).into()));
    server.state.config.appearance.decoration_mode = DecorationPreference::Server;
    server.state.refresh_decoration_modes();
    server.roundtrip(&mut client);
    window.xdg.ack_configure(client.latest_configure(&window.xdg));
    window.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(server.state.space.element_location(&window.window), Some((900, 132).into()));
}

#[test]
fn initial_configure_advertises_only_supported_wm_capabilities() {
    use wayland_protocols::xdg::shell::client::xdg_toplevel::WmCapabilities;
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 200, 150);
    let (_, capabilities) = client.data.toplevel_capabilities.iter()
        .find(|(toplevel, _)| toplevel == &window.toplevel)
        .expect("initial configure must advertise wm_capabilities to v5 clients");
    let mut actual = capabilities.clone();
    actual.sort_unstable();
    let mut expected = vec![
        WmCapabilities::Maximize as u32,
        WmCapabilities::Fullscreen as u32,
        WmCapabilities::Minimize as u32,
    ];
    expected.sort_unstable();
    assert_eq!(actual, expected, "window-menu requests are not implemented");
}

#[test]
fn initial_window_rule_is_one_configure_map_decision() {
    use crate::{shell::window_rule_opacity, window_rules::{parse_window_rules, RawWindowRule}};
    let mut server = TestServer::new();
    let mut client = server.connect();
    let rule = |workspace, opacity, size| RawWindowRule {
        app_id: Some("org.marshmallow.Rule".into()),
        workspace: Some(workspace),
        opacity: Some(opacity),
        size: Some(size),
        floating: Some(true),
        ..RawWindowRule::default()
    };
    server.state.config.window_rules = parse_window_rules(vec![rule(2, 0.6, [240, 160])]).unwrap();
    let qh = client.queue.handle();
    let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = client.data.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    toplevel.set_app_id("org.marshmallow.Rule".into());
    // A client request before initial configure must not override floating.
    toplevel.set_maximized();
    surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(client.latest_toplevel_size(&toplevel), Some((240, 160)));

    // A reload and metadata change before the first buffer do not mix
    // a new workspace/opacity with the size the client acknowledged.
    server.state.config.window_rules = parse_window_rules(vec![rule(3, 0.9, [300, 200])]).unwrap();
    toplevel.set_title("updated after configure".into());
    xdg.ack_configure(client.latest_configure(&xdg));
    let buffer = server.buffer(&mut client, 240, 160);
    xdg.set_window_geometry(0, 0, 240, 160);
    surface.attach(Some(&buffer), 0, 0);
    surface.commit();
    server.roundtrip(&mut client);
    let server_surface = server.surface(&client, &surface);
    let window = server.state.window_for_surface(&server_surface).unwrap();
    assert_eq!(server.state.stack.workspace_of(&window), Some(2));
    assert_eq!(window_rule_opacity(&window), 0.6);

    // A different toplevel owns a fresh snapshot from the new rule.
    let next = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let next_xdg = client.data.wm_base.as_ref().unwrap().get_xdg_surface(&next, &qh, ());
    let next_top = next_xdg.get_toplevel(&qh, ());
    next_top.set_app_id("org.marshmallow.Rule".into());
    next.commit();
    server.roundtrip(&mut client);
    assert_eq!(client.latest_toplevel_size(&next_top), Some((300, 200)));
    next_xdg.ack_configure(client.latest_configure(&next_xdg));
    let next_buffer = server.buffer(&mut client, 300, 200);
    next_xdg.set_window_geometry(0, 0, 300, 200);
    next.attach(Some(&next_buffer), 0, 0);
    next.commit();
    server.roundtrip(&mut client);
    let next_window = server.state.window_for_surface(&server.surface(&client, &next)).unwrap();
    assert_eq!(server.state.stack.workspace_of(&next_window), Some(3));
    assert_eq!(window_rule_opacity(&next_window), 0.9);
}

fn pending_bounds(server: &TestServer, client: &TestClient, surface: &WlSurface)
    -> Option<smithay::utils::Size<i32, smithay::utils::Logical>>
{
    let window = server.state.window_for_surface(&server.surface(client, surface)).unwrap();
    window.toplevel().unwrap().with_pending_state(|state| state.bounds)
}

#[test]
fn toplevel_bounds_follow_the_usable_area() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let qh = client.queue.handle();
    let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = client.data.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let _toplevel = xdg.get_toplevel(&qh, ());
    surface.commit();
    server.roundtrip(&mut client);
    let full = server.state.usable_area().size;
    assert_eq!(pending_bounds(&server, &client, &surface), Some(full));

    // An exclusive-zone panel shrinks the advertised bounds.
    let panel = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let layer = client.data.layer_shell.as_ref().unwrap().get_layer_surface(
        &panel, client.data.output.as_ref(), Layer::Top, "bounds-panel".into(), &qh, (),
    );
    layer.set_size(0, 30);
    layer.set_anchor(LayerAnchor::Top | LayerAnchor::Left | LayerAnchor::Right);
    layer.set_exclusive_zone(30);
    panel.commit();
    server.roundtrip(&mut client);
    let (_, serial, width, height) = client.data.layer_configures.last().unwrap();
    layer.ack_configure(*serial);
    let buffer = server.buffer(&client, *width as i32, *height as i32);
    panel.attach(Some(&buffer), 0, 0);
    panel.commit();
    server.roundtrip(&mut client);
    let shrunk = server.state.usable_area().size;
    assert_eq!(shrunk.h, full.h - 30);
    assert_eq!(pending_bounds(&server, &client, &surface), Some(shrunk));
}

#[test]
fn decoration_mode_follows_appearance_config() {
    use crate::focus_ring::DecorationPreference;
    use smithay::{
        reexports::wayland_protocols::xdg::decoration::zv1::server::zxdg_toplevel_decoration_v1::Mode,
        wayland::shell::xdg::{decoration::XdgDecorationHandler, ToplevelSurface},
    };
    let mut server = TestServer::new();
    let mut client = server.connect();
    let qh = client.queue.handle();
    let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = client.data.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let _toplevel = xdg.get_toplevel(&qh, ());
    surface.commit();
    server.roundtrip(&mut client);
    let window = server.state.window_for_surface(&server.surface(&client, &surface)).unwrap();
    let toplevel = window.toplevel().unwrap().clone();
    let mode = |toplevel: &ToplevelSurface| toplevel.with_pending_state(|state| state.decoration_mode);

    server.state.new_decoration(toplevel.clone());
    assert_eq!(mode(&toplevel), Some(Mode::ClientSide));
    server.state.config.appearance.decoration_mode = DecorationPreference::Server;
    server.state.new_decoration(toplevel.clone());
    assert_eq!(mode(&toplevel), Some(Mode::ServerSide));

    // A live reload re-negotiates toplevels that already own a decoration.
    server.state.config.appearance.decoration_mode = DecorationPreference::Client;
    server.state.refresh_decoration_modes();
    assert_eq!(mode(&toplevel), Some(Mode::ClientSide));
}

#[test]
fn nested_popup_scale_follows_the_parent_before_the_first_frame() {
    let mut server = TestServer::new();
    let extra = crate::backend::headless::virtual_outputs(&server.state.output, &[((800, 600), 60_000)]).unwrap();
    extra[0].output.change_current_state(None, None, Some(smithay::output::Scale::Fractional(1.5)), None);
    server.state.add_extra_outputs(extra);
    let mut client = server.connect();
    let window = server.window(&mut client, 220, 150);
    server.state.space.map_element(window.window.clone(), (820, 20), false);
    let menu = popup(&mut server, &mut client, &window.xdg, (10, 10), false, None);
    map_popup(&mut server, &mut client, &menu);
    let submenu = popup(&mut server, &mut client, &menu.xdg, (10, 10), false, None);
    let _scale = client.watch_scale(&submenu.surface);
    server.roundtrip(&mut client);
    assert_eq!(client.last_scale(&submenu.surface), Some(180));
}

#[test]
fn fractional_scale_uses_the_surfaces_own_output() {
    use smithay::output::Scale;
    let mut server = TestServer::new();
    let extra = crate::backend::headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)]).unwrap();
    extra[0].output.change_current_state(None, None, Some(Scale::Integer(2)), None);
    let secondary_x = extra[0].output.current_location().x;
    server.state.add_extra_outputs(extra);
    let mut client = server.connect();
    let qh = client.queue.handle();
    let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = client.data.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let _toplevel = xdg.get_toplevel(&qh, ());
    surface.commit();
    server.roundtrip(&mut client);
    xdg.ack_configure(client.latest_configure(&xdg));
    let buffer = server.buffer(&client, 200, 100);
    xdg.set_window_geometry(0, 0, 200, 100);
    surface.attach(Some(&buffer), 0, 0);
    surface.commit();
    server.roundtrip(&mut client);

    let server_surface = server.surface(&client, &surface);
    let window = server.state.window_for_surface(&server_surface).unwrap();
    server.state.space.map_element(window.clone(), (secondary_x + 20, 20), false);
    assert_eq!(server.state.fractional_scale_for_surface(&server_surface), 2.0);

    let primary_scale = server.state.output.current_scale().fractional_scale();
    server.state.space.map_element(window, (20, 20), false);
    assert_eq!(server.state.fractional_scale_for_surface(&server_surface), primary_scale);
}

struct Popup {
    surface: WlSurface,
    xdg: XdgSurface,
    role: XdgPopup,
}

fn popup(
    server: &mut TestServer,
    client: &mut TestClient,
    parent: &XdgSurface,
    anchor: (i32, i32),
    reactive: bool,
    grab: Option<u32>,
) -> Popup {
    let qh = client.queue.handle();
    let wm = client.data.wm_base.as_ref().unwrap();
    let positioner = wm.create_positioner(&qh, ());
    positioner.set_size(120, 80);
    positioner.set_anchor_rect(anchor.0, anchor.1, 10, 10);
    positioner.set_anchor(Anchor::BottomRight);
    positioner.set_gravity(Gravity::BottomRight);
    positioner.set_constraint_adjustment(ConstraintAdjustment::SlideX | ConstraintAdjustment::SlideY);
    if reactive { positioner.set_reactive(); }
    let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = wm.get_xdg_surface(&surface, &qh, ());
    let role = xdg.get_popup(Some(parent), &positioner, &qh, ());
    positioner.destroy();
    if let Some(serial) = grab { role.grab(client.data.seat.as_ref().unwrap(), serial); }
    surface.commit();
    server.roundtrip(client);
    Popup { surface, xdg, role }
}

fn map_popup(server: &mut TestServer, client: &mut TestClient, popup: &Popup) {
    popup.xdg.ack_configure(client.latest_configure(&popup.xdg));
    let buffer = server.buffer(client, 120, 80);
    popup.xdg.set_window_geometry(0, 0, 120, 80);
    popup.surface.attach(Some(&buffer), 0, 0);
    popup.surface.damage_buffer(0, 0, 120, 80);
    popup.surface.commit();
    server.roundtrip(client);
}

fn geometry(client: &TestClient, popup: &Popup) -> (i32, i32, i32, i32) {
    client.data.popup_configures.iter().rev().find(|(role, _)| role == &popup.role).unwrap().1
}

fn layer_popup(server: &mut TestServer, client: &mut TestClient, grab: Option<u32>) -> (Popup, WlSurface) {
    let qh = client.queue.handle();
    let root = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let layer = client.data.layer_shell.as_ref().unwrap().get_layer_surface(
        &root, client.data.output.as_ref(), Layer::Top, "popup-regression".into(), &qh, (),
    );
    layer.set_size(200, 100);
    layer.set_anchor(LayerAnchor::Bottom | LayerAnchor::Right);
    root.commit();
    server.roundtrip(client);
    let (_, serial, width, height) = client.data.layer_configures.last().unwrap();
    layer.ack_configure(*serial);
    let buffer = server.buffer(client, *width as i32, *height as i32);
    root.attach(Some(&buffer), 0, 0);
    root.commit();
    server.roundtrip(client);

    let wm = client.data.wm_base.as_ref().unwrap();
    let positioner = wm.create_positioner(&qh, ());
    positioner.set_size(120, 80);
    positioner.set_anchor_rect(190, 90, 10, 10);
    positioner.set_anchor(Anchor::BottomRight);
    positioner.set_gravity(Gravity::BottomRight);
    positioner.set_constraint_adjustment(ConstraintAdjustment::SlideX | ConstraintAdjustment::SlideY);
    positioner.set_reactive();
    let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = wm.get_xdg_surface(&surface, &qh, ());
    let role = xdg.get_popup(None, &positioner, &qh, ());
    layer.get_popup(&role);
    if let Some(serial) = grab { role.grab(client.data.seat.as_ref().unwrap(), serial); }
    positioner.destroy();
    surface.commit();
    server.roundtrip(client);
    (Popup { surface, xdg, role }, root)
}

#[test]
fn layer_popup_is_constrained_after_its_parent_is_assigned() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let (menu, _) = layer_popup(&mut server, &mut client, None);
    assert_eq!(geometry(&client, &menu), (80, 20, 120, 80));
}

#[test]
fn layer_popup_is_registered_only_once_across_both_role_callbacks() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let (menu, root) = layer_popup(&mut server, &mut client, None);
    map_popup(&mut server, &mut client, &menu);
    let root = server.surface(&client, &root);
    assert_eq!(smithay::desktop::PopupManager::popups_for_surface(&root).count(), 1,
        "get_popup and the subsequent commit must not duplicate the same render/input surface");
}

#[test]
fn denied_layer_popup_cannot_reinitialize_on_a_later_commit() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let (menu, root) = layer_popup(&mut server, &mut client, Some(0));
    assert!(client.data.dismissed_popups.contains(&menu.role));
    menu.surface.commit();
    server.roundtrip(&mut client);
    assert!(!client.data.popup_configures.iter().any(|(role, _)| role == &menu.role));
    assert!(!server.state.seat.get_keyboard().unwrap().is_grabbed());
    let root = server.surface(&client, &root);
    assert_eq!(smithay::desktop::PopupManager::popups_for_surface(&root).count(), 0,
        "a denied layer popup must leave neither a render target nor a pending parent attachment");
}

#[test]
fn reactive_popup_follows_parent_movement_without_waiting_for_client_reposition() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    server.state.space.map_element(window.window.clone(), (100, 100), false);
    let menu = popup(&mut server, &mut client, &window.xdg, (290, 190), true, None);
    map_popup(&mut server, &mut client, &menu);
    assert_eq!(geometry(&client, &menu), (300, 200, 120, 80));

    server.state.space.map_element(window.window.clone(), (600, 450), false);
    server.roundtrip(&mut client);
    assert_eq!(geometry(&client, &menu), (80, 70, 120, 80), "menu must remain inside the 800x600 output");
}

#[test]
fn reactive_popup_reconstrains_after_output_resize() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    server.state.space.map_element(window.window.clone(), (100, 100), false);
    let menu = popup(&mut server, &mut client, &window.xdg, (290, 190), true, None);
    map_popup(&mut server, &mut client, &menu);

    server.state.output.change_current_state(Some(Mode { size: (500, 400).into(), refresh: 60_000 }), None, None, None);
    server.state.output_layout_changed();
    server.roundtrip(&mut client);
    assert_eq!(geometry(&client, &menu), (280, 200, 120, 80));
}

#[test]
fn nonreactive_popup_keeps_its_original_configure() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    server.state.space.map_element(window.window.clone(), (100, 100), false);
    let menu = popup(&mut server, &mut client, &window.xdg, (290, 190), false, None);
    map_popup(&mut server, &mut client, &menu);
    let before = client.data.popup_configures.len();

    server.state.space.map_element(window.window.clone(), (600, 450), false);
    server.roundtrip(&mut client);
    assert_eq!(client.data.popup_configures.len(), before, "the client did not opt into reactive placement");
}

#[test]
fn unchanged_popup_constraints_do_not_generate_configure_storms() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let menu = popup(&mut server, &mut client, &window.xdg, (290, 190), true, None);
    map_popup(&mut server, &mut client, &menu);
    let before = client.data.popup_configures.len();
    for _ in 0..8 { server.roundtrip(&mut client); }
    assert_eq!(client.data.popup_configures.len(), before);
}

#[test]
fn reactive_submenu_uses_committed_parent_popup_coordinates() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    server.state.space.map_element(window.window.clone(), (100, 100), false);
    let menu = popup(&mut server, &mut client, &window.xdg, (290, 190), true, None);
    map_popup(&mut server, &mut client, &menu);
    let submenu = popup(&mut server, &mut client, &menu.xdg, (110, 70), true, None);
    map_popup(&mut server, &mut client, &submenu);

    server.state.space.map_element(window.window.clone(), (600, 450), false);
    server.roundtrip(&mut client);
    menu.xdg.ack_configure(client.latest_configure(&menu.xdg));
    menu.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(geometry(&client, &submenu), (0, 0, 120, 80), "nested menu remains bounded after its parent acknowledges movement");
}

#[test]
fn explicit_reposition_keeps_token_and_does_not_require_reactive_flag() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    server.state.space.map_element(window.window.clone(), (600, 450), false);
    let menu = popup(&mut server, &mut client, &window.xdg, (10, 10), false, None);
    map_popup(&mut server, &mut client, &menu);
    let positioner = client.data.wm_base.as_ref().unwrap().create_positioner(&client.queue.handle(), ());
    positioner.set_size(120, 80);
    positioner.set_anchor_rect(290, 190, 10, 10);
    positioner.set_anchor(Anchor::BottomRight);
    positioner.set_gravity(Gravity::BottomRight);
    positioner.set_constraint_adjustment(ConstraintAdjustment::SlideX | ConstraintAdjustment::SlideY);
    menu.role.reposition(&positioner, 42);
    positioner.destroy();
    server.roundtrip(&mut client);
    assert!(client.data.popup_repositions.contains(&(menu.role.clone(), 42)));
    assert_eq!(geometry(&client, &menu), (80, 70, 120, 80));
}

#[test]
fn forged_popup_serial_cannot_take_keyboard_focus() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let menu = popup(&mut server, &mut client, &window.xdg, (10, 10), false, Some(0));
    assert!(client.data.dismissed_popups.contains(&menu.role));
    assert!(!server.state.seat.get_keyboard().unwrap().is_grabbed());
    assert_eq!(client.data.keyboard_focus, Some(window.surface));
}

#[test]
fn pointer_serial_from_another_window_of_the_same_client_cannot_authorize_popup() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let unrelated = server.window(&mut client, 300, 200);
    let focused = server.window(&mut client, 200, 100);
    let serial = server.pointer_press(&focused.server_surface, BTN_LEFT);
    let menu = popup(&mut server, &mut client, &unrelated.xdg, (10, 10), false, Some(serial.into()));
    assert!(client.data.dismissed_popups.contains(&menu.role));
    assert_eq!(client.data.keyboard_focus, Some(focused.surface));
    assert!(!server.state.seat.get_keyboard().unwrap().is_grabbed());
}

#[test]
fn invalid_popup_grab_does_not_leave_a_partial_keyboard_grab() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    let serial = server.pointer_press(&window.server_surface, BTN_LEFT);
    let menu = popup(&mut server, &mut client, &window.xdg, (10, 10), false, Some(u32::from(serial).wrapping_add(100)));
    assert!(client.data.dismissed_popups.contains(&menu.role));
    assert!(!server.state.seat.get_keyboard().unwrap().is_grabbed());
    assert_eq!(client.data.keyboard_focus, Some(window.surface));
}

#[test]
fn real_keyboard_press_can_authorize_a_popup_after_key_release() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    server.state.on_key(Keycode::new(38), KeyState::Pressed, 1);
    server.roundtrip(&mut client);
    let serial = client.data.keyboard_keys.last().unwrap().0;
    server.state.on_key(Keycode::new(38), KeyState::Released, 2);
    let menu = popup(&mut server, &mut client, &window.xdg, (10, 10), false, Some(serial));
    assert!(!client.data.dismissed_popups.contains(&menu.role));
    assert_eq!(client.data.keyboard_focus, Some(menu.surface));
    assert!(server.state.seat.get_keyboard().unwrap().is_grabbed());
}

#[test]
fn parent_minimization_dismisses_popup_and_restores_reachable_focus() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let next = server.window(&mut client, 200, 100);
    let parent = server.window(&mut client, 300, 200);
    let serial = server.pointer_press(&parent.server_surface, BTN_LEFT);
    let menu = popup(&mut server, &mut client, &parent.xdg, (10, 10), false, Some(serial.into()));
    map_popup(&mut server, &mut client, &menu);
    parent.toplevel.set_minimized();
    server.roundtrip(&mut client);
    assert!(client.data.dismissed_popups.contains(&menu.role));
    assert_eq!(client.data.keyboard_focus, Some(next.surface));
    assert!(!server.state.seat.get_keyboard().unwrap().is_grabbed());
    client.data.pointer_buttons.clear();
    server.pointer_release(BTN_LEFT);
    server.roundtrip(&mut client);
    assert!(client.data.pointer_buttons.is_empty(), "the held popup button must not release into a new target");
}

#[test]
fn destroying_last_popup_restores_focus_without_another_input_event() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 300, 200);
    let serial = server.pointer_press(&parent.server_surface, BTN_LEFT);
    let menu = popup(&mut server, &mut client, &parent.xdg, (10, 10), false, Some(serial.into()));
    map_popup(&mut server, &mut client, &menu);
    menu.role.destroy();
    menu.xdg.destroy();
    menu.surface.destroy();
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_focus, Some(parent.surface));
    assert!(!server.state.seat.get_keyboard().unwrap().is_grabbed());
}

#[test]
fn unmapping_last_popup_releases_focus_and_cannot_revive_the_grab() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 300, 200);
    let serial = server.pointer_press(&parent.server_surface, BTN_LEFT);
    let menu = popup(&mut server, &mut client, &parent.xdg, (10, 10), false, Some(serial.into()));
    map_popup(&mut server, &mut client, &menu);
    let configures = client.data.popup_configures.len();
    menu.surface.attach(None, 0, 0);
    menu.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_focus, Some(parent.surface));
    assert!(client.data.dismissed_popups.contains(&menu.role));
    assert!(!server.state.seat.get_keyboard().unwrap().is_grabbed());
    menu.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(client.data.popup_configures.len(), configures,
        "an invisible dismissed popup must not start another configure/grab cycle");
}

#[test]
fn unmapping_a_submenu_returns_focus_to_its_visible_parent_menu() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 300, 200);
    let serial = server.pointer_press(&parent.server_surface, BTN_LEFT);
    let menu = popup(&mut server, &mut client, &parent.xdg, (10, 10), false, Some(serial.into()));
    map_popup(&mut server, &mut client, &menu);
    let submenu = popup(&mut server, &mut client, &menu.xdg, (20, 20), false, Some(serial.into()));
    map_popup(&mut server, &mut client, &submenu);
    submenu.surface.attach(None, 0, 0);
    submenu.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_focus, Some(menu.surface));
    assert!(client.data.dismissed_popups.contains(&submenu.role));
    assert!(!client.data.dismissed_popups.contains(&menu.role));
    assert!(server.state.seat.get_keyboard().unwrap().is_grabbed());
}

#[test]
fn nested_popup_can_inherit_its_parents_valid_grab_serial() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let parent = server.window(&mut client, 300, 200);
    let serial = server.pointer_press(&parent.server_surface, BTN_LEFT);
    let menu = popup(&mut server, &mut client, &parent.xdg, (10, 10), false, Some(serial.into()));
    map_popup(&mut server, &mut client, &menu);
    let submenu = popup(&mut server, &mut client, &menu.xdg, (20, 20), false, Some(serial.into()));
    map_popup(&mut server, &mut client, &submenu);
    assert!(!client.data.dismissed_popups.contains(&submenu.role));
    assert_eq!(client.data.keyboard_focus, Some(submenu.surface.clone()));
    submenu.role.destroy();
    submenu.xdg.destroy();
    submenu.surface.destroy();
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_focus, Some(menu.surface));
}

#[test]
fn recreating_popup_role_on_the_same_surface_starts_a_fresh_lifecycle() {
    for unmap_first in [false, true] {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let parent = server.window(&mut client, 300, 200);
        let serial = server.pointer_press(&parent.server_surface, BTN_LEFT);
        let menu = popup(&mut server, &mut client, &parent.xdg, (10, 10), false, Some(serial.into()));
        map_popup(&mut server, &mut client, &menu);
        server.pointer_release(BTN_LEFT);
        if unmap_first {
            menu.surface.attach(None, 0, 0);
            menu.surface.commit();
            server.roundtrip(&mut client);
            assert!(client.data.dismissed_popups.contains(&menu.role));
        }
        // The role object can be replaced while retaining the same xdg_surface
        // and wl_surface. Only the old popup's lifecycle has ended.
        menu.role.destroy();
        server.roundtrip(&mut client);

        let serial = server.pointer_press(&parent.server_surface, BTN_LEFT);
        let qh = client.queue.handle();
        let positioner = client.data.wm_base.as_ref().unwrap().create_positioner(&qh, ());
        positioner.set_size(120, 80);
        positioner.set_anchor_rect(20, 20, 10, 10);
        positioner.set_anchor(Anchor::BottomRight);
        positioner.set_gravity(Gravity::BottomRight);
        let role = menu.xdg.get_popup(Some(&parent.xdg), &positioner, &qh, ());
        role.grab(client.data.seat.as_ref().unwrap(), serial.into());
        positioner.destroy();
        menu.surface.attach(None, 0, 0);
        menu.surface.commit();
        server.roundtrip(&mut client);

        assert!(client.data.popup_configures.iter().any(|(candidate, _)| candidate == &role),
            "a fresh popup role requires its initial configure after its predecessor ends");
        assert!(!client.data.dismissed_popups.contains(&role),
            "the new popup must not inherit mapped or denied state from the old role");
        let replacement = Popup { surface: menu.surface, xdg: menu.xdg, role };
        map_popup(&mut server, &mut client, &replacement);
        assert_eq!(client.data.keyboard_focus.as_ref(), Some(&replacement.surface));
        assert_eq!(smithay::desktop::PopupManager::popups_for_surface(&parent.server_surface).count(), 1);
        server.pointer_release(BTN_LEFT);
    }
}

fn rule_decoration_window(
    server: &mut TestServer, client: &mut crate::test_support::TestClient, app_id: &str, late_app_id: bool,
) -> (
    wayland_client::protocol::wl_surface::WlSurface,
    wayland_protocols::xdg::shell::client::xdg_surface::XdgSurface,
    wayland_protocols::xdg::decoration::zv1::client::zxdg_toplevel_decoration_v1::ZxdgToplevelDecorationV1,
) {
    use wayland_protocols::xdg::decoration::zv1::client::zxdg_toplevel_decoration_v1::Mode;
    let qh = client.queue.handle();
    let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = client.data.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    let decoration = client.data.decoration_manager.as_ref().unwrap().get_toplevel_decoration(&toplevel, &qh, ());
    decoration.set_mode(Mode::ClientSide);
    if !late_app_id {
        toplevel.set_app_id(app_id.into());
    }
    surface.commit();
    server.roundtrip(client);
    xdg.ack_configure(client.latest_configure(&xdg));
    if late_app_id {
        toplevel.set_app_id(app_id.into());
        server.roundtrip(client);
        xdg.ack_configure(client.latest_configure(&xdg));
    }
    let buffer = server.buffer(client, 200, 150);
    xdg.set_window_geometry(0, 0, 200, 150);
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, 200, 150);
    surface.commit();
    server.roundtrip(client);
    std::mem::forget(toplevel);
    std::mem::forget(buffer);
    (surface, xdg, decoration)
}

fn last_decoration_mode(
    client: &crate::test_support::TestClient,
    decoration: &wayland_protocols::xdg::decoration::zv1::client::zxdg_toplevel_decoration_v1::ZxdgToplevelDecorationV1,
) -> Option<wayland_client::WEnum<wayland_protocols::xdg::decoration::zv1::client::zxdg_toplevel_decoration_v1::Mode>> {
    client.data.decoration_configures.iter().rev().find(|(object, _)| object == decoration).map(|(_, mode)| *mode)
}

#[test]
fn window_rule_decoration_mode_overrides_global_and_follows_reload() {
    use crate::window_rules::{parse_window_rules, RawWindowRule};
    use wayland_client::WEnum;
    use wayland_protocols::xdg::decoration::zv1::client::zxdg_toplevel_decoration_v1::Mode;
    let rule = |mode: &str| parse_window_rules(vec![RawWindowRule {
        app_id: Some("kitty".into()), decoration_mode: Some(mode.into()), ..RawWindowRule::default()
    }]).unwrap();
    let mut server = TestServer::new();
    server.state.config.window_rules = rule("server");
    let mut client = server.connect();

    let (kitty_surface, kitty_xdg, kitty) = rule_decoration_window(&mut server, &mut client, "kitty", false);
    let (late_surface, _late_xdg, late) = rule_decoration_window(&mut server, &mut client, "kitty", true);
    let (other_surface, _other_xdg, other) = rule_decoration_window(&mut server, &mut client, "firefox", false);
    assert_eq!(last_decoration_mode(&client, &kitty), Some(WEnum::Value(Mode::ServerSide)));
    assert_eq!(last_decoration_mode(&client, &late), Some(WEnum::Value(Mode::ServerSide)),
        "an app_id that arrives after new_decoration must renegotiate");
    assert_eq!(last_decoration_mode(&client, &other), Some(WEnum::Value(Mode::ClientSide)));
    let ssd = |server: &TestServer, client: &crate::test_support::TestClient, surface| {
        let window = server.state.window_for_surface(&server.surface(client, surface)).unwrap();
        crate::ssd::window_has_ssd(&window, false)
    };
    assert!(ssd(&server, &client, &kitty_surface));
    assert!(ssd(&server, &client, &late_surface));
    assert!(!ssd(&server, &client, &other_surface));

    // Hot reload: dropping the rule returns kitty to the global client mode.
    server.state.config.window_rules = Vec::new();
    server.state.refresh_decoration_modes();
    server.roundtrip(&mut client);
    kitty_xdg.ack_configure(client.latest_configure(&kitty_xdg));
    kitty_surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(last_decoration_mode(&client, &kitty), Some(WEnum::Value(Mode::ClientSide)));
    assert!(!ssd(&server, &client, &kitty_surface));

    // Reverse direction: global server, rule forces client. firefox asked for
    // client-side decorations, so a plain server preference leaves it alone...
    server.state.config.appearance.decoration_mode = crate::focus_ring::DecorationPreference::Server;
    server.state.config.window_rules = rule("client");
    server.state.refresh_decoration_modes();
    server.roundtrip(&mut client);
    assert_eq!(last_decoration_mode(&client, &kitty), Some(WEnum::Value(Mode::ClientSide)));
    assert_eq!(last_decoration_mode(&client, &other), Some(WEnum::Value(Mode::ClientSide)));
    // ...and only a forced server mode overrides its request; the rule still wins for kitty.
    server.state.config.appearance.decoration_mode = crate::focus_ring::DecorationPreference::ForceServer;
    server.state.refresh_decoration_modes();
    server.roundtrip(&mut client);
    assert_eq!(last_decoration_mode(&client, &kitty), Some(WEnum::Value(Mode::ClientSide)));
    assert_eq!(last_decoration_mode(&client, &other), Some(WEnum::Value(Mode::ServerSide)));
}

/// Map a toplevel that owns an xdg-decoration object and optionally asks for a mode.
fn negotiated_decoration_window(
    server: &mut TestServer,
    client: &mut crate::test_support::TestClient,
    request: Option<wayland_protocols::xdg::decoration::zv1::client::zxdg_toplevel_decoration_v1::Mode>,
) -> (
    wayland_client::protocol::wl_surface::WlSurface,
    wayland_protocols::xdg::shell::client::xdg_surface::XdgSurface,
    wayland_protocols::xdg::decoration::zv1::client::zxdg_toplevel_decoration_v1::ZxdgToplevelDecorationV1,
) {
    let qh = client.queue.handle();
    let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = client.data.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    let decoration = client.data.decoration_manager.as_ref().unwrap().get_toplevel_decoration(&toplevel, &qh, ());
    if let Some(mode) = request {
        decoration.set_mode(mode);
    }
    surface.commit();
    server.roundtrip(client);
    xdg.ack_configure(client.latest_configure(&xdg));
    let buffer = server.buffer(client, 200, 150);
    xdg.set_window_geometry(0, 0, 200, 150);
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, 200, 150);
    surface.commit();
    server.roundtrip(client);
    std::mem::forget(toplevel);
    std::mem::forget(buffer);
    (surface, xdg, decoration)
}

fn surface_has_ssd(
    server: &TestServer,
    client: &crate::test_support::TestClient,
    surface: &wayland_client::protocol::wl_surface::WlSurface,
) -> bool {
    let window = server.state.window_for_surface(&server.surface(client, surface)).unwrap();
    crate::ssd::window_has_ssd(&window, false)
}

#[test]
fn client_decoration_request_wins_over_the_default_preference() {
    use crate::focus_ring::DecorationPreference;
    use wayland_client::WEnum;
    use wayland_protocols::xdg::decoration::zv1::client::zxdg_toplevel_decoration_v1::Mode;
    let mut server = TestServer::new();
    assert_eq!(server.state.config.appearance.decoration_mode, DecorationPreference::Client);
    let mut client = server.connect();

    // An app that does not draw its own frame asks for server-side decorations
    // and gets the Marshmallow titlebar under the default client preference.
    let (ssd_surface, _ssd_xdg, ssd) = negotiated_decoration_window(&mut server, &mut client, Some(Mode::ServerSide));
    assert_eq!(last_decoration_mode(&client, &ssd), Some(WEnum::Value(Mode::ServerSide)));
    assert!(surface_has_ssd(&server, &client, &ssd_surface));
    // Without a request the configured preference answers.
    let (quiet_surface, _quiet_xdg, quiet) = negotiated_decoration_window(&mut server, &mut client, None);
    assert_eq!(last_decoration_mode(&client, &quiet), Some(WEnum::Value(Mode::ClientSide)));
    assert!(!surface_has_ssd(&server, &client, &quiet_surface));

    // Under a server preference, an app that draws its own frame keeps it.
    server.state.config.appearance.decoration_mode = DecorationPreference::Server;
    let (csd_surface, _csd_xdg, csd) = negotiated_decoration_window(&mut server, &mut client, Some(Mode::ClientSide));
    assert_eq!(last_decoration_mode(&client, &csd), Some(WEnum::Value(Mode::ClientSide)));
    assert!(!surface_has_ssd(&server, &client, &csd_surface));
    // A live reload re-answers windows that never asked, but keeps the requests.
    server.state.refresh_decoration_modes();
    server.roundtrip(&mut client);
    assert_eq!(last_decoration_mode(&client, &quiet), Some(WEnum::Value(Mode::ServerSide)));
    assert_eq!(last_decoration_mode(&client, &ssd), Some(WEnum::Value(Mode::ServerSide)));
    assert_eq!(last_decoration_mode(&client, &csd), Some(WEnum::Value(Mode::ClientSide)));
}

#[test]
fn mapped_client_can_switch_decoration_mode_and_unset_returns_to_preference() {
    use wayland_client::WEnum;
    use wayland_protocols::xdg::decoration::zv1::client::zxdg_toplevel_decoration_v1::Mode;
    let mut server = TestServer::new();
    let mut client = server.connect();
    let (surface, xdg, decoration) = negotiated_decoration_window(&mut server, &mut client, Some(Mode::ClientSide));
    assert!(!surface_has_ssd(&server, &client, &surface));

    decoration.set_mode(Mode::ServerSide);
    server.roundtrip(&mut client);
    assert_eq!(last_decoration_mode(&client, &decoration), Some(WEnum::Value(Mode::ServerSide)));
    xdg.ack_configure(client.latest_configure(&xdg));
    surface.commit();
    server.roundtrip(&mut client);
    assert!(surface_has_ssd(&server, &client, &surface));

    // unset_mode hands the choice back to the compositor's preference (client).
    decoration.unset_mode();
    server.roundtrip(&mut client);
    assert_eq!(last_decoration_mode(&client, &decoration), Some(WEnum::Value(Mode::ClientSide)));
    xdg.ack_configure(client.latest_configure(&xdg));
    surface.commit();
    server.roundtrip(&mut client);
    assert!(!surface_has_ssd(&server, &client, &surface));
}

#[test]
fn forced_decoration_mode_overrides_requests_and_releasing_it_restores_them() {
    use crate::focus_ring::DecorationPreference;
    use wayland_client::WEnum;
    use wayland_protocols::xdg::decoration::zv1::client::zxdg_toplevel_decoration_v1::Mode;
    let mut server = TestServer::new();
    server.state.config.appearance.decoration_mode = DecorationPreference::ForceClient;
    let mut client = server.connect();
    let (surface, xdg, decoration) = negotiated_decoration_window(&mut server, &mut client, Some(Mode::ServerSide));
    assert_eq!(last_decoration_mode(&client, &decoration), Some(WEnum::Value(Mode::ClientSide)));
    assert!(!surface_has_ssd(&server, &client, &surface));

    // Dropping the force on reload honours the request the client made earlier.
    server.state.config.appearance.decoration_mode = DecorationPreference::Client;
    server.state.refresh_decoration_modes();
    server.roundtrip(&mut client);
    assert_eq!(last_decoration_mode(&client, &decoration), Some(WEnum::Value(Mode::ServerSide)));
    xdg.ack_configure(client.latest_configure(&xdg));
    surface.commit();
    server.roundtrip(&mut client);
    assert!(surface_has_ssd(&server, &client, &surface));
}
