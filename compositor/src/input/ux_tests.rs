// SPDX-License-Identifier: GPL-3.0-or-later
//! Hot corner and accessibility zoom behaviour through the real input path.

use super::*;
use crate::test_support::TestServer;

fn move_to(server: &mut TestServer, x: f64, y: f64, time: u32) {
    server.state.on_pointer_motion((x, y).into(), time);
}

/// Leave the corner far enough to re-arm, then enter it again.
fn enter_corner(server: &mut TestServer, time: u32) {
    move_to(server, 200.0, 200.0, time);
    move_to(server, 0.0, 0.0, time + 1);
}

fn expire_cooldown(server: &mut TestServer) {
    server.state.hot_corner = crate::hot_corner::HotCorner::default();
}

#[test]
fn hot_corner_toggles_overview_on_entry_and_cooldown_blocks_a_bounce() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let _window = server.window(&mut client, 240, 160);
    assert!(server.state.config.hot_corner_overview, "enabled by default");
    enter_corner(&mut server, 10);
    assert!(server.state.overview.is_some(), "entering the corner opens the overview");
    server.state.close_overview();
    // A bounce inside the cooldown is swallowed, even after a full excursion.
    enter_corner(&mut server, 30);
    assert!(server.state.overview.is_none(), "cooldown blocks the immediate re-trigger");
    // Parked in the corner never repeats; a fresh excursion after the cooldown fires.
    std::thread::sleep(crate::hot_corner::COOLDOWN + std::time::Duration::from_millis(50));
    enter_corner(&mut server, 50);
    assert!(server.state.overview.is_some());
}

#[test]
fn hot_corner_requires_entry_from_outside_and_a_clear_rearm_distance() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let _window = server.window(&mut client, 240, 160);
    move_to(&mut server, 0.0, 0.0, 1);
    assert!(server.state.overview.is_none(), "starting in the corner does not fire");
    move_to(&mut server, 10.0, 10.0, 2);
    move_to(&mut server, 0.0, 0.0, 3);
    assert!(server.state.overview.is_none(), "10px away is not outside the corner zone");
    move_to(&mut server, 5.0, 0.0, 4);
    assert!(server.state.overview.is_none(), "5px is outside the 4px trigger zone");
    move_to(&mut server, 30.0, 3.0, 5);
    move_to(&mut server, 4.0, 4.0, 6);
    assert!(server.state.overview.is_some(), "re-armed beyond 24px, entry within 4px fires");
}

#[test]
fn hot_corner_is_suppressed_by_config_lock_grab_buttons_switcher_and_fullscreen() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 240, 160);

    server.state.config.hot_corner_overview = false;
    enter_corner(&mut server, 1);
    assert!(server.state.overview.is_none(), "disabled by config");
    server.state.config.hot_corner_overview = true;

    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 5);
    enter_corner(&mut server, 10);
    assert!(server.state.overview.is_none(), "a held pointer button suppresses the corner");
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 20);
    server.state.overview = None;

    server.state.set_fullscreen(&window.window, true);
    expire_cooldown(&mut server);
    enter_corner(&mut server, 30);
    assert!(server.state.overview.is_none(), "a fullscreen window is never interrupted");
    server.state.set_fullscreen(&window.window, false);
    // Leaving fullscreen disarmed the corner; it needs a fresh excursion.
    expire_cooldown(&mut server);
    enter_corner(&mut server, 40);
    assert!(server.state.overview.is_some(), "fires again once fullscreen is gone");
    server.state.close_overview();

    server.state.lock = crate::state::LockState::Locked;
    expire_cooldown(&mut server);
    enter_corner(&mut server, 50);
    assert!(server.state.overview.is_none(), "the lock screen disables the corner");
}

#[test]
fn zoom_actions_clamp_report_osd_and_reset() {
    let mut server = TestServer::new();
    assert_eq!(server.state.zoom_factor, 1.0);
    server.state.run_action(Action::ZoomIn);
    assert_eq!(server.state.zoom_factor, 1.25);
    assert_eq!(server.state.osd.as_ref().map(|osd| osd.kind.label()), Some("Zoom 125%".to_owned()));
    server.state.run_action(Action::ZoomIn);
    assert_eq!(server.state.osd.as_ref().map(|osd| osd.kind.label()), Some("Zoom 150%".to_owned()));
    for _ in 0..40 { server.state.run_action(Action::ZoomIn); }
    assert_eq!(server.state.zoom_factor, 4.0, "clamped at 4x");
    assert_eq!(server.state.osd.as_ref().map(|osd| osd.kind.label()), Some("Zoom 400%".to_owned()));
    server.state.run_action(Action::ZoomOut);
    assert_eq!(server.state.zoom_factor, 3.75);
    server.state.run_action(Action::ZoomReset);
    assert_eq!(server.state.zoom_factor, 1.0);
    assert_eq!(server.state.osd.as_ref().map(|osd| osd.kind.label()), Some("Zoom 100%".to_owned()));
    for _ in 0..8 { server.state.run_action(Action::ZoomOut); }
    assert_eq!(server.state.zoom_factor, 1.0, "never below 100%");
}

