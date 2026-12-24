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

/// The point the magnified view of the primary output is built around.
fn zoom_focal(server: &TestServer) -> (f64, f64) {
    let (_, focal) = server.state.zoom_scene_on(&server.state.output).expect("the primary output is magnified");
    (focal.x, focal.y)
}

/// The middle of `window`, and a place for the pointer in the corner of the
/// 800x600 screen away from it: at 400% the view from there cannot show it.
fn middle_and_far_corner(server: &TestServer, window: &smithay::desktop::Window) -> ((f64, f64), (f64, f64)) {
    let geometry = server.state.space.element_geometry(window).expect("mapped");
    let shown = geometry.intersection(server.state.output_geometry()).expect("on the screen");
    let middle = (f64::from(shown.loc.x) + f64::from(shown.size.w) / 2.0,
        f64::from(shown.loc.y) + f64::from(shown.size.h) / 2.0);
    let far = (if middle.0 > 400.0 { 1.0 } else { 798.0 }, if middle.1 > 300.0 { 1.0 } else { 598.0 });
    (middle, far)
}

/// Gives `window` the keyboard focus and lets the event loop finish its turn.
fn focus(server: &mut TestServer, window: &smithay::desktop::Window) {
    server.state.activate_window(window);
    server.state.refresh();
}

fn tap_a_key(server: &mut TestServer, time: u32) {
    server.state.on_key(38u32.into(), KeyState::Pressed, time);
    server.state.on_key(38u32.into(), KeyState::Released, time + 1);
}

fn nudge_pointer(server: &mut TestServer, time: u32) {
    let delta = (1.0, 0.0).into();
    server.state.on_relative_pointer_motion(RelativeMotionEvent { delta, delta_unaccel: delta, utime: 0 }, time);
}

#[test]
fn zoom_follows_the_keyboard_focus_to_a_window_out_of_view() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 300, 200);
    let second = server.window(&mut client, 300, 200);
    focus(&mut server, &second.window);
    server.state.zoom_factor = 4.0;
    let (middle, far) = middle_and_far_corner(&server, &first.window);
    move_to(&mut server, far.0, far.1, 1);
    assert_eq!(zoom_focal(&server), far, "the pointer leads the view");

    // No key was pressed: a focus change is not the keyboard's doing.
    focus(&mut server, &first.window);
    assert_eq!(zoom_focal(&server), far);
    focus(&mut server, &second.window);
    assert_eq!(zoom_focal(&server), far);

    tap_a_key(&mut server, 2);
    assert_eq!(zoom_focal(&server), far, "a key alone moves nothing");
    server.state.needs_redraw = false;
    focus(&mut server, &first.window);
    assert_eq!(zoom_focal(&server), middle, "the view goes to the window that took the keyboard");
    assert!(server.state.needs_redraw);

    // The pointer takes the view back the moment it moves.
    server.state.needs_redraw = false;
    nudge_pointer(&mut server, 4);
    assert_eq!(zoom_focal(&server), (far.0 + 1.0, far.1));
    assert!(server.state.needs_redraw);
    // And a focus change after that is the pointer's again.
    focus(&mut server, &second.window);
    assert_eq!(zoom_focal(&server), (far.0 + 1.0, far.1));
}

#[test]
fn zoom_stays_for_a_click_and_for_a_window_already_in_view() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 300, 200);
    let second = server.window(&mut client, 300, 200);
    focus(&mut server, &second.window);
    server.state.zoom_factor = 4.0;
    let (middle, far) = middle_and_far_corner(&server, &first.window);

    // A click ends the keyboard's lead before the focus it causes.
    move_to(&mut server, far.0, far.1, 1);
    tap_a_key(&mut server, 2);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 4);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 5);
    focus(&mut server, &first.window);
    assert_eq!(zoom_focal(&server), far);
    focus(&mut server, &second.window);

    // The pointer moved before the turn was over: the focus is its doing too.
    tap_a_key(&mut server, 20);
    server.state.activate_window(&first.window);
    nudge_pointer(&mut server, 22);
    server.state.refresh();
    assert_eq!(zoom_focal(&server), (far.0 + 1.0, far.1));
    focus(&mut server, &second.window);

    // The view already shows the middle of the window: nothing to move.
    let near = (middle.0 + 20.0, middle.1 + 20.0);
    move_to(&mut server, near.0, near.1, 6);
    tap_a_key(&mut server, 7);
    focus(&mut server, &first.window);
    assert_eq!(zoom_focal(&server), near);

    // At 100% nothing is remembered for later.
    server.state.zoom_factor = 1.0;
    move_to(&mut server, far.0, far.1, 9);
    tap_a_key(&mut server, 10);
    focus(&mut server, &second.window);
    focus(&mut server, &first.window);
    server.state.zoom_factor = 4.0;
    assert_eq!(zoom_focal(&server), far);
}

