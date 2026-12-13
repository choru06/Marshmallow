// SPDX-License-Identifier: MIT
//! Version-1 compositor contract; no shell commands or idle polling.
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, BTreeSet},
    io::{self, BufRead, BufReader, Read, Write},
    os::unix::net::UnixStream,
    path::{Path, PathBuf},
    sync::Mutex,
    time::{Duration, Instant},
};

pub(crate) const LIMIT: usize = 4 * 1024 * 1024;
const EVENT_LIMIT: usize = 64 * 1024;
const EVENT_BATCH_LIMIT: usize = 64;
pub(crate) const TIMEOUT: Duration = Duration::from_secs(3);

pub(crate) fn invalid() -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, "invalid compositor response")
}

pub fn detect_backend(env: impl Fn(&str) -> String) -> io::Result<&'static str> {
    let requested = env("MARSHMALLOW_COMPOSITOR").trim().to_ascii_lowercase();
    if !requested.is_empty() {
        return match requested.as_str() {
            "hyprland" => Ok("hyprland"),
            "niri" => Ok("niri"),
            "wayfire" => Ok("wayfire"),
            "labwc" => Ok("labwc"),
            "kwin" => Ok("kwin"),
            "marshmallow" => Ok("marshmallow"),
            "ext-toplevel" => Ok("ext-toplevel"),
            _ => Err(invalid()),
        };
    }
    if !env("HYPRLAND_INSTANCE_SIGNATURE").is_empty() {
        return Ok("hyprland");
    }
    if !env("NIRI_SOCKET").is_empty() {
        return Ok("niri");
    }
    if !env("WAYFIRE_SOCKET").is_empty() { return Ok("wayfire"); }
    let desktop = env("XDG_CURRENT_DESKTOP").to_ascii_lowercase();
    for (key, backend) in [
        ("hyprland", "hyprland"), ("niri", "niri"), ("wayfire", "wayfire"), ("labwc", "labwc"),
        ("marshmallow", "marshmallow"), ("kde", "kwin"), ("plasma", "kwin"), ("kwin", "kwin"),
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

pub mod niri;
pub mod wayfire;
pub mod kwin;
pub mod labwc;
pub mod marshmallow;
pub mod ext_toplevel;
pub mod virtual_keyboard;
mod ext_workspace;
mod window_workspace;
mod wayland_outputs;
mod unix_connect;
pub use wayland_outputs::stream_displays;

pub trait WindowBackend: Send + Sync {
    fn name(&self) -> &'static str { "hyprland" }
    fn validate_action(&self, verb: &str, id: &str, workspace: Option<i64>) -> io::Result<()> {
        action_command(verb, id, workspace).map(|_| ())
    }
    fn dispatch(&self, _verb: &str, _id: &str, _workspace: Option<i64>) -> io::Result<()> { Err(invalid()) }
    fn next_change(&self, reader: &mut dyn BufRead) -> io::Result<()> { next_change(reader) }
    fn focus_workspace(&self, _id: &str) -> io::Result<()> { Err(invalid()) }
    fn move_to_workspace(&self, _window: &str, _workspace: &str) -> io::Result<()> { Err(invalid()) }
    fn move_to_workspace_checked(&self, window: &str, _source: Option<&str>, workspace: &str) -> io::Result<()> {
        self.move_to_workspace(window, workspace)
    }
    fn snapshot(&self) -> io::Result<Value>;
    /// Fresh authorization data for ordinary window mutations. This is never
    /// published as observation telemetry. Workspace actions use snapshot().
    fn window_authority(&self) -> io::Result<Value> { self.snapshot() }
    fn subscribe(&self) -> io::Result<Box<dyn BufRead>>;
    fn stream_records(&self, publish: &mut dyn FnMut(&Value) -> io::Result<()>) -> io::Result<()> {
        let mut events = self.subscribe()?;
        publish_changes(|| self.snapshot(), || self.next_change(events.as_mut()), publish)
    }
}

// IPC snapshots and event streams refer to the same hexadecimal address.
// Keep it opaque on the JSON wire, without converting it through a JS number.
fn canonical_hypr_digits(digits: &str) -> Option<String> {
    if digits.is_empty() || digits.len() > 16 || !digits.bytes().all(|b| b.is_ascii_hexdigit()) {
        return None;
    }
    let digits = digits.trim_start_matches('0');
    if digits.is_empty() {
        return None;
    }
    Some(format!("0x{}", digits.to_ascii_lowercase()))
}

fn canonical_hypr_address(address: &str) -> Option<String> {
    canonical_hypr_digits(address.strip_prefix("0x")?)
}

// Both observation and authorization use the identical eligibility and
// identity normalization. Never authorize an unmapped/hidden or ambiguous ID.
fn hypr_identity(client: &Value) -> io::Result<Option<(String, String)>> {
    if !client.is_object() { return Err(invalid()); }
    if client["mapped"].as_bool() != Some(true) || client["hidden"].as_bool() == Some(true) {
        return Ok(None);
    }
    let id = client["address"].as_str().and_then(canonical_hypr_address).ok_or_else(invalid)?;
    let app = client["class"].as_str().unwrap_or("");
    Ok(Some((id, app.strip_suffix(".desktop").unwrap_or(app).to_owned())))
}

pub(crate) fn identity_authority(
    rows: impl IntoIterator<Item = io::Result<Option<(String, String)>>>,
    capabilities: &[&str],
) -> io::Result<Value> {
    let mut windows = BTreeMap::new();
    for row in rows {
        let Some((id, app)) = row? else { continue; };
        let value = json!({"id":id,"appId":app});
        if windows.insert(id, value).is_some() { return Err(invalid()); }
    }
    Ok(json!({"windows":windows.into_values().collect::<Vec<_>>(),"capabilities":capabilities}))
}

const HYPR_WINDOW_CAPABILITIES: &[&str] = &["window-focus","window-close","window-move-workspace"];

pub fn normalize(clients: &Value, monitors: &Value, active: &Value) -> io::Result<Value> {
    let clients = clients.as_array().ok_or_else(invalid)?;
    let monitors = monitors.as_array().ok_or_else(invalid)?;
    let active = active.as_object().ok_or_else(invalid)?;
    let active_id = active.get("address").and_then(Value::as_str).and_then(canonical_hypr_address);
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
        let Some((id, app)) = hypr_identity(client)? else { continue; };
        let output = client["monitor"].as_i64().and_then(|id| outputs.get(&id));
        let workspace = client["workspace"]["id"].as_i64();
        let mut record = json!({"id": id, "appId": app, "output": output,
                            "workspace": workspace, "active": active_id.as_deref() == Some(id.as_str())});
        if let Some(mode) = client["fullscreen"].as_u64().filter(|n| *n <= 3) {
            record["maximized"] = json!(mode & 1 != 0);
            record["fullscreen"] = json!(mode & 2 != 0);
        }
        if let Some(title) = client["title"].as_str() {
            record["title"] = json!(title.chars().filter(|c| !c.is_control()).take(512).collect::<String>());
        }
        if windows.insert(id, record).is_some() {
            return Err(invalid());
        }
    }
    let names: BTreeSet<_> = outputs.values().copied().collect();
    Ok(json!({"version": 1, "backend": "hyprland", "ok": true,"appIdExact":true,
              "windows": windows.into_values().collect::<Vec<_>>(), "outputs": names,
              "capabilities": ["window-list", "active-window", "output-list", "window-focus", "window-close", "window-move-workspace"]}))
}