#[test]
fn zoom_scene_follows_the_pointer_and_lock_bypasses_it() {
    let mut server = TestServer::new();
    assert!(server.state.zoom_scene_on(&server.state.output).is_none(), "100% draws the plain scene");
    server.state.run_action(Action::ZoomIn);
    server.state.run_action(Action::ZoomIn);
    move_to(&mut server, 321.0, 123.0, 1);
    let (factor, pointer) = server.state.zoom_scene_on(&server.state.output).expect("zoomed");
    assert_eq!((factor, pointer.x, pointer.y), (1.5, 321.0, 123.0));
    assert!(server.state.needs_redraw);

    server.state.lock = crate::state::LockState::Locked;
    assert!(server.state.zoom_scene_on(&server.state.output).is_none(), "the lock screen is drawn at 100%");
    server.state.run_action(Action::ZoomIn);
    assert_eq!(server.state.zoom_factor, 1.5, "zoom keys are inert while locked");
    server.state.lock = crate::state::LockState::Unlocked;
    assert!(server.state.zoom_scene_on(&server.state.output).is_some(), "zoom resumes after unlock");
}

#[test]
fn zoom_follows_the_pointer_to_another_output() {
    let mut server = TestServer::new();
    let extra = crate::backend::headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)])
        .expect("second output");
    server.state.add_extra_outputs(extra);
    let primary = server.state.output.clone();
    let second = server.state.extra_outputs[0].output.clone();
    server.state.run_action(Action::ZoomIn);
    server.state.run_action(Action::ZoomIn);
    move_to(&mut server, 321.0, 123.0, 1);
    assert_eq!(server.state.zoom_scene_on(&primary).map(|(factor, _)| factor), Some(1.5));
    assert!(server.state.zoom_scene_on(&second).is_none(), "only the pointer's output is magnified");

    server.state.needs_redraw = false;
    move_to(&mut server, 1000.0, 200.0, 2);
    let (factor, pointer) = server.state.zoom_scene_on(&second).expect("the zoom moves with the pointer");
    assert_eq!((factor, pointer.x, pointer.y), (1.5, 1000.0, 200.0));
    assert!(server.state.zoom_scene_on(&primary).is_none(), "the output left behind is back at 100%");
    assert!(server.state.needs_redraw, "both outputs repaint when the pointer crosses");

    server.state.run_action(Action::ZoomIn);
    assert_eq!(server.state.zoom_scene_on(&second).map(|(factor, _)| factor), Some(1.75),
        "zoom keys change the output under the pointer");
    server.state.lock = crate::state::LockState::Locked;
    assert!(server.state.zoom_scene_on(&second).is_none(), "every lock screen is drawn at 100%");
    server.state.lock = crate::state::LockState::Unlocked;
    move_to(&mut server, 10.0, 10.0, 3);
    assert_eq!(server.state.zoom_scene_on(&primary).map(|(factor, _)| factor), Some(1.75),
        "one zoom level travels back with the pointer");
    assert!(server.state.zoom_scene_on(&second).is_none());
}

#[test]
fn zoom_disables_hardware_cursor_and_direct_scanout() {
    use crate::drm_probe::scanout::{direct_scanout_blocker, Blocker, SceneFacts};
    let facts = SceneFacts { zoomed: true, ..Default::default() };
    assert_eq!(direct_scanout_blocker(&facts, None, (1920, 1080), &[]), Some(Blocker::Zoomed));
    let mut server = TestServer::new();
    server.state.run_action(Action::ZoomIn);
    // Headless has no cursor plane; the zoom input to the planner is the same flag.
    assert!(!server.state.drive_hw_cursor(0));
    assert!(crate::zoom::is_zoomed(server.state.zoom_factor));
}

#[test]
fn opening_windows_are_instant_without_window_animation() {
    let mut server = TestServer::new();
    server.state.config.window_animation_ms = 0;
    let mut client = server.connect();
    let _window = server.window(&mut client, 240, 160);
    assert!(server.state.window_fade_scene().entering.is_empty(), "reduced motion opens windows instantly");
}
