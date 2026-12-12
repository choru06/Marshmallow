// SPDX-License-Identifier: GPL-3.0-or-later

use super::*;
use crate::test_support::TestServer;
use smithay::input::keyboard::Keycode;

const ALT: u32 = 64; // KEY_LEFTALT + 8
const TAB: u32 = 23; // KEY_TAB + 8
const ESC: u32 = 9; // KEY_ESC + 8

fn press(server: &mut TestServer, key: u32, time: u32) {
    server.state.on_key(Keycode::new(key), KeyState::Pressed, time);
}

fn release(server: &mut TestServer, key: u32, time: u32) {
    server.state.on_key(Keycode::new(key), KeyState::Released, time);
}

fn tap(server: &mut TestServer, key: u32, time: u32) {
    press(server, key, time);
    release(server, key, time + 1);
}

#[test]
fn alt_tab_previews_previous_window_and_alt_release_commits() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 200, 150);
    let second = server.window(&mut client, 200, 150);
    let third = server.window(&mut client, 200, 150);
    assert_eq!(server.state.focused_window(), Some(third.window.clone()));

    press(&mut server, ALT, 1);
    press(&mut server, TAB, 2);
    release(&mut server, TAB, 3);
    let switcher = server.state.switcher.as_ref().expect("Alt+Tab opens the HUD");
    assert_eq!(switcher.entries.len(), 3);
    assert_eq!(switcher.selected_window(), Some(&second.window), "MRU second window is preselected");
    assert_eq!(server.state.focused_window(), Some(third.window.clone()), "focus is unchanged while previewing");

    tap(&mut server, TAB, 4);
    assert_eq!(server.state.switcher.as_ref().unwrap().selected_window(), Some(&first.window));

    release(&mut server, ALT, 6);
    assert!(server.state.switcher.is_none(), "releasing Alt closes the HUD");
    assert_eq!(server.state.focused_window(), Some(first.window.clone()));
    assert_eq!(server.state.stack.top_visible(), Some(&first.window), "committed window is raised");
}

#[test]
fn alt_shift_tab_reverse_selects_the_least_recent_window() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 200, 150);
    let _second = server.window(&mut client, 200, 150);
    let _third = server.window(&mut client, 200, 150);
    press(&mut server, ALT, 1);
    press(&mut server, 50, 2); // Shift_L
    press(&mut server, TAB, 3);
    assert_eq!(server.state.switcher.as_ref().and_then(|s| s.selected_window()), Some(&first.window));
}

#[test]
fn escape_cancels_the_switcher_without_changing_focus() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let _first = server.window(&mut client, 200, 150);
    let second = server.window(&mut client, 200, 150);
    press(&mut server, ALT, 1);
    tap(&mut server, TAB, 2);
    assert!(server.state.switcher.is_some());
    tap(&mut server, ESC, 4);
    assert!(server.state.switcher.is_none());
    release(&mut server, ALT, 6);
    assert_eq!(server.state.focused_window(), Some(second.window.clone()));
}

#[test]
fn return_confirms_and_arrow_keys_step_while_alt_stays_held() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 200, 150);
    let _second = server.window(&mut client, 200, 150);
    let _third = server.window(&mut client, 200, 150);
    press(&mut server, ALT, 1);
    tap(&mut server, TAB, 2);
    tap(&mut server, 114, 4); // Right
    assert_eq!(server.state.switcher.as_ref().unwrap().selected_window(), Some(&first.window));
    tap(&mut server, 36, 6); // Return
    assert!(server.state.switcher.is_none());
    assert_eq!(server.state.focused_window(), Some(first.window.clone()));
}

#[test]
fn alt_tab_can_return_to_a_minimized_window_and_unminimizes_it() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 200, 150);
    let second = server.window(&mut client, 200, 150);
    server.state.minimize(&first.window);
    assert!(server.state.stack.is_minimized(&first.window));
    assert_eq!(server.state.focused_window(), Some(second.window.clone()));
    press(&mut server, ALT, 1);
    tap(&mut server, TAB, 2);
    let switcher = server.state.switcher.as_ref().unwrap();
    assert!(switcher.entries[1].minimized);
    assert_eq!(switcher.selected_window(), Some(&first.window));
    release(&mut server, ALT, 4);
    assert!(!server.state.stack.is_minimized(&first.window));
    assert_eq!(server.state.focused_window(), Some(first.window.clone()));
}

#[test]
fn alt_tab_after_minimizing_every_window_restores_only_the_latest_and_delivers_keys() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let first = server.window(&mut app, 200, 150);
    let second = server.window(&mut app, 200, 150);
    server.state.minimize(&second.window);
    server.state.minimize(&first.window);
    assert!(server.state.focus.is_none());

    press(&mut server, ALT, 1);
    tap(&mut server, TAB, 2);
    let switcher = server.state.switcher.as_ref().expect("minimized windows remain reachable");
    assert_eq!(switcher.selected_window(), Some(&first.window));
    assert!(server.state.stack.top_visible().is_none(), "preview must not restore either window");
    release(&mut server, ALT, 4);
    tap(&mut server, 38, 5); // KEY_A + 8
    server.roundtrip(&mut app);
    assert_eq!(app.data.keyboard_focus.as_ref(), Some(&first.surface));
    assert_eq!(app.data.keyboard_keys.iter().map(|(_, key, _)| *key).collect::<Vec<_>>(), [30, 30]);
    assert!(server.state.stack.is_minimized(&second.window));
}

