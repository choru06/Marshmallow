// SPDX-License-Identifier: GPL-3.0-or-later

use std::time::{Duration, Instant};

use smithay::{backend::input::KeyState, input::keyboard::Keycode, reexports::wayland_server::Resource};
use wayland_client::{protocol::{wl_pointer, wl_surface::WlSurface}, Proxy};
use wayland_protocols::{
    ext::session_lock::v1::client::{
        ext_session_lock_surface_v1::ExtSessionLockSurfaceV1, ext_session_lock_v1::ExtSessionLockV1,
    },
    xdg::shell::client::xdg_popup::XdgPopup,
};

use crate::test_support::{TestClient, TestServer, TestWindow};

const BTN_LEFT: u32 = 0x110;

#[test]
fn session_lock_clears_desktop_cursor_override_and_keeps_locker_request() {
    use smithay::input::{pointer::{CursorIcon, CursorImageStatus}, SeatHandler};
    let mut server = TestServer::new();
    let mut locker = server.connect();
    server.state.compositor_cursor_override = Some(CursorIcon::Grabbing);
    let _lock = lock(&mut server, &mut locker);
    assert_eq!(server.state.compositor_cursor_override, None);
    // Even a stale desktop override cannot override a locker's cursor.
    server.state.compositor_cursor_override = Some(CursorIcon::ColResize);
    let seat = server.state.seat.clone();
    server.state.cursor_image(&seat, CursorImageStatus::Named(CursorIcon::Text));
    assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::Text));
}

fn lock(server: &mut TestServer, locker: &mut TestClient) -> ExtSessionLockV1 {
    let lock = locker
        .data
        .lock_manager
        .as_ref()
        .unwrap()
        .lock(&locker.queue.handle(), ());
    server.roundtrip(locker);
    server.state.render_frame();
    for index in 0..server.state.extra_outputs.len() {
        server.state.render_virtual(index);
    }
    server.roundtrip(locker);
    assert!(locker.data.locked);
    lock
}

fn two_output_lock(server: &mut TestServer) -> (TestClient, ExtSessionLockV1) {
    let outputs = crate::backend::headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)]).unwrap();
    server.state.add_extra_outputs(outputs);
    let mut locker = server.connect();
    let lock = lock(server, &mut locker);
    (locker, lock)
}

fn request_lock_surface(
    server: &mut TestServer,
    locker: &mut TestClient,
    lock: &ExtSessionLockV1,
    output: usize,
) -> (WlSurface, ExtSessionLockSurfaceV1) {
    let qh = locker.queue.handle();
    let surface = locker
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_surface(&qh, ());
    let role = lock.get_lock_surface(&surface, &locker.data.outputs[output], &qh, ());
    server.roundtrip(locker);
    (surface, role)
}

fn commit_lock_surface(
    server: &mut TestServer,
    locker: &mut TestClient,
    surface: &WlSurface,
    role: &ExtSessionLockSurfaceV1,
) {
    let (_, serial, width, height) = *locker.data.lock_configures.iter().rev()
        .find(|(configured, ..)| configured == role).expect("lock surface configure");
    role.ack_configure(serial);
    let buffer = server.buffer(locker, width as i32, height as i32);
    surface.attach(Some(&buffer), 0, 0);
    surface.commit();
    server.roundtrip(locker);
}

fn map_lock_surface(
    server: &mut TestServer,
    locker: &mut TestClient,
    lock: &ExtSessionLockV1,
) -> (WlSurface, ExtSessionLockSurfaceV1) {
    let (surface, role) = request_lock_surface(server, locker, lock, 0);
    commit_lock_surface(server, locker, &surface, &role);
    assert_eq!(locker.data.keyboard_focus.as_ref(), Some(&surface));
    (surface, role)
}

fn assert_lock_focus(server: &TestServer, locker: &TestClient, expected: Option<&WlSurface>) {
    assert!(server.state.lock.is_locked());
    let keyboard = server.state.seat.get_keyboard().unwrap();
    assert_eq!(keyboard.current_focus(), expected.map(|surface| server.surface(locker, surface)));
    assert_eq!(locker.data.keyboard_focus.as_ref(), expected);
}

fn type_key(server: &mut TestServer, locker: &mut TestClient) {
    server.state.on_key(Keycode::new(38), KeyState::Pressed, 4);
    server.state.on_key(Keycode::new(38), KeyState::Released, 5);
    server.roundtrip(locker);
}

