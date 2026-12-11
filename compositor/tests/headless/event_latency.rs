// SPDX-License-Identifier: GPL-3.0-or-later
//! Opt-in measurement: how fast a window map/unmap reaches the shell through
//! (A) `marshmallow-daemon` stdout (wlr-foreign-toplevel client → JSON line) and
//! (B) the compositor IPC `subscribe` stream, plus the follow-up `windows` query
//! a direct consumer needs because events only carry counts.
//!
//! Not a regression test: it is `#[ignore]` and needs the daemon binary.
//!
//! ```sh
//! MARSHMALLOW_BENCH_DAEMON=/path/to/marshmallow-daemon \
//! MARSHMALLOW_BENCH_ROUNDS=100 \
//! cargo test --locked --release --test headless event_latency -- --ignored --nocapture
//! ```
//!
//! The daemon only talks to the compositor over Wayland, exactly as in a session;
//! no daemon code is linked here.

use super::*;
use std::io::{BufRead, BufReader};
use std::sync::mpsc;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Seen {
    /// `true` when the bench window with this round is present.
    Daemon { round: u32, present: bool },
    IpcEvent { count: usize },
    IpcQuery { round: u32, present: bool },
}

fn bench_title(round: u32) -> String {
    format!("mm-bench-{round}")
}

fn ipc_request(path: &Path, request: &str) -> String {
    let mut stream = UnixStream::connect(path).expect("connect compositor IPC");
    stream.write_all(format!("{request}\n").as_bytes()).expect("write IPC request");
    let _ = stream.shutdown(std::net::Shutdown::Write);
    let mut response = String::new();
    std::io::Read::read_to_string(&mut stream, &mut response).expect("read IPC response");
    response
}

fn round_of(line: &str) -> Option<u32> {
    let start = line.find("\"mm-bench-")? + "\"mm-bench-".len();
    let digits: String = line[start..].chars().take_while(char::is_ascii_digit).collect();
    digits.parse().ok()
}

fn percentile(sorted: &[Duration], p: f64) -> Duration {
    if sorted.is_empty() {
        return Duration::ZERO;
    }
    let index = ((sorted.len() - 1) as f64 * p).round() as usize;
    sorted[index]
}

fn report(label: &str, samples: &mut [Duration]) {
    samples.sort();
    let micros = |d: Duration| d.as_secs_f64() * 1e6;
    let mean = samples.iter().map(|d| micros(*d)).sum::<f64>() / samples.len().max(1) as f64;
    println!(
        "{label:<34} n={:<4} p50={:>8.0}µs p95={:>8.0}µs max={:>8.0}µs mean={:>8.0}µs",
        samples.len(),
        micros(percentile(samples, 0.5)),
        micros(percentile(samples, 0.95)),
        micros(*samples.last().unwrap_or(&Duration::ZERO)),
        mean,
    );
}

/// Wait for the first observation of a path that satisfies `want`, discarding
/// earlier (stale or intermediate) ones.
fn wait_seen(rx: &mpsc::Receiver<(Instant, Seen)>, what: &str, want: impl Fn(Seen) -> bool) -> Instant {
    let deadline = Instant::now() + TIMEOUT;
    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        match rx.recv_timeout(remaining) {
            Ok((at, seen)) if want(seen) => return at,
            Ok(_) => continue,
            Err(err) => panic!("{what}: {err}"),
        }
    }
}

