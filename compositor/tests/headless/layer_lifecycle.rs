// SPDX-License-Identifier: GPL-3.0-or-later
//! Exercise layer mapping through the real Wayland socket, including the
//! configure handshake which must be repeated after a null-buffer unmap.

use super::*;

fn maximized_window(queue: &mut EventQueue<Client>, client: &mut Client) -> Toplevel {
    let window = create_toplevel(client, &queue.handle(), "layer lifecycle observer");
    window.toplevel.set_maximized();
    map_toplevel(queue, client, &window, OUTPUT_SIZE, 0xff_20_40_60);
    wait_until(queue, client, "observer focus", |c| {
        c.keyboard_focus.as_ref() == Some(&window.surface)
    });
    assert_eq!(client.toplevel_size, Some((1280, 800)));
    window
}

fn pending_exclusive_layer(client: &Client, qh: &QueueHandle<Client>) -> (WlSurface, ZwlrLayerSurfaceV1) {
    let surface = Client::global(&client.compositor, "wl_compositor").create_surface(qh, ());
    let layer = Client::global(&client.layer_shell, "zwlr_layer_shell_v1").get_layer_surface(
        &surface, None, zwlr_layer_shell_v1::Layer::Top, "lifecycle-test".into(), qh, (),
    );
    set_bar_geometry(&layer, 40);
    layer.set_exclusive_zone(40);
    layer.set_keyboard_interactivity(zwlr_layer_surface_v1::KeyboardInteractivity::Exclusive);
    (surface, layer)
}

fn set_bar_geometry(layer: &ZwlrLayerSurfaceV1, height: u32) {
    layer.set_size(0, height);
    layer.set_anchor(zwlr_layer_surface_v1::Anchor::Top
        | zwlr_layer_surface_v1::Anchor::Left | zwlr_layer_surface_v1::Anchor::Right);
}

fn initial_configure(queue: &mut EventQueue<Client>, client: &mut Client, surface: &WlSurface) -> (u32, u32, u32) {
    client.layer_configure = None;
    surface.commit();
    wait_until(queue, client, "layer initial configure", |c| c.layer_configure.is_some());
    client.layer_configure.take().unwrap()
}

fn map_layer(queue: &mut EventQueue<Client>, client: &mut Client, surface: &WlSurface,
             layer: &ZwlrLayerSurfaceV1, configure: (u32, u32, u32)) {
    let (serial, width, height) = configure;
    layer.ack_configure(serial);
    let buffer = client.buffer(&queue.handle(), width as i32, height as i32, 0xff_60_40_20);
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, width as i32, height as i32);
    surface.commit();
    queue.roundtrip(client).expect("map layer");
}

#[test]
fn configured_but_unmapped_layer_has_neither_focus_nor_exclusive_zone() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let window = maximized_window(&mut queue, &mut client);
    let (surface, layer) = pending_exclusive_layer(&client, &queue.handle());
    let configure = initial_configure(&mut queue, &mut client, &surface);
    assert_eq!((configure.1, configure.2), (1280, 40));
    assert_eq!(client.keyboard_focus.as_ref(), Some(&window.surface));
    assert_eq!(client.toplevel_size, Some((1280, 800)));

    // Acknowledging a configure alone does not display a layer either.
    layer.ack_configure(configure.0);
    surface.commit();
    queue.roundtrip(&mut client).expect("empty acknowledged commit");
    assert_eq!(client.keyboard_focus.as_ref(), Some(&window.surface));
    assert_eq!(client.toplevel_size, Some((1280, 800)));
}

#[test]
fn null_buffer_unmaps_layer_and_remapping_resets_zone_and_interactivity() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let window = maximized_window(&mut queue, &mut client);
    let (surface, layer) = pending_exclusive_layer(&client, &queue.handle());
    let first = initial_configure(&mut queue, &mut client, &surface);
    map_layer(&mut queue, &mut client, &surface, &layer, first);
    wait_until(&mut queue, &mut client, "exclusive layer focus", |c| {
        c.keyboard_focus.as_ref() == Some(&surface) && c.toplevel_size == Some((1280, 760))
    });

    surface.attach(None, 0, 0);
    surface.commit();
    wait_until(&mut queue, &mut client, "layer unmap restores desktop", |c| {
        c.keyboard_focus.as_ref() == Some(&window.surface) && c.toplevel_size == Some((1280, 800))
    });

    // The protocol resets anchor/size as well: set only the geometry again.
    // Neither the old exclusive zone nor the old keyboard request may survive.
    set_bar_geometry(&layer, 30);
    let second = initial_configure(&mut queue, &mut client, &surface);
    assert_ne!(first.0, second.0);
    assert_eq!((second.1, second.2), (1280, 30));
    assert_eq!(client.keyboard_focus.as_ref(), Some(&window.surface));
    map_layer(&mut queue, &mut client, &surface, &layer, second);
    assert_eq!(client.keyboard_focus.as_ref(), Some(&window.surface));
    assert_eq!(client.toplevel_size, Some((1280, 800)));
}