#[test]
fn lock_surface_scale_uses_its_output_before_first_buffer_and_after_resize() {
    use smithay::output::Scale;
    let mut server = TestServer::new();
    let (mut locker, lock) = two_output_lock(&mut server);
    let second = server.state.extra_outputs[0].output.clone();
    second.change_current_state(None, None, Some(Scale::Fractional(1.25)), None);
    let (root, _role) = request_lock_surface(&mut server, &mut locker, &lock, 1);
    let _scale = locker.watch_scale(&root);
    server.roundtrip(&mut locker);
    assert_eq!(locker.last_scale(&root), Some(150));
    second.change_current_state(None, None, Some(Scale::Integer(2)), None);
    server.state.output_layout_changed();
    server.roundtrip(&mut locker);
    assert_eq!(locker.last_scale(&root), Some(240));
    assert_eq!(locker.data.lock_configures.last().unwrap().2, 320);
    assert_lock_focus(&server, &locker, None);
}

#[test]
fn hidden_primary_receives_no_keys_until_it_returns() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let _window = server.window(&mut app, 300, 200);
    let (mut locker, lock) = two_output_lock(&mut server);
    let (primary, _role) = map_lock_surface(&mut server, &mut locker, &lock);

    server.state.primary_display_lost();
    type_key(&mut server, &mut locker);
    server.roundtrip(&mut app);
    assert!(locker.data.keyboard_keys.is_empty(), "keys reached a hidden primary");
    assert!(app.data.keyboard_keys.is_empty());
    assert!(app.data.keyboard_focus.is_none());
    assert_lock_focus(&server, &locker, None);

    server.state.primary_display_returned();
    type_key(&mut server, &mut locker);
    assert_lock_focus(&server, &locker, Some(&primary));
    assert_eq!(locker.data.keyboard_keys.len(), 2);
}

#[test]
fn hidden_secondary_cannot_be_the_fallback_for_a_black_primary() {
    let mut server = TestServer::new();
    let (mut locker, lock) = two_output_lock(&mut server);
    let (secondary, role) = request_lock_surface(&mut server, &mut locker, &lock, 1);
    commit_lock_surface(&mut server, &mut locker, &secondary, &role);
    assert_lock_focus(&server, &locker, Some(&secondary));

    let output = server.state.extra_outputs[0].output.clone();
    server.state.take_output_out_of_layout(&output);
    server.state.output_layout_changed();
    type_key(&mut server, &mut locker);
    assert!(locker.data.keyboard_keys.is_empty(), "keys reached a hidden secondary");
    assert_lock_focus(&server, &locker, None);

    server.state.return_output_to_layout(&output);
    server.state.output_layout_changed();
    server.roundtrip(&mut locker);
    assert_lock_focus(&server, &locker, Some(&secondary));
}

#[test]
fn lock_on_an_already_disabled_secondary_is_ready_when_it_returns() {
    let mut server = TestServer::new();
    let (mut locker, lock) = two_output_lock(&mut server);
    let output = server.state.extra_outputs[0].output.clone();
    server.state.take_output_out_of_layout(&output);
    server.state.output_layout_changed();
    let (secondary, role) = request_lock_surface(&mut server, &mut locker, &lock, 1);
    commit_lock_surface(&mut server, &mut locker, &secondary, &role);
    assert_lock_focus(&server, &locker, None);
    server.state.return_output_to_layout(&output);
    server.state.output_layout_changed();
    server.roundtrip(&mut locker);
    assert_lock_focus(&server, &locker, Some(&secondary));
}

#[test]
fn unmapping_the_lock_role_transfers_keys_before_wl_surface_is_destroyed() {
    let mut server = TestServer::new();
    let (mut locker, lock) = two_output_lock(&mut server);
    let (primary, primary_role) = map_lock_surface(&mut server, &mut locker, &lock);
    let (secondary, role) = request_lock_surface(&mut server, &mut locker, &lock, 1);
    commit_lock_surface(&mut server, &mut locker, &secondary, &role);
    assert_lock_focus(&server, &locker, Some(&primary));

    primary_role.destroy();
    server.roundtrip(&mut locker);
    assert_lock_focus(&server, &locker, Some(&secondary));
    type_key(&mut server, &mut locker);
    assert_eq!(locker.data.keyboard_keys.len(), 2);
    assert!(server.screenshot_pixels().chunks_exact(4).all(|pixel| pixel == [0, 0, 0, 255]));
}

