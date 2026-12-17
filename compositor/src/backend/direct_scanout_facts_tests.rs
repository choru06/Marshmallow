// SPDX-License-Identifier: GPL-3.0-or-later
//! Direct-scanout facts read from live scenes. Each test maps a real
//! fullscreen client through the protocol, builds the primary scene exactly
//! as `render_frame` does and checks the facts the planner receives: every
//! scene changes the one fact it is about and nothing else.
//!
//! The fixture renders with pixman and offers no `zwp_linux_dmabuf_v1`, so
//! every client buffer here is SHM. `verdict_as_dmabuf` therefore swaps in
//! the facts an opaque linear XRGB8888 DMA-BUF of the same size would give
//! and runs the real gate on them; no buffer reaches a KMS plane here.

#![allow(clippy::expect_used, clippy::unwrap_used)]

use smithay::{backend::allocator::Fourcc, desktop::Window};
use wayland_client::{
    delegate_noop,
    protocol::{
        wl_output,
        wl_registry::{self, WlRegistry},
        wl_surface::WlSurface,
    },
    Connection, Dispatch, EventQueue, QueueHandle,
};
use wayland_protocols::{
    wp::viewporter::client::{wp_viewport::WpViewport, wp_viewporter::WpViewporter},
    xdg::shell::client::{
        xdg_positioner::{Anchor, Gravity},
        xdg_surface::XdgSurface,
        xdg_toplevel::XdgToplevel,
    },
};
use wayland_protocols_wlr::layer_shell::v1::client::zwlr_layer_shell_v1::Layer;

use super::*;
use crate::{
    drm_probe::scanout::{direct_scanout_blocker, Blocker, DmabufFacts, SceneFacts, WindowFacts},
    test_support::{TestClient, TestServer},
};

const OUTPUT: (i32, i32) = (800, 600);
const XRGB: u32 = Fourcc::Xrgb8888 as u32;
/// One linear XRGB8888 primary plane, as virtio-gpu and VKMS offer.
const PLANE: &[(u32, u64)] = &[(XRGB, 0)];

/// The planner's input for the primary output, built like `render_frame`.
fn facts(state: &State) -> (SceneFacts, Option<WindowFacts>) {
    let cursor = state.cursor_surface();
    let fullscreen = state.fullscreen_window_on(&state.output);
    let pointer_location = state
        .seat
        .get_pointer()
        .map(|pointer| pointer.current_location().to_i32_round())
        .unwrap_or_default();
    let mut scene = scene!(
        state,
        fullscreen.as_ref(),
        cursor.as_ref().map(|(surface, pos)| (surface, *pos))
    );
    scene.dnd_icon = state.dnd_icon.as_ref().map(|icon| (icon, pointer_location));
    output_features::scanout_facts(&scene)
}

fn verdict(state: &State) -> Option<Blocker> {
    let (scene, window) = facts(state);
    direct_scanout_blocker(&scene, window.as_ref(), OUTPUT, PLANE)
}

/// The gate's verdict if the client had attached an opaque linear XRGB8888
/// DMA-BUF instead of its SHM buffer: only the buffer-type facts change.
fn verdict_as_dmabuf(state: &State) -> Option<Blocker> {
    let (scene, window) = facts(state);
    let window = window.map(|window| WindowFacts {
        opaque: true,
        dmabuf: Some(DmabufFacts {
            fourcc: XRGB,
            modifier: 0,
        }),
        ..window
    });
    direct_scanout_blocker(&scene, window.as_ref(), OUTPUT, PLANE)
}

/// What a clean fullscreen SHM window yields: everything qualifies except
/// the buffer, which is not a DMA-BUF and therefore not known to be opaque.
fn clean_window() -> WindowFacts {
    WindowFacts {
        fullscreen: true,
        opacity: 1.0,
        opaque: false,
        covers_output: true,
        extra_surfaces: false,
        decorated: false,
        buffer_size: OUTPUT,
        transform_matches: true,
        dmabuf: None,
    }
}

struct Fullscreen {
    surface: WlSurface,
    xdg: XdgSurface,
    toplevel: XdgToplevel,
    window: Window,
}

