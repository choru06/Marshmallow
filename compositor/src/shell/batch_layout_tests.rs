// SPDX-License-Identifier: GPL-3.0-or-later
//! Actual xdg-shell clients, with deterministic input and geometry.
use crate::{test_support::TestServer, wm::{batch_layout::BatchLayout, geometry::SnapSide}};
use smithay::backend::input::KeyState;

fn chord(server: &mut TestServer, key: u32) {
    for code in [125, 56, key] {
        server.state.on_key((code + 8).into(), KeyState::Pressed, 0);
    }
    for code in [key, 56, 125] {
        server.state.on_key((code + 8).into(), KeyState::Released, 0);
    }
}
#[test]
fn grid_shortcut_arranges_all_windows_and_restores_original_geometry() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let a = server.window(&mut client, 200, 140);
    let b = server.window(&mut client, 240, 160);
    let c = server.window(&mut client, 300, 200);
    let original: Vec<_> = [&a.window, &b.window, &c.window].into_iter()
        .map(|w| server.state.space.element_geometry(w).unwrap()).collect();
    chord(&mut server, 63); // Super+Alt+F5
    server.roundtrip(&mut client);
    for (w, loc, size) in [(&c, (0, 0), (400, 300)), (&b, (400, 0), (400, 300)), (&a, (0, 300), (800, 300))] {
        assert_eq!(server.state.space.element_location(&w.window), Some(loc.into()));
        assert_eq!(client.latest_toplevel_size(&w.toplevel), Some(size));
        assert!(server.state.is_snapped(&w.window));
    }
    assert_eq!(server.state.focused_window().as_ref(), Some(&c.window));
    chord(&mut server, 63); // Reapplying must not unsnap.
    assert!(server.state.is_snapped(&a.window));
    server.state.arrange_windows(BatchLayout::MainRight);
    assert_eq!(server.state.space.element_location(&c.window), Some((320, 0).into()));
    chord(&mut server, 68); // Super+Alt+F10
    server.roundtrip(&mut client);
    for (w, old) in [&a, &b, &c].into_iter().zip(original) {
        assert!(!server.state.is_snapped(&w.window));
        assert_eq!(server.state.space.element_location(&w.window), Some(old.loc));
        assert_eq!(client.latest_toplevel_size(&w.toplevel), Some((old.size.w, old.size.h)));
    }
    assert_eq!(server.state.focused_window().as_ref(), Some(&c.window));
    assert!(!client.data.keyboard_keys.iter().any(|(_, key, _)| [63, 68].contains(key)));
}
#[test]
fn incompatible_client_size_aborts_before_any_window_moves() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let a = server.window(&mut client, 300, 200);
    let b = server.window(&mut client, 300, 200);
    a.toplevel.set_min_size(500, 100);
    a.surface.commit();
    server.roundtrip(&mut client);
    let before = server.state.space.element_location(&b.window);
    assert!(server.state.batch_layout_plan(BatchLayout::Columns).is_none());
    server.state.arrange_windows(BatchLayout::Columns);
    assert!(!server.state.is_snapped(&a.window));
    assert!(!server.state.is_snapped(&b.window));
    assert_eq!(server.state.space.element_location(&b.window), before);
}
#[test]
fn manual_snap_detaches_from_batch_restore_and_blocks_rearrangement() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let a = server.window(&mut client, 200, 140);
    let b = server.window(&mut client, 220, 160);
    server.state.arrange_windows(BatchLayout::Columns);
    server.state.snap_window(&a.window, SnapSide::Top);
    assert!(server.state.batch_layout_plan(BatchLayout::Rows).is_none());
    server.state.restore_arranged_windows();
    assert!(server.state.is_snapped(&a.window));
    assert!(!server.state.is_snapped(&b.window));
}
#[test]
fn batch_scope_excludes_minimized_and_inactive_workspaces_and_respects_overview() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    server.state.switch_workspace(2);
    let hidden = server.window(&mut client, 200, 140);
    server.state.switch_workspace(1);
    let minimized = server.window(&mut client, 200, 140);
    server.state.minimize(&minimized.window);
    let a = server.window(&mut client, 200, 140);
    let b = server.window(&mut client, 220, 160);
    server.state.toggle_overview();
    assert!(server.state.batch_layout_plan(BatchLayout::Grid).is_none());
    server.state.close_overview();
    server.state.arrange_windows(BatchLayout::Grid);
    assert!(server.state.is_snapped(&a.window));
    assert!(server.state.is_snapped(&b.window));
    assert!(!server.state.is_snapped(&hidden.window));
    assert!(!server.state.is_snapped(&minimized.window));
    assert!(server.state.stack.is_minimized(&minimized.window));
    assert!(server.state.space.element_location(&hidden.window).is_none());
}
#[test]
fn transient_and_fixed_windows_block_batch_without_partial_changes() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let a = server.window(&mut client, 200, 140);
    let b = server.window(&mut client, 220, 160);
    b.toplevel.set_parent(Some(&a.toplevel));
    b.surface.commit();
    server.roundtrip(&mut client);
    assert!(server.state.batch_layout_plan(BatchLayout::Grid).is_none());
    b.toplevel.set_parent(None);
    b.surface.commit();
    server.roundtrip(&mut client);
    server.state.set_maximized(&a.window, true);
    assert!(server.state.batch_layout_plan(BatchLayout::Grid).is_none());
    assert!(!server.state.is_snapped(&b.window));
}