#[test]
fn pending_lock_surface_cannot_receive_pointer_input_before_its_first_buffer() {
    let mut server = TestServer::new();
    let (mut locker, lock) = two_output_lock(&mut server);
    let (secondary, role) = request_lock_surface(&mut server, &mut locker, &lock, 1);
    let point = (900.0, 90.0).into();
    assert!(server.state.hit_test(point).is_none());
    commit_lock_surface(&mut server, &mut locker, &secondary, &role);
    assert_eq!(server.state.hit_test(point).unwrap().1, server.surface(&locker, &secondary));
    role.destroy();
    server.roundtrip(&mut locker);
    assert!(server.state.hit_test(point).is_none());
}

#[test]
fn lock_waits_for_a_visible_buffer_and_keeps_focus_when_the_hidden_surface_dies() {
    let mut server = TestServer::new();
    let (mut locker, lock) = two_output_lock(&mut server);
    let (primary, primary_role) = map_lock_surface(&mut server, &mut locker, &lock);
    let (secondary, role) = request_lock_surface(&mut server, &mut locker, &lock, 1);
    server.state.primary_display_lost();
    type_key(&mut server, &mut locker);
    assert!(locker.data.keyboard_keys.is_empty(), "the secondary has not committed a buffer");
    assert_lock_focus(&server, &locker, None);

    commit_lock_surface(&mut server, &mut locker, &secondary, &role);
    assert_lock_focus(&server, &locker, Some(&secondary));
    primary_role.destroy();
    primary.destroy();
    server.roundtrip(&mut locker);
    assert_lock_focus(&server, &locker, Some(&secondary));
    type_key(&mut server, &mut locker);
    assert_eq!(locker.data.keyboard_keys.len(), 2);
}

#[test]
fn lock_transfers_to_the_remaining_output_and_drops_focus_on_last_unplug() {
    let mut server = TestServer::new();
    let (mut locker, lock) = two_output_lock(&mut server);
    let (primary, _role) = map_lock_surface(&mut server, &mut locker, &lock);
    let (secondary, role) = request_lock_surface(&mut server, &mut locker, &lock, 1);
    commit_lock_surface(&mut server, &mut locker, &secondary, &role);
    assert_lock_focus(&server, &locker, Some(&primary));

    server.state.primary_display_lost();
    server.roundtrip(&mut locker);
    assert_lock_focus(&server, &locker, Some(&secondary));
    server.state.retire_extra_output(0);
    type_key(&mut server, &mut locker);
    assert!(locker.data.keyboard_keys.is_empty(), "keys reached an unplugged output");
    assert_lock_focus(&server, &locker, None);
}

#[test]
fn disabled_primary_lock_configure_uses_its_own_rotated_logical_size() {
    let mut server = TestServer::new();
    let (mut locker, lock) = two_output_lock(&mut server);
    server.state.primary_display_lost();
    server.state.output.change_current_state(
        None, Some(smithay::utils::Transform::_90), Some(smithay::output::Scale::Integer(2)), None,
    );
    let (_primary, role) = request_lock_surface(&mut server, &mut locker, &lock, 0);
    let (configured, _, width, height) = locker.data.lock_configures.last().unwrap();
    assert_eq!(configured, &role);
    assert_eq!((*width, *height), (300, 400));
    assert_lock_focus(&server, &locker, None);
}

fn request_popup(
    server: &mut TestServer,
    app: &mut TestClient,
    window: &TestWindow,
    serial: u32,
) -> XdgPopup {
    let qh = app.queue.handle();
    let wm_base = app.data.wm_base.as_ref().unwrap();
    let positioner = wm_base.create_positioner(&qh, ());
    positioner.set_size(60, 40);
    positioner.set_anchor_rect(0, 0, 10, 10);
    let surface = app
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_surface(&qh, ());
    let xdg = wm_base.get_xdg_surface(&surface, &qh, ());
    let popup = xdg.get_popup(Some(&window.xdg), &positioner, &qh, ());
    popup.grab(app.data.seat.as_ref().unwrap(), serial);
    positioner.destroy();
    server.roundtrip(app);
    popup
}

