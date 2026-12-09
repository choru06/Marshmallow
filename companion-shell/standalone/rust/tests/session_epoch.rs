// SPDX-License-Identifier: MIT
//! Exercise the actual interactive daemon across a reused compositor-local ID.
use serde_json::{json, Value};
use std::{io::{BufRead, BufReader, Read, Write}, os::unix::net::UnixListener,
    path::PathBuf, process::{Child, Command, Stdio}, sync::{Arc, atomic::{AtomicBool, AtomicUsize, Ordering}, mpsc},
    thread, time::Duration};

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

#[test]
fn stale_epoch_cannot_dispatch_to_reused_window_id() {
    let root = std::env::temp_dir().join(format!("mm-session-epoch-{}", std::process::id()));
    let stop = Arc::new(AtomicBool::new(false));
    let _cleanup = Cleanup(root.clone(), stop.clone());
    let ipc = root.join("hypr/test");
    std::fs::create_dir_all(&ipc).unwrap();
    let commands = UnixListener::bind(ipc.join(".socket.sock")).unwrap();
    commands.set_nonblocking(true).unwrap();
    let events = UnixListener::bind(ipc.join(".socket2.sock")).unwrap();
    events.set_nonblocking(true).unwrap();
    let count = Arc::new(AtomicUsize::new(0));
    let writes = count.clone();
    let worker = thread::spawn(move || {
        while !stop.load(Ordering::SeqCst) {
            let (mut conn, _) = match commands.accept() {
                Ok(pair) => pair,
                Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => { thread::sleep(Duration::from_millis(5)); continue; }
                Err(_) => break,
            };
            conn.set_read_timeout(Some(Duration::from_secs(3))).unwrap();
            let mut request = [0; 128];
            let n = conn.read(&mut request).unwrap();
            let reply = match &request[..n] {
                b"j/clients" => r#"[{"address":"0xabc","mapped":true,"class":"Browser","monitor":2}]"#,
                b"j/monitors" => r#"[{"id":2,"name":"DP-1"}]"#,
                b"j/activewindow" => r#"{"address":"0xabc"}"#,
                b"j/workspaces" => r#"[{"id":1,"name":"1","monitor":"DP-1"}]"#,
                b"dispatch closewindow address:0xabc" => { writes.fetch_add(1, Ordering::SeqCst); "ok" }
                other => panic!("unexpected command: {other:?}"),
            };
            conn.write_all(reply.as_bytes()).unwrap();
        }
    });
    let mut child = Daemon(Command::new(env!("CARGO_BIN_EXE_marshmallow-daemon"))
        .env("MARSHMALLOW_COMPOSITOR", "hyprland").env("XDG_RUNTIME_DIR", &root)
        .env("HYPRLAND_INSTANCE_SIGNATURE", "test").arg("--interactive")
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().unwrap());
    let mut input = child.0.stdin.take().unwrap();
    let stdout = child.0.stdout.take().unwrap();
    let (tx,rx) = mpsc::channel();
    let output = thread::spawn(move || {
        for line in BufReader::new(stdout).lines() {
            let Ok(line) = line else { break; };
            let record: Value = serde_json::from_str(&line).unwrap();
            if tx.send(record).is_err() { break; }
        }
    });
    let accept_event = || {
        let deadline = std::time::Instant::now() + Duration::from_secs(5);
        loop {
            match events.accept() {
                Ok((socket,_)) => return socket,
                Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                    assert!(std::time::Instant::now() < deadline, "missing event subscription");
                    thread::sleep(Duration::from_millis(5));
                }
                Err(e) => panic!("{e}"),
            }
        }
    };
    let first = accept_event();
    let snapshot = rx.recv_timeout(Duration::from_secs(5)).unwrap();
    let epoch = snapshot["sessionEpoch"].as_u64().unwrap();
    assert_eq!(snapshot["windows"][0]["id"],"0xabc");
    drop(first);
    assert_eq!(rx.recv_timeout(Duration::from_secs(5)).unwrap()["ok"],false);
    let _second = accept_event();
    let next = rx.recv_timeout(Duration::from_secs(5)).unwrap();
    let next_epoch = next["sessionEpoch"].as_u64().unwrap();
    assert!(next_epoch > epoch);
    assert_eq!(next["windows"][0]["id"],"0xabc");
    for (serial, generation, expected) in [(1,epoch,false),(2,next_epoch,true)] {
        let request = json!({"version":1,"requestId":serial,"sessionEpoch":generation,
            "verb":"close","targets":[{"id":"0xabc","appId":"Browser"}]});
        writeln!(input,"{request}").unwrap();
        input.flush().unwrap();
        let reply = rx.recv_timeout(Duration::from_secs(5)).unwrap();
        assert_eq!(reply["sessionEpoch"],generation);
        assert_eq!(reply["ok"],expected);
        if !expected { assert_eq!(reply["error"],"stale-session"); assert_eq!(count.load(Ordering::SeqCst),0); }
    }
    assert_eq!(count.load(Ordering::SeqCst),1);
    drop(input);
    child.0.wait().unwrap();
    output.join().unwrap();
    _cleanup.1.store(true, Ordering::SeqCst);
    worker.join().unwrap();
}
