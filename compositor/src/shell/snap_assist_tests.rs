// SPDX-License-Identifier: GPL-3.0-or-later
//! Real xdg-shell clients with deterministic seat input.

use std::{fs::File, path::Path};

use smithay::{backend::input::KeyState, desktop::Window};

use crate::{
    config,
    test_support::{TestClient, TestServer},
    wm::geometry::SnapSide,
    zone_profile::Monitor,
};

fn window(server: &mut TestServer, client: &mut TestClient, location: (i32, i32)) -> Window {
    let window = server.window(client, 160, 120).window;
    server
        .state
        .space
        .map_element(window.clone(), location, false);
    window
}

fn shortcut(server: &mut TestServer, evdev: u32, super_alt: bool) {
    // The compositor receives XKB keycodes (evdev + 8).
    let modifiers: &[u32] = if super_alt { &[125, 56] } else { &[125] };
    chord(server, evdev, modifiers);
}

fn chord(server: &mut TestServer, evdev: u32, modifiers: &[u32]) {
    for key in modifiers {
        server.state.on_key((key + 8).into(), KeyState::Pressed, 0);
    }
    server
        .state
        .on_key((evdev + 8).into(), KeyState::Pressed, 0);
    server
        .state
        .on_key((evdev + 8).into(), KeyState::Released, 0);
    for key in modifiers.iter().rev() {
        server.state.on_key((key + 8).into(), KeyState::Released, 0);
    }
}

fn capture(server: &mut TestServer) -> Vec<u8> {
    let path = Path::new(&server.state.socket_name).with_file_name("assist.png");
    server.state.take_screenshot(&path);
    let mut reader = png::Decoder::new(File::open(path).unwrap())
        .read_info()
        .unwrap();
    let mut pixels = vec![0; reader.output_buffer_size()];
    let frame = reader.next_frame(&mut pixels).unwrap();
    assert_eq!((frame.width, frame.height), (800, 600));
    pixels
}

#[test]
fn keyboard_snap_assist_requires_fresh_consent() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    assert!(server.state.switch_workspace(2));
    let hidden = window(&mut server, &mut client, (40, 80));
    assert!(server.state.switch_workspace(1));
    let competitor = window(&mut server, &mut client, (420, 240));
    let candidate = window(&mut server, &mut client, (200, 140));
    let anchor = window(&mut server, &mut client, (40, 60));

    shortcut(&mut server, 105, false); // Super+Left
    assert!(server.state.is_snapped(&anchor));
    assert!(
        server.state.snap_assist_preview().is_none(),
        "automatic offers default to off"
    );
    shortcut(&mut server, 30, true); // Super+Alt+A
    let (source, target) = server.state.snap_assist_preview().unwrap();
    assert_eq!(source.loc, (200, 140).into());
    assert_eq!(target.loc, (400, 0).into());
    assert!(!server.state.is_snapped(&candidate));
    let pixel = |frame: &[u8], x: usize, y: usize| -> [u8; 4] {
        let offset = (y * 800 + x) * 4;
        frame[offset..offset + 4].try_into().unwrap()
    };
    let offer = capture(&mut server);
    assert_eq!(pixel(&offer, 202, 160), [255, 184, 51, 255]);
    assert_eq!(pixel(&offer, 402, 80), [255, 255, 255, 255]);
    assert!(pixel(&offer, 500, 300)[0] > 200, "white client buffer is visible inside the card");
    assert!(pixel(&offer, 500, 100)[0] < 90, "the rest of the card has a dark backing");
    shortcut(&mut server, 30, true);
    assert_eq!(
        server.state.snap_assist_preview().unwrap().0.loc,
        (420, 240).into()
    );
    shortcut(&mut server, 30, true);
    assert_eq!(server.state.snap_assist_preview().unwrap().0, source);

    shortcut(&mut server, 1, true); // Super+Alt+Escape
    assert!(server.state.snap_assist_preview().is_none());
    let cancelled = capture(&mut server);
    assert_ne!(pixel(&cancelled, 202, 160), pixel(&offer, 202, 160));
    assert_ne!(pixel(&cancelled, 402, 80), pixel(&offer, 402, 80));
    shortcut(&mut server, 28, true); // Super+Alt+Return
    assert!(!server.state.is_snapped(&candidate));

    shortcut(&mut server, 30, true);
    server.state.activate_window(&competitor);
    server.state.activate_window(&anchor);
    shortcut(&mut server, 28, true);
    assert!(
        !server.state.is_snapped(&candidate),
        "focus loss must discard old consent"
    );

    shortcut(&mut server, 30, true);
    let output = server.state.output.clone();
    let original_mode = output.current_mode().unwrap();
    let mut resized = original_mode;
    resized.size.w += 20;
    output.change_current_state(Some(resized), None, None, None);
    server.state.output_layout_changed();
    output.change_current_state(Some(original_mode), None, None, None);
    server.state.output_layout_changed();
    // Two geometry notifications can occur before the next event-loop refresh.
    shortcut(&mut server, 28, true);
    assert!(
        !server.state.is_snapped(&candidate),
        "an output change must discard old consent"
    );
    assert!(
        !server.state.is_snapped(&competitor),
        "an output change must discard old consent"
    );

    shortcut(&mut server, 30, true);
    let lock = client
        .data
        .lock_manager
        .as_ref()
        .unwrap()
        .lock(&client.queue.handle(), ());
    server.roundtrip(&mut client);
    assert!(server.state.lock.is_locked());
    server.state.render_frame();
    server.roundtrip(&mut client);
    assert!(client.data.locked);
    lock.unlock_and_destroy();
    server.roundtrip(&mut client);
    assert_eq!(server.state.focused_window().as_ref(), Some(&anchor));
    shortcut(&mut server, 28, true);
    assert!(
        !server.state.is_snapped(&candidate),
        "unlock must not revive the suggestion"
    );
    assert!(
        !server.state.is_snapped(&competitor),
        "unlock must not revive the suggestion"
    );

    // Select a candidate and check that the same placement path can restore it.
    shortcut(&mut server, 30, true);
    let (source, target) = server.state.snap_assist_preview().unwrap();
    let selected = if source.loc == (200, 140).into() {
        &candidate
    } else {
        &competitor
    };
    shortcut(&mut server, 28, true);
    assert_eq!(server.state.focused_window().as_ref(), Some(selected));
    assert_eq!(
        server.state.space.element_location(selected),
        Some(target.loc)
    );
    assert!(!server.state.is_snapped(&hidden));
    assert!(server.state.is_snapped(selected));
    shortcut(&mut server, 108, false); // Super+Down
    assert!(!server.state.is_snapped(selected));
    assert_eq!(
        server.state.space.element_location(selected),
        Some(source.loc)
    );
}