// Display telemetry is optional and never authorizes writes. Do not include
// EDID serials, manufacturer strings or any physical identifiers.
pub(crate) fn display_detail(name: &str, width: u64, height: u64, scale: f64, hz: f64, transform: &str) -> io::Result<Value> {
    if name.is_empty() || name.len() > 128 || name.chars().any(char::is_control)
        || !(1..=65535).contains(&width) || !(1..=65535).contains(&height)
        || !scale.is_finite() || !(0.1..=16.0).contains(&scale)
        || !hz.is_finite() || !(0.1..=1000.0).contains(&hz)
        || !["normal","90","180","270","flipped","flipped-90","flipped-180","flipped-270"].contains(&transform) {
        return Err(invalid());
    }
    Ok(json!({"name":name,"width":width,"height":height,"scale":scale,"refreshHz":hz,"transform":transform}))
}
fn hypr_displays(monitors: &Value) -> io::Result<Value> {
    let mut rows = BTreeMap::new();
    let transforms = ["normal","90","180","270","flipped","flipped-90","flipped-180","flipped-270"];
    for item in monitors.as_array().filter(|rows| rows.len() <= 128).ok_or_else(invalid)? {
        if item["disabled"] == true { continue; }
        let name = item["name"].as_str().ok_or_else(invalid)?;
        let transform = item["transform"].as_u64().and_then(|i| transforms.get(i as usize)).ok_or_else(invalid)?;
        let row = display_detail(name,item["width"].as_u64().ok_or_else(invalid)?,
            item["height"].as_u64().ok_or_else(invalid)?,item["scale"].as_f64().ok_or_else(invalid)?,
            item["refreshRate"].as_f64().ok_or_else(invalid)?,transform)?;
        if rows.insert(name,row).is_some() { return Err(invalid()); }
    }
    Ok(json!(rows.into_values().collect::<Vec<_>>()))
}

/// Only numbered Hyprland workspaces are addressable through this contract.
fn hypr_workspace_id(id: &str) -> Option<i64> {
    let raw = id.strip_prefix("hyprland:")?;
    let number = raw.parse::<i64>().ok()?;
    ((1..=9999).contains(&number) && raw == number.to_string()).then_some(number)
}
fn hypr_workspaces(workspaces: &Value, monitors: &Value) -> io::Result<Value> {
    let mut active = BTreeMap::new();
    for monitor in monitors.as_array().ok_or_else(invalid)? {
        if let Some(id) = monitor["activeWorkspace"]["id"].as_i64() {
            if active.insert(id, monitor["focused"].as_bool().unwrap_or(false)).is_some() { return Err(invalid()); }
        }
    }
    let mut rows = BTreeMap::new();
    for ws in workspaces.as_array().filter(|rows| rows.len() <= 4096).ok_or_else(invalid)? {
        let id = ws["id"].as_i64().ok_or_else(invalid)?;
        if !(1..=9999).contains(&id) { continue; }
        let output = ws["monitor"].as_str().filter(|s| !s.is_empty()).ok_or_else(invalid)?;
        let name: String = ws["name"].as_str().unwrap_or("").chars().filter(|c| !c.is_control()).take(128).collect();
        let row = json!({"id":format!("hyprland:{id}"),"index":id,"name":name,"output":output,
            "active":active.contains_key(&id),"focused":active.get(&id)==Some(&true)});
        if rows.insert(id,row).is_some() { return Err(invalid()); }
    }
    Ok(json!(rows.into_values().collect::<Vec<_>>()))
}

pub struct HyprlandBackend {
    path: PathBuf,
    // Hyprland reports urgency only as an event, so the windows that asked
    // are remembered here until they are focused or closed.
    urgent: Mutex<BTreeSet<String>>,
}

impl HyprlandBackend {
    pub fn new(path: PathBuf) -> Self {
        Self { path, urgent: Mutex::new(BTreeSet::new()) }
    }

    fn event_reader(&self) -> io::Result<BufReader<UnixStream>> {
        let socket = crate::unix_connect::connect(self.path.join(".socket2.sock"))?;
        // An address is scoped to the event connection. Do not inherit
        // urgency across a disconnect/reconnect or compositor restart.
        self.urgent.lock().map_err(|_| invalid())?.clear();
        Ok(BufReader::new(socket))
    }

    fn apply_event(&self, line: &[u8]) -> io::Result<()> {
        let mut urgent = self.urgent.lock().map_err(|_| invalid())?;
        if let Some(address) = event_address(line, "urgent") {
            if urgent.len() < URGENT_LIMIT { urgent.insert(address); }
        } else if let Some(address) = event_address(line, "activewindowv2")
            .or_else(|| event_address(line, "closewindow")) {
            urgent.remove(&address);
        }
        Ok(())
    }

    fn next_buffered_batch<R: Read>(&self, reader: &mut BufReader<R>) -> io::Result<usize> {
        self.next_change(reader)?;
        let mut count = 1;
        // Only consume complete records already in userspace. Never perform
        // another socket read or wait for a partial line to coalesce a batch.
        // Cap work per snapshot even under continuous event production.
        while count < EVENT_BATCH_LIMIT {
            let buffer = reader.buffer();
            let Some(end) = buffer.iter().position(|b| *b == b'\n') else { break; };
            let line = &buffer[..=end];
            if line.len() > EVENT_LIMIT { return Err(invalid()); }
            if relevant(line) { self.apply_event(line)?; }
            reader.consume(end + 1);
            count += 1;
        }
        Ok(count)
    }

    fn request_bytes(&self, command: &str) -> io::Result<Vec<u8>> {
        let start = Instant::now();
        let mut socket = crate::unix_connect::connect(self.path.join(".socket.sock"))?;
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
        Ok(data)
    }

    fn request(&self, command: &str) -> io::Result<Value> {
        serde_json::from_slice(&self.request_bytes(command)?).map_err(|_| invalid())
    }
}

// Only typed requests from the owning QML process, never arbitrary dispatcher strings.
pub fn action_command(verb: &str, id: &str, workspace: Option<i64>) -> io::Result<String> {
    let id = canonical_hypr_address(id).ok_or_else(invalid)?;
    match (verb, workspace) {
        ("activate", None) => Ok(format!("dispatch focuswindow address:{id}")),
        ("close", None) => Ok(format!("dispatch closewindow address:{id}")),
        ("move-workspace", Some(n)) if (1..=9999).contains(&n) =>
            Ok(format!("dispatch movetoworkspacesilent {n},address:{id}")),
        _ => Err(invalid()),
    }
}

/// Hyprland 0.5x evaluates `dispatch` as Lua (`hl.dispatch(...)`) and rejects
/// the legacy dispatcher strings before acting on them.
pub fn lua_action_command(verb: &str, id: &str, workspace: Option<i64>) -> io::Result<String> {
    let id = canonical_hypr_address(id).ok_or_else(invalid)?;
    action_command(verb, &id, workspace)?;
    match (verb, workspace) {
        ("activate", None) => Ok(format!("dispatch hl.dsp.focus({{ window = \"address:{id}\" }})")),
        ("close", None) => Ok(format!("dispatch hl.dsp.window.close({{ window = \"address:{id}\" }})")),
        ("move-workspace", Some(n)) =>
            Ok(format!("dispatch hl.dsp.window.move({{ workspace = {n}, window = \"address:{id}\", follow = false }})")),
        _ => Err(invalid()),
    }
}

/// A legacy command refused as Lua has had no effect, so the Lua form may be sent.
fn refused_as_lua(reply: &[u8]) -> bool {
    std::str::from_utf8(reply).is_ok_and(|s| s.contains("hl.dispatch"))
}

pub fn action_reply(backend: &dyn WindowBackend, request: &Value) -> Value {
    guarded_action_reply(backend, request, || true)
}

