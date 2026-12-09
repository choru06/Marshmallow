// SPDX-License-Identifier: MIT
//! Niri's newline-delimited JSON IPC; explicit window IDs, no CLI or polling.
use crate::{display_detail, invalid, publish_changes, WindowBackend, EVENT_BATCH_LIMIT, LIMIT, TIMEOUT};
use serde_json::{json, Value};
use std::{collections::{BTreeMap, BTreeSet}, io::{self, BufRead, BufReader, Read, Write},
          os::unix::net::UnixStream, path::PathBuf, time::Instant};

struct DeadlineSocket { socket: UnixStream, start: Option<Instant> }
impl Read for DeadlineSocket {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        if let Some(start) = self.start {
            let remaining = TIMEOUT.checked_sub(start.elapsed()).filter(|d| !d.is_zero())
                .ok_or_else(|| io::Error::new(io::ErrorKind::TimedOut, "Niri IPC deadline"))?;
            self.socket.set_read_timeout(Some(remaining))?;
        }
        self.socket.read(buf)
    }
}
pub struct NiriBackend { path: PathBuf }

impl NiriBackend {
    pub fn new(path: PathBuf) -> io::Result<Self> {
        if !path.is_absolute() { return Err(invalid()); }
        Ok(Self { path })
    }

    fn exchange(&self, request: &Value) -> io::Result<(Value, BufReader<DeadlineSocket>)> {
        let start = Instant::now();
        let mut socket = crate::unix_connect::connect(&self.path)?;
        socket.set_read_timeout(Some(TIMEOUT))?;
        socket.set_write_timeout(Some(TIMEOUT))?;
        // serde's streaming writer issues small writes for JSON tokens.
        // Requests are local, bounded command objects; send a single frame.
        let mut frame = serde_json::to_vec(request).map_err(io::Error::other)?;
        frame.push(b'\n');
        socket.write_all(&frame)?;
        let mut reader = BufReader::new(DeadlineSocket { socket, start: Some(start) });
        let reply = read_record(&mut reader)?;
        let value = take_reply(reply)?;
        Ok((value, reader))
    }

    fn request(&self, request: &Value) -> io::Result<Value> {
        self.exchange(request).map(|(reply, _)| reply)
    }

    fn event_reader(&self) -> io::Result<BufReader<DeadlineSocket>> {
        let (reply, mut reader) = self.exchange(&json!("EventStream"))?;
        if reply != json!("Handled") { return Err(invalid()); }
        reader.get_mut().socket.set_read_timeout(None)?;
        reader.get_mut().start = None;
        Ok(reader)
    }
}

// Take ownership of the validated response payload. A snapshot can be up
// to LIMIT bytes; cloning the parsed JSON tree doubles its live allocation.
fn take_reply(reply: Value) -> io::Result<Value> {
    match reply {
        Value::Object(mut envelope) if envelope.len() == 1 =>
            envelope.remove("Ok").ok_or_else(invalid),
        _ => Err(invalid()),
    }
}

fn read_record(reader: &mut dyn BufRead) -> io::Result<Value> {
    let mut line = Vec::new();
    let n = reader.take((LIMIT + 1) as u64).read_until(b'\n', &mut line)?;
    if n == 0 { return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "niri disconnected")); }
    if n > LIMIT || !line.ends_with(b"\n") { return Err(invalid()); }
    serde_json::from_slice(&line).map_err(|_| invalid())
}

fn relevant(event: &Value) -> io::Result<bool> {
    let obj = event.as_object().ok_or_else(invalid)?;
    // Geometry and focus timestamps are not part of our snapshot.
    Ok(obj.keys().any(|k| !["WindowLayoutsChanged","WindowFocusTimestampChanged","WorkspaceUrgencyChanged","WorkspaceActiveWindowChanged"].contains(&k.as_str()) && (k.starts_with("Window") || k.starts_with("Workspace") || k.starts_with("Output") || k == "ConfigLoaded")))
}