/// Map a toplevel, make it fullscreen and commit an output-sized buffer
/// for the acknowledged fullscreen configure.
fn fullscreen_window(
    server: &mut TestServer,
    client: &mut TestClient,
    title: Option<&str>,
) -> Fullscreen {
    let qh = client.queue.handle();
    let surface = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_surface(&qh, ());
    let xdg = client
        .data
        .wm_base
        .as_ref()
        .unwrap()
        .get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    if let Some(title) = title {
        toplevel.set_title(title.into());
    }
    surface.commit();
    server.roundtrip(client);
    xdg.ack_configure(client.latest_configure(&xdg));
    let buffer = server.buffer(client, 200, 150);
    xdg.set_window_geometry(0, 0, 200, 150);
    surface.attach(Some(&buffer), 0, 0);
    surface.commit();
    server.roundtrip(client);
    let window = server
        .state
        .window_for_surface(&server.surface(client, &surface))
        .expect("mapped window");

    server.state.set_fullscreen(&window, true);
    server.roundtrip(client);
    assert_eq!(client.latest_toplevel_size(&toplevel), Some(OUTPUT));
    xdg.ack_configure(client.latest_configure(&xdg));
    attach(server, client, &surface, OUTPUT);
    xdg.set_window_geometry(0, 0, OUTPUT.0, OUTPUT.1);
    surface.commit();
    server.roundtrip(client);
    Fullscreen {
        surface,
        xdg,
        toplevel,
        window,
    }
}

/// Attach a fresh SHM buffer of `size` without committing it.
fn attach(server: &TestServer, client: &TestClient, surface: &WlSurface, size: (i32, i32)) {
    let buffer = server.buffer(client, size.0, size.1);
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, size.0, size.1);
}

/// A server without window animations, so no fade is in flight unless a
/// test asks for one.
fn server() -> (TestServer, TestClient) {
    let mut server = TestServer::new();
    server.state.config.window_animation_ms = 0;
    let client = server.connect();
    (server, client)
}

fn assert_clean(state: &State) {
    let (scene, window) = facts(state);
    assert_eq!(scene, SceneFacts::default());
    assert_eq!(window, Some(clean_window()));
}

/// Only `expected` differs from the clean window and it is the first
/// reason the gate gives, also for a DMA-BUF.
fn assert_window_fact(state: &State, expected: WindowFacts, blocker: Blocker) {
    let (scene, window) = facts(state);
    assert_eq!(scene, SceneFacts::default());
    assert_eq!(window, Some(expected));
    assert_eq!(verdict_as_dmabuf(state), Some(blocker));
}

/// Only `expected` differs from a clean scene and it is the first reason
/// the gate gives, also for a DMA-BUF.
fn assert_scene_fact(state: &State, expected: SceneFacts, blocker: Blocker) {
    let (scene, _) = facts(state);
    assert_eq!(scene, expected);
    assert_eq!(verdict_as_dmabuf(state), Some(blocker));
}

#[test]
fn clean_fullscreen_window_qualifies_except_for_its_shm_buffer() {
    let (mut server, mut client) = server();
    let app = fullscreen_window(&mut server, &mut client, None);
    assert_eq!(
        server.state.fullscreen_window_on(&server.state.output),
        Some(app.window.clone())
    );
    assert_clean(&server.state);
    // SHM is never treated as opaque, so that is the reason reported first.
    assert_eq!(verdict(&server.state), Some(Blocker::NotOpaque));
    assert_eq!(verdict_as_dmabuf(&server.state), None);
}

/// Exercise the dispatch shared by both outputs. The gate and callbacks
/// are real, the KMS outcome is supplied: this fixture has only SHM buffers.
fn direct_primary_frame(
    state: &State,
    app: &Fullscreen,
    outcome: ClientScanout,
    time: Duration,
) -> Option<OutputPresentationFeedback> {
    assert_eq!(verdict_as_dmabuf(state), None);
    let fullscreen = state.fullscreen_window_on(&state.output);
    assert_eq!(fullscreen.as_ref(), Some(&app.window));
    let scene = scene!(state, fullscreen.as_ref(), None);
    let pending = direct_scanout_feedback(&scene, Some(&(outcome, app.window.clone())));
    render::send_frames(&scene, time);
    pending
}