#[test]
fn zoom_reset_forgets_the_followed_place() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 300, 200);
    let second = server.window(&mut client, 300, 200);
    focus(&mut server, &second.window);
    server.state.zoom_factor = 4.0;
    let (middle, far) = middle_and_far_corner(&server, &first.window);
    move_to(&mut server, far.0, far.1, 1);
    tap_a_key(&mut server, 2);
    focus(&mut server, &first.window);
    assert_eq!(zoom_focal(&server), middle);

    // Zooming keeps looking at the same place.
    server.state.run_action(Action::ZoomOut);
    assert_eq!(server.state.zoom_factor, 3.75);
    assert_eq!(zoom_focal(&server), middle);
    // The lock screen is drawn at 100%, and the place is still there after it.
    server.state.lock = crate::state::LockState::Locked;
    assert!(server.state.zoom_scene_on(&server.state.output).is_none());
    server.state.lock = crate::state::LockState::Unlocked;
    assert_eq!(zoom_focal(&server), middle);

    server.state.run_action(Action::ZoomReset);
    assert_eq!(server.state.zoom_factor, 1.0);
    server.state.zoom_factor = 4.0;
    assert_eq!(zoom_focal(&server), far, "switched on again, the pointer leads");
}

#[test]
fn zoom_follows_the_caret_while_typing() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    focus(&mut server, &window.window);
    server.state.zoom_factor = 4.0;
    let geometry = server.state.space.element_geometry(&window.window).expect("mapped");
    let (_, far) = middle_and_far_corner(&server, &window.window);
    move_to(&mut server, far.0, far.1, 1);
    let caret = |x: i32| -> Rectangle<i32, Logical> { Rectangle::new((x, 30).into(), (2, 18).into()) };

    // While the pointer leads, where the caret is changes nothing.
    server.state.zoom_follow_caret(&window.server_surface, caret(40));
    assert_eq!(zoom_focal(&server), far);

    tap_a_key(&mut server, 2);
    server.state.needs_redraw = false;
    server.state.zoom_follow_caret(&window.server_surface, caret(40));
    let at = (f64::from(geometry.loc.x + 40) + 1.0, f64::from(geometry.loc.y + 30) + 9.0);
    assert_eq!(zoom_focal(&server), at, "the view goes to the text being typed");
    assert!(server.state.needs_redraw);
    // Typing on: the view stays with the caret.
    server.state.zoom_follow_caret(&window.server_surface, caret(49));
    assert_eq!(zoom_focal(&server), (at.0 + 9.0, at.1));

    // A caret no display shows is not a place to look at, and neither is
    // the empty rectangle some clients send before they have a caret.
    server.state.zoom_follow_caret(&window.server_surface, caret(100_000));
    assert_eq!(zoom_focal(&server), (at.0 + 9.0, at.1));
    server.state.zoom_follow_caret(&window.server_surface, Rectangle::new((0, 0).into(), (0, 0).into()));
    assert_eq!(zoom_focal(&server), (at.0 + 9.0, at.1));

    nudge_pointer(&mut server, 4);
    assert_eq!(zoom_focal(&server), (far.0 + 1.0, far.1), "the pointer takes the view back");
    server.state.zoom_follow_caret(&window.server_surface, caret(58));
    assert_eq!(zoom_focal(&server), (far.0 + 1.0, far.1));
}

#[test]
fn zoom_follows_the_keyboard_focus_to_another_output() {
    let mut server = TestServer::new();
    let extra = crate::backend::headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)])
        .expect("second output");
    server.state.add_extra_outputs(extra);
    let primary = server.state.output.clone();
    let second = server.state.extra_outputs[0].output.clone();
    let place = server.state.space.output_geometry(&second).expect("second output geometry");
    let mut client = server.connect();
    let window = server.window(&mut client, 300, 200);
    // Put the window on the second display, well inside it.
    server.state.space.map_element(window.window.clone(), (place.loc.x + 100, place.loc.y + 100), false);
    let geometry = server.state.space.element_geometry(&window.window).expect("mapped");
    assert_eq!(place.intersection(geometry), Some(geometry), "all of the window is on the second display");

    server.state.zoom_factor = 4.0;
    move_to(&mut server, 10.0, 10.0, 1);
    assert!(server.state.zoom_scene_on(&primary).is_some());
    assert!(server.state.zoom_scene_on(&second).is_none());

    tap_a_key(&mut server, 2);
    server.state.zoom_follow_focus(&window.server_surface);
    let (factor, focal) = server.state.zoom_scene_on(&second).expect("the magnifier moved with the keyboard");
    assert_eq!(factor, 4.0);
    assert_eq!((focal.x, focal.y), (f64::from(geometry.loc.x) + f64::from(geometry.size.w) / 2.0,
        f64::from(geometry.loc.y) + f64::from(geometry.size.h) / 2.0));
    assert!(server.state.zoom_scene_on(&primary).is_none(), "the display left behind is back at 100%");

    // Moving the pointer brings it back to the pointer's display.
    nudge_pointer(&mut server, 4);
    assert!(server.state.zoom_scene_on(&primary).is_some());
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
