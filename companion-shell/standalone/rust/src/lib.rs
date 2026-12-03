// SPDX-License-Identifier: MIT
//! Version-1 read-only compositor contract; no shell commands or idle polling.
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, BTreeSet},
    io::{self, BufRead, BufReader, Read, Write},
    os::unix::net::UnixStream,
    path::{Path, PathBuf},
    time::{Duration, Instant},
};

const LIMIT: usize = 4 * 1024 * 1024;
const EVENT_LIMIT: usize = 64 * 1024;
const TIMEOUT: Duration = Duration::from_secs(3);

fn invalid() -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, "invalid compositor response")
}

pub fn detect_backend(env: impl Fn(&str) -> String) -> io::Result<&'static str> {
    let requested = env("MARSHMALLOW_COMPOSITOR").trim().to_ascii_lowercase();
    if !requested.is_empty() {
        return match requested.as_str() {
            "hyprland" => Ok("hyprland"),
            "niri" => Ok("niri"),
            "labwc" => Ok("labwc"),
            "kwin" => Ok("kwin"),
            _ => Err(invalid()),
        };
    }
    if !env("HYPRLAND_INSTANCE_SIGNATURE").is_empty() {
        return Ok("hyprland");
    }
    if !env("NIRI_SOCKET").is_empty() {
        return Ok("niri");
    }
    let desktop = env("XDG_CURRENT_DESKTOP").to_ascii_lowercase();
    for (key, backend) in [
        ("hyprland", "hyprland"), ("niri", "niri"), ("labwc", "labwc"),
        ("kde", "kwin"), ("plasma", "kwin"),
    ] {
        if desktop.split(':').any(|item| item == key) {
            return Ok(backend);
        }
    }
    Ok("unknown")
}

pub fn hyprland_path(runtime: &Path, signature: &str) -> io::Result<PathBuf> {
    if !runtime.is_absolute() || signature.is_empty()
        || !signature.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
    {
        return Err(invalid());
    }
    Ok(runtime.join("hypr").join(signature))
}

pub fn error_record(backend: &str, code: &str) -> Value {
    json!({"version": 1, "backend": backend, "ok": false, "error": code})
}

pub trait WindowBackend {
    fn snapshot(&self) -> io::Result<Value>;
    fn subscribe(&self) -> io::Result<Box<dyn BufRead>>;
}

pub fn normalize(clients: &Value, monitors: &Value, active: &Value) -> io::Result<Value> {
    let clients = clients.as_array().ok_or_else(invalid)?;
    let monitors = monitors.as_array().ok_or_else(invalid)?;
    let active = active.as_object().ok_or_else(invalid)?;
    let active_id = active.get("address").and_then(Value::as_str);
    let mut outputs = BTreeMap::new();
    for monitor in monitors {
        let id = monitor["id"].as_i64().ok_or_else(invalid)?;
        let name = monitor["name"].as_str().filter(|s| !s.is_empty()).ok_or_else(invalid)?;
        if outputs.insert(id, name).is_some() {
            return Err(invalid());
        }
    }
    let mut windows = BTreeMap::new();
    for client in clients {
        if !client.is_object() {
            return Err(invalid());
        }
        if client["mapped"].as_bool() != Some(true) || client["hidden"].as_bool() == Some(true) {
            continue;
        }
        let id = client["address"].as_str().ok_or_else(invalid)?;
        if !id.strip_prefix("0x").is_some_and(|s| !s.is_empty() && s.bytes().all(|b| b.is_ascii_hexdigit())) {
            return Err(invalid());
        }
        let app = client["class"].as_str().unwrap_or("");
        let app = app.strip_suffix(".desktop").unwrap_or(app).to_lowercase();
        let output = client["monitor"].as_i64().and_then(|id| outputs.get(&id));
        let workspace = client["workspace"]["id"].as_i64();
        let record = json!({"id": id, "appId": app, "output": output,
                            "workspace": workspace, "active": active_id == Some(id)});
        if windows.insert(id, record).is_some() {
            return Err(invalid());
        }
    }
    let names: BTreeSet<_> = outputs.values().copied().collect();
    Ok(json!({"version": 1, "backend": "hyprland", "ok": true,
              "windows": windows.into_values().collect::<Vec<_>>(), "outputs": names,
              "capabilities": ["window-list", "active-window", "output-list"]}))
}