#[test]
fn alt_tab_after_show_desktop_can_cancel_step_and_survive_a_closing_selection() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 200, 150);
    let second = server.window(&mut client, 200, 150);
    let dialog = server.window_with_parent(&mut client, 120, 80, Some(&second.toplevel));
    server.state.toggle_desktop();

    press(&mut server, ALT, 1);
    press(&mut server, 50, 2); // Shift_L
    tap(&mut server, TAB, 3);
    let switcher = server.state.switcher.as_ref().expect("reverse from desktop");
    assert_eq!(switcher.entries.len(), 2, "dialogs have no separate card");
    assert_eq!(switcher.selected_window(), Some(&first.window));
    release(&mut server, 50, 5);
    tap(&mut server, ESC, 6);
    release(&mut server, ALT, 8);
    assert!(server.state.stack.top_visible().is_none());

    press(&mut server, ALT, 9);
    tap(&mut server, TAB, 10);
    tap(&mut server, TAB, 12);
    assert_eq!(server.state.switcher.as_ref().unwrap().selected_window(), Some(&first.window));
    server.state.remove_window(&first.window);
    release(&mut server, ALT, 14);
    assert_eq!(server.state.focused_window().as_ref(), Some(&second.window));
    assert!(server.state.stack.is_minimized(&dialog.window));
}

#[test]
fn cycle_with_alt_and_no_focus_starts_at_the_top_visible_window() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let _first = server.window(&mut client, 200, 150);
    let top = server.window(&mut client, 200, 150);
    let keyboard = server.state.seat.get_keyboard().unwrap();
    keyboard.set_focus(&mut server.state, None, SERIAL_COUNTER.next_serial());
    server.state.focus = None;

    press(&mut server, ALT, 1);
    server.state.run_action(Action::CycleWindows { reverse: false });
    assert_eq!(server.state.switcher.as_ref().and_then(|s| s.selected_window()), Some(&top.window));
    release(&mut server, ALT, 2);
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&top.surface));
}

#[test]
fn empty_workspace_does_not_consume_alt_tab_or_restore_another_workspaces_window() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let hidden = server.window(&mut client, 200, 150);
    server.state.minimize(&hidden.window);
    server.state.run_action(Action::CycleWindows { reverse: false });
    assert!(server.state.switcher.is_none());
    assert!(server.state.stack.is_minimized(&hidden.window));
    assert!(server.state.switch_workspace(2));
    press(&mut server, ALT, 1);
    press(&mut server, TAB, 2);
    assert!(!server.state.suppressed_keys.contains(&Keycode::new(TAB)));
    assert!(server.state.switcher.is_none());
    release(&mut server, TAB, 3);
    release(&mut server, ALT, 4);
    assert_eq!(server.state.stack.active_workspace(), 2);
    assert!(server.state.stack.is_minimized(&hidden.window));
}

#[test]
fn exclusive_keyboard_layer_cancels_the_preview_and_keeps_alt_tab() {
    use wayland_protocols_wlr::layer_shell::v1::client::{
        zwlr_layer_shell_v1::Layer, zwlr_layer_surface_v1::KeyboardInteractivity,
    };

    let mut server = TestServer::new();
    let mut app = server.connect();
    let hidden = server.window(&mut app, 200, 150);
    let _visible = server.window(&mut app, 200, 150);
    server.state.minimize(&hidden.window);
    press(&mut server, ALT, 1);
    tap(&mut server, TAB, 2);
    assert_eq!(server.state.switcher.as_ref().unwrap().selected_window(), Some(&hidden.window));

    let mut shell = server.connect();
    let qh = shell.queue.handle();
    let surface = shell.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let layer = shell.data.layer_shell.as_ref().unwrap().get_layer_surface(
        &surface, None, Layer::Overlay, "switcher-test".into(), &qh, (),
    );
    layer.set_size(200, 100);
    layer.set_keyboard_interactivity(KeyboardInteractivity::Exclusive);
    surface.commit();
    server.roundtrip(&mut shell);
    layer.ack_configure(shell.data.layer_configures.last().unwrap().1);
    let buffer = server.buffer(&shell, 200, 100);
    surface.attach(Some(&buffer), 0, 0);
    surface.commit();
    server.roundtrip(&mut shell);
    assert_eq!(shell.data.keyboard_focus.as_ref(), Some(&surface));
    assert!(server.state.switcher.is_none());
    tap(&mut server, TAB, 4);
    release(&mut server, ALT, 6);
    server.roundtrip(&mut shell);
    assert!(shell.data.keyboard_keys.iter().any(|(_, key, _)| *key == TAB - 8));
    assert!(server.state.stack.is_minimized(&hidden.window));
}