#[test]
fn committed_size_hint_invalidates_only_the_incompatible_snap() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let a = server.window(&mut client, 300, 200);
    let b = server.window(&mut client, 250, 180);
    let original = server.state.space.element_location(&a.window);
    server.state.arrange_windows(BatchLayout::Columns);
    assert!(server.state.is_snapped(&a.window));
    assert!(server.state.is_snapped(&b.window));
    // A min_size request is double-buffered; before commit, it must have
    // no effect on the current layout.
    a.toplevel.set_min_size(500, 100);
    server.roundtrip(&mut client);
    assert!(server.state.is_snapped(&a.window));
    a.surface.commit();
    server.roundtrip(&mut client);
    assert!(!server.state.is_snapped(&a.window));
    assert!(server.state.is_snapped(&b.window));
    assert_eq!(client.latest_toplevel_size(&a.toplevel), Some((500,200)));
    assert_eq!(server.state.space.element_location(&a.window), original);
    assert_eq!(server.state.focused_window().as_ref(), Some(&b.window));
    server.state.restore_arranged_windows();
    assert!(!server.state.is_snapped(&b.window));
}

#[test]
fn compatible_hint_commit_does_not_unsnap_or_resize_a_valid_window() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let a = server.window(&mut client, 300, 200);
    server.state.snap_window(&a.window, SnapSide::Left);
    server.roundtrip(&mut client);
    let old = server.state.space.element_location(&a.window);
    a.toplevel.set_min_size(200, 100);
    a.toplevel.set_max_size(600, 700);
    a.surface.commit();
    server.roundtrip(&mut client);
    assert!(server.state.is_snapped(&a.window));
    assert_eq!(server.state.space.element_location(&a.window), old);
    assert_eq!(client.latest_toplevel_size(&a.toplevel), Some((400,600)));
}

#[test]
fn hidden_snapped_window_remains_hidden_when_committed_maximum_changes() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let a = server.window(&mut client, 300, 200);
    server.state.snap_window(&a.window, SnapSide::Left);
    server.state.minimize(&a.window);
    a.toplevel.set_max_size(350, 500);
    a.surface.commit();
    server.roundtrip(&mut client);
    assert!(!server.state.is_snapped(&a.window));
    assert!(server.state.stack.is_minimized(&a.window));
    assert!(server.state.space.element_location(&a.window).is_none());
    assert_eq!(client.latest_toplevel_size(&a.toplevel), Some((300,200)));
    server.state.restore(&a.window);
    assert!(!server.state.is_snapped(&a.window));
    assert!(server.state.space.element_location(&a.window).is_some());
}

#[test]
fn grid_reassigns_a_constrained_peer_and_restores_every_window() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let a = server.window(&mut client, 200, 140);
    let b = server.window(&mut client, 700, 160);
    let c = server.window(&mut client, 300, 200);
    b.toplevel.set_min_size(700, 100);
    b.surface.commit();
    server.roundtrip(&mut client);
    let original: Vec<_> = [&a.window, &b.window, &c.window]
        .into_iter()
        .map(|w| server.state.space.element_geometry(w).unwrap())
        .collect();
    server.state.arrange_windows(BatchLayout::Grid);
    server.roundtrip(&mut client);
    assert_eq!(
        server.state.space.element_location(&b.window),
        Some((0, 300).into())
    );
    assert_eq!(client.latest_toplevel_size(&b.toplevel), Some((800, 300)));
    assert_eq!(
        server.state.space.element_location(&c.window),
        Some((0, 0).into())
    );
    assert_eq!(server.state.focused_window().as_ref(), Some(&c.window));
    server.state.restore_arranged_windows();
    server.roundtrip(&mut client);
    for (w, old) in [&a, &b, &c].into_iter().zip(original) {
        assert!(!server.state.is_snapped(&w.window));
        assert_eq!(
            server.state.space.element_location(&w.window),
            Some(old.loc)
        );
        assert_eq!(
            client.latest_toplevel_size(&w.toplevel),
            Some((old.size.w, old.size.h))
        );
    }
}

#[test]
fn grid_falls_back_to_rows_via_shortcut_and_restores_both_windows() {
    let mut server = TestServer::new();
    let mut client = server.connect();
    let wide = server.window(&mut client, 600, 200);
    let focused = server.window(&mut client, 300, 200);
    wide.toplevel.set_min_size(600, 0);
    wide.surface.commit();
    server.roundtrip(&mut client);
    let windows = [&focused, &wide];
    let original = windows.map(|w| server.state.space.element_geometry(&w.window).unwrap());

    chord(&mut server, 63); // Super+Alt+F5
    server.roundtrip(&mut client);
    for (window, expected_y) in windows.into_iter().zip([0, 300]) {
        assert_eq!(
            server.state.space.element_location(&window.window),
            Some((0, expected_y).into())
        );
        assert_eq!(client.latest_toplevel_size(&window.toplevel), Some((800, 300)));
    }
    assert_eq!(server.state.focused_window().as_ref(), Some(&focused.window));

    chord(&mut server, 68); // Super+Alt+F10
    server.roundtrip(&mut client);
    for (window, old) in windows.into_iter().zip(original) {
        assert_eq!(server.state.space.element_location(&window.window), Some(old.loc));
        assert_eq!(
            client.latest_toplevel_size(&window.toplevel),
            Some((old.size.w, old.size.h))
        );
        assert!(!server.state.is_snapped(&window.window));
    }
}
