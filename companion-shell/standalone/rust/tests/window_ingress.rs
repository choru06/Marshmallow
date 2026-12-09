// SPDX-License-Identifier: MIT
//! Actual daemon IPC, with an intentionally blocked compositor action.
use serde_json::{json, Value};
use std::{io::{BufRead, BufReader, Read, Write}, os::unix::net::UnixListener,
    path::{Path, PathBuf}, process::{Child, Command, Stdio}, sync::{Arc, atomic::{AtomicBool, AtomicUsize, Ordering}, mpsc},
    thread, time::{Duration, Instant}};

struct Cleanup(PathBuf, Arc<AtomicBool>);
impl Drop for Cleanup {
    fn drop(&mut self) {
        self.1.store(true, Ordering::SeqCst);
        let _ = std::fs::remove_dir_all(&self.0);
    }
}
struct Daemon(Child);
impl Drop for Daemon {
    fn drop(&mut self) { let _ = self.0.kill(); let _ = self.0.wait(); }
}

fn action(id: u32, epoch: u64) -> Value {
    json!({"version":1,"requestId":id,"sessionEpoch":epoch,"verb":"close",
        "targets":[{"id":"0xabc","appId":"Browser"}]})
}

fn scenario(binary: &Path, suffix: &str, benchmark_hold: Option<Duration>) -> Duration {
    let root = std::env::temp_dir().join(format!("mm-ingress-{}-{suffix}", std::process::id()));
    let stop = Arc::new(AtomicBool::new(false));
    let cleanup = Cleanup(root.clone(), stop.clone());
    let ipc = root.join("hypr/test");
    std::fs::create_dir_all(&ipc).unwrap();
    let commands = UnixListener::bind(ipc.join(".socket.sock")).unwrap();
    commands.set_nonblocking(true).unwrap();
    let events = UnixListener::bind(ipc.join(".socket2.sock")).unwrap();
    events.set_nonblocking(true).unwrap();
    let writes = Arc::new(AtomicUsize::new(0));
    let count = writes.clone();
    let (blocked_tx, blocked_rx) = mpsc::channel();
    let (release_tx, release_rx) = mpsc::channel();
    let worker = thread::spawn(move || {
        let mut clients = 0;
        while !stop.load(Ordering::SeqCst) {
            let (mut conn, _) = match commands.accept() {
                Ok(pair) => pair,
                Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                    thread::sleep(Duration::from_millis(2)); continue;
                }
                Err(e) => panic!("{e}"),
            };
            conn.set_read_timeout(Some(Duration::from_secs(3))).unwrap();
            let mut request = [0; 128];
            let n = conn.read(&mut request).unwrap();
            let reply = match &request[..n] {
                b"j/clients" => {
                    clients += 1;
                    if clients == 2 {
                        blocked_tx.send(()).unwrap();
                        // Less than the real Hyprland IPC timeout (3 seconds).
                        release_rx.recv_timeout(Duration::from_millis(2500)).unwrap();
                    }
                    r#"[{"address":"0xabc","mapped":true,"class":"Browser","monitor":2}]"#
                }
                b"j/monitors" => r#"[{"id":2,"name":"DP-1"}]"#,
                b"j/activewindow" => r#"{"address":"0xabc"}"#,
                b"j/workspaces" => r#"[{"id":1,"name":"1","monitor":"DP-1"}]"#,
                b"dispatch closewindow address:0xabc" => { count.fetch_add(1, Ordering::SeqCst); "ok" }
                other => panic!("unexpected command: {other:?}"),
            };
            conn.write_all(reply.as_bytes()).unwrap();
        }
    });
    let mut child = Daemon(Command::new(binary)
        .env("MARSHMALLOW_COMPOSITOR", "hyprland").env("XDG_RUNTIME_DIR", &root)
        .env("HYPRLAND_INSTANCE_SIGNATURE", "test").arg("--interactive")
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().unwrap());
    let mut input = child.0.stdin.take().unwrap();
    let stdout = child.0.stdout.take().unwrap();
    let (tx, rx) = mpsc::channel();
    let output = thread::spawn(move || {
        for line in BufReader::new(stdout).lines() {
            let Ok(line) = line else { break; };
            let record: Value = serde_json::from_str(&line).unwrap();
            if tx.send(record).is_err() { break; }
        }
    });
    let _event_socket = {
        let deadline = Instant::now() + Duration::from_secs(5);
        loop {
            match events.accept() {
                Ok((socket, _)) => break socket,
                Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                    assert!(Instant::now() < deadline, "missing event subscription");
                    thread::sleep(Duration::from_millis(2));
                }
                Err(e) => panic!("{e}"),
            }
        }
    };
    let snapshot = rx.recv_timeout(Duration::from_secs(5)).unwrap();
    assert_eq!(snapshot["windows"][0]["id"], "0xabc");
    let epoch = snapshot["sessionEpoch"].as_u64().unwrap();
    writeln!(input, "{}", action(1, epoch)).unwrap();
    input.flush().unwrap();
    blocked_rx.recv_timeout(Duration::from_secs(5)).unwrap();
    let started = Instant::now();
    writeln!(input, "{}", json!({"version":1,"kind":"device-action","requestId":2,
        "verb":"brightness","setting":50})).unwrap();
    writeln!(input, "{}", json!({"version":1,"kind":"bt-pairing-action","requestId":3,
        "verb":"confirm","accept":false})).unwrap();
    if benchmark_hold.is_none() {
        writeln!(input, "{}", action(4, epoch)).unwrap();
    }
    input.flush().unwrap();

    let elapsed;
    if let Some(hold) = benchmark_hold {
        // Same hold interval on both binaries. The release is independent
        // of their replies, so the comparison does not favor either one.
        let timer = thread::spawn(move || {
            thread::sleep(hold.saturating_sub(started.elapsed()));
            release_tx.send(()).unwrap();
        });
        let mut device = None;
        let mut pairing = false;
        let mut window = false;
        for _ in 0..3 {
            let reply = rx.recv_timeout(Duration::from_secs(5)).unwrap();
            match reply["requestId"].as_u64().unwrap() {
                1 => { assert_eq!(reply["ok"], true); window = true; }
                2 => { assert_eq!(reply["error"], "unavailable"); device = Some(started.elapsed()); }
                3 => { assert_eq!(reply["error"], "unavailable"); pairing = true; }
                id => panic!("unexpected reply {id}"),
            }
        }
        timer.join().unwrap();
        assert!(window && pairing);
        elapsed = device.unwrap();
    } else {
        // Without --devices the replies are deliberately unavailable:
        // this tests routing, not real hardware or D-Bus response times.
        // The gate remains closed until ALL independent replies arrive.
        let mut ids = Vec::new();
        for _ in 0..3 {
            let reply = rx.recv_timeout(Duration::from_secs(2)).expect("stdin blocked by window IPC");
            let id = reply["requestId"].as_u64().unwrap();
            match id {
                2 => { assert_eq!(reply["kind"], "device-action"); assert_eq!(reply["error"], "unavailable"); }
                3 => { assert_eq!(reply["kind"], "bt-pairing-action"); assert_eq!(reply["error"], "unavailable"); }
                4 => {
                    assert_eq!(reply["kind"], "action");
                    assert_eq!(reply["sessionEpoch"], epoch);
                    assert_eq!(reply["error"], "busy");
                    assert_eq!(reply["completed"], 0);
                }
                _ => panic!("unexpected reply: {reply}"),
            }
            assert_eq!(reply["ok"], false);
            ids.push(id);
        }
        ids.sort_unstable();
        assert_eq!(ids, [2,3,4]);
        assert_eq!(writes.load(Ordering::SeqCst), 0);
        elapsed = started.elapsed();
        release_tx.send(()).unwrap();
        let reply = rx.recv_timeout(Duration::from_secs(5)).unwrap();
        assert_eq!(reply["requestId"], 1);
        assert_eq!(reply["ok"], true);
        assert_eq!(writes.load(Ordering::SeqCst), 1);
        // A completed action frees the slot; an old epoch cannot mutate.
        for (id, generation, ok) in [(5, epoch + 1, false), (6, epoch, true)] {
            writeln!(input, "{}", action(id, generation)).unwrap();
            input.flush().unwrap();
            let reply = rx.recv_timeout(Duration::from_secs(5)).unwrap();
            assert_eq!(reply["requestId"], id);
            assert_eq!(reply["ok"], ok);
            if !ok { assert_eq!(reply["error"], "stale-session"); }
        }
    }
    assert_eq!(writes.load(Ordering::SeqCst), if benchmark_hold.is_some() { 1 } else { 2 });
    drop(input);
    assert!(child.0.wait().unwrap().success());
    output.join().unwrap();
    cleanup.1.store(true, Ordering::SeqCst);
    worker.join().unwrap();
    elapsed
}