#[test]
#[ignore = "measurement; needs MARSHMALLOW_BENCH_DAEMON"]
fn event_latency() {
    let Some(daemon) = std::env::var_os("MARSHMALLOW_BENCH_DAEMON") else {
        eprintln!("MARSHMALLOW_BENCH_DAEMON is not set; skipping");
        return;
    };
    let rounds: u32 = std::env::var("MARSHMALLOW_BENCH_ROUNDS")
        .ok()
        .and_then(|value| value.parse().ok())
        .unwrap_or(60)
        .clamp(1, 500);
    let gap_ms: u64 = std::env::var("MARSHMALLOW_BENCH_GAP_MS")
        .ok()
        .and_then(|value| value.parse().ok())
        .unwrap_or(20)
        .clamp(1, 2000);
    // Extra compositor arguments, e.g. `--headless-gles`.
    let extra = std::env::var("MARSHMALLOW_BENCH_ARGS").unwrap_or_default();
    let extra: Vec<&str> = extra.split_whitespace().collect();

    let compositor = Compositor::start(&extra);
    let ipc_path = compositor.runtime_dir.join("marshmallow-compositor-wayland-test.sock");
    let deadline = Instant::now() + TIMEOUT;
    while !ipc_path.exists() {
        assert!(Instant::now() < deadline, "compositor IPC socket did not appear");
        thread::sleep(Duration::from_millis(20));
    }

    // (A) daemon: one window-state JSON line per change on stdout.
    let (daemon_tx, daemon_rx) = mpsc::channel();
    let mut daemon_child = Command::new(&daemon)
        .env("XDG_RUNTIME_DIR", &compositor.runtime_dir)
        .env("WAYLAND_DISPLAY", "wayland-test")
        .env("MARSHMALLOW_COMPOSITOR", "marshmallow")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .expect("start marshmallow-daemon");
    let daemon_out = daemon_child.stdout.take().expect("daemon stdout");
    thread::spawn(move || {
        for line in BufReader::new(daemon_out).lines() {
            let Ok(line) = line else { break };
            let at = Instant::now();
            if !line.contains("\"windows\"") {
                continue;
            }
            let seen = match round_of(&line) {
                Some(round) => Seen::Daemon { round, present: true },
                None => Seen::Daemon { round: 0, present: false },
            };
            if daemon_tx.send((at, seen)).is_err() {
                break;
            }
        }
    });

    // (B) compositor IPC: subscribe, then re-query `windows` on each count change.
    let (event_tx, event_rx) = mpsc::channel();
    let (query_tx, query_rx) = mpsc::channel();
    let subscribe_path = ipc_path.clone();
    let query_path = ipc_path.clone();
    thread::spawn(move || {
        let mut stream = UnixStream::connect(&subscribe_path).expect("connect IPC subscribe");
        stream.write_all(b"subscribe\n").expect("subscribe");
        for line in BufReader::new(stream).lines() {
            let Ok(line) = line else { break };
            let at = Instant::now();
            let Some(rest) = line.strip_prefix("{\"event\":\"windows_changed\",\"count\":") else {
                continue;
            };
            let count = rest.trim_end_matches('}').parse().unwrap_or(usize::MAX);
            if event_tx.send((at, Seen::IpcEvent { count })).is_err() {
                break;
            }
            let response = ipc_request(&query_path, "windows");
            let at = Instant::now();
            let seen = match round_of(&response) {
                Some(round) => Seen::IpcQuery { round, present: true },
                None => Seen::IpcQuery { round: 0, present: false },
            };
            if query_tx.send((at, seen)).is_err() {
                break;
            }
        }
    });

    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    // Let both observers publish their baseline before the first round.
    thread::sleep(Duration::from_millis(500));
    while daemon_rx.try_recv().is_ok() {}
    while event_rx.try_recv().is_ok() {}
    while query_rx.try_recv().is_ok() {}

    let mut daemon_map = Vec::new();
    let mut daemon_unmap = Vec::new();
    let mut event_map = Vec::new();
    let mut event_unmap = Vec::new();
    let mut query_map = Vec::new();
    let mut query_unmap = Vec::new();
    let mut buffer_prep = Vec::new();

    for round in 1..=rounds {
        let title = bench_title(round);
        let window = create_toplevel(&client, &qh, &title);
        client.xdg_configure = None;
        window.surface.commit();
        wait_until(&mut queue, &mut client, "initial xdg configure", |c| c.xdg_configure.is_some());

        // Prepare the buffer first: shm file I/O is client cost, not delivery.
        let (xdg_surface, serial) = client.xdg_configure.take().expect("xdg configure");
        xdg_surface.ack_configure(serial);
        let prep = Instant::now();
        let buffer = client.buffer(&qh, 320, 200, 0xff_ff_cc_dd);
        buffer_prep.push(prep.elapsed());
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.damage_buffer(0, 0, 320, 200);
        // The mapping commit is the trigger.
        let start = Instant::now();
        window.surface.commit();
        queue.flush().expect("flush map");
        let event = wait_seen(&event_rx, "IPC map event", |s| s == Seen::IpcEvent { count: 1 });
        let query = wait_seen(&query_rx, "IPC map query", |s| s == Seen::IpcQuery { round, present: true });
        let daemon_at = wait_seen(&daemon_rx, "daemon map record", |s| s == Seen::Daemon { round, present: true });
        event_map.push(event - start);
        query_map.push(query - start);
        daemon_map.push(daemon_at - start);
        queue.roundtrip(&mut client).expect("drain map events");

        let start = Instant::now();
        window.toplevel.destroy();
        window.xdg_surface.destroy();
        window.surface.destroy();
        queue.flush().expect("flush unmap");
        let event = wait_seen(&event_rx, "IPC unmap event", |s| s == Seen::IpcEvent { count: 0 });
        let query = wait_seen(&query_rx, "IPC unmap query", |s| matches!(s, Seen::IpcQuery { present: false, .. }));
        let daemon_at = wait_seen(&daemon_rx, "daemon unmap record", |s| matches!(s, Seen::Daemon { present: false, .. }));
        event_unmap.push(event - start);
        query_unmap.push(query - start);
        daemon_unmap.push(daemon_at - start);
        queue.roundtrip(&mut client).expect("drain unmap events");
        // Keep rounds apart so one round's late observation cannot satisfy the next.
        // A longer gap also lets open/close animations finish before the next map.
        thread::sleep(Duration::from_millis(gap_ms));
        while daemon_rx.try_recv().is_ok() {}
        while event_rx.try_recv().is_ok() {}
        while query_rx.try_recv().is_ok() {}
    }

    let slow = event_map.iter().filter(|d| **d > Duration::from_millis(8)).count();
    println!(
        "\n== window event latency, trigger commit → observer ({rounds} rounds, gap {gap_ms}ms, args {extra:?}) =="
    );
    println!("map rounds with IPC event > 8ms: {slow}");
    let worst = |samples: &[Duration]| {
        samples.iter().enumerate().max_by_key(|(_, d)| **d).map(|(i, _)| i + 1).unwrap_or(0)
    };
    println!(
        "worst round: buffer prep #{}, map query #{}, map daemon #{}",
        worst(&buffer_prep), worst(&query_map), worst(&daemon_map)
    );
    report("client shm buffer prep (excluded)", &mut buffer_prep);
    report("map   A daemon stdout record", &mut daemon_map);
    report("map   B IPC windows_changed", &mut event_map);
    report("map   B IPC event + windows query", &mut query_map);
    report("unmap A daemon stdout record", &mut daemon_unmap);
    report("unmap B IPC windows_changed", &mut event_unmap);
    report("unmap B IPC event + windows query", &mut query_unmap);

    let _ = daemon_child.kill();
    let _ = daemon_child.wait();
}