fn next_change(reader: &mut dyn BufRead) -> io::Result<()> {
    loop {
        if relevant(&read_record(reader)?)? { return Ok(()); }
    }
}

fn next_buffered_batch<R: Read>(reader: &mut BufReader<R>) -> io::Result<usize> {
    next_change(reader)?;
    let mut count = 1;
    // These events only invalidate a full snapshot; none carries local state.
    // Drain complete frames already in userspace, never wait for a partial one.
    while count < EVENT_BATCH_LIMIT {
        let bytes = reader.buffer();
        let Some(end) = bytes.iter().position(|b| *b == b'\n') else { break; };
        if end + 1 > LIMIT { return Err(invalid()); }
        let event = serde_json::from_slice(&bytes[..=end]).map_err(|_| invalid())?;
        relevant(&event)?;
        reader.consume(end + 1);
        count += 1;
    }
    Ok(count)
}

fn display_rows(outputs: &Value) -> io::Result<Value> {
    let mut rows = Vec::new();
    for (name,item) in outputs.as_object().filter(|o| o.len() <= 128).ok_or_else(invalid)? {
        if item.get("current_mode").is_some_and(Value::is_null) { continue; }
        if item["name"].as_str()!=Some(name.as_str()) { return Err(invalid()); }
        let index = item["current_mode"].as_u64().and_then(|n| usize::try_from(n).ok()).ok_or_else(invalid)?;
        let mode = item["modes"].as_array().and_then(|m| m.get(index)).ok_or_else(invalid)?;
        let logical = &item["logical"];
        let transform = match logical["transform"].as_str().ok_or_else(invalid)? {
            "Normal"=>"normal","90"=>"90","180"=>"180","270"=>"270",
            "Flipped"=>"flipped","Flipped90"=>"flipped-90","Flipped180"=>"flipped-180","Flipped270"=>"flipped-270",
            _=>return Err(invalid())
        };
        rows.push(display_detail(name,mode["width"].as_u64().ok_or_else(invalid)?,
            mode["height"].as_u64().ok_or_else(invalid)?,logical["scale"].as_f64().ok_or_else(invalid)?,
            mode["refresh_rate"].as_u64().ok_or_else(invalid)? as f64 / 1000.0,transform)?);
    }
    Ok(json!(rows))
}

const WINDOW_CAPABILITIES: &[&str] = &["window-focus","window-close"];

fn window_identity(win: &Value) -> io::Result<(u64, String, bool)> {
    let id = win["id"].as_u64().ok_or_else(invalid)?;
    let app = win["app_id"].as_str().unwrap_or("");
    let active = win["is_focused"].as_bool().ok_or_else(invalid)?;
    Ok((id, app.strip_suffix(".desktop").unwrap_or(app).to_owned(), active))
}