fn queued_primary_frame(state: &State, app: &Fullscreen, time: Duration) {
    assert!(direct_primary_frame(state, app, ClientScanout::Queued, time).is_some());
}

fn current_buffer_key(server: &TestServer, client: &TestClient, app: &Fullscreen) -> u64 {
    let root = server.surface(client, &app.surface);
    smithay::backend::renderer::utils::with_renderer_surface_state(&root, |state| {
        output_features::buffer_key(state.buffer().expect("attached buffer"))
    })
    .unwrap()
}

#[test]
fn unchanged_front_never_claims_the_next_flip() {
    let (mut server, mut client) = server();
    let app = fullscreen_window(&mut server, &mut client, None);
    let now = Duration::from(server.state.clock.now());
    queued_primary_frame(&server.state, &app, now);
    let front = current_buffer_key(&server, &client, &app);
    let qh = client.queue.handle();
    let presentation = client.data.presentation.clone().unwrap();
    // One callback-only commit, two timing requests for the same submission.
    app.surface.frame(&qh, 1);
    presentation.feedback(&app.surface, &qh, 10);
    presentation.feedback(&app.surface, &qh, 11);
    app.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(current_buffer_key(&server, &client, &app), front);
    assert!(direct_primary_frame(&server.state, &app, ClientScanout::Unchanged, now).is_none());
    server.roundtrip(&mut client);
    assert_eq!(client.data.overlay_frames, [1]);
    let immediate = client.data.presentation_events.clone();

    // No new timing request: Smithay keeps uncollected callbacks across
    // this commit. A later flip must not report the old requests as its own.
    attach(&server, &client, &app.surface, OUTPUT);
    app.surface.commit();
    server.roundtrip(&mut client);
    assert_ne!(current_buffer_key(&server, &client, &app), front);
    let mut next = direct_primary_frame(&server.state, &app, ClientScanout::Queued, now).unwrap();
    next.presented::<_, Monotonic>(
        now,
        Refresh::Unknown,
        42,
        wp_presentation_feedback::Kind::Vsync,
    );
    server.roundtrip(&mut client);
    assert_eq!(client.data.presentation_events, [(10, None), (11, None)]);
    assert_eq!(immediate, client.data.presentation_events);
    assert!(client.data.presentation_outputs.is_empty());
    assert_eq!(client.data.overlay_frames, [1]);
}

#[test]
fn unchanged_front_reclaims_callbacks_when_the_faster_output_retires() {
    let (mut server, mut client) = server();
    let extras = headless::virtual_outputs(&server.state.output, &[(OUTPUT, 120_000)]).unwrap();
    let retired = extras[0].output.clone();
    server.state.add_extra_outputs(extras);
    let app = fullscreen_window(&mut server, &mut client, None);
    let root = server.surface(&client, &app.surface);
    let front = current_buffer_key(&server, &client, &app);
    let now = Duration::from(server.state.clock.now());
    queued_primary_frame(&server.state, &app, now);
    assert_eq!(primary(&root).as_ref(), Some(&server.state.output));

    // The faster screen takes primary ownership before the first output
    // has repainted. It disappears with the first buffer still in front.
    server
        .state
        .set_fullscreen_on(&app.window, true, Some(&retired));
    server.roundtrip(&mut client);
    server.state.render_virtual(0);
    assert_eq!(primary(&root).as_ref(), Some(&retired));
    server.state.retire_extra_output(0);
    server.roundtrip(&mut client);
    let qh = client.queue.handle();
    app.surface.frame(&qh, 1);
    client
        .data
        .presentation
        .as_ref()
        .unwrap()
        .feedback(&app.surface, &qh, 2);
    app.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(current_buffer_key(&server, &client, &app), front);
    assert_eq!(primary(&root).as_ref(), Some(&retired));
    assert!(direct_primary_frame(&server.state, &app, ClientScanout::Unchanged, now).is_none());
    server.roundtrip(&mut client);
    assert_eq!(client.data.overlay_frames, [1]);
    assert_eq!(primary(&root).as_ref(), Some(&server.state.output));
    assert_eq!(client.data.presentation_events, [(2, None)]);
    assert!(client.data.presentation_outputs.is_empty());
}