#[test]
fn closing_a_window_mid_switch_updates_or_closes_the_hud() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 200, 150);
    let _second = server.window(&mut client, 200, 150);
    press(&mut server, ALT, 1);
    tap(&mut server, TAB, 2);
    server.state.remove_window(&first.window);
    let switcher = server.state.switcher.as_ref().expect("one window remains");
    assert_eq!(switcher.entries.len(), 1);
    assert_eq!(switcher.selected, 0);
}

#[test]
fn ipc_style_cycle_without_modifiers_stays_immediate() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let first = server.window(&mut client, 200, 150);
    let _second = server.window(&mut client, 200, 150);
    server.state.run_action(Action::CycleWindows { reverse: false });
    assert!(server.state.switcher.is_none());
    assert_eq!(server.state.focused_window(), Some(first.window.clone()));
}

#[test]
fn overview_and_workspace_switch_cancel_the_switcher() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let _first = server.window(&mut client, 200, 150);
    let _second = server.window(&mut client, 200, 150);
    press(&mut server, ALT, 1);
    tap(&mut server, TAB, 2);
    assert!(server.state.switcher.is_some());
    server.state.toggle_overview();
    assert!(server.state.switcher.is_none());
    server.state.close_overview();
    tap(&mut server, TAB, 4);
    assert!(server.state.switcher.is_some());
    assert!(server.state.switch_workspace(2));
    assert!(server.state.switcher.is_none());
}

/// Pixels of the centered HUD panel region differ from the plain desktop.
fn hud_region_pixels(pixels: &[u8]) -> Vec<u8> {
    let (w, h) = (800usize, 600usize);
    let mut region = Vec::new();
    for y in (h / 2 - 40)..(h / 2 + 40) {
        region.extend_from_slice(&pixels[(y * w + 160) * 4..(y * w + 640) * 4]);
    }
    region
}

#[test]
fn hud_renders_over_the_desktop_and_lock_hides_it() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let _first = server.window(&mut client, 200, 150);
    let _second = server.window(&mut client, 200, 150);
    let plain = hud_region_pixels(&server.screenshot_pixels());
    press(&mut server, ALT, 1);
    tap(&mut server, TAB, 2);
    assert!(server.state.switcher.is_some());
    let with_hud = hud_region_pixels(&server.screenshot_pixels());
    assert_ne!(plain, with_hud, "the HUD is composited");
    // A cream panel pixel (#FCF8FC-ish, strongly lit) appears at its center row.
    assert!(with_hud.chunks_exact(4).any(|p| p[0] > 225 && p[1] > 215 && p[2] > 225 && p[3] == 255));

    let mut locker = server.connect();
    let qh = locker.queue.handle();
    let _lock = locker.data.lock_manager.as_ref().expect("lock manager").lock(&qh, ());
    server.roundtrip(&mut locker);
    assert!(server.state.lock.is_locked());
    assert!(server.state.switcher.is_none(), "locking cancels the switcher");
    let locked = server.screenshot_pixels();
    assert!(locked.chunks_exact(4).all(|p| p[..3] == [0, 0, 0]), "no HUD or desktop pixels on the lock screen");
}

#[test]
fn drag_snap_drop_preview_is_visible_only_while_a_candidate_is_active() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let w = server.window(&mut client, 300, 200);
    let point = server.state.space.element_location(&w.window).unwrap() + Point::<i32, Logical>::from((50, 50));
    let logo = Keycode::new(133);
    server.state.on_pointer_motion(point.to_f64(), 1);
    server.state.on_key(logo, KeyState::Pressed, 2);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 3);
    server.state.on_pointer_motion((790.0, 300.0).into(), 4);
    let target = server.state.snap_preview_rect().expect("snap candidate");
    let (_, rect) = server.state.drop_preview_scene().expect("preview scene").clone();
    assert_eq!(rect, target);
    // Sample inside the inset zone, well away from the dragged window.
    let probe = |pixels: &[u8]| {
        let (x, y) = ((target.loc.x + target.size.w / 2) as usize, (target.loc.y + target.size.h - 40) as usize);
        let i = (y * 800 + x) * 4;
        [pixels[i], pixels[i + 1], pixels[i + 2]]
    };
    let with_preview = probe(&server.screenshot_pixels());
    server.state.clear_drag_snap();
    assert!(server.state.drop_preview_scene().is_none());
    let without = probe(&server.screenshot_pixels());
    assert_ne!(with_preview, without, "preview tints the drop zone");
    // Translucent lavender glass: lighter and bluer than the bare desktop.
    assert!(with_preview[2] > without[2] || with_preview[0] > without[0]);
    assert!(with_preview[2] >= with_preview[1], "lavender leans blue over green: {with_preview:?}");
}

#[test]
fn overview_and_switcher_share_one_app_icon_cache() {
    let server = TestServer::new();
    assert!(std::rc::Rc::ptr_eq(&server.state.overview_paint.icons, &server.state.switcher_paint.icons),
        "an app shown in both is resolved and decoded once");
}