pub struct HyprlandBackend {
    path: PathBuf,
}

impl HyprlandBackend {
    pub fn new(path: PathBuf) -> Self {
        Self { path }
    }

    fn request(&self, command: &str) -> io::Result<Value> {
        let start = Instant::now();
        let mut socket = UnixStream::connect(self.path.join(".socket.sock"))?;
        socket.set_write_timeout(Some(TIMEOUT))?;
        socket.write_all(command.as_bytes())?;
        let mut data = Vec::new();
        let mut buffer = [0; 16384];
        loop {
            let remaining = TIMEOUT.checked_sub(start.elapsed())
                .filter(|d| !d.is_zero())
                .ok_or_else(|| io::Error::new(io::ErrorKind::TimedOut, "IPC deadline"))?;
            socket.set_read_timeout(Some(remaining))?;
            let count = socket.read(&mut buffer)?;
            if count == 0 {
                break;
            }
            if data.len() + count > LIMIT {
                return Err(invalid());
            }
            data.extend_from_slice(&buffer[..count]);
        }
        serde_json::from_slice(&data).map_err(|_| invalid())
    }
}

impl WindowBackend for HyprlandBackend {
    fn snapshot(&self) -> io::Result<Value> {
        // IPC queries are not atomic. Events queued during the snapshot repair races.
        normalize(&self.request("j/clients")?, &self.request("j/monitors")?,
                  &self.request("j/activewindow")?)
    }

    fn subscribe(&self) -> io::Result<Box<dyn BufRead>> {
        let socket = UnixStream::connect(self.path.join(".socket2.sock"))?;
        Ok(Box::new(BufReader::new(socket)))
    }
}

fn relevant(line: &[u8]) -> bool {
    let Some(sep) = line.windows(2).position(|w| w == b">>") else { return false; };
    let event = &line[..sep];
    [b"activewindow".as_slice(), b"openwindow", b"closewindow", b"movewindow",
     b"monitor", b"workspace", b"focusedmon", b"changefloatingmode",
     b"fullscreen", b"windowtitle", b"activespecial", b"configreloaded"]
        .iter().any(|prefix| event.starts_with(prefix))
}

/// Bound event allocation while blocking on the socket; EOF invalidates the snapshot.
pub fn next_change(reader: &mut dyn BufRead) -> io::Result<()> {
    loop {
        let mut line = Vec::new();
        let count = reader.take((EVENT_LIMIT + 1) as u64).read_until(b'\n', &mut line)?;
        if count == 0 {
            return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "compositor disconnected"));
        }
        if count > EVENT_LIMIT || !line.ends_with(b"\n") {
            return Err(invalid());
        }
        if relevant(&line) {
            return Ok(());
        }
    }
}