fn normalize(windows: &Value, workspaces: &Value, outputs: &Value) -> io::Result<Value> {
    let display = display_rows(outputs).ok();
    let mut workspace_outputs = BTreeMap::new();
    let mut workspace_rows = BTreeMap::new();
    let mut complete = true;
    for ws in workspaces.as_array().ok_or_else(invalid)? {
        let id = ws["id"].as_u64().ok_or_else(invalid)?;
        if workspace_outputs.insert(id, ws["output"].as_str()).is_some() { return Err(invalid()); }
        if let (Some(index),Some(active),Some(focused)) = (ws["idx"].as_u64().filter(|n| (1..=255).contains(n)), ws["is_active"].as_bool(), ws["is_focused"].as_bool()) {
            let name: String = ws["name"].as_str().unwrap_or("").chars().filter(|c| !c.is_control()).take(128).collect();
            workspace_rows.insert(id,json!({"id":format!("niri:{id}"),"index":index,"name":name,
                "output":ws["output"].as_str(),"active":active,"focused":focused}));
        } else { complete = false; }
    }
    let outputs: BTreeSet<_> = outputs.as_object().ok_or_else(invalid)?.keys().collect();
    let mut rows = BTreeMap::new();
    for win in windows.as_array().ok_or_else(invalid)? {
        let (id, app, active) = window_identity(win)?;
        let workspace = win["workspace_id"].as_u64();
        let output = workspace.and_then(|id| workspace_outputs.get(&id).copied().flatten());
        let title = win["title"].as_str().unwrap_or("").chars().filter(|c| !c.is_control()).take(512).collect::<String>();
        let mut row = json!({"id":format!("niri:{id}"),"appId":app,"output":output,"workspace":workspace,"active":active,"title":title});
        if let Some(id) = workspace { row["workspaceRef"] = json!(format!("niri:{id}")); }
        if let Some(urgent) = win["is_urgent"].as_bool() { row["urgent"] = json!(urgent && !active); }
        if rows.insert(id, row).is_some() { return Err(invalid()); }
    }
    let mut result = json!({"version":1,"backend":"niri","ok":true,"appIdExact":true,"windows":rows.into_values().collect::<Vec<_>>(),
              "outputs":outputs,"capabilities":["window-list","active-window","output-list","window-focus","window-close"]});
    if let Some(rows) = display {
        result["displays"] = rows;
        result["capabilities"].as_array_mut().unwrap().push(json!("display-details"));
    }
    if complete && workspace_rows.len() <= 4096 {
        result["workspaces"] = json!(workspace_rows.into_values().collect::<Vec<_>>());
        result["capabilities"].as_array_mut().unwrap().extend([json!("workspace-list"),json!("workspace-focus"),json!("window-move-workspace-ref")]);
    }
    Ok(result)
}

fn action(verb: &str, id: &str, workspace: Option<i64>) -> io::Result<Value> {
    let number = id.strip_prefix("niri:").filter(|s| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit()))
        .and_then(|s| s.parse::<u64>().ok()).ok_or_else(invalid)?;
    match (verb, workspace) {
        ("activate", None) => Ok(json!({"Action":{"FocusWindow":{"id":number}}})),
        ("close", None) => Ok(json!({"Action":{"CloseWindow":{"id":number}}})),
        _ => Err(invalid()),
    }
}

fn reference_id(id: &str) -> io::Result<u64> {
    let raw = id.strip_prefix("niri:").ok_or_else(invalid)?;
    let number = raw.parse::<u64>().map_err(|_| invalid())?;
    if raw != number.to_string() { return Err(invalid()); }
    Ok(number)
}
fn focus_request(id: &str) -> io::Result<Value> {
    Ok(json!({"Action":{"FocusWorkspace":{"reference":{"Id":reference_id(id)?}}}}))
}
fn move_request(window: &str, workspace: &str) -> io::Result<Value> {
    Ok(json!({"Action":{"MoveWindowToWorkspace":{
        "window_id":reference_id(window)?,"reference":{"Id":reference_id(workspace)?},"focus":false}}}))
}

