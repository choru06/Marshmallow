// SPDX-License-Identifier: GPL-3.0-or-later

use super::*;
use crate::test_support::TestServer;
use smithay::output::{Mode, Scale};
use wayland_client::{protocol::wl_pointer, WEnum};

#[test]
fn overview_pointer_press_discards_previous_fractional_scroll() {
    use crate::overview::ScrollTarget;
    let mut server = TestServer::new();
    let mut client = server.connect();
    let _window = server.window(&mut client, 240, 160);
    server.state.toggle_overview();
    assert!(server.state.overview.is_some());
    let target = ScrollTarget::Selection;
    assert_eq!(server.state.overview_scroll.advance(target, false, 0.75, 10), 0);
    // A secondary press is consumed but does not select or close the gallery.
    // No wheel event is delivered during the press itself.
    server.state.on_pointer_button(0x111, ButtonState::Pressed, 20);
    server.state.on_pointer_button(0x111, ButtonState::Released, 21);
    assert!(server.state.overview.is_some());
    assert_eq!(server.state.overview_scroll.advance(target, false, 0.5, 30), 0);
    assert_eq!(server.state.overview_scroll.advance(target, false, 0.5, 40), 1);
}

#[test]
fn overview_cancels_snap_assist_pointer_pick_and_drains_its_release() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let candidate = server.window(&mut client, 240, 160);
    let anchor = server.window(&mut client, 240, 160);
    server.state.snap_window(&anchor.window, crate::wm::geometry::SnapSide::Left);
    server.state.next_snap_assist();
    server.state.on_pointer_motion((600.0, 300.0).into(), 1);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
    assert!(server.state.assist_pointer.active());

    server.state.run_action(Action::ToggleOverview);
    assert!(server.state.overview.is_some());
    assert!(server.state.snap_assist.is_none());
    assert!(!server.state.assist_pointer.active());
    assert!(server.state.assist_pointer.is_orphaned(BTN_LEFT));

    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 3);
    assert!(server.state.overview.is_some());
    assert!(!server.state.assist_pointer.is_orphaned(BTN_LEFT));
    assert!(!server.state.is_snapped(&candidate.window));
    server.state.close_overview();

    let location = server.state.space.element_location(&anchor.window).unwrap().to_f64();
    server.state.on_pointer_motion(location + Point::<f64, Logical>::from((50.0, 50.0)), 4);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 5);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 6);
    server.roundtrip(&mut client);
    assert_eq!(client.data.pointer_buttons.len(), 2, "the first desktop click must arrive as a pair");
}

#[test]
fn unplugged_pointer_cannot_commit_an_armed_overview_or_assist_action() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let candidate = server.window(&mut client, 240, 160);
    let anchor = server.window(&mut client, 240, 160);
    server.state.snap_window(&anchor.window, crate::wm::geometry::SnapSide::Left);
    server.state.next_snap_assist();
    server.state.on_pointer_motion((600.0, 300.0).into(), 1);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
    assert!(server.state.assist_pointer.active());
    server.state.release_removed_buttons(&[BTN_LEFT], 3);
    assert!(!server.state.assist_pointer.active());
    assert!(!server.state.is_snapped(&candidate.window));

    server.state.toggle_overview();
    let layout = server.state.overview.as_ref().unwrap().layout(server.state.output_geometry()).unwrap();
    let card = layout.cards[0].1;
    let point = card.loc.to_f64() + Point::<f64, Logical>::from((20.0, 20.0));
    server.state.on_pointer_motion(point, 4);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 5);
    assert!(server.state.overview_pointer_press.is_some());
    server.state.release_removed_buttons(&[BTN_LEFT], 6);
    assert!(server.state.overview.is_some());
    assert!(server.state.overview_buttons.is_empty());
}

#[test]
fn snap_assist_pointer_release_creates_a_group() {
    use crate::config::SnapGroupAction;

    let mut server = TestServer::new();
    let mut client = server.connect();
    let candidate = server.window(&mut client, 240, 160);
    let anchor = server.window(&mut client, 240, 160);
    server.state.snap_window(&anchor.window, crate::wm::geometry::SnapSide::Left);
    server.state.next_snap_assist();
    server.state.on_pointer_motion((600.0, 300.0).into(), 1);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
    assert!(!server.state.can_snap_group_action(SnapGroupAction::Minimize));
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 3);
    server.state.run_action(Action::SnapGroup(SnapGroupAction::Minimize));
    assert!(server.state.stack.is_minimized(&anchor.window));
    assert!(server.state.stack.is_minimized(&candidate.window));
}