#[test]
fn slow_window_action_does_not_block_device_or_pairing_ingress() {
    scenario(Path::new(env!("CARGO_BIN_EXE_marshmallow-daemon")), "regression", None);
}

#[test]
#[ignore = "requires a separately built baseline daemon; see docs/research/WINDOW-ACTION-INGRESS.ko.md"]
fn compare_real_daemon_ingress() {
    let baseline = PathBuf::from(std::env::var_os("MM_BASELINE_DAEMON").expect("baseline binary"));
    let candidate = Path::new(env!("CARGO_BIN_EXE_marshmallow-daemon"));
    assert_ne!(baseline.canonicalize().unwrap(), candidate.canonicalize().unwrap());
    let hold = Some(Duration::from_secs(1));
    let mut samples = [Vec::new(), Vec::new()];
    for run in 0..5 {
        for index in if run % 2 == 0 { [0,1] } else { [1,0] } {
            let binary = if index == 0 { baseline.as_path() } else { candidate };
            samples[index].push(scenario(binary, &format!("bench-{run}-{index}"), hold).as_secs_f64()*1000.0);
        }
    }
    for (name, values) in ["baseline", "candidate"].into_iter().zip(&samples) {
        let mut sorted = values.clone();
        sorted.sort_by(f64::total_cmp);
        println!("{name}: samples_ms={values:?}, median_ms={:.3}, max_ms={:.3}", sorted[2], sorted[4]);
    }
}
