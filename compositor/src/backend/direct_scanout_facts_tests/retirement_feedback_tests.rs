// SPDX-License-Identifier: GPL-3.0-or-later
//! Exercise real wp_presentation requests across output loss. The SHM fixture
//! injects the post-submit snapshot and simulated flip completion only: no
//! native buffer import or DRM event delivery is claimed here.

use super::*;
use wayland_client::WEnum;
use wayland_protocols::wp::presentation_time::client::wp_presentation_feedback::Kind;

fn commit(server: &mut TestServer, client: &mut TestClient, app: &Fullscreen, tag: u32) {
    let qh = client.queue.handle();
    let presentation = client.data.presentation.as_ref().expect("wp_presentation");
    let _feedback = presentation.feedback(&app.surface, &qh, tag);
    app.surface.frame(&qh, tag);
    attach(server, client, &app.surface, OUTPUT);
    app.surface.commit();
    server.roundtrip(client);
}

/// Stop at the boundary at which a queued KMS flip owns a snapshot.
fn queue(state: &mut State, index: usize, app: &Fullscreen) {
    let output = &state.extra_outputs[index].output;
    let scene = virtual_scene!(state, output, None, None);
    assert_eq!(scene.fullscreen.first().copied(), Some(&app.window));
    let feedback = render::take_direct_scanout_feedback(&scene, &app.window);
    render::send_frames(&scene, Duration::from(state.clock.now()));
    let pending = &mut state.extra_outputs[index].backend.pending_presentation;
    assert!(pending.is_none());
    *pending = Some(PendingPresentation {
        feedback,
        lock_epoch: None,
        mark: None,
    });
}

fn complete(state: &mut State, index: usize, seq: u64) {
    let mut pending = state.extra_outputs[index]
        .backend
        .pending_presentation
        .take()
        .unwrap();
    pending.feedback.presented::<_, Monotonic>(
        Duration::from(state.clock.now()),
        output_refresh(&state.extra_outputs[index].output),
        seq,
        wp_presentation_feedback::Kind::Vsync,
    );
    drop(pending);
}

fn with_pending(outputs: usize) -> (TestServer, TestClient, Fullscreen) {
    let (mut server, mut client) = server();
    let extras =
        headless::virtual_outputs(&server.state.output, &vec![(OUTPUT, 60_000); outputs]).unwrap();
    let output = extras[0].output.clone();
    server.state.add_extra_outputs(extras);
    let app = fullscreen_window(&mut server, &mut client, None);
    server
        .state
        .set_fullscreen_on(&app.window, true, Some(&output));
    server.roundtrip(&mut client);
    assert_eq!(client.data.outputs.len(), outputs + 1);
    commit(&mut server, &mut client, &app, 1);
    queue(&mut server.state, 0, &app);
    server.roundtrip(&mut client);
    // A frame callback permits another commit; it does not prove presentation.
    assert_eq!(client.data.overlay_frames, [1]);
    assert!(client.data.presentation_events.is_empty());
    assert!(client.data.presentation_outputs.is_empty());
    (server, client, app)
}

#[test]
fn retirement_discards_only_the_queued_commit_and_preserves_the_next_on_primary() {
    let (mut server, mut client, app) = with_pending(1);
    let retired = server.state.extra_outputs[0].output.clone();
    commit(&mut server, &mut client, &app, 2);
    assert!(client.data.presentation_events.is_empty());
    server.state.retire_extra_output(0);
    server.roundtrip(&mut client);
    assert_eq!(client.data.presentation_events, [(1, None)]);
    assert!(client.data.presentation_outputs.is_empty());
    assert_eq!(client.data.overlay_frames, [1]);

    // No third commit. The already waiting second commit must be collected
    // on the first real Pixman render, even with the old Output still alive.
    server.state.render_frame();
    server.roundtrip(&mut client);
    assert_eq!(client.data.overlay_frames, [1, 2]);
    assert_eq!(client.data.presentation_events, [(1, None), (2, Some(0))]);
    assert_eq!(
        client.data.presentation_outputs,
        [(2, client.data.outputs[0].clone())]
    );
    assert_eq!(
        client.data.presentation_flags,
        [(2, WEnum::Value(Kind::empty()))]
    );
    drop(retired);
}

#[test]
fn same_name_replug_never_completes_the_previous_outputs_feedback() {
    let (mut server, mut client, app) = with_pending(1);
    let retired = server.state.extra_outputs[0].output.clone();
    server.state.retire_extra_output(0);
    let extras = headless::virtual_outputs(&server.state.output, &[(OUTPUT, 60_000)]).unwrap();
    let replacement = extras[0].output.clone();
    assert_eq!(retired.name(), replacement.name());
    assert_ne!(retired, replacement);
    server.state.add_extra_outputs(extras);
    server.state.return_to_output(&replacement);
    server.state.output_layout_changed();
    server.roundtrip(&mut client);
    assert_eq!(client.data.outputs.len(), 3);
    assert_eq!(client.data.presentation_events, [(1, None)]);
    commit(&mut server, &mut client, &app, 2);
    queue(&mut server.state, 0, &app);
    server.roundtrip(&mut client);
    assert_eq!(client.data.overlay_frames, [1, 2]);
    assert_eq!(client.data.presentation_events, [(1, None)]);
    assert!(client.data.presentation_outputs.is_empty());

    let seq = (1_u64 << 32) + 7;
    complete(&mut server.state, 0, seq);
    server.roundtrip(&mut client);
    assert_eq!(client.data.presentation_events, [(1, None), (2, Some(seq))]);
    assert_eq!(
        client.data.presentation_outputs,
        [(2, client.data.outputs[2].clone())]
    );
    assert_eq!(
        client.data.presentation_flags,
        [(2, WEnum::Value(Kind::Vsync | Kind::ZeroCopy))]
    );
}

#[cfg(feature = "native-session")]
#[test]
fn parking_before_retirement_discards_once_without_waiting_for_another_frame() {
    let (mut server, mut client, _app) = with_pending(1);
    server.state.extra_outputs[0].backend.park_kms();
    server.roundtrip(&mut client);
    assert_eq!(client.data.presentation_events, [(1, None)]);
    server.state.retire_extra_output(0);
    server.roundtrip(&mut client);
    assert_eq!(client.data.presentation_events, [(1, None)]);
    assert!(client.data.presentation_outputs.is_empty());
}

#[test]
fn retiring_one_output_leaves_the_shifted_siblings_flip_pending() {
    let (mut server, mut client, _app) = with_pending(2);
    let survivor = server.state.extra_outputs[1].output.clone();
    let other = fullscreen_window(&mut server, &mut client, None);
    server
        .state
        .set_fullscreen_on(&other.window, true, Some(&survivor));
    server.roundtrip(&mut client);
    commit(&mut server, &mut client, &other, 2);
    queue(&mut server.state, 1, &other);
    server.roundtrip(&mut client);
    assert!(client.data.presentation_events.is_empty());
    server.state.retire_extra_output(0);
    server.roundtrip(&mut client);
    assert_eq!(client.data.presentation_events, [(1, None)]);
    assert!(client.data.presentation_outputs.is_empty());
    assert_eq!(server.state.extra_outputs[0].output, survivor);

    complete(&mut server.state, 0, 31);
    server.roundtrip(&mut client);
    assert_eq!(client.data.presentation_events, [(1, None), (2, Some(31))]);
    assert_eq!(
        client.data.presentation_outputs,
        [(2, client.data.outputs[2].clone())]
    );
}