#[test]
fn overview_lock_hides_entry_and_exit_previews_before_acknowledgment() {
    for exiting in [false, true] {
        let mut server = TestServer::new();
        let mut app = server.connect();
        let desktop = server.window(&mut app, 450, 320);
        let mut locker = server.connect();

        server.state.toggle_overview();
        assert!(server.state.overview.is_some());
        if exiting {
            server.state.cancel_overview_or_search();
            assert!(server.state.overview_exit.is_some());
        }
        let desktop_pixels = server.screenshot_pixels();
        assert!(
            desktop_pixels
                .chunks_exact(4)
                .filter(|p| *p == [255, 255, 255, 255])
                .count()
                > 2_000
        );

        let qh = locker.queue.handle();
        let lock = locker
            .data
            .lock_manager
            .as_ref()
            .expect("lock manager")
            .lock(&qh, ());
        server.roundtrip(&mut locker);
        server.roundtrip(&mut app);
        assert!(
            !locker.data.locked,
            "locked requires an actual secure frame"
        );
        assert!(server.state.overview.is_none() && server.state.overview_exit.is_none());
        assert!(app.data.keyboard_focus.is_none());
        let pixels = server.screenshot_pixels();
        assert!(!pixels.is_empty());
        assert!(pixels.chunks_exact(4).all(|p| p == [0, 0, 0, 255]));

        let surface = locker
            .data
            .compositor
            .as_ref()
            .expect("locker compositor")
            .create_surface(&qh, ());
        let role = lock.get_lock_surface(
            &surface,
            locker.data.output.as_ref().expect("output"),
            &qh,
            (),
        );
        server.roundtrip(&mut locker);
        let (_, serial, width, height) =
            locker.data.lock_configures.last().expect("lock configure");
        role.ack_configure(*serial);
        let buffer = server.buffer(&locker, *width as i32, *height as i32);
        surface.attach(Some(&buffer), 0, 0);
        surface.commit();
        server.roundtrip(&mut locker);
        server.state.render_frame();
        server.roundtrip(&mut locker);
        assert!(locker.data.locked);
        assert_eq!(locker.data.keyboard_focus.as_ref(), Some(&surface));
        let pixels = server.screenshot_pixels();
        assert!(!pixels.is_empty());
        assert!(pixels.chunks_exact(4).all(|p| p == [255, 255, 255, 255]));

        lock.unlock_and_destroy();
        server.roundtrip(&mut locker);
        server.roundtrip(&mut app);
        assert_eq!(app.data.keyboard_focus.as_ref(), Some(&desktop.surface));
    }
}

#[test]
fn host_focus_loss_discards_overview_press_without_selecting_or_leaking() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let _a = server.window(&mut client, 300, 200);
    let b = server.window(&mut client, 300, 200);
    server.state.toggle_overview();
    let layout = server.state.overview.as_ref().unwrap().layout(server.state.output_geometry()).unwrap();
    let card = layout.cards[0].1;
    server.state.on_pointer_motion((card.loc + Point::<i32, Logical>::from((card.size.w/2,card.size.h/2))).to_f64(), 1);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
    assert!(server.state.overview_pointer_press.is_some());
    server.state.recover_host_input(&[], &[BTN_LEFT], 3);
    assert!(server.state.overview.is_none());
    assert!(server.state.overview_buttons.is_empty());
    assert!(!server.state.discarded_overview_buttons.contains(&BTN_LEFT));
    assert_eq!(server.state.focused_window().as_ref(), Some(&b.window));
    server.roundtrip(&mut client);
    assert!(client.data.pointer_buttons.is_empty());
    let point = server.state.space.element_location(&b.window).unwrap() + Point::<i32, Logical>::from((50,50));
    server.state.on_pointer_motion(point.to_f64(), 4);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 5);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 6);
    server.roundtrip(&mut client);
    assert_eq!(client.data.pointer_buttons.len(), 2);
}

#[test]
fn host_focus_loss_cancels_snap_drop_and_releases_move_grab() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let w = server.window(&mut client, 300, 200);
    let point = server.state.space.element_location(&w.window).unwrap() + Point::<i32, Logical>::from((50,50));
    let logo = smithay::input::keyboard::Keycode::new(133);
    server.state.on_pointer_motion(point.to_f64(), 1);
    server.state.on_key(logo, KeyState::Pressed, 2);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 3);
    assert!(server.state.drag_snap.is_some());
    server.state.on_pointer_motion((790.0,300.0).into(), 4);
    assert!(server.state.snap_preview_rect().is_some());
    let before = server.state.space.element_location(&w.window);
    server.state.recover_host_input(&[logo], &[BTN_LEFT], 5);
    assert!(server.state.drag_snap.is_none());
    assert!(!server.state.is_snapped(&w.window));
    assert!(!server.state.seat.get_pointer().unwrap().is_grabbed());
    assert!(!server.state.seat.get_keyboard().unwrap().modifier_state().logo);
    server.state.on_pointer_motion((400.0,300.0).into(), 6);
    assert_eq!(server.state.space.element_location(&w.window), before);
    server.roundtrip(&mut client);
    assert!(client.data.pointer_buttons.is_empty());
}