fn primary(
    surface: &smithay::reexports::wayland_server::protocol::wl_surface::WlSurface,
) -> Option<smithay::output::Output> {
    with_states(surface, |data| {
        smithay::desktop::utils::surface_primary_scanout_output(surface, data)
    })
}

fn queued_after_retirement(replug_before_frame: bool) {
    use smithay::backend::input::KeyState;
    use wayland_client::{protocol::wl_keyboard, WEnum};

    let (mut server, mut client) = server();
    let extras = headless::virtual_outputs(&server.state.output, &[(OUTPUT, 60_000)]).unwrap();
    let retired = extras[0].output.clone();
    server.state.add_extra_outputs(extras);
    let app = fullscreen_window(&mut server, &mut client, None);
    let root = server.surface(&client, &app.surface);
    server
        .state
        .set_fullscreen_on(&app.window, true, Some(&retired));
    server.roundtrip(&mut client);
    // Pin the callback clock so a slow test cannot trigger the fallback.
    let now = Duration::from(server.state.clock.now());
    server.state.render_virtual(0);
    assert_eq!(primary(&root).as_ref(), Some(&retired));

    // Keep the old Output alive, just as an output-management head can.
    server.state.retire_extra_output(0);
    if replug_before_frame {
        let extras = headless::virtual_outputs(&server.state.output, &[(OUTPUT, 60_000)]).unwrap();
        let replacement = extras[0].output.clone();
        assert_eq!(replacement.name(), retired.name());
        assert_ne!(replacement, retired);
        server.state.add_extra_outputs(extras);
        server.state.return_to_output(&replacement);
        server.state.output_layout_changed();
    }
    server.roundtrip(&mut client);
    assert_eq!(client.data.keyboard_focus.as_ref(), Some(&app.surface));
    server.state.on_key(38u32.into(), KeyState::Pressed, 1);
    server.state.on_key(38u32.into(), KeyState::Released, 2);
    server.roundtrip(&mut client);
    assert!(matches!(
        client.data.keyboard_keys.as_slice(),
        [
            (_, 30, WEnum::Value(wl_keyboard::KeyState::Pressed)),
            (_, 30, WEnum::Value(wl_keyboard::KeyState::Released)),
        ]
    ));

    // The first redraw of the same window must not wait for the fallback
    // callback throttle. There is no composited frame on the survivor.
    app.surface.frame(&client.queue.handle(), 1);
    attach(&server, &client, &app.surface, OUTPUT);
    app.surface.commit();
    server.roundtrip(&mut client);
    assert!(client.data.overlay_frames.is_empty());
    assert_eq!(primary(&root).as_ref(), Some(&retired));
    let target = if replug_before_frame {
        let state = &server.state;
        let output = &state.extra_outputs[0].output;
        let scene = virtual_scene!(state, output, None, None);
        assert_eq!(
            output_features::scanout_facts(&scene),
            (SceneFacts::default(), Some(clean_window()))
        );
        let _pending = render::take_direct_scanout_feedback(&scene, &app.window);
        render::send_frames(&scene, now);
        output.clone()
    } else {
        queued_primary_frame(&server.state, &app, now);
        server.state.output.clone()
    };
    server.roundtrip(&mut client);
    assert_eq!(client.data.overlay_frames, [1]);
    assert_eq!(primary(&root), Some(target));
}

#[test]
fn queued_fullscreen_frame_replaces_a_referenced_retired_primary() {
    queued_after_retirement(false);
}

#[test]
fn queued_fullscreen_frame_recognizes_a_same_name_replacement() {
    queued_after_retirement(true);
}