#[test]
fn live_profile_revokes_an_offer_as_soon_as_the_target_is_removed() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let mapped = server.window(&mut client, 160, 120);
    let candidate = mapped.window;
    let floating_location = server.state.space.element_location(&candidate);
    let anchor = window(&mut server, &mut client, (40, 60));

    let full_profile = "version = 1\n[snap_zones]\nediting = [0, 0, 6500, 10000]\ntools = [6500, 0, 10000, 5000]\n";
    server.state.config.auto_snap_assist = true;
    server.state.zone_profile_monitor = Some(Monitor::with_sample(full_profile));
    server.pump();
    let editing = server.state.config.snap_zones["editing"];
    server.state.snap_window(&anchor, SnapSide::Zone(editing));
    // Automatic offers run after input dispatch has released seat grab locks.
    server.pump();
    let (_, target) = server
        .state
        .snap_assist_preview()
        .expect("automatic offer for a custom zone");
    assert_eq!(target.loc, (520, 0).into());
    assert_eq!(target.size, (280, 300).into());

    let reduced_profile = "version = 1\n[snap_zones]\nediting = [0, 0, 6500, 10000]\n";
    server.state.zone_profile_monitor = Some(Monitor::with_sample(reduced_profile));
    server.pump();
    assert!(!server.state.config.snap_zones.contains_key("tools"));
    assert!(
        server.state.snap_assist.is_none(),
        "publishing a removed target must discard the offer"
    );
    shortcut(&mut server, 28, true);
    assert!(!server.state.is_snapped(&candidate));

    server.state.zone_profile_monitor = Some(Monitor::with_sample(full_profile));
    server.pump();
    shortcut(&mut server, 28, true);
    assert!(
        !server.state.is_snapped(&candidate),
        "restoring a zone must not restore consent"
    );
    shortcut(&mut server, 30, true);
    shortcut(&mut server, 28, true);
    assert!(server.state.is_snapped(&candidate));
    assert_eq!(
        server.state.space.element_location(&candidate),
        Some(target.loc)
    );
    server.roundtrip(&mut client);
    assert_eq!(
        client.latest_toplevel_size(&mapped.toplevel),
        Some((280, 300))
    );
    shortcut(&mut server, 108, false); // Super+Down
    server.roundtrip(&mut client);
    assert_eq!(
        client.latest_toplevel_size(&mapped.toplevel),
        Some((160, 120))
    );
    assert_eq!(
        server.state.space.element_location(&candidate),
        floating_location
    );
}