#[test]
fn session_lock_cancels_popup_grab_and_drains_held_button() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = server.window(&mut app, 300, 200);
    let serial = server.pointer_press(&window.server_surface, BTN_LEFT);
    let popup = request_popup(&mut server, &mut app, &window, serial.into());
    let keyboard = server.state.seat.get_keyboard().unwrap();
    assert!(keyboard.is_grabbed(), "the desktop popup held the keyboard");

    let mut locker = server.connect();
    let lock = lock(&mut server, &mut locker);
    assert!(
        !keyboard.is_grabbed(),
        "the lock must revoke the popup grab"
    );
    let (surface, _role) = map_lock_surface(&mut server, &mut locker, &lock);
    server.roundtrip(&mut app);
    assert!(app.data.keyboard_focus.is_none());
    assert!(app.data.dismissed_popups.contains(&popup));

    app.data.pointer_buttons.clear();
    locker.data.pointer_buttons.clear();
    server.pointer_release(BTN_LEFT);
    server.roundtrip(&mut app);
    server.roundtrip(&mut locker);
    assert!(app.data.pointer_buttons.is_empty());
    assert!(locker.data.pointer_buttons.is_empty());
    assert_eq!(locker.data.keyboard_focus.as_ref(), Some(&surface));

    let delayed = request_popup(&mut server, &mut app, &window, serial.into());
    assert!(app.data.dismissed_popups.contains(&delayed));
    assert!(!keyboard.is_grabbed());

    lock.unlock_and_destroy();
    server.roundtrip(&mut locker);
    server.roundtrip(&mut app);
    assert_eq!(app.data.keyboard_focus.as_ref(), Some(&window.surface));
    let serial = server.pointer_press(&window.server_surface, BTN_LEFT);
    let _next = request_popup(&mut server, &mut app, &window, serial.into());
    assert!(
        keyboard.is_grabbed(),
        "the earlier popup cannot block a new grab"
    );
}

#[test]
fn session_unlock_drains_the_lockers_held_button() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = server.window(&mut app, 300, 200);
    let mut locker = server.connect();
    let lock = lock(&mut server, &mut locker);
    let (surface, _role) = map_lock_surface(&mut server, &mut locker, &lock);
    server.pointer_press(&server.surface(&locker, &surface), BTN_LEFT);
    server.roundtrip(&mut locker);
    assert!(matches!(
        locker.data.pointer_buttons.last(),
        Some((
            _,
            BTN_LEFT,
            wayland_client::WEnum::Value(wl_pointer::ButtonState::Pressed)
        ))
    ));
    locker.data.pointer_buttons.clear();

    lock.unlock_and_destroy();
    server.roundtrip(&mut locker);
    server.pointer_release(BTN_LEFT);
    server.roundtrip(&mut locker);
    server.roundtrip(&mut app);
    assert!(
        locker.data.pointer_buttons.is_empty(),
        "release crossed the unlock boundary"
    );
    assert!(app.data.pointer_buttons.is_empty());
    assert_eq!(app.data.keyboard_focus.as_ref(), Some(&window.surface));
}

#[test]
fn session_lock_falls_back_to_black_when_surface_is_destroyed() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = server.window(&mut app, 300, 200);
    let mut locker = server.connect();
    let lock = lock(&mut server, &mut locker);
    let (surface, role) = map_lock_surface(&mut server, &mut locker, &lock);
    assert_eq!(&server.screenshot_pixels()[..4], &[255, 255, 255, 255]);
    server.state.render_frame();

    role.destroy();
    surface.destroy();
    server.roundtrip(&mut locker);
    assert!(server.state.lock.is_locked());
    assert!(server.state.lock_wl_surface().is_none());
    assert!(server.state.needs_redraw);
    assert!(server
        .state
        .seat
        .get_keyboard()
        .unwrap()
        .current_focus()
        .is_none());

    server.state.on_key(
        Keycode::new(38),
        smithay::backend::input::KeyState::Pressed,
        4,
    );
    server.roundtrip(&mut app);
    assert!(app.data.keyboard_keys.is_empty());
    assert!(app.data.keyboard_focus.is_none());
    assert!(server
        .screenshot_pixels()
        .chunks_exact(4)
        .all(|pixel| pixel == [0, 0, 0, 255]));

    lock.unlock_and_destroy();
    server.roundtrip(&mut locker);
    server.roundtrip(&mut app);
    assert_eq!(app.data.keyboard_focus.as_ref(), Some(&window.surface));
}