#[test]
fn host_focus_loss_cancels_strip_reorder_but_an_ordinary_release_commits_it() {
    use smithay::input::keyboard::Keycode;
    for lost_focus in [false, true] {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let first = server.window(&mut client, 240, 160);
        let second = server.window(&mut client, 240, 160);
        server.state.config.strip_pointer_reorder = true;
        server.state.config.viewport_animation_ms = 0;
        server.state.toggle_strip();
        server.state.refresh_auto_layout();
        server.roundtrip(&mut client);
        let mut expected = server.state.stack.layout_candidates().unwrap();
        let start = server.state.space.element_geometry(&second.window).unwrap().loc.to_f64()
            + Point::from((50.0, 50.0));
        let target = server.state.space.element_geometry(&first.window).unwrap().loc.to_f64()
            + Point::from((25.0, 50.0));
        let keys = [Keycode::new(133), Keycode::new(50)]; // Super + Shift
        server.state.on_pointer_motion(start, 1);
        server.state.on_key(keys[0], KeyState::Pressed, 2);
        server.state.on_key(keys[1], KeyState::Pressed, 3);
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 4);
        server.state.on_pointer_motion(target, 5);
        assert!(server.state.strip_reorder_preview().unwrap().geometry.marker.is_some(),
            "the drag must have a valid drop target before focus is lost");

        if lost_focus {
            server.state.recover_host_input(&keys, &[BTN_LEFT], 6);
        } else {
            for key in keys { server.state.on_key(key, KeyState::Released, 6); }
            server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 7);
            expected.swap(0, 1);
        }
        assert_eq!(server.state.stack.layout_candidates().unwrap(), expected, "lost_focus={lost_focus}");
        assert!(server.state.strip_reorder_drag.is_none());
        assert!(server.state.compositor_cursor_override.is_none());
        assert!(!server.state.seat.get_pointer().unwrap().is_grabbed());
        assert!(server.state.seat.get_keyboard().unwrap().pressed_keys().is_empty());
        server.roundtrip(&mut client);
        assert!(client.data.pointer_buttons.is_empty(), "the grab owns both button edges");
    }
}

#[test]
fn host_focus_loss_delivers_balanced_release_to_ordinary_client_click() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let w = server.window(&mut client, 300, 200);
    let point = server.state.space.element_location(&w.window).unwrap() + Point::<i32, Logical>::from((50,50));
    server.state.on_pointer_motion(point.to_f64(), 1);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
    server.state.on_pointer_button(BTN_RIGHT, ButtonState::Pressed, 3);
    server.state.recover_host_input(&[], &[BTN_LEFT, BTN_RIGHT], 4);
    assert!(!server.state.seat.get_pointer().unwrap().is_grabbed());
    server.roundtrip(&mut client);
    assert_eq!(client.data.pointer_buttons.len(), 4);
    server.state.recover_host_input(&[], &[], 5);
    server.roundtrip(&mut client);
    assert_eq!(client.data.pointer_buttons.len(), 4);
}

#[test]
fn overview_output_relayout_discards_an_in_flight_card_press() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 450, 320);
    server.state.toggle_overview();
    let area = server.state.output_geometry();
    let layout = server
        .state
        .overview
        .as_ref()
        .expect("overview")
        .layout(area)
        .expect("layout");
    let card = layout.cards[0].1;
    let offset = Point::<i32, Logical>::from((card.size.w / 2, card.size.h / 2));
    let center = (card.loc + offset).to_f64();
    server.state.on_pointer_motion(center, 1);
    server
        .state
        .on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
    assert!(server.state.overview_pointer_press.is_some());

    server.state.output.change_current_state(
        Some(Mode {
            size: (900, 675).into(),
            refresh: 60_000,
        }),
        None,
        Some(Scale::Fractional(1.25)),
        None,
    );
    server.state.output_layout_changed();
    server.roundtrip(&mut client);
    assert!(server.state.overview.is_none() && server.state.overview_exit.is_none());
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&window.surface));

    let location = server
        .state
        .space
        .element_location(&window.window)
        .expect("window location");
    server.state.on_pointer_motion(
        (location + Point::<i32, Logical>::from((50, 50))).to_f64(),
        3,
    );
    server
        .state
        .on_pointer_button(BTN_LEFT, ButtonState::Released, 4);
    server.roundtrip(&mut client);
    assert!(
        client.data.pointer_buttons.is_empty(),
        "the desktop received an unmatched release"
    );

    server
        .state
        .on_pointer_button(BTN_LEFT, ButtonState::Pressed, 5);
    server
        .state
        .on_pointer_button(BTN_LEFT, ButtonState::Released, 6);
    server.roundtrip(&mut client);
    let states: Vec<_> = client
        .data
        .pointer_buttons
        .iter()
        .map(|(_, button, state)| (*button, *state))
        .collect();
    assert_eq!(
        states,
        [
            (BTN_LEFT, WEnum::Value(wl_pointer::ButtonState::Pressed)),
            (BTN_LEFT, WEnum::Value(wl_pointer::ButtonState::Released))
        ]
    );
}