#[test]
fn a_queued_root_does_not_unthrottle_a_now_empty_child() {
    let (mut server, mut client) = server();
    let app = fullscreen_window(&mut server, &mut client, None);
    let qh = client.queue.handle();
    let child = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_surface(&qh, ());
    let _role =
        client
            .data
            .subcompositor
            .as_ref()
            .unwrap()
            .get_subsurface(&child, &app.surface, &qh, ());
    attach(&server, &client, &child, (64, 48));
    child.commit();
    app.surface.commit();
    server.roundtrip(&mut client);
    assert_eq!(
        verdict_as_dmabuf(&server.state),
        Some(Blocker::ExtraSurfaces)
    );
    let now = Duration::from(server.state.clock.now());
    server.state.render_frame();
    let subsurface = server.surface(&client, &child);
    assert_eq!(primary(&subsurface).as_ref(), Some(&server.state.output));

    child.frame(&qh, 2);
    child.attach(None, 0, 0);
    child.commit();
    app.surface.frame(&qh, 1);
    attach(&server, &client, &app.surface, OUTPUT);
    app.surface.commit();
    server.roundtrip(&mut client);
    queued_primary_frame(&server.state, &app, now);
    server.roundtrip(&mut client);
    assert_eq!(client.data.overlay_frames, [1]);
    assert_eq!(primary(&subsurface), None);
}

#[test]
fn window_that_is_not_fullscreen_gives_no_window_facts() {
    let (mut server, mut client) = server();
    let window = server.window(&mut client, OUTPUT.0, OUTPUT.1);
    server.state.set_maximized(&window.window, true);
    server.roundtrip(&mut client);
    let (scene, window) = facts(&server.state);
    assert_eq!(scene, SceneFacts::default());
    assert_eq!(window, None);
    assert_eq!(
        verdict_as_dmabuf(&server.state),
        Some(Blocker::NoFullscreenWindow)
    );
}

#[test]
fn ordinary_window_raised_over_fullscreen_hides_the_fullscreen_window() {
    let (mut server, mut client) = server();
    let _app = fullscreen_window(&mut server, &mut client, None);
    let other = server.window(&mut client, 200, 150);
    server.state.activate_window(&other.window);
    server.roundtrip(&mut client);
    assert_eq!(facts(&server.state).1, None);
    assert_eq!(
        verdict_as_dmabuf(&server.state),
        Some(Blocker::NoFullscreenWindow)
    );
}

#[test]
fn subsurface_with_content_is_an_extra_surface_but_an_empty_one_is_not() {
    let (mut server, mut client) = server();
    let app = fullscreen_window(&mut server, &mut client, None);
    let qh = client.queue.handle();
    let child = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_surface(&qh, ());
    let role =
        client
            .data
            .subcompositor
            .as_ref()
            .unwrap()
            .get_subsurface(&child, &app.surface, &qh, ());
    role.set_position(20, 20);
    child.commit();
    app.surface.commit();
    server.roundtrip(&mut client);
    assert_clean(&server.state);

    attach(&server, &client, &child, (64, 48));
    child.commit();
    app.surface.commit();
    server.roundtrip(&mut client);
    assert_window_fact(
        &server.state,
        WindowFacts {
            extra_surfaces: true,
            ..clean_window()
        },
        Blocker::ExtraSurfaces,
    );
}

#[test]
fn popup_is_an_extra_surface() {
    let (mut server, mut client) = server();
    let app = fullscreen_window(&mut server, &mut client, None);
    let qh = client.queue.handle();
    let positioner = client
        .data
        .wm_base
        .as_ref()
        .unwrap()
        .create_positioner(&qh, ());
    positioner.set_size(120, 80);
    positioner.set_anchor_rect(100, 100, 1, 1);
    positioner.set_anchor(Anchor::TopLeft);
    positioner.set_gravity(Gravity::BottomRight);
    let surface = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_surface(&qh, ());
    let xdg = client
        .data
        .wm_base
        .as_ref()
        .unwrap()
        .get_xdg_surface(&surface, &qh, ());
    let _popup = xdg.get_popup(Some(&app.xdg), &positioner, &qh, ());
    positioner.destroy();
    surface.commit();
    server.roundtrip(&mut client);
    xdg.ack_configure(client.latest_configure(&xdg));
    xdg.set_window_geometry(0, 0, 120, 80);
    attach(&server, &client, &surface, (120, 80));
    surface.commit();
    server.roundtrip(&mut client);
    assert_window_fact(
        &server.state,
        WindowFacts {
            extra_surfaces: true,
            ..clean_window()
        },
        Blocker::ExtraSurfaces,
    );
}