#[test]
fn session_lock_request_from_dead_locker_never_panics_and_replacement_takes_over() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let _window = server.window(&mut app, 300, 200);
    let mut locker = server.connect();
    // Request the lock but render no frame: the locker dies while Pending.
    let old_lock = locker
        .data
        .lock_manager
        .as_ref()
        .unwrap()
        .lock(&locker.queue.handle(), ());
    server.roundtrip(&mut locker);
    assert!(matches!(
        server.state.lock,
        crate::state::LockState::Pending(_)
    ));
    drop((old_lock, locker));
    let deadline = Instant::now() + Duration::from_secs(5);
    loop {
        let dead = match &server.state.lock {
            crate::state::LockState::Pending(locker) => !locker.ext_session_lock().is_alive(),
            _ => false,
        };
        if dead {
            break;
        }
        assert!(Instant::now() < deadline, "dead locker was not noticed");
        server.roundtrip(&mut app);
    }
    // Confirming the lock must not panic on the dead resource; the session
    // stays locked (black) until a replacement locker takes over.
    server.state.render_frame();
    server.roundtrip(&mut app);
    assert!(server.state.lock.is_locked());
    assert!(server
        .screenshot_pixels()
        .chunks_exact(4)
        .all(|pixel| pixel == [0, 0, 0, 255]));

    let mut replacement = server.connect();
    let new_lock = lock(&mut server, &mut replacement);
    map_lock_surface(&mut server, &mut replacement, &new_lock);
}

#[test]
fn session_lock_survives_disconnect_and_confirms_replacement_on_black() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let _window = server.window(&mut app, 300, 200);
    let mut locker = server.connect();
    let old_lock = lock(&mut server, &mut locker);
    let (surface, role) = map_lock_surface(&mut server, &mut locker, &old_lock);
    let old_surface = server.surface(&locker, &surface);
    server.state.render_frame();

    drop((surface, role, old_lock, locker));
    let deadline = Instant::now() + Duration::from_secs(5);
    while old_surface.is_alive() {
        assert!(Instant::now() < deadline, "locker did not disconnect");
        server.roundtrip(&mut app);
    }
    assert!(server.state.lock.is_locked());
    assert!(server.state.lock_wl_surface().is_none());
    assert!(app.data.keyboard_focus.is_none());
    assert!(server
        .screenshot_pixels()
        .chunks_exact(4)
        .all(|pixel| pixel == [0, 0, 0, 255]));
    server.state.render_frame(); // Render the fallback before the replacement arrives.

    let mut replacement = server.connect();
    let new_lock = lock(&mut server, &mut replacement);
    map_lock_surface(&mut server, &mut replacement, &new_lock);
}

#[test]
fn session_lock_clears_the_osd_and_never_accepts_desktop_swipes() {
    let mut server = TestServer::new();
    let mut locker = server.connect();
    server.state.show_osd(crate::osd::OsdKind::Reload);
    assert!(server.state.begin_desktop_swipe("pad", 3));
    let _lock = lock(&mut server, &mut locker);
    assert!(server.state.osd.is_none(), "the lock clears the OSD immediately");
    assert!(server.state.desktop_swipe.is_none(), "a swipe in flight is abandoned");
    server.state.show_osd(crate::osd::OsdKind::Pinned(true));
    assert!(server.state.osd.is_none(), "the lock screen never shows desktop OSDs");
    assert!(!server.state.begin_desktop_swipe("pad", 3));
    assert!(server.state.desktop_swipe.is_none());
}

/// ext_session_lock_v1.error.invalid_unlock
const INVALID_UNLOCK: u32 = 1;

fn expect_invalid_unlock(server: &mut TestServer, client: &TestClient, lock_id: u32) {
    let deadline = Instant::now() + Duration::from_secs(5);
    loop {
        let _ = client.connection.flush();
        server.pump();
        if let Some(read) = client.connection.prepare_read() {
            let _ = read.read();
        }
        if let Some(error) = client.connection.protocol_error() {
            // unlock_and_destroy is a destructor, so the client may already
            // have forgotten the object the error names.
            assert!(
                (error.object_interface == "ext_session_lock_v1" && error.object_id == lock_id)
                    || (error.object_interface.is_empty() && error.object_id == 0),
                "unexpected protocol error {error:?}",
            );
            assert_eq!(error.code, INVALID_UNLOCK);
            break;
        }
        assert!(Instant::now() < deadline, "expected invalid_unlock");
    }
}

