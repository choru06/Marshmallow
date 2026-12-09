// SPDX-License-Identifier: GPL-3.0-or-later
//! Real nested EGL regressions: callback-only clients must neither spin nor
//! repaint an unchanged output. Run on the private Xvfb used by compositor CI.

use super::*;

fn voluntary_switches(pid: u32) -> u64 {
    let status = fs::read_to_string(format!("/proc/{pid}/status")).unwrap();
    status
        .lines()
        .find_map(|line| {
            line.strip_prefix("voluntary_ctxt_switches:")
                .map(|value| value.trim().parse().unwrap())
        })
        .unwrap()
}

#[test]
fn headless_idle_loop_does_not_poll_at_refresh_rate() {
    let compositor = Compositor::start(&[]);
    // Let socket setup and the first output repaint settle. With no clients,
    // only the 250ms maintenance heartbeat should wake the compositor.
    thread::sleep(Duration::from_millis(200));
    let before = voluntary_switches(compositor.child.id());
    thread::sleep(Duration::from_millis(800));
    let after = voluntary_switches(compositor.child.id());
    assert!(
        after.saturating_sub(before) < 20,
        "idle compositor woke {} times in 800ms",
        after.saturating_sub(before)
    );
}

#[test]
#[ignore = "requires private Xvfb and Mesa software GLES"]
fn nested_render_callback_only_commits_are_paced_and_skip_unchanged_pixels() {
    assert_eq!(std::env::var("MM_NESTED_TEST").as_deref(), Ok("1"));
    assert!(std::env::var("DISPLAY").unwrap().starts_with(':'));
    assert!(std::env::var_os("WAYLAND_DISPLAY").is_none());
    let compositor = Compositor::start_with(&["--backend", "winit"], |runtime, command| {
        let log = File::create(runtime.join("render.log")).unwrap();
        command.env("RUST_LOG", "warn,smithay::backend::renderer::damage=trace,marshmallow_compositor::backend::winit=trace")
            .stderr(Stdio::from(log));
    });
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let window = create_toplevel(&client, &qh, "Unchanged callback client");
    map_toplevel(&mut queue, &mut client, &window, (320, 240), 0xff_12_34_56);
    wait_until(&mut queue, &mut client, "mapped window", |c| {
        c.keyboard_focus.as_ref() == Some(&window.surface)
    });

    // Unlike the general fixture, do not add a ten-millisecond client delay:
    // only the compositor's advertised output rate should pace this stream.
    let deadline = Instant::now() + TIMEOUT;
    for tag in 1..=20 {
        window.surface.frame(&qh, tag);
        window.surface.commit();
        while !client.frame_callbacks.iter().any(|&(seen, _)| seen == tag) {
            assert!(Instant::now() < deadline, "callback-only commit stalled");
            queue.roundtrip(&mut client).unwrap();
        }
    }
    let first = client.frame_callbacks.first().unwrap().1;
    let last = client.frame_callbacks.last().unwrap().1;
    assert!(
        last.wrapping_sub(first) >= 285,
        "20 callbacks ran faster than the 60 Hz output: {} ms",
        last.wrapping_sub(first)
    );
    let log = fs::read_to_string(compositor.runtime_dir.join("render.log")).unwrap();
    let ages: Vec<usize> = log
        .lines()
        .filter(|line| line.contains("nested buffer age"))
        .filter_map(|line| {
            line.split("buffer_age=")
                .nth(1)?
                .split_whitespace()
                .next()?
                .parse()
                .ok()
        })
        .collect();
    assert!(
        !ages.is_empty(),
        "nested rendering did not report its buffer ages"
    );
    if ages.iter().any(|age| *age > 0) {
        assert!(
            log.contains("no damage, skipping rendering"),
            "known-age unchanged commits still repainted the output; render log:\n{log}"
        );
    } else {
        // Some EGL implementations do not support buffer age. They must keep
        // the full-repaint fallback; the callback-rate assertion still applies.
        eprintln!("EGL returned only unknown buffer ages; partial-repaint assertion unavailable");
    }
}