#[test]
fn dialog_is_an_extra_surface_and_its_scrim_blocks_first() {
    let (mut server, mut client) = server();
    let app = fullscreen_window(&mut server, &mut client, None);
    server.state.config.appearance.dim_behind_modal = false;
    let _dialog = server.window_with_parent(&mut client, 200, 150, Some(&app.toplevel));
    server.state.advance_modal_dim();
    assert_eq!(
        server.state.fullscreen_window_on(&server.state.output),
        Some(app.window.clone())
    );
    assert_window_fact(
        &server.state,
        WindowFacts {
            extra_surfaces: true,
            ..clean_window()
        },
        Blocker::ExtraSurfaces,
    );

    server.state.config.appearance.dim_behind_modal = true;
    server.state.advance_modal_dim();
    let (scene, window) = facts(&server.state);
    assert_eq!(
        scene,
        SceneFacts {
            modal_scrim: true,
            ..SceneFacts::default()
        }
    );
    assert_eq!(
        window,
        Some(WindowFacts {
            extra_surfaces: true,
            ..clean_window()
        })
    );
    assert_eq!(verdict_as_dmabuf(&server.state), Some(Blocker::ModalScrim));
}

#[test]
fn client_shadow_margin_leaves_the_root_buffer_off_the_output_corner() {
    let (mut server, mut client) = server();
    let app = fullscreen_window(&mut server, &mut client, None);
    // Same buffer size; the window geometry excludes a 10 px shadow.
    app.xdg
        .set_window_geometry(10, 10, OUTPUT.0 - 20, OUTPUT.1 - 20);
    attach(&server, &client, &app.surface, OUTPUT);
    app.surface.commit();
    server.roundtrip(&mut client);
    assert_window_fact(
        &server.state,
        WindowFacts {
            covers_output: false,
            ..clean_window()
        },
        Blocker::NotCoveringOutput,
    );
}

#[test]
fn buffer_larger_than_the_output_is_a_size_mismatch() {
    let (mut server, mut client) = server();
    let app = fullscreen_window(&mut server, &mut client, None);
    attach(&server, &client, &app.surface, (1024, 768));
    app.surface.commit();
    server.roundtrip(&mut client);
    assert_window_fact(
        &server.state,
        WindowFacts {
            buffer_size: (1024, 768),
            ..clean_window()
        },
        Blocker::SizeMismatch,
    );
}

#[test]
fn buffer_scale_other_than_the_output_scale_is_a_transform_mismatch() {
    let (mut server, mut client) = server();
    let app = fullscreen_window(&mut server, &mut client, None);
    // The same pixels at scale 2 are a 400x300 logical surface.
    app.surface.set_buffer_scale(2);
    attach(&server, &client, &app.surface, OUTPUT);
    app.surface.commit();
    server.roundtrip(&mut client);
    assert_window_fact(
        &server.state,
        WindowFacts {
            transform_matches: false,
            ..clean_window()
        },
        Blocker::TransformMismatch,
    );
}

#[test]
fn rotated_buffer_is_a_transform_mismatch() {
    let (mut server, mut client) = server();
    let app = fullscreen_window(&mut server, &mut client, None);
    // A portrait buffer rotated into the landscape output.
    app.surface.set_buffer_transform(wl_output::Transform::_90);
    attach(&server, &client, &app.surface, (OUTPUT.1, OUTPUT.0));
    app.surface.commit();
    server.roundtrip(&mut client);
    assert_window_fact(
        &server.state,
        WindowFacts {
            transform_matches: false,
            ..clean_window()
        },
        Blocker::TransformMismatch,
    );
}

/// Binds `wp_viewporter` on a queue of its own; the shared fixture does
/// not bind it.
#[derive(Default)]
struct ViewporterGlobals {
    viewporter: Option<WpViewporter>,
}