#[test]
fn a_second_lock_is_refused_and_cannot_unlock_or_cover_the_session() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = server.window(&mut app, 300, 200);
    let mut locker = server.connect();
    let holder = lock(&mut server, &mut locker);
    let (surface, _role) = map_lock_surface(&mut server, &mut locker, &holder);
    let server_holder = server.state.lock_owner.clone().expect("lock holder");

    let mut intruder = server.connect();
    let qh = intruder.queue.handle();
    let second = intruder.data.lock_manager.as_ref().unwrap().lock(&qh, ());
    // A client racing `finished` may already have asked for a lock surface.
    let fake = intruder.data.compositor.as_ref().unwrap().create_surface(&qh, ());
    let fake_role = second.get_lock_surface(&fake, intruder.data.output.as_ref().unwrap(), &qh, ());
    server.roundtrip(&mut intruder);
    assert!(intruder.data.lock_finished, "the second lock gets finished");
    assert_eq!(server.state.lock_owner.as_ref(), Some(&server_holder));
    assert!(matches!(server.state.lock, crate::state::LockState::Locked));

    let (_, serial, width, height) = *intruder.data.lock_configures.last().unwrap();
    fake_role.ack_configure(serial);
    let buffer = server.buffer_color(&intruder, width as i32, height as i32, 0xff00_ff00);
    fake.attach(Some(&buffer), 0, 0);
    fake.commit();
    server.roundtrip(&mut intruder);
    server.state.render_frame();
    server.roundtrip(&mut locker);
    assert!(!intruder.data.locked, "the refused lock is never confirmed");
    assert_eq!(server.state.lock_wl_surface(), Some(&server.surface(&locker, &surface)));
    assert!(intruder.data.keyboard_focus.is_none());
    assert_eq!(locker.data.keyboard_focus.as_ref(), Some(&surface));
    assert!(server
        .screenshot_pixels()
        .chunks_exact(4)
        .all(|pixel| pixel == [255, 255, 255, 255]), "only the holder's surface is shown");

    let second_id = second.id().protocol_id();
    second.unlock_and_destroy();
    expect_invalid_unlock(&mut server, &intruder, second_id);
    server.roundtrip(&mut app);
    server.roundtrip(&mut locker);
    assert!(server.state.lock.is_locked());
    assert!(app.data.keyboard_focus.is_none());
    assert_eq!(locker.data.keyboard_focus.as_ref(), Some(&surface));

    holder.unlock_and_destroy();
    server.roundtrip(&mut locker);
    server.roundtrip(&mut app);
    assert!(!server.state.lock.is_locked());
    assert_eq!(app.data.keyboard_focus.as_ref(), Some(&window.surface));
}

#[test]
fn an_unconfirmed_lock_cannot_unlock_and_a_dead_holder_is_replaced() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = server.window(&mut app, 300, 200);
    let mut locker = server.connect();
    let early = locker.data.lock_manager.as_ref().unwrap().lock(&locker.queue.handle(), ());
    server.roundtrip(&mut locker);
    assert!(!locker.data.locked);
    let server_early = server.state.lock_owner.clone().expect("lock holder");

    let early_id = early.id().protocol_id();
    early.unlock_and_destroy();
    expect_invalid_unlock(&mut server, &locker, early_id);
    let deadline = Instant::now() + Duration::from_secs(5);
    while server_early.is_alive() {
        assert!(Instant::now() < deadline, "the erroring locker was not disconnected");
        server.pump();
    }
    server.roundtrip(&mut app);
    assert!(server.state.lock.is_locked(), "a lock is never lifted before `locked`");
    assert!(app.data.keyboard_focus.is_none());

    let mut replacement = server.connect();
    let new_lock = lock(&mut server, &mut replacement);
    new_lock.unlock_and_destroy();
    server.roundtrip(&mut replacement);
    server.roundtrip(&mut app);
    assert!(!server.state.lock.is_locked());
    assert_eq!(app.data.keyboard_focus.as_ref(), Some(&window.surface));
}