fn enable_group_minimize(server: &mut TestServer) {
    server.state.config = config::parse(
        r#"[[binding]]
keys = "Super+Alt+F1"
action = "snap-group-minimize""#,
    )
    .expect("group minimize can be bound without replacing focus isolation");
}

#[test]
fn group_minimize_requires_accepted_assist_and_restores_the_pair() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    enable_group_minimize(&mut server);
    let candidate = window(&mut server, &mut client, (200, 140));
    let anchor = window(&mut server, &mut client, (40, 60));

    shortcut(&mut server, 105, false); // Super+Left
    shortcut(&mut server, 30, true); // Super+Alt+A
    shortcut(&mut server, 1, true); // Super+Alt+Escape
    shortcut(&mut server, 28, true); // Super+Alt+Return
    shortcut(&mut server, 59, true); // Super+Alt+F1
    assert!(server.state.stack.is_visible(&anchor));
    assert!(server.state.stack.is_visible(&candidate));

    shortcut(&mut server, 30, true);
    shortcut(&mut server, 28, true);
    assert_eq!(server.state.focused_window().as_ref(), Some(&candidate));
    shortcut(&mut server, 59, true);
    assert!(server.state.stack.is_minimized(&anchor));
    assert!(server.state.stack.is_minimized(&candidate));

    shortcut(&mut server, 19, true); // Super+Alt+R, with no window focused
    assert!(server.state.stack.is_visible(&anchor));
    assert!(server.state.stack.is_visible(&candidate));
    assert!(server.state.is_snapped(&anchor));
    assert!(server.state.is_snapped(&candidate));
    assert_eq!(server.state.focused_window().as_ref(), Some(&candidate));
}

#[test]
fn same_app_restore_all_releases_group_restore_ownership() {
    use crate::config::{Action, AppWindowAction, SnapGroupAction};

    let mut server = TestServer::new();
    let mut client = server.connect();
    enable_group_minimize(&mut server);
    let candidate = server.window(&mut client, 160, 120);
    let anchor = server.window(&mut client, 160, 120);
    for window in [&candidate, &anchor] {
        window.toplevel.set_app_id("org.editor".into());
    }
    server.roundtrip(&mut client);
    shortcut(&mut server, 105, false);
    shortcut(&mut server, 30, true);
    shortcut(&mut server, 28, true);
    shortcut(&mut server, 59, true);
    assert!(server.state.stack.is_minimized(&anchor.window));
    assert!(server.state.stack.is_minimized(&candidate.window));

    let peer = server.window(&mut client, 160, 120);
    peer.toplevel.set_app_id("org.editor".into());
    server.roundtrip(&mut client);
    server
        .state
        .run_action(Action::AppWindow(AppWindowAction::RestoreAll));
    assert!(server.state.stack.is_visible(&anchor.window));
    assert!(server.state.stack.is_visible(&candidate.window));
    assert!(!server.state.can_snap_group_action(SnapGroupAction::Restore));
    server
        .state
        .run_action(Action::AppWindow(AppWindowAction::MinimizePeers));
    shortcut(&mut server, 19, true);
    assert!(server.state.stack.is_minimized(&anchor.window));
    assert!(server.state.stack.is_minimized(&candidate.window));
}

#[test]
fn move_and_follow_detaches_the_group_member_and_dissolves_the_pair() {
    use crate::{config::Action, wm::stack::WorkspaceTarget};

    let mut server = TestServer::new();
    let mut client = server.connect();
    enable_group_minimize(&mut server);
    let candidate = window(&mut server, &mut client, (200, 140));
    let anchor = window(&mut server, &mut client, (40, 60));
    shortcut(&mut server, 105, false);
    shortcut(&mut server, 30, true);
    shortcut(&mut server, 28, true);

    server.state.run_action(Action::NavigateWorkspace {
        target: WorkspaceTarget::Next,
        follow: true,
    });
    assert_eq!(server.state.stack.active_workspace(), 2);
    assert_eq!(server.state.focused_window().as_ref(), Some(&candidate));
    assert!(server.state.is_snapped(&candidate));
    shortcut(&mut server, 59, true);
    assert!(server.state.stack.is_visible(&candidate));

    assert!(server.state.switch_workspace(1));
    assert_eq!(server.state.focused_window().as_ref(), Some(&anchor));
    assert!(server.state.is_snapped(&anchor));
    shortcut(&mut server, 59, true);
    assert!(server.state.stack.is_visible(&anchor));
}