/// Subscribe before the first snapshot and publish only distinct records.
pub fn stream(backend: &dyn WindowBackend, mut publish: impl FnMut(&Value) -> io::Result<()>) -> io::Result<()> {
    let mut events = backend.subscribe()?;
    let mut previous = None;
    loop {
        let current = backend.snapshot()?;
        if previous.as_ref() != Some(&current) {
            publish(&current)?;
            previous = Some(current);
        }
        next_change(events.as_mut())?;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{io::Cursor, os::unix::net::UnixListener, sync::mpsc, thread};

    #[test]
    fn detects_and_validates_session() {
        assert_eq!(detect_backend(|k| if k == "HYPRLAND_INSTANCE_SIGNATURE" { "abc".into() } else { "".into() }).unwrap(), "hyprland");
        assert!(detect_backend(|_| "bogus".into()).is_err());
        assert!(hyprland_path(Path::new("/tmp"), "../bad").is_err());
        assert!(hyprland_path(Path::new("tmp"), "abc").is_err());
    }

    #[test]
    fn normalizes_and_rejects_duplicate_ids() {
        let c = json!({"address":"0xabc","mapped":true,"class":"Firefox.desktop","monitor":2,"workspace":{"id":1}});
        let m = json!([{"id":2,"name":"DP-1"}]);
        let a = json!({"address":"0xabc"});
        let v = normalize(&json!([c.clone(), {"mapped":false}]), &m, &a).unwrap();
        assert_eq!(v["windows"], json!([{"id":"0xabc","appId":"firefox","output":"DP-1","workspace":1,"active":true}]));
        assert_eq!(v["outputs"], json!(["DP-1"]));
        assert!(normalize(&json!([c.clone(), c]), &m, &a).is_err());
        assert!(normalize(&json!({}), &m, &a).is_err());
    }

    #[test]
    fn event_filter_and_size_limit() {
        let mut input = Cursor::new(b"unknown>>x\nactivewindowv2>>abc\n");
        next_change(&mut input).unwrap();
        assert_eq!(next_change(&mut input).unwrap_err().kind(), io::ErrorKind::UnexpectedEof);
        let mut huge = Cursor::new(vec![b'a'; EVENT_LIMIT + 1]);
        assert_eq!(next_change(&mut huge).unwrap_err().kind(), io::ErrorKind::InvalidData);
    }

    #[test]
    fn native_socket_feed_deduplicates_and_reports_disconnect() {
        let path = std::env::temp_dir().join(format!("marshmallow-rust-test-{}", std::process::id()));
        std::fs::create_dir(&path).unwrap();
        struct Cleanup(PathBuf);
        impl Drop for Cleanup { fn drop(&mut self) { let _ = std::fs::remove_dir_all(&self.0); } }
        let _cleanup = Cleanup(path.clone());
        let commands = UnixListener::bind(path.join(".socket.sock")).unwrap();
        let events = UnixListener::bind(path.join(".socket2.sock")).unwrap();
        let (requests_tx, requests_rx) = mpsc::channel();
        let server = thread::spawn(move || {
            for i in 0..9 {
                let (mut conn, _) = commands.accept().unwrap();
                conn.set_read_timeout(Some(TIMEOUT)).unwrap();
                let mut request = [0; 32];
                let n = conn.read(&mut request).unwrap();
                let reply = match &request[..n] {
                    b"j/clients" if i < 6 => r#"[{"address":"0xabc","mapped":true,"class":"Browser","monitor":2}]"#,
                    b"j/clients" => "[]",
                    b"j/monitors" => r#"[{"id":2,"name":"DP-1"}]"#,
                    b"j/activewindow" => r#"{"address":"0xabc"}"#,
                    other => panic!("unexpected request: {other:?}"),
                };
                conn.write_all(reply.as_bytes()).unwrap();
                drop(conn);
                requests_tx.send(i).unwrap();
            }
        });
        let (records_tx, records_rx) = mpsc::channel();
        let worker = thread::spawn(move || stream(&HyprlandBackend::new(path), |value| {
            records_tx.send(value.clone()).unwrap();
            Ok(())
        }));
        let (mut event_socket, _) = events.accept().unwrap();
        assert_eq!(records_rx.recv_timeout(TIMEOUT).unwrap()["windows"].as_array().unwrap().len(), 1);
        event_socket.write_all(b"activewindowv2>>abc\n").unwrap();
        for i in 0..6 { assert_eq!(requests_rx.recv_timeout(TIMEOUT).unwrap(), i); }
        event_socket.write_all(b"closewindow>>abc\n").unwrap();
        assert_eq!(records_rx.recv_timeout(TIMEOUT).unwrap()["windows"], json!([]));
        drop(event_socket);
        assert_eq!(worker.join().unwrap().unwrap_err().kind(), io::ErrorKind::UnexpectedEof);
        server.join().unwrap();
        assert!(records_rx.try_recv().is_err());
    }
}