/// Interactive requests must belong to the currently published connection.
pub fn session_action_reply(backend: &dyn WindowBackend, request: &Value, current_epoch: impl Fn() -> u32) -> Value {
    let epoch = request["sessionEpoch"].as_u64()
        .filter(|n| (1..=2_147_483_647).contains(n)).map(|n| n as u32);
    let mut reply = guarded_action_reply(backend, request, || epoch.is_some_and(|e| e == current_epoch()));
    reply["sessionEpoch"] = json!(epoch);
    reply
}

// Match an opaque ID exactly once before checking its other attributes.
// A duplicate ID with a different app ID is still an ambiguous target.
fn unique_snapshot_row<'a>(rows: &'a Value, id: &str) -> Option<&'a Value> {
    let mut matches = rows.as_array()?.iter().filter(|row| row["id"].as_str() == Some(id));
    let row = matches.next()?;
    matches.next().is_none().then_some(row)
}

fn guarded_action_reply(backend: &dyn WindowBackend, request: &Value, current: impl Fn() -> bool) -> Value {
    let serial = request["requestId"].as_u64().filter(|n| (1..=2_147_483_647).contains(n));
    let reply = |ok: bool, error: &str, completed: usize| json!({
        "version":1, "backend":backend.name(), "kind":"action", "requestId":serial,
        "ok":ok, "error":error, "completed":completed
    });
    let Some(verb) = request["verb"].as_str() else { return reply(false, "invalid-action", 0); };
    let Some(targets) = request["targets"].as_array() else { return reply(false, "invalid-action", 0); };
    let workspace = request["workspace"].as_i64();
    let output_guard = ["sourceOutput", "destinationOutput", "destinationActive"]
        .iter().any(|key| request.get(*key).is_some());
    if output_guard && verb != "move-workspace-ref" {
        return reply(false, "invalid-action", 0);
    }
    if verb == "focus-workspace" {
        let Some(id) = request["workspaceRef"].as_str().filter(|id| !id.is_empty() && id.len() <= 64) else {
            return reply(false, "invalid-action", 0);
        };
        if request["version"] != 1 || serial.is_none() || !targets.is_empty() || request.get("workspace").is_some() {
            return reply(false, "invalid-action", 0);
        }
        if !current() { return reply(false, "stale-session", 0); }
        let Ok(snapshot) = backend.snapshot() else { return reply(false,"disconnected",0); };
        if !snapshot["capabilities"].as_array().is_some_and(|caps| caps.iter().any(|c| c == "workspace-focus")) {
            return reply(false,"unsupported-action",0);
        }
        let Some(row) = unique_snapshot_row(&snapshot["workspaces"], id) else {
            return reply(false,"workspace-unavailable",0);
        };
        if !current() { return reply(false,"stale-session",0); }
        if row["focused"] == true { return reply(true,"",1); }
        if backend.focus_workspace(id).is_err() { return reply(false,"dispatch-failed",0); }
        return if current() { reply(true,"",1) } else { reply(false,"stale-session",1) };
    }
    if verb == "move-workspace-ref" {
        let Some(destination) = request["workspaceRef"].as_str().filter(|s| !s.is_empty() && s.len() <= 64) else {
            return reply(false,"invalid-action",0);
        };
        if request["version"] != 1 || serial.is_none() || targets.len() != 1 || request.get("workspace").is_some() {
            return reply(false,"invalid-action",0);
        }
        let (Some(id),Some(app)) = (targets[0]["id"].as_str(),targets[0]["appId"].as_str()) else {
            return reply(false,"invalid-action",0);
        };
        if !current() { return reply(false,"stale-session",0); }
        let Ok(snapshot) = backend.snapshot() else { return reply(false,"disconnected",0); };
        if !snapshot["capabilities"].as_array().is_some_and(|caps| caps.iter().any(|c| c == "window-move-workspace-ref")) {
            return reply(false,"unsupported-action",0);
        }
        let Some(destination_row) = unique_snapshot_row(&snapshot["workspaces"], destination) else {
            return reply(false,"workspace-unavailable",0);
        };
        let Some(row) = unique_snapshot_row(&snapshot["windows"], id).filter(|row| row["appId"] == app) else {
            return reply(false,"window-closed",0);
        };
        if !current() { return reply(false,"stale-session",0); }
        // Hyprland reports numbered membership; the other backends report
        // opaque references. Bind every move (including a no-op) to the
        // source the user actually saw, and require both workspaces live.
        let hypr_source = if backend.name() == "hyprland" {
            row["workspace"].as_i64().filter(|n| (1..=9999).contains(n))
                .map(|n| format!("hyprland:{n}"))
        } else { None };
        let observed_source = if backend.name() == "hyprland" {
            hypr_source.as_deref()
        } else { row["workspaceRef"].as_str() };
        let Some(source) = observed_source.filter(|source|
            request["sourceWorkspaceRef"].as_str() == Some(*source)
            && unique_snapshot_row(&snapshot["workspaces"], source).is_some()
        ) else { return reply(false,"stale-workspace",0); };
        // Output-targeted moves and saved layouts bind the reviewed topology
        // as well as opaque membership. A connector can keep the same
        // workspace ID while moving it to another physical output.
        if output_guard {
            let valid_output = |value: &Value| value.as_str().is_some_and(|name|
                !name.is_empty() && name.len() <= 512 && !name.chars().any(char::is_control));
            if !valid_output(&request["sourceOutput"]) || !valid_output(&request["destinationOutput"])
                || !request["destinationActive"].is_boolean() {
                return reply(false,"invalid-action",0);
            }
            let source_row = unique_snapshot_row(&snapshot["workspaces"], source);
            if !source_row.is_some_and(|row| row["output"] == request["sourceOutput"])
                || destination_row["output"] != request["destinationOutput"]
                || (request["destinationActive"] == true && destination_row["active"] != true) {
                return reply(false,"stale-workspace",0);
            }
        }
        if !current() { return reply(false,"stale-session",0); }
        if source == destination { return reply(true,"",1); }
        if backend.move_to_workspace_checked(id,Some(source),destination).is_err() { return reply(false,"dispatch-failed",0); }
        return if current() { reply(true,"",1) } else { reply(false,"stale-session",1) };
    }
    if request.get("workspaceRef").is_some() { return reply(false,"invalid-action",0); }
    if request["version"] != 1 || serial.is_none() || targets.is_empty() || targets.len() > 16
        || (verb != "close" && targets.len() != 1) ||
        (request.get("workspace").is_some() && workspace.is_none()) {
        return reply(false, "invalid-action", 0);
    }
    let mut commands = Vec::new();
    let mut seen = BTreeSet::new();
    for target in targets {
        let (Some(id), Some(app)) = (target["id"].as_str(), target["appId"].as_str()) else {
            return reply(false, "invalid-action", 0);
        };
        if backend.validate_action(verb, id, workspace).is_err() { return reply(false, "invalid-action", 0); }
        if !seen.insert(id) { return reply(false, "invalid-action", 0); }
        commands.push((id, app));
    }
    // Revalidate identities against the compositor immediately before dispatch.
    // Addresses remain session-local; no action is retried automatically.
    if !current() { return reply(false, "stale-session", 0); }
    let authority = || if verb == "move-workspace" { backend.snapshot() } else { backend.window_authority() };
    let Ok(snapshot) = authority() else { return reply(false, "disconnected", 0); };
    let windows = &snapshot["windows"];
    if !windows.is_array() { return reply(false, "disconnected", 0); }
    let capability = match verb { "activate" => "window-focus", "close" => "window-close", "minimize" | "restore" => "window-minimize", "maximize" | "unmaximize" => "window-maximize", "fullscreen" | "unfullscreen" => "window-fullscreen", "snap-left" => "window-snap-left", "snap-right" => "window-snap-right", "move-workspace" => "window-move-workspace", _ => "" };
    if !snapshot["capabilities"].as_array().is_some_and(|caps| caps.iter().any(|cap| cap.as_str() == Some(capability))) {
        return reply(false, "unsupported-action", 0);
    }
    if !commands.iter().all(|(id, app)| unique_snapshot_row(windows, id).is_some_and(|w| w["appId"].as_str() == Some(*app))) {
        return reply(false, "window-closed", 0);
    }
    // Refuse unsupported per-window operations before any member of a batch is changed.
    let allowed = match verb { "close" => "closeable", "minimize" | "restore" => "minimizable", "maximize" | "unmaximize" => "maximizable", "fullscreen" | "unfullscreen" => "fullscreenable", _ => "" };
    if !allowed.is_empty() && commands.iter().any(|(id, _)| unique_snapshot_row(windows, id).is_some_and(|w| w[allowed].as_bool() == Some(false))) {
        return reply(false, "unsupported-window-action", 0);
    }
    for (completed, (id, app)) in commands.iter().enumerate() {
        if !current() { return reply(false, "stale-session", completed); }
        // Refresh each subsequent member; a prior close may change the list.
        if completed > 0 {
            let Ok(fresh) = authority() else { return reply(false, "disconnected", completed); };
            if !fresh["capabilities"].as_array().is_some_and(|caps| caps.iter().any(|cap| cap.as_str() == Some(capability))) {
                return reply(false, "unsupported-action", completed);
            }
            let Some(row) = unique_snapshot_row(&fresh["windows"], id).filter(|w| w["appId"].as_str() == Some(*app)) else {
                return reply(false, "window-closed", completed);
            };
            if !allowed.is_empty() && row[allowed].as_bool() == Some(false) {
                return reply(false, "unsupported-window-action", completed);
            }
            if !current() { return reply(false, "stale-session", completed); }
        }
        if backend.dispatch(verb, id, workspace).is_err() { return reply(false, "dispatch-failed", completed); }
    }
    if !current() { return reply(false, "stale-session", commands.len()); }
    reply(true, "", commands.len())
}

