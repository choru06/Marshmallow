// SPDX-License-Identifier: GPL-3.0-or-later
//! Release comparisons use real Wayland commits and read back the result to
//! include completion of the work, not just queuing commands to the GPU.
use super::*;
use crate::{
    backend::headless::{self, HeadlessBackend},
    focus_ring::{AppearanceConfig, FocusRingPaint},
    test_support::{TestClient, TestServer},
};
use wayland_client::protocol::{wl_buffer::WlBuffer, wl_surface::WlSurface};
use wayland_protocols_wlr::layer_shell::v1::client::zwlr_layer_shell_v1::Layer as ClientLayer;

struct Panels {
    server: TestServer,
    client: TestClient,
    backend: HeadlessBackend,
    paint: FocusRingPaint,
    appearance: AppearanceConfig,
    lower: WlSurface,
    glass: WlSurface,
    buffers: Vec<WlBuffer>,
}

impl Panels {
    fn new(gles: bool) -> Self {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let qh = client.queue.handle();
        let mut panel = |layer| {
            let root = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
            let role = client.data.layer_shell.as_ref().unwrap().get_layer_surface(
                &root, client.data.output.as_ref(), layer, "glass".into(), &qh, (),
            );
            role.set_size(640, 400);
            role.set_exclusive_zone(-1);
            root.commit();
            server.roundtrip(&mut client);
            role.ack_configure(client.data.layer_configures.last().unwrap().1);
            root
        };
        let lower = panel(ClientLayer::Background);
        let glass = panel(ClientLayer::Overlay);
        let buffers = [0xffff0000, 0xff0000ff, 0x40404040, 0x20202020, 0].into_iter()
            .map(|color| server.buffer_color(&client, 640, 400, color)).collect();
        let (backend, _) = headless::init_with_renderer((800, 600), 60_000, gles, None).unwrap();
        let mut result = Self {
            server, client, backend, lower, glass, buffers, paint: FocusRingPaint::default(),
            appearance: AppearanceConfig {
                blur_enabled: true, blur_layer_surfaces: true, blur_radius: 12,
                blur_passes: 3, blur_noise: 0.0, ..Default::default()
            },
        };
        result.commit(0);
        result.commit(2);
        result
    }

    fn commit(&mut self, index: usize) {
        let surface = if index < 2 { &self.lower } else { &self.glass };
        surface.attach(Some(&self.buffers[index]), 0, 0);
        surface.damage_buffer(0, 0, 640, 400);
        surface.commit();
        self.server.roundtrip(&mut self.client);
    }

    fn render(&mut self) -> Vec<u8> {
        capture_windows_with(&self.server, &mut self.backend, &self.paint, &self.appearance,
            &[], vec![], false, None).rgba
    }
}

#[test]
fn a_transparent_first_commit_never_becomes_the_frosted_source() {
    let mut panel = Panels::new(false);
    panel.commit(4);
    let clear = panel.render();
    panel.commit(2);
    let frosted = panel.render();
    assert_ne!(clear, frosted);
    let mut fresh = Panels::new(false);
    assert_eq!(frosted, fresh.render());
    panel.commit(4);
    assert_eq!(clear, panel.render());
    panel.commit(2);
    assert_eq!(frosted, panel.render());
    panel.commit(4);
    panel.commit(1);
    panel.render();
    panel.commit(2);
    fresh.commit(1);
    let blue = panel.render();
    assert_ne!(frosted, blue);
    assert_eq!(blue, fresh.render());
}

#[test]
#[ignore = "requires surfaceless EGL; run with LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless"]
fn gles_moving_glass_reuses_only_the_unchanged_lower_scene() {
    let runs = || gles_blur::BLUR_RUNS.with(std::cell::Cell::get);
    let mut panel = Panels::new(true);
    let original = panel.render();
    assert_eq!(runs(), 1);
    panel.commit(3);
    assert_ne!(original, panel.render());
    panel.commit(4);
    let transparent = panel.render();
    assert_eq!(&transparent[(300 * 800 + 400) * 4..][..4], &[255, 0, 0, 255]);
    panel.commit(2);
    assert_eq!(original, panel.render());
    assert_eq!(runs(), 1, "only the mask and client pixels changed");
    panel.commit(1);
    let blue = panel.render();
    assert_ne!(blue, original);
    assert_eq!(runs(), 2, "a lower buffer commit must invalidate the filter");
    panel.appearance.blur_radius = 3;
    panel.render();
    assert_eq!(runs(), 3, "changed blur parameters must invalidate the filter");
    let (fresh, _) = headless::init_with_renderer((800, 600), 60_000, true, None).unwrap();
    panel.backend = fresh;
    panel.render();
    assert_eq!(runs(), 4, "a different renderer must never sample cached textures");
}

#[test]
#[ignore = "release comparison with surfaceless Mesa"]
fn measure_animated_panel() {
    for gles in [false, true] {
        let mut panel = Panels::new(gles);
        let before = gles_blur::BLUR_RUNS.with(std::cell::Cell::get);
        let first = panel.render();
        let mut samples = Vec::new();
        for index in 0..24 {
            panel.commit(if index % 2 == 0 { 3 } else { 2 });
            let start = Instant::now();
            let pixels = panel.render();
            samples.push(start.elapsed().as_micros());
            assert_eq!(first == pixels, index % 2 != 0);
        }
        samples.sort_unstable();
        let chains = gles_blur::BLUR_RUNS.with(std::cell::Cell::get) - before;
        eprintln!("animated-panel gles={gles} p50_us={} p95_us={} chains={chains}", samples[11], samples[22]);
    }
}

#[test]
fn unchanged_decorated_windows_do_not_resubmit_pixels() {
    let mut server = TestServer::new();
    server.state.config.window_animation_ms = 0;
    let mut client = server.connect();
    let first = server.window(&mut client, 160, 90);
    let second = server.window(&mut client, 180, 120);
    server.state.space.map_element(first.window.clone(), (10, 50), false);
    server.state.space.map_element(second.window.clone(), (330, 250), false);
    server.state.refresh();
    let stats = |server: &TestServer| {
        server.state.frame_stats.to_json(&[(server.state.output.name(), 60_000)], Duration::from_secs(1))
    };
    server.state.render_frame();
    let first_frame = stats(&server);
    for _ in 0..3 { server.state.render_frame(); }
    assert_eq!(stats(&server), first_frame, "clean windows must not acquire new damage identities");
    server.state.activate_window(&first.window);
    server.state.render_frame();
    assert_ne!(stats(&server), first_frame, "moving focus must still repaint the changed effects");
}

#[test]
#[ignore = "release comparison of unchanged client dispatch and frame preparation"]
fn measure_desktop_dispatch() {
    use std::hint::black_box;
    for count in [0, 8, 32] {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let _windows: Vec<_> = (0..count).map(|_| server.window(&mut client, 150, 110)).collect();
        server.state.config.window_animation_ms = 0;
        server.state.refresh();
        let start = Instant::now();
        for _ in 0..2000 {
            black_box(&mut server.state).refresh();
        }
        let refresh = start.elapsed().as_nanos() / 2000;
        for _ in 0..8 { server.state.render_frame(); }
        let start = Instant::now();
        for _ in 0..400 {
            black_box(&mut server.state).render_frame();
        }
        eprintln!("desktop windows={count} dispatch_ns={refresh} frame_ns={}", start.elapsed().as_nanos() / 400);
    }
}