impl WindowBackend for NiriBackend {
    fn move_to_workspace(&self,window:&str,workspace:&str)->io::Result<()> {
        if self.request(&move_request(window,workspace)?)? == json!("Handled") { Ok(()) } else { Err(invalid()) }
    }
    fn focus_workspace(&self,id:&str)->io::Result<()> {
        if self.request(&focus_request(id)?)? == json!("Handled") { Ok(()) } else { Err(invalid()) }
    }
    fn name(&self) -> &'static str { "niri" }
    fn window_authority(&self) -> io::Result<Value> {
        let w = self.request(&json!("Windows"))?;
        crate::identity_authority(w["Windows"].as_array().ok_or_else(invalid)?.iter().map(|win| {
            let (id, app, _) = window_identity(win)?;
            Ok(Some((format!("niri:{id}"), app)))
        }), WINDOW_CAPABILITIES)
    }
    fn snapshot(&self) -> io::Result<Value> {
        let w = self.request(&json!("Windows"))?;
        let s = self.request(&json!("Workspaces"))?;
        let o = self.request(&json!("Outputs"))?;
        normalize(&w["Windows"], &s["Workspaces"], &o["Outputs"])
    }
    fn subscribe(&self) -> io::Result<Box<dyn BufRead>> {
        Ok(Box::new(self.event_reader()?))
    }
    fn next_change(&self, reader: &mut dyn BufRead) -> io::Result<()> {
        next_change(reader)
    }
    fn stream_records(&self, publish: &mut dyn FnMut(&Value) -> io::Result<()>) -> io::Result<()> {
        let mut events = self.event_reader()?;
        publish_changes(|| self.snapshot(), || next_buffered_batch(&mut events).map(|_| ()), publish)
    }
    fn validate_action(&self, verb: &str, id: &str, workspace: Option<i64>) -> io::Result<()> {
        action(verb, id, workspace).map(|_| ())
    }
    fn dispatch(&self, verb: &str, id: &str, workspace: Option<i64>) -> io::Result<()> {
        if self.request(&action(verb, id, workspace)?)? == json!("Handled") { Ok(()) } else { Err(invalid()) }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn reply_payload_is_moved_without_copy_and_envelope_stays_strict() {
        let payload = json!({"Windows": [{"title": "long title ".repeat(256)}]});
        let reply = json!({"Ok": payload});
        // Take the pointer from the actual envelope: json! may serialize
        // the input into a new allocation.
        let address = reply["Ok"]["Windows"][0]["title"].as_str().unwrap().as_ptr();
        let value = take_reply(reply).unwrap();
        assert_eq!(value["Windows"][0]["title"].as_str().unwrap().as_ptr(), address);
        assert_eq!(take_reply(json!({"Ok": null})).unwrap(), Value::Null);
        for invalid in [json!(null), json!([]), json!({}), json!({"Err":"error"}),
                        json!({"Ok":true,"extra":false})] {
            assert!(take_reply(invalid).is_err());
        }
    }

    #[test]
    fn buffered_burst_reduces_snapshot_requests_without_losing_a_partial_event() {
        let line = b"{\"WindowFocusChanged\":{\"id\":42}}\n";
        let mut bytes = line.repeat(EVENT_BATCH_LIMIT + 1);
        bytes.extend_from_slice(line);
        let mut baseline = BufReader::with_capacity(line.len() * (EVENT_BATCH_LIMIT + 1) + 5, io::Cursor::new(bytes.clone()));
        let mut baseline_snapshots = 0;
        let mut baseline_records = Vec::new();
        let err = publish_changes(|| { baseline_snapshots += 1; Ok(json!({"ok":true})) },
            || next_change(&mut baseline), &mut |record| { baseline_records.push(record.clone()); Ok(()) }).unwrap_err();
        assert_eq!(err.kind(), io::ErrorKind::UnexpectedEof);
        assert_eq!(baseline_snapshots, EVENT_BATCH_LIMIT + 3);
        let mut reader = BufReader::with_capacity(line.len() * (EVENT_BATCH_LIMIT + 1) + 5, io::Cursor::new(bytes));
        let mut snapshots = 0;
        let mut records = Vec::new();
        let err = publish_changes(|| { snapshots += 1; Ok(json!({"ok":true})) },
            || next_buffered_batch(&mut reader).map(|_| ()), &mut |record| { records.push(record.clone()); Ok(()) }).unwrap_err();
        assert_eq!(records, baseline_records);
        assert_eq!(err.kind(), io::ErrorKind::UnexpectedEof);
        // Initial snapshot + 64-event batch + 1 buffered event + partial event.
        assert_eq!(snapshots, 4);
    }

    #[test]
    fn buffered_event_validation_and_no_wait_for_partial_line() {
        let line = b"{\"WindowFocusChanged\":{}}\n";
        let mut bytes = line.to_vec();
        bytes.extend_from_slice(b"{\"Window");
        let mut reader = BufReader::new(io::Cursor::new(bytes));
        assert_eq!(next_buffered_batch(&mut reader).unwrap(), 1);
        assert_eq!(reader.buffer(), b"{\"Window");
        assert_eq!(next_buffered_batch(&mut reader).unwrap_err().kind(), io::ErrorKind::InvalidData);
        let mut bad = line.to_vec();
        bad.extend_from_slice(b"[]\n");
        assert_eq!(next_buffered_batch(&mut BufReader::new(io::Cursor::new(bad))).unwrap_err().kind(), io::ErrorKind::InvalidData);
    }

    #[test]
    fn ids_preserve_u64_and_output_mapping() {
        let w = json!([{"id":18446744073709551615u64,"app_id":"Firefox.desktop","title":"Test","workspace_id":2,"is_focused":true}]);
        let ws = json!([{"id":2,"output":"DP-1"}]);
        let o = json!({"DP-1":{}});
        let v = normalize(&w,&ws,&o).unwrap();
        assert_eq!(v["windows"][0]["id"], "niri:18446744073709551615");
        assert_eq!(v["windows"][0]["output"], "DP-1");
        assert_eq!(v["windows"][0]["appId"], "Firefox");
        assert!(v["windows"][0].get("urgent").is_none(), "an older niri does not report urgency");
        let asking = json!([{"id":1,"app_id":"chat","workspace_id":2,"is_focused":false,"is_urgent":true},
            {"id":2,"app_id":"mail","workspace_id":2,"is_focused":true,"is_urgent":true},
            {"id":3,"app_id":"notes","workspace_id":2,"is_focused":false,"is_urgent":false}]);
        let v = normalize(&asking,&ws,&o).unwrap();
        assert_eq!([&v["windows"][0]["urgent"],&v["windows"][1]["urgent"],&v["windows"][2]["urgent"]], [&json!(true),&json!(false),&json!(false)]);
        assert!(normalize(&json!([w[0].clone(),w[0].clone()]),&ws,&o).is_err());
    }
    #[test]
    fn display_mode_is_resolved_and_millihertz_converted() {
        let o=json!({"DP-1":{"name":"DP-1","current_mode":1,"modes":[
            {"width":1920,"height":1080,"refresh_rate":60000},{"width":2560,"height":1440,"refresh_rate":119880}],
            "logical":{"scale":1.5,"transform":"90"},"serial":"private"},
            "DP-2":{"current_mode":null}});
        let rows=display_rows(&o).unwrap();
        assert_eq!(rows[0],json!({"name":"DP-1","width":2560,"height":1440,"refreshHz":119.88,"scale":1.5,"transform":"90"}));
        assert_eq!(rows.as_array().unwrap().len(),1);
        let mut bad=o.clone();bad["DP-1"]["current_mode"]=json!(9);
        assert!(display_rows(&bad).is_err());
    }
    #[test]
    fn workspace_ids_remain_exact_above_javascript_safe_integer() {
        let id=u64::MAX;
        let w=json!([{"id":1,"app_id":"browser","workspace_id":id,"is_focused":true}]);
        let ws=json!([{"id":id,"idx":1,"name":"work","output":"DP-1","is_active":true,"is_focused":true}]);
        let v=normalize(&w,&ws,&json!({"DP-1":{}})).unwrap();
        assert_eq!(v["workspaces"][0]["id"],"niri:18446744073709551615");
        assert_eq!(v["windows"][0]["workspaceRef"],v["workspaces"][0]["id"]);
        assert_eq!(focus_request("niri:18446744073709551615").unwrap()["Action"]["FocusWorkspace"]["reference"]["Id"],json!(id));
        assert_eq!(move_request("niri:4","niri:18446744073709551615").unwrap(),
            json!({"Action":{"MoveWindowToWorkspace":{"window_id":4,"reference":{"Id":id},"focus":false}}}));
        assert!(move_request("niri:4","hyprland:1").is_err());
        assert!(focus_request("niri:01").is_err());
        assert!(focus_request("niri:18446744073709551616").is_err());
    }
    #[test]
    fn action_is_explicit_and_never_targets_current_focus() {
        assert_eq!(action("close","niri:42",None).unwrap(),json!({"Action":{"CloseWindow":{"id":42}}}));
        assert_eq!(action("activate","niri:42",None).unwrap(),json!({"Action":{"FocusWindow":{"id":42}}}));
        assert!(action("close","niri:42;evil",None).is_err());
        assert!(action("close","0xabc",None).is_err());
    }
    #[test]
    fn deadline_cannot_be_extended_by_fragmented_reads() {
        let (socket, _peer) = UnixStream::pair().unwrap();
        let mut reader = DeadlineSocket { socket, start: Some(Instant::now() - TIMEOUT) };
        assert_eq!(reader.read(&mut [0]).unwrap_err().kind(), io::ErrorKind::TimedOut);
    }
    #[test]
    fn event_ack_preserves_buffered_events_and_uses_separate_action_socket() {
        use std::{os::unix::net::UnixListener, thread};
        let dir = std::env::temp_dir().join(format!("mm-niri-event-{}", std::process::id()));
        std::fs::create_dir(&dir).unwrap();
        struct Cleanup(PathBuf);
        impl Drop for Cleanup { fn drop(&mut self) { let _ = std::fs::remove_dir_all(&self.0); } }
        let _cleanup = Cleanup(dir.clone());
        let path = dir.join("ipc");
        let listener = UnixListener::bind(&path).unwrap();
        let worker = thread::spawn(move || {
            let (events, _) = listener.accept().unwrap();
            events.set_read_timeout(Some(TIMEOUT)).unwrap();
            let mut reader = BufReader::new(events);
            assert_eq!(read_record(&mut reader).unwrap(), json!("EventStream"));
            reader.get_mut().write_all(b"{\"Ok\":\"Handled\"}\n{\"WindowFocusChanged\":{\"id\":42}}\n").unwrap();
            let (action_socket, _) = listener.accept().unwrap();
            action_socket.set_read_timeout(Some(TIMEOUT)).unwrap();
            let mut action_reader = BufReader::new(action_socket);
            assert_eq!(read_record(&mut action_reader).unwrap(), json!({"Action":{"CloseWindow":{"id":42}}}));
            action_reader.get_mut().write_all(b"{\"Ok\":\"Handled\"}\n").unwrap();
            for expected in [
                json!({"Action":{"FocusWorkspace":{"reference":{"Id":u64::MAX}}}}),
                json!({"Action":{"MoveWindowToWorkspace":{"window_id":42,"reference":{"Id":u64::MAX},"focus":false}}})
            ] {
                let (socket,_) = listener.accept().unwrap();
                socket.set_read_timeout(Some(TIMEOUT)).unwrap();
                let mut reader = BufReader::new(socket);
                assert_eq!(read_record(&mut reader).unwrap(), expected);
                reader.get_mut().write_all(b"{\"Ok\":\"Handled\"}\n").unwrap();
            }
        });
        let backend = NiriBackend::new(path).unwrap();
        let mut events = backend.subscribe().unwrap();
        backend.next_change(events.as_mut()).unwrap();
        backend.dispatch("close", "niri:42", None).unwrap();
        backend.focus_workspace("niri:18446744073709551615").unwrap();
        backend.move_to_workspace("niri:42","niri:18446744073709551615").unwrap();
        worker.join().unwrap();
        assert_eq!(backend.next_change(events.as_mut()).unwrap_err().kind(), io::ErrorKind::UnexpectedEof);
    }
    #[test]
    fn ignores_unrelated_events_and_detects_eof() {
        let b = NiriBackend::new(PathBuf::from("/tmp/niri")).unwrap();
        let mut input = io::Cursor::new(b"{\"KeyboardLayoutsChanged\":{}}\n{\"WindowLayoutsChanged\":{}}\n{\"WindowFocusTimestampChanged\":{}}\n{\"WindowUrgencyChanged\":{}}\n{\"WindowFocusChanged\":{\"id\":42}}\n");
        // Urgency is part of the snapshot: the app bar marks the asking app.
        b.next_change(&mut input).unwrap();
        b.next_change(&mut input).unwrap();
        assert_eq!(b.next_change(&mut input).unwrap_err().kind(),io::ErrorKind::UnexpectedEof);
    }
}