impl WindowBackend for HyprlandBackend {
    fn move_to_workspace(&self, window: &str, workspace: &str) -> io::Result<()> {
        self.dispatch("move-workspace",window,Some(hypr_workspace_id(workspace).ok_or_else(invalid)?))
    }
    fn focus_workspace(&self, id: &str) -> io::Result<()> {
        let number = hypr_workspace_id(id).ok_or_else(invalid)?;
        let mut data = self.request_bytes(&format!("dispatch workspace {number}"))?;
        if refused_as_lua(&data) {
            data = self.request_bytes(&format!("dispatch hl.dsp.focus({{ workspace = {number} }})"))?;
        }
        if std::str::from_utf8(&data).is_ok_and(|s| s.trim() == "ok") { Ok(()) } else { Err(invalid()) }
    }
    fn dispatch(&self, verb: &str, id: &str, workspace: Option<i64>) -> io::Result<()> {
        let mut data = self.request_bytes(&action_command(verb, id, workspace)?)?;
        if refused_as_lua(&data) {
            data = self.request_bytes(&lua_action_command(verb, id, workspace)?)?;
        }
        if std::str::from_utf8(&data).is_ok_and(|s| s.trim() == "ok") { Ok(()) } else { Err(invalid()) }
    }

    fn next_change(&self, reader: &mut dyn BufRead) -> io::Result<()> {
        self.apply_event(&next_event(reader)?)
    }

    fn window_authority(&self) -> io::Result<Value> {
        let clients = self.request("j/clients")?;
        identity_authority(clients.as_array().ok_or_else(invalid)?.iter().map(hypr_identity),
            HYPR_WINDOW_CAPABILITIES)
    }

    fn snapshot(&self) -> io::Result<Value> {
        // IPC queries are not atomic. Events queued during the snapshot repair races.
        let clients = self.request("j/clients")?;
        let monitors = self.request("j/monitors")?;
        let active = self.request("j/activewindow")?;
        let mut snapshot = normalize(&clients,&monitors,&active)?;
        apply_urgent(&mut snapshot, &mut *self.urgent.lock().map_err(|_| invalid())?);
        if let Ok(rows) = hypr_displays(&monitors) {
            snapshot["displays"] = rows;
            snapshot["capabilities"].as_array_mut().unwrap().push(json!("display-details"));
        }
        // Workspace data is optional: a failed list must not erase working
        // window control. Omit the capabilities until the next valid event.
        if let Ok(rows) = self.request("j/workspaces").and_then(|v| hypr_workspaces(&v,&monitors)) {
            snapshot["workspaces"] = rows;
            snapshot["capabilities"].as_array_mut().unwrap().extend([json!("workspace-list"),json!("workspace-focus"),json!("window-move-workspace-ref")]);
        }
        Ok(snapshot)
    }

    fn subscribe(&self) -> io::Result<Box<dyn BufRead>> {
        Ok(Box::new(self.event_reader()?))
    }

    fn stream_records(&self, publish: &mut dyn FnMut(&Value) -> io::Result<()>) -> io::Result<()> {
        let mut events = self.event_reader()?;
        publish_changes(|| self.snapshot(), || self.next_buffered_batch(&mut events).map(|_| ()), publish)
    }
}

fn relevant(line: &[u8]) -> bool {
    let Some(sep) = line.windows(2).position(|w| w == b">>") else { return false; };
    let event = &line[..sep];
    [b"activewindow".as_slice(), b"openwindow", b"closewindow", b"movewindow",
     b"monitor", b"workspace", b"focusedmon", b"changefloatingmode",
     b"fullscreen", b"windowtitle", b"activespecial", b"configreloaded",
     b"createworkspace", b"destroyworkspace", b"moveworkspace", b"renameworkspace", b"urgent"]
        .iter().any(|prefix| event.starts_with(prefix))
}

const URGENT_LIMIT: usize = 4096;

/// The window address of an `EVENT>>ADDRESS` record, in the `0x…` form of the client list.
fn event_address(line: &[u8], event: &str) -> Option<String> {
    let text = std::str::from_utf8(line).ok()?.trim_end_matches('\n');
    let address = text.strip_prefix(event)?.strip_prefix(">>")?;
    canonical_hypr_digits(address.strip_prefix("0x").unwrap_or(address))
}

/// Mark the remembered windows and forget those that are in front or gone.
fn apply_urgent(snapshot: &mut Value, urgent: &mut BTreeSet<String>) {
    let mut waiting = BTreeSet::new();
    for row in snapshot["windows"].as_array_mut().into_iter().flatten() {
        let Some(id) = row["id"].as_str().map(str::to_owned) else { continue; };
        if row["active"] != true && urgent.contains(&id) {
            row["urgent"] = json!(true);
            waiting.insert(id);
        }
    }
    *urgent = waiting;
}

/// Bound event allocation while blocking on the socket; EOF invalidates the snapshot.
pub fn next_change(reader: &mut dyn BufRead) -> io::Result<()> {
    next_event(reader).map(|_| ())
}

fn next_event(reader: &mut dyn BufRead) -> io::Result<Vec<u8>> {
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
            return Ok(line);
        }
    }
}

/// Subscribe before the first snapshot and publish only distinct records.
pub fn stream(backend: &dyn WindowBackend, mut publish: impl FnMut(&Value) -> io::Result<()>) -> io::Result<()> {
    backend.stream_records(&mut publish)
}