#[test]
fn layer_dropping_keyboard_interactivity_returns_focus_to_the_window() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let window = maximized_window(&mut queue, &mut client);
    let (surface, layer) = pending_exclusive_layer(&client, &queue.handle());
    let configure = initial_configure(&mut queue, &mut client, &surface);
    map_layer(&mut queue, &mut client, &surface, &layer, configure);
    wait_until(&mut queue, &mut client, "exclusive layer focus", |c| c.keyboard_focus.as_ref() == Some(&surface));
    layer.set_keyboard_interactivity(zwlr_layer_surface_v1::KeyboardInteractivity::None);
    surface.commit();
    wait_until(&mut queue, &mut client, "released layer focus", |c| c.keyboard_focus.as_ref() == Some(&window.surface));
    layer.set_keyboard_interactivity(zwlr_layer_surface_v1::KeyboardInteractivity::OnDemand);
    surface.commit();
    queue.roundtrip(&mut client).expect("on-demand commit");
    assert_eq!(client.keyboard_focus.as_ref(), Some(&window.surface));
}

#[test]
fn destroying_wl_surface_without_layer_object_releases_focus_and_zone() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let window = maximized_window(&mut queue, &mut client);
    let (surface, layer) = pending_exclusive_layer(&client, &queue.handle());
    let configure = initial_configure(&mut queue, &mut client, &surface);
    map_layer(&mut queue, &mut client, &surface, &layer, configure);
    wait_until(&mut queue, &mut client, "exclusive layer focus", |c| c.keyboard_focus.as_ref() == Some(&surface));
    // Keep the layer protocol object alive: cleanup must also observe the
    // underlying wl_surface lifetime, not just layer_destroyed callbacks.
    surface.destroy();
    wait_until(&mut queue, &mut client, "destroyed layer cleanup", |c| {
        c.keyboard_focus.as_ref() == Some(&window.surface) && c.toplevel_size == Some((1280, 800))
    });
    layer.destroy();
    queue.roundtrip(&mut client).expect("late layer destruction");
}

#[test]
fn layer_buffer_before_initial_configure_ack_is_rejected() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let (surface, _layer) = pending_exclusive_layer(&client, &queue.handle());
    let _configure = initial_configure(&mut queue, &mut client, &surface);
    let buffer = client.buffer(&queue.handle(), 1280, 40, 0xff_ff_00_00);
    surface.attach(Some(&buffer), 0, 0);
    surface.commit();
    assert!(queue.roundtrip(&mut client).is_err(), "unacknowledged layer buffer must be a protocol error");
}

#[test]
fn configure_from_previous_mapping_cannot_authorize_remapping() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let (surface, layer) = pending_exclusive_layer(&client, &queue.handle());
    let configure = initial_configure(&mut queue, &mut client, &surface);
    map_layer(&mut queue, &mut client, &surface, &layer, configure);

    // Leave a previously issued configure outstanding, then unmap. Smithay
    // 0.7 retains pending configure serials, so the compositor must reject
    // their use across this mapping boundary.
    client.layer_configure = None;
    set_bar_geometry(&layer, 60);
    surface.commit();
    wait_until(&mut queue, &mut client, "pending resize configure", |c| c.layer_configure.is_some());
    let old_serial = client.layer_configure.take().unwrap().0;
    surface.attach(None, 0, 0);
    surface.commit();
    queue.roundtrip(&mut client).expect("unmap");
    set_bar_geometry(&layer, 40);
    let remap = initial_configure(&mut queue, &mut client, &surface);
    assert_ne!(old_serial, remap.0);
    layer.ack_configure(old_serial);
    let buffer = client.buffer(&queue.handle(), 1280, 40, 0xff_ff_00_00);
    surface.attach(Some(&buffer), 0, 0);
    surface.commit();
    assert!(queue.roundtrip(&mut client).is_err(), "a stale layer configure must not map the layer");
}

#[test]
fn releasing_a_buffer_after_layer_role_destruction_keeps_the_connection() {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    for _ in 0..3 {
        let (surface, layer) = create_bar(&mut queue, &mut client, BAR_HEIGHT, 0xff_20_40_60);
        layer.destroy();
        // Qt can destroy the role before releasing the wl_surface buffer.
        surface.attach(None, 0, 0);
        surface.commit();
        queue.roundtrip(&mut client).expect("release after layer role destruction");
        surface.destroy();
    }
    queue.roundtrip(&mut client).expect("connection is still usable");
}

#[test]
fn a_live_layer_still_rejects_zero_width_without_horizontal_anchors() {
    let compositor = Compositor::start(&[]);
    let (connection, mut queue, mut client) = compositor.connect();
    let (surface, layer) = create_bar(&mut queue, &mut client, BAR_HEIGHT, 0xff_20_40_60);
    layer.set_anchor(zwlr_layer_surface_v1::Anchor::Top);
    surface.commit();
    assert!(queue.roundtrip(&mut client).is_err(), "zero width requires both horizontal anchors");
    let error = connection.protocol_error().expect("layer protocol error");
    assert_eq!(error.object_interface, "zwlr_layer_surface_v1");
    assert_eq!(error.object_id, layer.id().protocol_id());
    assert_eq!(error.code, zwlr_layer_surface_v1::Error::InvalidSize as u32);
}