#[test]
fn manual_group_shortcut_uses_existing_snaps_without_repositioning() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    enable_group_minimize(&mut server);
    let left = window(&mut server, &mut client, (40, 60));
    shortcut(&mut server, 105, false); // Super+Left
    let right = window(&mut server, &mut client, (420, 140));
    shortcut(&mut server, 106, false); // Super+Right
    let left_location = server.state.space.element_location(&left);
    let right_location = server.state.space.element_location(&right);

    shortcut(&mut server, 59, true);
    assert!(server.state.stack.is_visible(&left));
    assert!(server.state.stack.is_visible(&right));
    chord(&mut server, 36, &[125, 56, 42]); // Super+Alt+Shift+J
    assert_eq!(server.state.space.element_location(&left), left_location);
    assert_eq!(server.state.space.element_location(&right), right_location);
    assert_eq!(server.state.focused_window().as_ref(), Some(&right));

    shortcut(&mut server, 59, true);
    assert!(server.state.stack.is_minimized(&left));
    assert!(server.state.stack.is_minimized(&right));
}

#[test]
fn group_move_shortcut_keeps_owned_restore_with_the_group() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    enable_group_minimize(&mut server);
    assert!(server.state.switch_workspace(2));
    let destination_peer = window(&mut server, &mut client, (20, 20));
    let destination_location = server.state.space.element_location(&destination_peer);
    assert!(server.state.switch_workspace(1));
    let source_peer = window(&mut server, &mut client, (450, 240));
    let right = window(&mut server, &mut client, (200, 140));
    let floating_right = server.state.space.element_location(&right);
    let left = window(&mut server, &mut client, (40, 60));
    shortcut(&mut server, 105, false);
    shortcut(&mut server, 30, true);
    shortcut(&mut server, 28, true); // Use the real Snap Assist selection.
    assert_eq!(server.state.focused_window().as_ref(), Some(&right));
    let right_location = server.state.space.element_location(&right);
    let left_location = server.state.space.element_location(&left);

    shortcut(&mut server, 59, true);
    server.state.restore(&right); // Explicit individual restore supersedes group ownership.
    assert_eq!(server.state.focused_window().as_ref(), Some(&right));
    assert!(server.state.stack.is_minimized(&left));

    let membership = client.watch_workspace_membership();
    server.roundtrip(&mut client);
    client.data.membership_snapshots.clear();
    chord(&mut server, 3, &[125, 56, 42]); // Super+Alt+Shift+2
    server.roundtrip(&mut client);
    let mut expected = [
        (&source_peer, 1),
        (&destination_peer, 2),
        (&left, 2),
        (&right, 2),
    ].map(|(window, workspace)| (
        crate::state::State::foreign_identifier(window).expect("mapped window identifier"),
        workspace,
    ));
    expected.sort_unstable();
    assert_eq!(client.data.membership_snapshots, vec![expected.to_vec()]);
    membership.destroy();
    assert_eq!(server.state.stack.active_workspace(), 1);
    assert_eq!(server.state.stack.workspace_of(&right), Some(2));
    assert_eq!(server.state.stack.workspace_of(&left), Some(2));
    assert_eq!(server.state.focused_window().as_ref(), Some(&source_peer));
    assert_eq!(server.state.space.element_location(&right), None);
    shortcut(&mut server, 19, true);
    assert!(server.state.stack.is_minimized(&left));

    shortcut(&mut server, 3, false); // Super+2
    assert_eq!(server.state.space.element_location(&destination_peer), destination_location);
    assert_eq!(server.state.space.element_location(&right), right_location);
    assert_eq!(server.state.focused_window().as_ref(), Some(&right));
    assert!(server.state.stack.is_minimized(&left));
    shortcut(&mut server, 19, true);
    assert!(server.state.stack.is_visible(&left));
    assert_eq!(server.state.space.element_location(&left), left_location);

    server.state.activate_window(&right);
    shortcut(&mut server, 108, false); // Super+Down restores the original floating placement.
    assert_eq!(server.state.space.element_location(&right), floating_right);
    assert!(!server.state.is_snapped(&right));
}