fn publish_changes(mut snapshot: impl FnMut() -> io::Result<Value>,
                   mut next: impl FnMut() -> io::Result<()>,
                   publish: &mut dyn FnMut(&Value) -> io::Result<()>) -> io::Result<()> {
    let mut previous = None;
    loop {
        let current = snapshot()?;
        if previous.as_ref() != Some(&current) {
            publish(&current)?;
            previous = Some(current);
        }
        next()?;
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
        assert_eq!(detect_backend(|k| if k == "MARSHMALLOW_COMPOSITOR" { "ext-toplevel".into() } else { "".into() }).unwrap(), "ext-toplevel");
        assert!(hyprland_path(Path::new("/tmp"), "../bad").is_err());
        assert!(hyprland_path(Path::new("tmp"), "abc").is_err());
    }

    #[test]
    fn normalizes_and_rejects_duplicate_ids() {
        let c = json!({"address":"0xabc","mapped":true,"class":"Firefox.desktop","monitor":2,"workspace":{"id":1}});
        let m = json!([{"id":2,"name":"DP-1"}]);
        let a = json!({"address":"0xabc"});
        let v = normalize(&json!([c.clone(), {"mapped":false}]), &m, &a).unwrap();
        assert_eq!(v["windows"], json!([{"id":"0xabc","appId":"Firefox","output":"DP-1","workspace":1,"active":true}]));
        assert_eq!(v["outputs"], json!(["DP-1"]));
        assert!(normalize(&json!([c.clone(), c]), &m, &a).is_err());
        assert!(normalize(&json!({}), &m, &a).is_err());
    }


    #[test]
    fn hyprland_window_addresses_are_canonical_across_snapshot_and_events() {
        let client = json!({"address":"0x000ABC","mapped":true,"class":"Editor","monitor":2});
        let monitors = json!([{"id":2,"name":"DP-1"}]);
        let active = json!({"address":"0xAbC"});
        let snapshot = normalize(&json!([client.clone()]), &monitors, &active).unwrap();
        assert_eq!(snapshot["windows"][0]["id"], "0xabc");
        assert_eq!(snapshot["windows"][0]["active"], true);
        assert_eq!(snapshot["windows"][0]["appId"], "Editor");
        assert_eq!(snapshot["appIdExact"], true);
        let mut lower = client.clone();
        lower["address"] = json!("0xdef");
        lower["class"] = json!("editor.desktop");
        let distinct = normalize(&json!([client.clone(), lower]), &monitors, &active).unwrap();
        assert_eq!(distinct["windows"][0]["appId"], "Editor");
        assert_eq!(distinct["windows"][1]["appId"], "editor");
        let authority = identity_authority([hypr_identity(&client),hypr_identity(&json!({"address":"0xdef","mapped":true,"class":"editor.desktop"}))], HYPR_WINDOW_CAPABILITIES).unwrap();
        assert_eq!(authority["windows"][0]["appId"], "Editor");
        assert_eq!(authority["windows"][1]["appId"], "editor");
        let mut duplicate = client.clone();
        duplicate["address"] = json!("0xabc");
        assert!(normalize(&json!([client.clone(), duplicate]), &monitors, &active).is_err());

        let backend = HyprlandBackend::new(PathBuf::from("/nonexistent"));
        backend.apply_event(b"urgent>>000aBC\n").unwrap();
        let mut snapshot = normalize(&json!([client]), &monitors, &json!({})).unwrap();
        apply_urgent(&mut snapshot, &mut backend.urgent.lock().unwrap());
        assert_eq!(snapshot["windows"][0]["urgent"], true);
        backend.apply_event(b"activewindowv2>>0xABC\n").unwrap();
        assert!(backend.urgent.lock().unwrap().is_empty());
        backend.apply_event(b"urgent>>abc\n").unwrap();
        backend.apply_event(b"closewindow>>000ABC\n").unwrap();
        assert!(backend.urgent.lock().unwrap().is_empty());
    }

    #[test]
    fn hyprland_address_bounds_agree_between_observation_and_commands() {
        for invalid_id in ["0x0", "0x000", "0x", "0x12345678901234567", "0x-1", "123"] {
            let clients = json!([{"address":invalid_id,"mapped":true}]);
            assert!(normalize(&clients, &json!([]), &json!({})).is_err(), "{invalid_id}");
            assert!(action_command("activate", invalid_id, None).is_err(), "{invalid_id}");
            assert!(lua_action_command("activate", invalid_id, None).is_err(), "{invalid_id}");
        }
        assert!(event_address(b"urgent>>0\n", "urgent").is_none());
        let max = "0xFFFFFFFFFFFFFFFF";
        let clients = json!([{"address":max,"mapped":true}]);
        let snapshot = normalize(&clients, &json!([]), &json!({"address":"0x0"})).unwrap();
        assert_eq!(snapshot["windows"][0]["id"], "0xffffffffffffffff");
        assert_eq!(snapshot["windows"][0]["active"], false);
        assert_eq!(action_command("activate", max, None).unwrap(), "dispatch focuswindow address:0xffffffffffffffff");
        assert_eq!(lua_action_command("close", "0x000ABC", None).unwrap(),
            "dispatch hl.dsp.window.close({ window = \"address:0xabc\" })");
    }

    #[test]
    fn urgent_events_mark_windows_until_they_are_focused_or_closed() {
        assert_eq!(event_address(b"urgent>>abc\n","urgent").as_deref(),Some("0xabc"));
        assert_eq!(event_address(b"urgent>>0xABC\n","urgent").as_deref(),Some("0xabc"));
        assert_eq!(event_address(b"activewindowv2>>abc\n","activewindowv2").as_deref(),Some("0xabc"));
        for bad in [&b"urgent>>\n"[..],b"urgent>>xyz\n",b"urgent>>abc,def\n",b"urgentx>>abc\n",b"urgent>>0123456789abcdef0\n",b"activewindow>>class,title\n"] {
            assert!(event_address(bad,"urgent").is_none());
        }
        assert!(relevant(b"urgent>>abc\n"));
        let mut urgent: BTreeSet<String> = ["0xabc","0xdef","0x999"].into_iter().map(String::from).collect();
        let mut snapshot = json!({"windows":[{"id":"0xabc","active":false},{"id":"0xdef","active":true},{"id":"0x111","active":false}]});
        apply_urgent(&mut snapshot,&mut urgent);
        assert_eq!(snapshot["windows"], json!([{"id":"0xabc","active":false,"urgent":true},{"id":"0xdef","active":true},{"id":"0x111","active":false}]));
        assert_eq!(urgent.into_iter().collect::<Vec<_>>(), ["0xabc"], "focused and closed windows stop asking");
        let backend = HyprlandBackend::new(PathBuf::from("/nonexistent"));
        let mut events = io::Cursor::new(b"urgent>>abc\nurgent>>def\nactivewindowv2>>abc\n".to_vec());
        for _ in 0..3 { backend.next_change(&mut events).unwrap(); }
        assert_eq!(backend.urgent.lock().unwrap().iter().cloned().collect::<Vec<_>>(), ["0xdef"]);
    }

    #[test]
    fn hyprland_buffered_batches_bound_reads_and_preserve_event_order() {
        let backend = HyprlandBackend::new(PathBuf::from("/nonexistent"));
        let input = b"urgent>>abc\nurgent>>def\nactivewindowv2>>abc\nclosewindow>>def\nopenwindow>>def\nurgent>>123\n";
        let mut reader = BufReader::new(Cursor::new(input));
        assert_eq!(backend.next_buffered_batch(&mut reader).unwrap(), 6);
        assert_eq!(backend.urgent.lock().unwrap().iter().cloned().collect::<Vec<_>>(), ["0x123"]);
        assert_eq!(backend.next_buffered_batch(&mut reader).unwrap_err().kind(), io::ErrorKind::UnexpectedEof);

        let input = b"workspace>>1\n".repeat(128);
        let mut reader = BufReader::new(Cursor::new(input));
        assert_eq!(backend.next_buffered_batch(&mut reader).unwrap(), 64);
        assert_eq!(backend.next_buffered_batch(&mut reader).unwrap(), 64);
        assert_eq!(backend.next_buffered_batch(&mut reader).unwrap_err().kind(), io::ErrorKind::UnexpectedEof);
    }

    #[test]
    fn hyprland_batch_leaves_partial_record_for_next_read() {
        let backend = HyprlandBackend::new(PathBuf::from("/nonexistent"));
        let input = b"urgent>>abc\nactivewindowv2>>abc\n";
        // Capacity ends inside the second line. The first batch must not
        // refill the buffer or consume the incomplete next record.
        let mut reader = BufReader::with_capacity(15, Cursor::new(input));
        assert_eq!(backend.next_buffered_batch(&mut reader).unwrap(), 1);
        assert_eq!(reader.buffer(), b"act");
        assert!(backend.urgent.lock().unwrap().contains("0xabc"));
        assert_eq!(backend.next_buffered_batch(&mut reader).unwrap(), 1);
        assert!(backend.urgent.lock().unwrap().is_empty());
    }

    #[test]
    fn hyprland_buffered_burst_reduces_snapshot_count() {
        let backend = HyprlandBackend::new(PathBuf::from("/nonexistent"));
        let input = b"workspace>>1\n".repeat(128);
        let mut reader = BufReader::new(Cursor::new(input.clone()));
        let mut baseline = 0;
        assert_eq!(publish_changes(|| { baseline += 1; Ok(json!({})) },
            || backend.next_change(&mut reader), &mut |_| Ok(())).unwrap_err().kind(),
            io::ErrorKind::UnexpectedEof);
        let mut reader = BufReader::new(Cursor::new(input));
        let mut batched = 0;
        assert_eq!(publish_changes(|| { batched += 1; Ok(json!({})) },
            || backend.next_buffered_batch(&mut reader).map(|_| ()), &mut |_| Ok(())).unwrap_err().kind(),
            io::ErrorKind::UnexpectedEof);
        assert_eq!((baseline, batched), (129, 3));
    }

    #[test]
    fn display_details_are_bounded_and_omit_disabled_outputs() {
        let monitor=json!({"name":"DP-1","width":2560,"height":1440,"refreshRate":143.98,"scale":1.25,"transform":1,
            "serial":"private"});
        let rows=hypr_displays(&json!([monitor.clone(),{"disabled":true}])).unwrap();
        assert_eq!(rows[0],json!({"name":"DP-1","width":2560,"height":1440,"refreshHz":143.98,"scale":1.25,"transform":"90"}));
        assert!(hypr_displays(&json!([monitor.clone(),monitor])).is_err());
        assert!(display_detail("bad\n",100,100,1.0,60.0,"normal").is_err());
        assert!(display_detail("DP-1",100,100,f64::NAN,60.0,"normal").is_err());
    }
    #[test]
    fn workspace_list_distinguishes_active_and_focused_and_excludes_special() {
        let rows = hypr_workspaces(&json!([{"id":2,"name":"2","monitor":"DP-2"},
            {"id":1,"name":"1","monitor":"DP-1"},{"id":-99,"name":"special","monitor":"DP-1"}]),
            &json!([{"activeWorkspace":{"id":1},"focused":true},{"activeWorkspace":{"id":2},"focused":false}])).unwrap();
        assert_eq!(rows.as_array().unwrap().len(),2);
        assert_eq!(rows[0]["focused"],true); assert_eq!(rows[1]["active"],true);
        assert_eq!(rows[1]["focused"],false);
        for bad in ["hyprland:01","hyprland:-1","hyprland:10000","hyprland:1;exec","niri:1"] { assert!(hypr_workspace_id(bad).is_none()); }
        assert_eq!(hypr_workspace_id("hyprland:9999"),Some(9999));
    }

    #[test]
    fn workspace_focus_checks_existence_epoch_and_avoids_duplicate_focus() {
        use std::sync::atomic::{AtomicU32,Ordering};
        struct Fake(AtomicU32);
        impl WindowBackend for Fake {
            fn snapshot(&self)->io::Result<Value>{Ok(json!({"capabilities":["workspace-focus"],"workspaces":[
                {"id":"hyprland:1","focused":true},{"id":"hyprland:2","focused":false}]}))}
            fn subscribe(&self)->io::Result<Box<dyn BufRead>>{Err(invalid())}
            fn focus_workspace(&self,id:&str)->io::Result<()>{assert_eq!(id,"hyprland:2");self.0.fetch_add(1,Ordering::SeqCst);Ok(())}
        }
        let backend=Fake(AtomicU32::new(0));
        let mut req=json!({"version":1,"requestId":1,"sessionEpoch":3,"verb":"focus-workspace","targets":[],"workspaceRef":"hyprland:1"});
        assert_eq!(session_action_reply(&backend,&req,||3)["ok"],true);
        assert_eq!(backend.0.load(Ordering::SeqCst),0);
        req["workspaceRef"]=json!("hyprland:2");
        assert_eq!(session_action_reply(&backend,&req,||4)["error"],"stale-session");
        assert_eq!(session_action_reply(&backend,&req,||3)["completed"],1);
        req["workspaceRef"]=json!("hyprland:3");
        assert_eq!(session_action_reply(&backend,&req,||3)["error"],"workspace-unavailable");
        assert_eq!(backend.0.load(Ordering::SeqCst),1);
    }

    #[test]
    fn marshmallow_move_requires_current_source_even_for_same_destination() {
        use std::sync::atomic::{AtomicUsize, Ordering};
        struct Fake(AtomicUsize);
        impl WindowBackend for Fake {
            fn name(&self)->&'static str { "ext-toplevel" }
            fn snapshot(&self)->io::Result<Value> { Ok(json!({
                "capabilities":["window-move-workspace-ref"],
                "workspaces":[{"id":"marshmallow:1"},{"id":"marshmallow:2"}],
                "windows":[{"id":"ext-toplevel:1","appId":"editor","workspaceRef":"marshmallow:1"}]
            })) }
            fn subscribe(&self)->io::Result<Box<dyn BufRead>> { Err(invalid()) }
            fn move_to_workspace_checked(&self,window:&str,source:Option<&str>,destination:&str)->io::Result<()> {
                assert_eq!(window,"ext-toplevel:1");
                assert_eq!(source,Some("marshmallow:1"));
                assert_eq!(destination,"marshmallow:2");
                self.0.fetch_add(1,Ordering::SeqCst);
                Ok(())
            }
        }
        let backend=Fake(AtomicUsize::new(0));
        let mut req=json!({"version":1,"requestId":1,"sessionEpoch":3,"verb":"move-workspace-ref",
            "targets":[{"id":"ext-toplevel:1","appId":"editor"}],"workspaceRef":"marshmallow:2"});
        assert_eq!(session_action_reply(&backend,&req,||3)["error"],"stale-workspace");
        req["sourceWorkspaceRef"]=json!("marshmallow:2");
        assert_eq!(session_action_reply(&backend,&req,||3)["error"],"stale-workspace");
        req["workspaceRef"]=json!("marshmallow:1");
        assert_eq!(session_action_reply(&backend,&req,||3)["error"],"stale-workspace");
        req["sourceWorkspaceRef"]=json!("marshmallow:1");
        req["workspaceRef"]=json!("marshmallow:2");
        assert_eq!(session_action_reply(&backend,&req,||3)["ok"],true);
        assert_eq!(backend.0.load(Ordering::SeqCst),1);
    }

    #[test]
    fn workspace_move_ref_revalidates_window_destination_and_session() {
        use std::sync::atomic::{AtomicU32,Ordering};
        struct Fake(AtomicU32);
        impl WindowBackend for Fake {
            fn name(&self)->&'static str {"niri"}
            fn snapshot(&self)->io::Result<Value>{Ok(json!({"capabilities":["window-move-workspace-ref"],
                "workspaces":[{"id":"niri:1"},{"id":"niri:18446744073709551615"}],
                "windows":[{"id":"niri:4","appId":"browser","workspaceRef":"niri:1"}]}))}
            fn subscribe(&self)->io::Result<Box<dyn BufRead>>{Err(invalid())}
            fn move_to_workspace(&self,w:&str,d:&str)->io::Result<()>{
                assert_eq!(w,"niri:4");assert_eq!(d,"niri:18446744073709551615");
                self.0.fetch_add(1,Ordering::SeqCst);Ok(())
            }
        }
        let backend=Fake(AtomicU32::new(0));
        let mut req=json!({"version":1,"requestId":1,"sessionEpoch":3,"verb":"move-workspace-ref",
            "targets":[{"id":"niri:4","appId":"browser"}],"workspaceRef":"niri:1","sourceWorkspaceRef":"niri:1"});
        assert_eq!(session_action_reply(&backend,&req,||3)["ok"],true);
        assert_eq!(backend.0.load(Ordering::SeqCst),0);
        req["workspaceRef"]=json!("niri:18446744073709551615");
        assert_eq!(session_action_reply(&backend,&req,||4)["error"],"stale-session");
        req["targets"][0]["appId"]=json!("different");
        assert_eq!(session_action_reply(&backend,&req,||3)["error"],"window-closed");
        req["targets"][0]["appId"]=json!("browser");
        assert_eq!(session_action_reply(&backend,&req,||3)["ok"],true);
        req["workspaceRef"]=json!("niri:3");
        assert_eq!(session_action_reply(&backend,&req,||3)["error"],"workspace-unavailable");
        assert_eq!(backend.0.load(Ordering::SeqCst),1);
    }



    #[test]
    fn output_guard_rejects_moved_or_inactive_workspace_before_dispatch() {
        use std::sync::atomic::{AtomicUsize, Ordering};
        struct Fake { data: Value, calls: AtomicUsize }
        impl WindowBackend for Fake {
            fn name(&self) -> &'static str { "niri" }
            fn snapshot(&self) -> io::Result<Value> { Ok(self.data.clone()) }
            fn subscribe(&self) -> io::Result<Box<dyn BufRead>> { Err(invalid()) }
            fn move_to_workspace(&self, _: &str, _: &str) -> io::Result<()> {
                self.calls.fetch_add(1, Ordering::SeqCst);
                Ok(())
            }
        }
        let data = json!({"capabilities":["window-move-workspace-ref"],
            "workspaces":[{"id":"niri:1","output":"DP-1","active":true},
                          {"id":"niri:2","output":"DP-2","active":true}],
            "windows":[{"id":"niri:4","appId":"editor","workspaceRef":"niri:1"}]});
        let request = json!({"version":1,"requestId":1,"sessionEpoch":3,"verb":"move-workspace-ref",
            "targets":[{"id":"niri:4","appId":"editor"}],"sourceWorkspaceRef":"niri:1","workspaceRef":"niri:2",
            "sourceOutput":"DP-1","destinationOutput":"DP-2","destinationActive":true});
        let mut backend = Fake { data: data.clone(), calls: AtomicUsize::new(0) };
        for (index,key,value) in [(0,"output",json!("DP-3")),(1,"output",json!("DP-3")),
                                 (1,"active",json!(false))] {
            backend.data = data.clone();
            backend.data["workspaces"][index][key] = value;
            assert_eq!(session_action_reply(&backend,&request,||3)["error"],"stale-workspace");
        }
        assert_eq!(backend.calls.load(Ordering::SeqCst),0);
        backend.data = data.clone();
        let mut bad = request.clone();
        bad.as_object_mut().unwrap().remove("sourceOutput");
        assert_eq!(session_action_reply(&backend,&bad,||3)["error"],"invalid-action");
        assert_eq!(backend.calls.load(Ordering::SeqCst),0);
        assert_eq!(session_action_reply(&backend,&request,||3)["ok"],true);
        backend.data["workspaces"][1]["active"]=json!(false);
        let mut preset = request.clone();
        preset["destinationActive"]=json!(false);
        assert_eq!(session_action_reply(&backend,&preset,||3)["ok"],true);
        assert_eq!(backend.calls.load(Ordering::SeqCst),2);
    }

    #[test]
    fn workspace_moves_bind_source_for_every_backend_and_reject_ambiguous_rows() {
        use std::sync::atomic::{AtomicUsize, Ordering};
        struct Fake { name: &'static str, data: Value, calls: AtomicUsize }
        impl WindowBackend for Fake {
            fn name(&self) -> &'static str { self.name }
            fn snapshot(&self) -> io::Result<Value> { Ok(self.data.clone()) }
            fn subscribe(&self) -> io::Result<Box<dyn BufRead>> { Err(invalid()) }
            fn move_to_workspace_checked(&self, _: &str, source: Option<&str>, _: &str) -> io::Result<()> {
                assert!(source.is_some());
                self.calls.fetch_add(1, Ordering::SeqCst);
                Ok(())
            }
            fn focus_workspace(&self, _: &str) -> io::Result<()> {
                self.calls.fetch_add(1, Ordering::SeqCst);
                Ok(())
            }
        }
        for (name, prefix, id) in [("niri", "niri", "niri:4"), ("hyprland", "hyprland", "0xa"),
                                   ("ext-toplevel", "marshmallow", "ext-toplevel:1")] {
            let from = format!("{prefix}:1");
            let to = format!("{prefix}:2");
            let window = if name == "hyprland" {
                json!({"id":id,"appId":"editor","workspace":1})
            } else { json!({"id":id,"appId":"editor","workspaceRef":from}) };
            let data = json!({"capabilities":["window-move-workspace-ref","workspace-focus"],
                "workspaces":[{"id":from},{"id":to}],"windows":[window]});
            let mut backend = Fake { name, data: data.clone(), calls: AtomicUsize::new(0) };
            let mut request = json!({"version":1,"requestId":1,"sessionEpoch":3,"verb":"move-workspace-ref",
                "targets":[{"id":id,"appId":"editor"}],"workspaceRef":to});
            assert_eq!(session_action_reply(&backend,&request,||3)["error"],"stale-workspace");
            request["sourceWorkspaceRef"]=json!(to);
            assert_eq!(session_action_reply(&backend,&request,||3)["error"],"stale-workspace");
            request["sourceWorkspaceRef"]=json!(from);
            backend.data["windows"].as_array_mut().unwrap().push(json!({"id":id,"appId":"other"}));
            assert_eq!(session_action_reply(&backend,&request,||3)["error"],"window-closed");
            backend.data=data.clone();
            backend.data["workspaces"].as_array_mut().unwrap().push(json!({"id":to}));
            assert_eq!(session_action_reply(&backend,&request,||3)["error"],"workspace-unavailable");
            let focus=json!({"version":1,"requestId":2,"sessionEpoch":3,"verb":"focus-workspace",
                "targets":[],"workspaceRef":to});
            assert_eq!(session_action_reply(&backend,&focus,||3)["error"],"workspace-unavailable");
            backend.data=data.clone();
            backend.data["workspaces"].as_array_mut().unwrap().remove(0);
            assert_eq!(session_action_reply(&backend,&request,||3)["error"],"stale-workspace");
            assert_eq!(backend.calls.load(Ordering::SeqCst),0);
            backend.data=data;
            assert_eq!(session_action_reply(&backend,&request,||3)["ok"],true);
            assert_eq!(backend.calls.load(Ordering::SeqCst),1);
        }
    }

    #[test]
    fn duplicate_window_ids_never_authorize_batch_commands() {
        use std::sync::atomic::{AtomicUsize, Ordering};
        struct Fake { calls: AtomicUsize, duplicate_after_first: bool }
        impl WindowBackend for Fake {
            fn snapshot(&self) -> io::Result<Value> {
                let mut rows = vec![json!({"id":"0xa","appId":"editor"}),json!({"id":"0xb","appId":"editor"})];
                if !self.duplicate_after_first || self.calls.load(Ordering::SeqCst)>0 {
                    rows.push(json!({"id":"0xb","appId":"other"}));
                }
                Ok(json!({"capabilities":["window-close"],"windows":rows}))
            }
            fn subscribe(&self) -> io::Result<Box<dyn BufRead>> { Err(invalid()) }
            fn dispatch(&self, _: &str, _: &str, _: Option<i64>) -> io::Result<()> {
                self.calls.fetch_add(1, Ordering::SeqCst);
                Ok(())
            }
        }
        let request=json!({"version":1,"requestId":1,"sessionEpoch":3,"verb":"close",
            "targets":[{"id":"0xa","appId":"editor"},{"id":"0xb","appId":"editor"}]});
        for later in [false,true] {
            let backend=Fake{calls:AtomicUsize::new(0),duplicate_after_first:later};
            let reply=session_action_reply(&backend,&request,||3);
            assert_eq!(reply["error"],"window-closed");
            assert_eq!(reply["completed"],if later {1} else {0});
            assert_eq!(backend.calls.load(Ordering::SeqCst),usize::from(later));
        }
    }

    #[test]
    fn validates_typed_actions() {
        assert_eq!(action_command("activate", "0xabc", None).unwrap(), "dispatch focuswindow address:0xabc");
        assert_eq!(action_command("close", "0xabc", None).unwrap(), "dispatch closewindow address:0xabc");
        assert_eq!(action_command("move-workspace", "0xabc", Some(2)).unwrap(), "dispatch movetoworkspacesilent 2,address:0xabc");
        assert_eq!(lua_action_command("activate", "0xabc", None).unwrap(), "dispatch hl.dsp.focus({ window = \"address:0xabc\" })");
        assert_eq!(lua_action_command("close", "0xabc", None).unwrap(), "dispatch hl.dsp.window.close({ window = \"address:0xabc\" })");
        assert_eq!(lua_action_command("move-workspace", "0xabc", Some(2)).unwrap(),
            "dispatch hl.dsp.window.move({ workspace = 2, window = \"address:0xabc\", follow = false })");
        assert!(lua_action_command("close", "0xabc\" })", None).is_err());
        assert!(lua_action_command("move-workspace", "0xabc", Some(0)).is_err());
        assert!(refused_as_lua(b"error: 3 [string \"return hl.dispatch(closewindow address:0x1\"]:1: ')' expected"));
        assert!(!refused_as_lua(b"ok"));
        for id in ["0x", "0xabc;exec evil", "activewindow", "0xabc\n"] {
            assert!(action_command("close", id, None).is_err());
        }
        assert!(action_command("exec", "0xabc", None).is_err());
        assert!(action_command("move-workspace", "0xabc", Some(-1)).is_err());
    }

    #[test]
    fn session_guard_rejects_stale_requests_and_rechecks_batch_identity() {
        use std::sync::atomic::{AtomicU32, Ordering};
        struct Fake { epoch: AtomicU32, calls: AtomicU32, replace_second: bool, retire: bool }
        impl WindowBackend for Fake {
            fn snapshot(&self) -> io::Result<Value> {
                let second = if self.replace_second && self.calls.load(Ordering::SeqCst) > 0 { "other" } else { "browser" };
                Ok(json!({"capabilities":["window-close"],"windows":[
                    {"id":"0xa","appId":"browser"},{"id":"0xb","appId":second}]}))
            }
            fn subscribe(&self) -> io::Result<Box<dyn BufRead>> { Err(invalid()) }
            fn dispatch(&self, _: &str, _: &str, _: Option<i64>) -> io::Result<()> {
                self.calls.fetch_add(1, Ordering::SeqCst);
                if self.retire { self.epoch.store(2, Ordering::SeqCst); }
                Ok(())
            }
        }
        let request = json!({"version":1,"requestId":1,"sessionEpoch":1,"verb":"close",
            "targets":[{"id":"0xa","appId":"browser"},{"id":"0xb","appId":"browser"}]});
        let make = |epoch, replace_second, retire| Fake { epoch: AtomicU32::new(epoch), calls: AtomicU32::new(0), replace_second, retire };
        let stale = make(2,false,false);
        let response = session_action_reply(&stale,&request,||stale.epoch.load(Ordering::SeqCst));
        assert_eq!(response["error"],"stale-session");
        assert_eq!(response["sessionEpoch"],1);
        assert_eq!(stale.calls.load(Ordering::SeqCst),0);
        let mut missing = request.clone(); missing.as_object_mut().unwrap().remove("sessionEpoch");
        assert_eq!(session_action_reply(&stale,&missing,||2)["error"],"stale-session");
        let changed = make(1,true,false);
        let response = session_action_reply(&changed,&request,||changed.epoch.load(Ordering::SeqCst));
        assert_eq!(response["error"],"window-closed"); assert_eq!(response["completed"],1);
        let retired = make(1,false,true);
        let response = session_action_reply(&retired,&request,||retired.epoch.load(Ordering::SeqCst));
        assert_eq!(response["error"],"stale-session"); assert_eq!(response["completed"],1);
        let good = make(1,false,false);
        assert_eq!(session_action_reply(&good,&request,||1)["completed"],2);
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
            for i in 0..12 {
                let (mut conn, _) = commands.accept().unwrap();
                conn.set_read_timeout(Some(TIMEOUT)).unwrap();
                let mut request = [0; 32];
                let n = conn.read(&mut request).unwrap();
                let reply = match &request[..n] {
                    b"j/clients" if i < 8 => r#"[{"address":"0xabc","mapped":true,"class":"Browser","monitor":2}]"#,
                    b"j/clients" => "[]",
                    b"j/monitors" => r#"[{"id":2,"name":"DP-1","activeWorkspace":{"id":1},"focused":true}]"#,
                    b"j/workspaces" => r#"[{"id":1,"name":"1","monitor":"DP-1"}]"#,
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
        for i in 0..8 { assert_eq!(requests_rx.recv_timeout(TIMEOUT).unwrap(), i); }
        event_socket.write_all(b"closewindow>>abc\n").unwrap();
        assert_eq!(records_rx.recv_timeout(TIMEOUT).unwrap()["windows"], json!([]));
        drop(event_socket);
        assert_eq!(worker.join().unwrap().unwrap_err().kind(), io::ErrorKind::UnexpectedEof);
        server.join().unwrap();
        assert!(records_rx.try_recv().is_err());
    }
}