impl Dispatch<WlRegistry, ()> for ViewporterGlobals {
    fn event(
        state: &mut Self,
        registry: &WlRegistry,
        event: wl_registry::Event,
        _: &(),
        _: &Connection,
        qh: &QueueHandle<Self>,
    ) {
        if let wl_registry::Event::Global {
            name, interface, ..
        } = event
        {
            if interface == "wp_viewporter" {
                state.viewporter = Some(registry.bind(name, 1, qh, ()));
            }
        }
    }
}

delegate_noop!(ViewporterGlobals: ignore WpViewporter);
delegate_noop!(ViewporterGlobals: ignore WpViewport);

#[test]
fn cropping_viewport_counts_as_decoration() {
    let (mut server, mut client) = server();
    let app = fullscreen_window(&mut server, &mut client, None);
    let mut queue: EventQueue<ViewporterGlobals> = client.connection.new_event_queue();
    let mut globals = ViewporterGlobals::default();
    let _registry = client
        .connection
        .display()
        .get_registry(&queue.handle(), ());
    server.roundtrip(&mut client);
    queue
        .dispatch_pending(&mut globals)
        .expect("registry events");
    let viewporter = globals.viewporter.clone().expect("wp_viewporter global");
    let viewport = viewporter.get_viewport(&app.surface, &queue.handle(), ());

    // Destination equal to the buffer: nothing is cropped or scaled.
    viewport.set_destination(OUTPUT.0, OUTPUT.1);
    app.surface.commit();
    server.roundtrip(&mut client);
    assert_clean(&server.state);

    // Show the top-left quarter stretched over the output.
    viewport.set_source(0.0, 0.0, f64::from(OUTPUT.0 / 2), f64::from(OUTPUT.1 / 2));
    app.surface.commit();
    server.roundtrip(&mut client);
    queue
        .dispatch_pending(&mut globals)
        .expect("viewporter events");
    assert_window_fact(
        &server.state,
        WindowFacts {
            decorated: true,
            ..clean_window()
        },
        Blocker::Decorated,
    );
}

#[test]
fn server_decorations_are_dropped_in_fullscreen() {
    let (mut server, mut client) = server();
    let window = server.ssd_window(&mut client, 200, 150);
    server.state.set_fullscreen(&window.window, true);
    server.roundtrip(&mut client);
    window
        .xdg
        .ack_configure(client.latest_configure(&window.xdg));
    attach(&server, &client, &window.surface, OUTPUT);
    window.xdg.set_window_geometry(0, 0, OUTPUT.0, OUTPUT.1);
    window.surface.commit();
    server.roundtrip(&mut client);
    // The titlebar is not drawn over a fullscreen window, so it is no reason.
    assert_clean(&server.state);
}

#[test]
fn window_rule_opacity_is_translucent() {
    use crate::window_rules::{parse_window_rules, RawWindowRule};
    let (mut server, mut client) = server();
    server.state.config.window_rules = parse_window_rules(vec![RawWindowRule {
        title: Some("translucent game".into()),
        opacity: Some(0.8),
        ..RawWindowRule::default()
    }])
    .unwrap();
    let _app = fullscreen_window(&mut server, &mut client, Some("translucent game"));
    assert_window_fact(
        &server.state,
        WindowFacts {
            opacity: 0.8,
            ..clean_window()
        },
        Blocker::Translucent,
    );
}

fn layer_surface(server: &mut TestServer, client: &mut TestClient, layer: Layer) {
    let qh = client.queue.handle();
    let surface = client
        .data
        .compositor
        .as_ref()
        .unwrap()
        .create_surface(&qh, ());
    let role = client.data.layer_shell.as_ref().unwrap().get_layer_surface(
        &surface,
        client.data.output.as_ref(),
        layer,
        "scanout-facts".into(),
        &qh,
        (),
    );
    role.set_size(100, 30);
    surface.commit();
    server.roundtrip(client);
    let serial = client
        .data
        .layer_configures
        .iter()
        .rev()
        .find(|(other, ..)| other == &role)
        .unwrap()
        .1;
    role.ack_configure(serial);
    attach(server, client, &surface, (100, 30));
    surface.commit();
    server.roundtrip(client);
}

#[test]
fn overlay_layer_blocks_but_top_layer_is_drawn_below_fullscreen() {
    let (mut server, mut client) = server();
    let _app = fullscreen_window(&mut server, &mut client, None);
    layer_surface(&mut server, &mut client, Layer::Top);
    assert_clean(&server.state);
    layer_surface(&mut server, &mut client, Layer::Overlay);
    assert_scene_fact(
        &server.state,
        SceneFacts {
            visible_overlay_layers: 1,
            ..SceneFacts::default()
        },
        Blocker::OverlayLayer,
    );
}

#[test]
fn session_lock_blocks() {
    let (mut server, mut client) = server();
    let _app = fullscreen_window(&mut server, &mut client, None);
    server.state.lock = LockState::Locked;
    assert_scene_fact(
        &server.state,
        SceneFacts {
            locked: true,
            ..SceneFacts::default()
        },
        Blocker::Locked,
    );
}

#[test]
fn overview_blocks() {
    let (mut server, mut client) = server();
    let _app = fullscreen_window(&mut server, &mut client, None);
    server.state.toggle_overview();
    assert_scene_fact(
        &server.state,
        SceneFacts {
            overview_open: true,
            ..SceneFacts::default()
        },
        Blocker::OverviewOpen,
    );
}

#[test]
fn window_switcher_blocks() {
    let (mut server, mut client) = server();
    let _app = fullscreen_window(&mut server, &mut client, None);
    server.state.switcher = crate::switcher::WindowSwitcher::open_from_entries(
        server.state.switcher_entries(),
        server.state.focus.is_some(),
        false,
    );
    assert!(server.state.switcher.is_some());
    assert_scene_fact(
        &server.state,
        SceneFacts {
            switcher_open: true,
            ..SceneFacts::default()
        },
        Blocker::SwitcherOpen,
    );
}

#[test]
fn osd_blocks() {
    let (mut server, mut client) = server();
    let _app = fullscreen_window(&mut server, &mut client, None);
    server.state.show_osd(crate::osd::OsdKind::Reload);
    assert_scene_fact(
        &server.state,
        SceneFacts {
            osd_active: true,
            ..SceneFacts::default()
        },
        Blocker::OsdActive,
    );
}

#[test]
fn zoom_blocks() {
    let (mut server, mut client) = server();
    let _app = fullscreen_window(&mut server, &mut client, None);
    server.state.zoom_factor = 2.0;
    assert_scene_fact(
        &server.state,
        SceneFacts {
            zoomed: true,
            ..SceneFacts::default()
        },
        Blocker::Zoomed,
    );
}

#[test]
fn software_cursor_blocks_unless_the_client_hides_it() {
    let (mut server, mut client) = server();
    let _app = fullscreen_window(&mut server, &mut client, None);
    // A configured theme makes the named cursor a software element here.
    server.state.config.cursor.theme = Some("default".into());
    assert_scene_fact(
        &server.state,
        SceneFacts {
            software_cursor_on_primary: true,
            ..SceneFacts::default()
        },
        Blocker::SoftwareCursor,
    );
    server.state.cursor_status = CursorImageStatus::Hidden;
    assert_clean(&server.state);
}

#[test]
fn opening_fade_of_a_dialog_blocks_but_the_fullscreen_window_never_fades() {
    let (mut server, mut client) = server();
    server.state.config.window_animation_ms = 250;
    server.state.config.appearance.dim_behind_modal = false;
    let app = fullscreen_window(&mut server, &mut client, None);
    // A fullscreen window gets no opening fade, so nothing is in flight.
    assert_clean(&server.state);

    let _dialog = server.window_with_parent(&mut client, 200, 150, Some(&app.toplevel));
    let (scene, window) = facts(&server.state);
    assert_eq!(
        scene,
        SceneFacts {
            active_animations: 1,
            ..SceneFacts::default()
        }
    );
    assert_eq!(
        window,
        Some(WindowFacts {
            extra_surfaces: true,
            ..clean_window()
        })
    );
    assert_eq!(verdict_as_dmabuf(&server.state), Some(Blocker::Animating));
}

mod retirement_feedback_tests;
