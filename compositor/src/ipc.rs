// SPDX-License-Identifier: GPL-3.0-or-later

//! Bounded, one-request-per-connection IPC for a trusted per-user runtime directory.

#![forbid(unsafe_code)]

use std::cell::RefCell;
use std::fs::{self, Permissions};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::Shutdown;
use std::os::unix::fs::{FileTypeExt, PermissionsExt};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::{Path, PathBuf};
use std::time::Duration;
use rustix::time::{clock_gettime, ClockId};

pub const MAX_REQUEST_BYTES: usize = 4096;
pub const MAX_RESPONSE_BYTES: usize = 262_144;
/// Upper bound on concurrently streaming `subscribe` clients.
pub const MAX_SUBSCRIBERS: usize = 16;
const MAX_PENDING_CLIENTS: usize = 16;
const IO_TIMEOUT: Duration = Duration::from_millis(150);
pub(crate) const POLL_INTERVAL: Duration = Duration::from_millis(10);

fn ipc_clock() -> Duration {
    let boot = clock_gettime(ClockId::Boottime);
    Duration::new(boot.tv_sec as u64, boot.tv_nsec as u32)
}

enum ClientPhase {
    Reading(Vec<u8>),
    Writing { bytes: Vec<u8>, sent: usize },
}

struct PendingClient {
    stream: UnixStream,
    phase: ClientPhase,
    deadline: Duration,
}

impl PendingClient {
    fn new(stream: UnixStream) -> io::Result<Self> {
        stream.set_nonblocking(true)?;
        Ok(Self {
            stream,
            phase: ClientPhase::Reading(Vec::new()),
            deadline: ipc_clock() + IO_TIMEOUT,
        })
    }
}

/// Derive an IPC socket path without allowing display names to escape the directory.
pub fn socket_path_for(runtime_dir: &Path, wayland_socket: &str) -> Result<PathBuf, String> {
    if wayland_socket.is_empty()
        || wayland_socket.len() > 64
        || matches!(wayland_socket, "." | "..")
        || !wayland_socket
            .bytes()
            .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_' | b'.'))
    {
        return Err("invalid Wayland socket name: expected 1..=64 ASCII letters, digits, '-', '_' or '.', excluding '.' and '..'".into());
    }
    Ok(runtime_dir.join(format!("marshmallow-compositor-{wayland_socket}.sock")))
}

/// Resolve the per-user runtime directory and the selected Wayland display.
pub fn default_socket_path(wayland_socket_override: Option<&str>) -> Result<PathBuf, String> {
    let runtime_dir = std::env::var_os("XDG_RUNTIME_DIR")
        .filter(|value| !value.is_empty())
        .ok_or_else(|| "XDG_RUNTIME_DIR is missing or empty".to_owned())?;
    let display = match wayland_socket_override {
        Some(display) => display.to_owned(),
        None => std::env::var("WAYLAND_DISPLAY")
            .map_err(|_| "WAYLAND_DISPLAY is missing or is not valid UTF-8".to_owned())?,
    };
    if display.is_empty() {
        return Err("WAYLAND_DISPLAY is empty".into());
    }
    socket_path_for(Path::new(&runtime_dir), &display)
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum IpcRequest {
    Status,
    Outputs,
    Windows,
    Workspaces,
    /// The live keybindings, as `binds.rs` describes them.
    Binds,
    /// The connected input devices, as `input_devices.rs` describes them.
    InputDevices,
    Reload,
    Subscribe,
    /// Per-output frame timing since the last reset.
    Stats,
    /// Start a new frame timing window.
    StatsReset,
    Action(String),
}

/// Parse the plain-text request line; action names may contain printable UTF-8.
pub fn parse_request(line: &str) -> Result<IpcRequest, String> {
    let line = line.trim_matches(|character: char| character.is_ascii_whitespace());
    match line {
        "status" => Ok(IpcRequest::Status),
        "outputs" => Ok(IpcRequest::Outputs),
        "windows" => Ok(IpcRequest::Windows),
        "workspaces" => Ok(IpcRequest::Workspaces),
        "binds" => Ok(IpcRequest::Binds),
        "input-devices" => Ok(IpcRequest::InputDevices),
        "reload" => Ok(IpcRequest::Reload),
        "subscribe" => Ok(IpcRequest::Subscribe),
        "stats" => Ok(IpcRequest::Stats),
        "stats reset" => Ok(IpcRequest::StatsReset),
        _ => {
            if let Some(name) = line.strip_prefix("action ") {
                let name = name.trim_matches(|character: char| character.is_ascii_whitespace());
                if name.is_empty() || name.len() > 128 || name.chars().any(char::is_control) {
                    return Err(
                        "action name must be 1..=128 bytes with no control characters".into(),
                    );
                }
                Ok(IpcRequest::Action(name.to_owned()))
            } else {
                Err("unknown request: expected status, outputs, windows, workspaces, binds, input-devices, reload, subscribe, stats, stats reset or action <name>".into())
            }
        }
    }
}

/// Format a request without its line terminator.
pub fn format_request(req: &IpcRequest) -> String {
    match req {
        IpcRequest::Status => "status".into(),
        IpcRequest::Outputs => "outputs".into(),
        IpcRequest::Windows => "windows".into(),
        IpcRequest::Workspaces => "workspaces".into(),
        IpcRequest::Binds => "binds".into(),
        IpcRequest::InputDevices => "input-devices".into(),
        IpcRequest::Reload => "reload".into(),
        IpcRequest::Subscribe => "subscribe".into(),
        IpcRequest::Stats => "stats".into(),
        IpcRequest::StatsReset => "stats reset".into(),
        IpcRequest::Action(name) => format!("action {name}"),
    }
}

/// Quote a UTF-8 string for JSON, escaping all U+0000 through U+001F controls.
pub fn json_escape(input: &str) -> String {
    const HEX: &[u8; 16] = b"0123456789ABCDEF";
    let mut escaped = String::new();
    escaped.push('"');
    for character in input.chars() {
        match character {
            '"' => escaped.push_str("\\\""),
            '\\' => escaped.push_str("\\\\"),
            '\u{8}' => escaped.push_str("\\b"),
            '\u{c}' => escaped.push_str("\\f"),
            '\n' => escaped.push_str("\\n"),
            '\r' => escaped.push_str("\\r"),
            '\t' => escaped.push_str("\\t"),
            control if control < '\u{20}' => {
                let byte = control as usize;
                escaped.push_str("\\u00");
                escaped.push(char::from(HEX[byte >> 4]));
                escaped.push(char::from(HEX[byte & 0x0f]));
            }
            character => escaped.push(character),
        }
    }
    escaped.push('"');
    escaped
}

pub fn json_error(message: &str) -> String {
    format!("{{\"ok\":false,\"error\":{}}}", json_escape(message))
}

pub fn json_ok_message(message: &str) -> String {
    format!("{{\"ok\":true,\"message\":{}}}", json_escape(message))
}

fn optional_json_string(value: &Option<String>) -> String {
    value.as_deref().map_or_else(|| "null".into(), json_escape)
}

fn json_array<T>(key: &str, items: &[T], serialize: impl Fn(&T) -> String) -> String {
    let mut json = format!("{{\"ok\":true,{}:[", json_escape(key));
    for (index, item) in items.iter().enumerate() {
        if index != 0 {
            json.push(',');
        }
        json.push_str(&serialize(item));
    }
    json.push_str("]}");
    json
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StatusSnapshot {
    pub version: String,
    pub socket: String,
    pub backend: String,
    pub locked: bool,
    pub workspace: u8,
    pub focused_app_id: Option<String>,
    pub focused_title: Option<String>,
    pub window_count: usize,
    pub output_count: usize,
    pub keyboard_layout: Option<String>,
    /// The `sticky_keys` member: the setting and the modifiers it holds.
    pub sticky_keys: crate::a11y_keys::StickySnapshot,
    /// The `mouse_keys` member: the setting, the chosen button and the
    /// buttons that stay down.
    pub mouse_keys: crate::a11y_mouse_keys::MouseKeysSnapshot,
    /// `tablet_mode`, `touch_present`, `pointing` and `text_input_active`.
    pub input: crate::input_state::InputFacts,
}

impl StatusSnapshot {
    pub fn to_json(&self) -> String {
        format!(
            concat!(
                "{{\"ok\":true,\"version\":{},\"socket\":{},\"backend\":{},",
                "\"locked\":{},\"workspace\":{},\"focused_app_id\":{},",
                "\"focused_title\":{},\"window_count\":{},\"output_count\":{},\"keyboard_layout\":{},",
                "\"sticky_keys\":{{{}}},\"mouse_keys\":{{{}}},{}}}"
            ),
            json_escape(&self.version),
            json_escape(&self.socket),
            json_escape(&self.backend),
            self.locked,
            self.workspace,
            optional_json_string(&self.focused_app_id),
            optional_json_string(&self.focused_title),
            self.window_count,
            self.output_count,
            optional_json_string(&self.keyboard_layout),
            self.sticky_keys.json_fields(),
            self.mouse_keys.json_fields(),
            self.input.json_fields(),
        )
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct OutputSnapshot {
    pub name: String,
    pub make: String,
    pub model: String,
    pub x: i32,
    pub y: i32,
    pub width: i32,
    pub height: i32,
    pub refresh_mhz: i32,
    pub scale: f64,
    pub transform: String,
    pub primary: bool,
    pub gamma_size: usize,
    pub gamma_active: bool,
    pub vrr_capable: bool,
    pub vrr_enabled: bool,
    pub direct_scanout: bool,
}

pub fn outputs_to_json(outputs: &[OutputSnapshot]) -> String {
    json_array("outputs", outputs, |output| {
        // JSON has no NaN or infinity literals.
        let scale = if output.scale.is_finite() {
            output.scale.to_string()
        } else {
            "null".into()
        };
        format!(
            concat!(
                "{{\"name\":{},\"make\":{},\"model\":{},\"x\":{},\"y\":{},",
                "\"width\":{},\"height\":{},\"refresh_mhz\":{},\"scale\":{},",
                "\"transform\":{},\"primary\":{},",
                "\"gamma_size\":{},\"gamma_active\":{},",
                "\"vrr_capable\":{},\"vrr_enabled\":{},\"direct_scanout\":{}}}"
            ),
            json_escape(&output.name),
            json_escape(&output.make),
            json_escape(&output.model),
            output.x,
            output.y,
            output.width,
            output.height,
            output.refresh_mhz,
            scale,
            json_escape(&output.transform),
            output.primary,
            output.gamma_size,
            output.gamma_active,
            output.vrr_capable,
            output.vrr_enabled,
            output.direct_scanout,
        )
    })
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct WindowSnapshot {
    pub id: u64,
    pub app_id: String,
    pub title: String,
    pub workspace: u8,
    pub floating: bool,
    pub focused: bool,
    pub minimized: bool,
    pub maximized: bool,
    pub fullscreen: bool,
    pub pinned: bool,
    pub scratchpad: bool,
    pub x: i32,
    pub y: i32,
    pub width: i32,
    pub height: i32,
}

pub fn windows_to_json(windows: &[WindowSnapshot]) -> String {
    json_array("windows", windows, |window| {
        format!(
            concat!(
                "{{\"id\":{},\"app_id\":{},\"title\":{},\"workspace\":{},",
                "\"floating\":{},\"focused\":{},\"minimized\":{},\"maximized\":{},",
                "\"fullscreen\":{},\"pinned\":{},\"scratchpad\":{},",
                "\"x\":{},\"y\":{},\"width\":{},\"height\":{}}}"
            ),
            window.id,
            json_escape(&window.app_id),
            json_escape(&window.title),
            window.workspace,
            window.floating,
            window.focused,
            window.minimized,
            window.maximized,
            window.fullscreen,
            window.pinned,
            window.scratchpad,
            window.x,
            window.y,
            window.width,
            window.height,
        )
    })
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct WorkspaceSnapshot {
    pub number: u8,
    pub active: bool,
    pub window_count: usize,
    pub focused_app_id: Option<String>,
}

pub fn workspaces_to_json(workspaces: &[WorkspaceSnapshot]) -> String {
    json_array("workspaces", workspaces, |workspace| {
        format!(
            "{{\"number\":{},\"active\":{},\"window_count\":{},\"focused_app_id\":{}}}",
            workspace.number,
            workspace.active,
            workspace.window_count,
            optional_json_string(&workspace.focused_app_id),
        )
    })
}

/// Live state change pushed to `subscribe` clients as one NDJSON line each.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum IpcEvent {
    Workspace { workspace: u8 },
    Focus { app_id: Option<String>, title: Option<String> },
    Lock { locked: bool },
    WindowsChanged { count: usize },
    OutputsChanged { count: usize },
    ConfigReloaded,
    /// Any of the four input facts changed; the event carries all of them.
    Input(crate::input_state::InputFacts),
    /// The sticky-keys setting or the modifiers it holds changed. Always all
    /// three members, and only modifier names: never an ordinary key.
    StickyKeys(crate::a11y_keys::StickySnapshot),
    /// The mouse-keys setting, the button the keypad acts on or the buttons
    /// it keeps down changed. Always all three members.
    MouseKeys(crate::a11y_mouse_keys::MouseKeysSnapshot),
}

impl IpcEvent {
    pub fn to_json(&self) -> String {
        match self {
            Self::Workspace { workspace } => {
                format!("{{\"event\":\"workspace\",\"workspace\":{workspace}}}")
            }
            Self::Focus { app_id, title } => format!(
                "{{\"event\":\"focus\",\"app_id\":{},\"title\":{}}}",
                optional_json_string(app_id),
                optional_json_string(title),
            ),
            Self::Lock { locked } => format!("{{\"event\":\"lock\",\"locked\":{locked}}}"),
            Self::WindowsChanged { count } => {
                format!("{{\"event\":\"windows_changed\",\"count\":{count}}}")
            }
            Self::OutputsChanged { count } => {
                format!("{{\"event\":\"outputs_changed\",\"count\":{count}}}")
            }
            Self::ConfigReloaded => "{\"event\":\"config_reloaded\"}".into(),
            Self::Input(input) => format!("{{\"event\":\"input\",{}}}", input.json_fields()),
            Self::StickyKeys(sticky) => format!("{{\"event\":\"sticky_keys\",{}}}", sticky.json_fields()),
            Self::MouseKeys(mouse) => format!("{{\"event\":\"mouse_keys\",{}}}", mouse.json_fields()),
        }
    }
}

pub struct IpcServer {
    listener: UnixListener,
    path: PathBuf,
    subscribers: RefCell<Vec<UnixStream>>,
    pending: RefCell<Vec<PendingClient>>,
}

impl IpcServer {
    /// Bind in a trusted runtime directory, preserving live sockets and non-socket files.
    pub fn bind(path: PathBuf) -> io::Result<Self> {
        match fs::symlink_metadata(&path) {
            Ok(metadata) => {
                if !metadata.file_type().is_socket() {
                    return Err(io::Error::new(
                        io::ErrorKind::AlreadyExists,
                        "IPC path exists and is not a socket",
                    ));
                }
                match UnixStream::connect(&path) {
                    Ok(_) => {
                        return Err(io::Error::new(
                            io::ErrorKind::AddrInUse,
                            "IPC socket already active",
                        ));
                    }
                    Err(error)
                        if matches!(
                            error.kind(),
                            io::ErrorKind::ConnectionRefused | io::ErrorKind::NotFound
                        ) =>
                    {
                        match fs::remove_file(&path) {
                            Ok(()) => {}
                            Err(error) if error.kind() == io::ErrorKind::NotFound => {}
                            Err(error) => return Err(error),
                        }
                    }
                    Err(error) => return Err(error),
                }
            }
            Err(error) if error.kind() == io::ErrorKind::NotFound => {}
            Err(error) => return Err(error),
        }
        let listener = UnixListener::bind(&path)?;
        // Own the path before fallible setup so Drop also cleans up setup failures.
        let server = Self { listener, path, subscribers: RefCell::new(Vec::new()), pending: RefCell::new(Vec::new()) };
        fs::set_permissions(&server.path, Permissions::from_mode(0o600))?;
        server.listener.set_nonblocking(true)?;
        Ok(server)
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    pub fn listener(&self) -> &UnixListener {
        &self.listener
    }

    /// Advance each pending peer once and accept at most max_clients new peers.
    /// All stream I/O is nonblocking; the caller must keep handlers quick.
    pub fn accept_pending(
        &self,
        max_clients: usize,
        mut handle: impl FnMut(IpcRequest) -> String,
    ) -> usize {
        let mut retained = Vec::new();
        for peer in self.pending.take() {
            if let Some(peer) = self.advance(peer, &mut handle) {
                retained.push(peer);
            }
        }
        let mut accepted = 0;
        for _ in 0..max_clients {
            match self.listener.accept() {
                Ok((stream, _)) => {
                    accepted += 1;
                    if retained.len() >= MAX_PENDING_CLIENTS {
                        // Drain the listener without exceeding our descriptor budget.
                        continue;
                    }
                    if let Ok(peer) = PendingClient::new(stream) {
                        if let Some(peer) = self.advance(peer, &mut handle) {
                            retained.push(peer);
                        }
                    }
                }
                Err(error) if error.kind() == io::ErrorKind::WouldBlock => break,
                Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
                Err(_) => break,
            }
        }
        let _ = self.pending.replace(retained);
        accepted
    }

    pub(crate) fn has_pending(&self) -> bool {
        !self.pending.borrow().is_empty()
    }

    pub(crate) fn clear_pending(&self) {
        self.pending.borrow_mut().clear();
    }

    fn advance(
        &self,
        mut peer: PendingClient,
        handle: &mut impl FnMut(IpcRequest) -> String,
    ) -> Option<PendingClient> {
        if ipc_clock() >= peer.deadline {
            return None;
        }
        if let ClientPhase::Reading(bytes) = &mut peer.phase {
            let request = match read_request(&mut peer.stream, bytes) {
                Ok(Some(request)) => request,
                Ok(None) => return Some(peer),
                Err(_) => return None,
            };
            // A partial frame must not extend its original deadline.
            if ipc_clock() >= peer.deadline {
                return None;
            }
            if matches!(&request, Ok(IpcRequest::Subscribe))
                && self.subscribers.borrow().len() < MAX_SUBSCRIBERS
            {
                let ack = b"{\"ok\":true,\"subscribed\":true}\n";
                // Never register a subscriber that received only part of its ack.
                if peer.stream.write(ack).is_ok_and(|n| n == ack.len()) {
                    self.subscribers.borrow_mut().push(peer.stream);
                }
                return None;
            }
            let mut response = match request {
                Ok(IpcRequest::Subscribe) => json_error("too many subscribers"),
                Ok(request) => handle(request),
                Err(error) => json_error(&error),
            };
            if response.len().saturating_add(1) > MAX_RESPONSE_BYTES {
                response = json_error("response too large");
            }
            response.push('\n');
            peer.phase = ClientPhase::Writing { bytes: response.into_bytes(), sent: 0 };
            // The response gets its own bounded write window. The handler is
            // never called again for this connection.
            peer.deadline = ipc_clock() + IO_TIMEOUT;
        }
        let keep = match &mut peer.phase {
            ClientPhase::Writing { bytes, sent } => match peer.stream.write(&bytes[*sent..]) {
                Ok(0) => false,
                Ok(n) => {
                    *sent += n;
                    *sent < bytes.len()
                }
                Err(error) if matches!(error.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::Interrupted) => true,
                Err(_) => false,
            },
            ClientPhase::Reading(_) => false,
        };
        keep.then_some(peer)
    }

    /// Number of live subscriber streams (closed ones are pruned on the next broadcast).
    pub fn subscriber_count(&self) -> usize {
        self.subscribers.borrow().len()
    }

    /// Push one event line to every subscriber without ever blocking the caller.
    /// Any subscriber whose non-blocking write fails or would block is dropped.
    pub fn broadcast(&self, event: &IpcEvent) {
        let mut subscribers = self.subscribers.borrow_mut();
        if subscribers.is_empty() {
            return;
        }
        let mut line = event.to_json();
        line.push('\n');
        subscribers.retain_mut(|stream| stream.write_all(line.as_bytes()).is_ok());
    }
}

impl Drop for IpcServer {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.path);
    }
}

fn read_request(
    stream: &mut UnixStream,
    bytes: &mut Vec<u8>,
) -> io::Result<Option<Result<IpcRequest, String>>> {
    // The sentinel detects an oversized unterminated frame. One read per
    // dispatch avoids spinning even if a peer continuously sends data.
    let mut chunk = [0u8; MAX_REQUEST_BYTES + 1];
    let count = match stream.read(&mut chunk[..MAX_REQUEST_BYTES + 1 - bytes.len()]) {
        Ok(count) => count,
        Err(error) if matches!(error.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::Interrupted) => return Ok(None),
        Err(error) => return Err(error),
    };
    bytes.extend_from_slice(&chunk[..count]);
    let frame = if let Some(end) = bytes.iter().position(|&byte| byte == b'\n') {
        &bytes[..end]
    } else if bytes.len() > MAX_REQUEST_BYTES {
        return Ok(Some(Err("request too large".into())));
    } else if count == 0 {
        // Preserve the original EOF-terminated request behavior.
        bytes.as_slice()
    } else {
        return Ok(None);
    };
    Ok(Some(
        std::str::from_utf8(frame)
            .map_err(|_| "request must be valid UTF-8".to_owned())
            .and_then(parse_request),
    ))
}

/// Subscribe and invoke `on_line` for each NDJSON line (acknowledgement first)
/// until it returns `false` or the server closes the stream.
pub fn subscribe_stream(path: &Path, mut on_line: impl FnMut(&str) -> bool) -> Result<(), String> {
    let mut stream = UnixStream::connect(path).map_err(|error| {
        format!("could not connect to IPC socket {}: {error}", path.display())
    })?;
    stream
        .set_write_timeout(Some(Duration::from_secs(2)))
        .map_err(|error| format!("could not configure IPC timeouts: {error}"))?;
    stream
        .write_all(b"subscribe\n")
        .and_then(|()| stream.flush())
        .map_err(|error| format!("could not send IPC request: {error}"))?;
    // Keep the read side open and untimed: events arrive whenever state changes.
    let mut reader = BufReader::new(stream);
    loop {
        let mut bytes = Vec::new();
        let read = reader
            .by_ref()
            .take(MAX_RESPONSE_BYTES as u64 + 1)
            .read_until(b'\n', &mut bytes)
            .map_err(|error| format!("could not read IPC event: {error}"))?;
        if read == 0 {
            return Ok(());
        }
        if bytes.len() > MAX_RESPONSE_BYTES {
            return Err("event line too large".into());
        }
        if bytes.pop() != Some(b'\n') {
            return Err("incomplete IPC event".into());
        }
        let line = std::str::from_utf8(&bytes)
            .map_err(|_| "IPC event is not valid UTF-8".to_owned())?
            .trim();
        if !line.is_empty() && !on_line(line) {
            return Ok(());
        }
    }
}

/// Send one validated request and read a size-limited UTF-8 response.
pub fn send_request(path: &Path, request: &IpcRequest) -> Result<String, String> {
    send_request_with(request, |frame, deadline| {
        let mut stream = UnixStream::connect(path).map_err(|error| {
            format!("could not connect to IPC socket {}: {error}", path.display())
        })?;
        stream
            .set_write_timeout(Some(remaining_time(deadline)?))
            .map_err(|error| format!("could not configure IPC timeouts: {error}"))?;
        // Offer the complete line in one write rather than leaving the server
        // waiting for a second dispatch just to read the newline.
        stream
            .write_all(frame)
            .and_then(|()| stream.flush())
            .and_then(|()| stream.shutdown(Shutdown::Write))
            .map_err(|error| format!("could not send IPC request: {error}"))?;
        stream
            .set_read_timeout(Some(remaining_time(deadline)?))
            .map_err(|error| format!("could not configure IPC timeouts: {error}"))?;
        Ok(stream)
    })
}

fn remaining_time(deadline: Duration) -> Result<Duration, String> {
    let remaining = deadline.saturating_sub(ipc_clock());
    if remaining.is_zero() {
        return Err("IPC request timed out".into());
    }
    Ok(remaining)
}

fn send_request_with<R: Read>(
    request: &IpcRequest,
    mut exchange: impl FnMut(&[u8], Duration) -> Result<R, String>,
) -> Result<String, String> {
    let mut line = format_request(request);
    // Public enum construction must not permit newline injection or lossy round trips.
    if parse_request(&line).as_ref() != Ok(request) {
        return Err("request cannot be represented as a single valid request line".into());
    }
    if line.len() > MAX_REQUEST_BYTES {
        return Err("request too large".into());
    }
    line.push('\n');
    let deadline = ipc_clock() + Duration::from_secs(2);
    // A connection can reset before any snapshot response arrives. Only
    // these read-only requests may reconnect once, within the same I/O budget.
    let mut can_retry = matches!(request, IpcRequest::Status | IpcRequest::Windows | IpcRequest::Outputs);
    let mut bytes = Vec::new();
    loop {
        let stream = exchange(line.as_bytes(), deadline)?;
        // Keep every byte even on read failure, including partial UTF-8.
        // The sentinel distinguishes an oversized response from a complete one.
        match stream.take(MAX_RESPONSE_BYTES as u64 + 1).read_to_end(&mut bytes) {
            Ok(_) => break,
            Err(error)
                if can_retry
                    && bytes.is_empty()
                    && error.kind() == io::ErrorKind::ConnectionReset
                    && ipc_clock() < deadline =>
            {
                can_retry = false;
                let _ = writeln!(
                    io::stderr(),
                    "marshmallow-compositor msg: {} reset before response; retrying once",
                    line.trim_end()
                );
            }
            Err(error) => return Err(format!("could not read IPC response: {error}")),
        }
    }
    if bytes.len() > MAX_RESPONSE_BYTES {
        return Err("response too large".into());
    }
    let mut response = String::from_utf8(bytes)
        .map_err(|_| "could not read IPC response: stream did not contain valid UTF-8".to_owned())?;
    // A timed-out writer may close after sending only a prefix. EOF alone
    // is not a complete response; the server always terminates its frame.
    if !response.ends_with('\n') {
        return Err("incomplete IPC response".into());
    }
    let trimmed_length = response.trim_end_matches(['\r', '\n']).len();
    response.truncate(trimmed_length);
    if response.is_empty() {
        return Err("IPC server returned an empty response".into());
    }
    Ok(response)
}

#[cfg(test)]
#[path = "ipc_snapshot_tests.rs"]
mod snapshot_tests;

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::DirBuilderExt;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::thread;
    use std::time::{Instant, SystemTime, UNIX_EPOCH};

    type TestResult = Result<(), Box<dyn std::error::Error>>;

    struct TestDir(PathBuf);

    impl TestDir {
        fn new() -> io::Result<Self> {
            static NEXT: AtomicUsize = AtomicUsize::new(0);
            let stamp = SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map_err(io::Error::other)?
                .as_nanos();
            let path = std::env::temp_dir().join(format!(
                "mm-ipc-{}-{stamp}-{}",
                std::process::id(),
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            fs::DirBuilder::new().mode(0o700).create(&path)?;
            Ok(Self(path))
        }

        fn socket(&self) -> PathBuf {
            self.0.join("ipc.sock")
        }
    }

    impl Drop for TestDir {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    /// A tablet being touched, with no text field focused.
    fn input_facts() -> crate::input_state::InputFacts {
        let mut state = crate::input_state::InputState::default();
        state.set_tablet_mode("hinge", true);
        state.touched("panel");
        state.facts(false, false)
    }

    /// Sticky keys on, with Shift tapped once and Ctrl tapped twice.
    fn sticky_keys() -> crate::a11y_keys::StickySnapshot {
        use crate::a11y_keys::{KeyClass, KeyFilter, Modifier, Settings};
        let mut filter = KeyFilter::new(Settings { sticky: true, bounce_ms: 0 });
        for (key, modifier, taps) in [(50, Modifier::Shift, 1), (37, Modifier::Ctrl, 2)] {
            for _ in 0..taps {
                filter.key_pressed(key, 0, KeyClass::Modifier(modifier));
                filter.key_released(key, 0);
            }
        }
        filter.snapshot()
    }

    /// Mouse keys on, with the right button chosen and held down.
    fn mouse_keys() -> crate::a11y_mouse_keys::MouseKeysSnapshot {
        let mut keys = crate::a11y_mouse_keys::MouseKeys::new(true);
        // The kernel's KEY_KPMINUS (the right button) and KEY_KP0 (hold).
        for key in [74, 82] {
            keys.key_pressed(key);
            keys.key_released(key);
        }
        keys.snapshot()
    }

    fn serve_one(server: &IpcServer, mut handle: impl FnMut(IpcRequest) -> String) {
        let deadline = Instant::now() + Duration::from_secs(3);
        let mut accepted = false;
        loop {
            accepted |= server.accept_pending(usize::from(!accepted), &mut handle) == 1;
            if accepted && !server.has_pending() {
                return;
            }
            assert!(Instant::now() < deadline, "client did not finish");
            thread::sleep(Duration::from_millis(1));
        }
    }

    #[test]
    fn socket_path_rejects_traversal_and_accepts_valid_names() -> TestResult {
        let runtime = Path::new("/run/user/1000");
        for invalid in [
            "",
            ".",
            "..",
            "../wayland-0",
            "/tmp/a",
            "a/b",
            "a\\b",
            "a b",
            "한글",
        ] {
            assert!(socket_path_for(runtime, invalid).is_err(), "{invalid:?}");
        }
        assert!(socket_path_for(runtime, &"a".repeat(65)).is_err());
        assert!(socket_path_for(runtime, &"a".repeat(64)).is_ok());
        assert_eq!(
            socket_path_for(runtime, "wayland-0_test.1")?,
            runtime.join("marshmallow-compositor-wayland-0_test.1.sock")
        );
        Ok(())
    }

    #[test]
    fn parse_and_format_request_roundtrip() -> TestResult {
        for (line, request) in [
            ("status", IpcRequest::Status),
            ("outputs", IpcRequest::Outputs),
            ("windows", IpcRequest::Windows),
            ("workspaces", IpcRequest::Workspaces),
            ("binds", IpcRequest::Binds),
            ("input-devices", IpcRequest::InputDevices),
            ("reload", IpcRequest::Reload),
            ("subscribe", IpcRequest::Subscribe),
            ("stats", IpcRequest::Stats),
            ("stats reset", IpcRequest::StatsReset),
            ("action focus-next", IpcRequest::Action("focus-next".into())),
            ("action 창 전환", IpcRequest::Action("창 전환".into())),
        ] {
            assert_eq!(parse_request(line)?, request);
            assert_eq!(format_request(&request), line);
            assert_eq!(parse_request(&format!(" \t{line}\r\n"))?, request);
        }
        assert_eq!(
            parse_request("action   focus-next  ")?,
            IpcRequest::Action("focus-next".into())
        );
        for invalid in [
            "",
            "unknown",
            "STATUS",
            "status extra",
            "binds extra",
            "BINDS",
            "input-devices extra",
            "input devices",
            "input_devices",
            "INPUT-DEVICES",
            "stats extra",
            "stats  reset",
            "STATS",
            "action",
            "action ",
            "action a\tb",
            "action a\u{7f}b",
            "action a\u{85}b",
            "\u{a0}status",
        ] {
            assert!(parse_request(invalid).is_err(), "{invalid:?}");
        }
        assert!(parse_request(&format!("action {}", "a".repeat(128))).is_ok());
        assert!(parse_request(&format!("action {}", "a".repeat(129))).is_err());
        Ok(())
    }

    #[test]
    fn json_escape_handles_quotes_controls_and_korean() {
        assert_eq!(
            json_escape("\"\\\u{8}\u{c}\n\r\t\0\u{1f}한글"),
            "\"\\\"\\\\\\b\\f\\n\\r\\t\\u0000\\u001F한글\""
        );
        assert_eq!(json_escape(""), "\"\"");
        assert_eq!(
            json_error("bad\ninput"),
            r#"{"ok":false,"error":"bad\ninput"}"#
        );
        assert_eq!(json_ok_message("완료"), r#"{"ok":true,"message":"완료"}"#);
    }

    #[test]
    fn snapshots_serialize_expected_json_fields() {
        let status = StatusSnapshot {
            version: "0.1.0".into(),
            socket: "wayland-0".into(),
            backend: "winit".into(),
            locked: false,
            workspace: 2,
            focused_app_id: Some("org.test".into()),
            focused_title: None,
            window_count: 3,
            output_count: 1,
            keyboard_layout: Some("English (US)".into()),
            sticky_keys: sticky_keys(),
            mouse_keys: mouse_keys(),
            input: input_facts(),
        };
        assert_eq!(
            status.to_json(),
            r#"{"ok":true,"version":"0.1.0","socket":"wayland-0","backend":"winit","locked":false,"workspace":2,"focused_app_id":"org.test","focused_title":null,"window_count":3,"output_count":1,"keyboard_layout":"English (US)","sticky_keys":{"enabled":true,"latched":["shift"],"locked":["ctrl"]},"mouse_keys":{"enabled":true,"button":"right","held":["right"]},"tablet_mode":true,"touch_present":true,"pointing":"touch","text_input_active":false}"#
        );
        // Off, the member is still there with both lists empty.
        let off = StatusSnapshot { sticky_keys: crate::a11y_keys::StickySnapshot::default(), ..status.clone() };
        assert!(
            off.to_json().contains(r#","sticky_keys":{"enabled":false,"latched":[],"locked":[]},"mouse_keys":{"#),
            "{}", off.to_json()
        );
        // The same for mouse keys: off, it names the left button and holds nothing.
        let off = StatusSnapshot { mouse_keys: Default::default(), ..status.clone() };
        assert!(
            off.to_json().contains(r#","mouse_keys":{"enabled":false,"button":"left","held":[]},"tablet_mode":"#),
            "{}", off.to_json()
        );
        let mut output = OutputSnapshot {
            name: "DP-1".into(),
            make: "Maker".into(),
            model: "Panel".into(),
            x: -100,
            y: 20,
            width: 1920,
            height: 1080,
            refresh_mhz: 60000,
            scale: 1.25,
            transform: "normal".into(),
            primary: true,
            gamma_size: 256,
            gamma_active: false,
            vrr_capable: true,
            vrr_enabled: false,
            direct_scanout: false,
        };
        assert_eq!(
            outputs_to_json(&[output.clone()]),
            r#"{"ok":true,"outputs":[{"name":"DP-1","make":"Maker","model":"Panel","x":-100,"y":20,"width":1920,"height":1080,"refresh_mhz":60000,"scale":1.25,"transform":"normal","primary":true,"gamma_size":256,"gamma_active":false,"vrr_capable":true,"vrr_enabled":false,"direct_scanout":false}]}"#
        );
        for scale in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            output.scale = scale;
            assert!(outputs_to_json(&[output.clone()]).contains("\"scale\":null"));
        }
        let window = WindowSnapshot {
            id: u64::MAX,
            app_id: "app".into(),
            title: "창\"\n".into(),
            workspace: 2,
            floating: true,
            focused: false,
            minimized: true,
            maximized: false,
            fullscreen: false,
            pinned: true,
            scratchpad: false,
            x: -1,
            y: 2,
            width: 300,
            height: 400,
        };
        assert_eq!(
            windows_to_json(&[window]),
            r#"{"ok":true,"windows":[{"id":18446744073709551615,"app_id":"app","title":"창\"\n","workspace":2,"floating":true,"focused":false,"minimized":true,"maximized":false,"fullscreen":false,"pinned":true,"scratchpad":false,"x":-1,"y":2,"width":300,"height":400}]}"#
        );
        let workspaces = [
            WorkspaceSnapshot {
                number: 1,
                active: false,
                window_count: 0,
                focused_app_id: None,
            },
            WorkspaceSnapshot {
                number: 2,
                active: true,
                window_count: 1,
                focused_app_id: Some("app".into()),
            },
        ];
        assert_eq!(
            workspaces_to_json(&workspaces),
            r#"{"ok":true,"workspaces":[{"number":1,"active":false,"window_count":0,"focused_app_id":null},{"number":2,"active":true,"window_count":1,"focused_app_id":"app"}]}"#
        );
        assert_eq!(outputs_to_json(&[]), r#"{"ok":true,"outputs":[]}"#);
        assert_eq!(windows_to_json(&[]), r#"{"ok":true,"windows":[]}"#);
        assert_eq!(workspaces_to_json(&[]), r#"{"ok":true,"workspaces":[]}"#);
    }

    #[test]
    fn server_and_client_roundtrip_and_cleans_up_socket() -> TestResult {
        let directory = TestDir::new()?;
        let path = directory.socket();
        let server = IpcServer::bind(path.clone())?;
        assert_eq!(server.path(), path);
        assert_eq!(
            server.listener().local_addr()?.as_pathname(),
            Some(path.as_path())
        );
        assert_eq!(fs::metadata(&path)?.permissions().mode() & 0o777, 0o600);
        assert_eq!(
            server.accept_pending(0, |_| panic!("no clients allowed")),
            0
        );
        assert_eq!(
            server.accept_pending(1, |_| panic!("no client connected")),
            0
        );
        let client = thread::spawn(move || send_request(&path, &IpcRequest::Status));
        serve_one(&server, |request| {
            assert_eq!(request, IpcRequest::Status);
            json_ok_message("ready")
        });
        assert_eq!(
            client.join().map_err(|_| "client panicked")??,
            r#"{"ok":true,"message":"ready"}"#
        );
        drop(server);
        assert!(!directory.socket().exists());
        Ok(())
    }

    #[test]
    fn oversized_request_returns_json_error() -> TestResult {
        let directory = TestDir::new()?;
        let server = IpcServer::bind(directory.socket())?;
        let mut client = UnixStream::connect(server.path())?;
        client.set_read_timeout(Some(Duration::from_secs(2)))?;
        client.write_all(&vec![b'x'; MAX_REQUEST_BYTES + 1])?;
        assert_eq!(
            server.accept_pending(1, |_| panic!("oversized request dispatched")),
            1
        );
        let mut response = String::new();
        client.read_to_string(&mut response)?;
        assert_eq!(response, "{\"ok\":false,\"error\":\"request too large\"}\n");
        Ok(())
    }

    #[test]
    fn request_limit_accepts_exact_boundary_and_dispatches_only_the_first_line() -> TestResult {
        let directory = TestDir::new()?;
        let server = IpcServer::bind(directory.socket())?;
        let padded = format!("status{}\n", " ".repeat(MAX_REQUEST_BYTES - 6));
        for request in [padded.as_bytes(), &b"status\nreload\n"[..]] {
            let mut client = UnixStream::connect(server.path())?;
            client.set_read_timeout(Some(Duration::from_secs(2)))?;
            client.write_all(request)?;
            let mut dispatched = 0;
            assert_eq!(
                server.accept_pending(1, |request| {
                    assert_eq!(request, IpcRequest::Status);
                    dispatched += 1;
                    json_ok_message("ready")
                }),
                1
            );
            assert_eq!(dispatched, 1);
            let mut response = String::new();
            client.read_to_string(&mut response)?;
            assert_eq!(response, "{\"ok\":true,\"message\":\"ready\"}\n");
        }
        Ok(())
    }

    #[test]
    fn partial_request_does_not_block_or_retire_a_ready_peer() -> TestResult {
        let directory = TestDir::new()?;
        let server = IpcServer::bind(directory.socket())?;
        let mut slow = UnixStream::connect(server.path())?;
        slow.set_read_timeout(Some(Duration::from_secs(2)))?;
        slow.write_all(b"sta")?;
        let mut fast = UnixStream::connect(server.path())?;
        fast.set_read_timeout(Some(Duration::from_secs(2)))?;
        fast.write_all(b"status\n")?;
        let mut dispatched = 0;
        assert_eq!(server.accept_pending(2, |request| {
            assert_eq!(request, IpcRequest::Status);
            dispatched += 1;
            json_ok_message("ready")
        }), 2);
        assert_eq!(dispatched, 1);
        let mut response = String::new();
        fast.read_to_string(&mut response)?;
        assert_eq!(response, "{\"ok\":true,\"message\":\"ready\"}\n");

        // The first peer still owns its incomplete frame. Completing it
        // must not require another connection or block the next event-loop turn.
        slow.write_all(b"tus\n")?;
        server.accept_pending(0, |request| {
            assert_eq!(request, IpcRequest::Status);
            dispatched += 1;
            json_ok_message("ready")
        });
        assert_eq!(dispatched, 2);
        response.clear();
        slow.read_to_string(&mut response)?;
        assert_eq!(response, "{\"ok\":true,\"message\":\"ready\"}\n");
        Ok(())
    }

    #[test]
    fn incomplete_frames_expire_and_release_the_pending_budget() -> TestResult {
        let directory = TestDir::new()?;
        let server = IpcServer::bind(directory.socket())?;
        let mut clients = Vec::new();
        for _ in 0..MAX_PENDING_CLIENTS + 2 {
            let mut client = UnixStream::connect(server.path())?;
            client.write_all(b"sta")?;
            assert_eq!(server.accept_pending(1, |_| panic!("incomplete frame dispatched")), 1);
            clients.push(client);
        }
        assert_eq!(server.pending.borrow().len(), MAX_PENDING_CLIENTS);
        for peer in server.pending.borrow_mut().iter_mut() {
            peer.deadline = Duration::ZERO;
        }
        clients[0].write_all(b"tus\n")?;
        server.accept_pending(0, |_| panic!("expired frame dispatched"));
        assert!(!server.has_pending());
        let mut ready = UnixStream::connect(server.path())?;
        ready.set_read_timeout(Some(Duration::from_secs(2)))?;
        ready.write_all(b"status\n")?;
        assert_eq!(server.accept_pending(1, |_| json_ok_message("ready")), 1);
        let mut response = String::new();
        ready.read_to_string(&mut response)?;
        assert_eq!(response, "{\"ok\":true,\"message\":\"ready\"}\n");
        Ok(())
    }

    #[test]
    fn large_response_resumes_without_dispatching_handler_twice() -> TestResult {
        let directory = TestDir::new()?;
        let server = IpcServer::bind(directory.socket())?;
        let mut client = UnixStream::connect(server.path())?;
        client.write_all(b"status\n")?;
        client.set_nonblocking(true)?;
        let response = "x".repeat(MAX_RESPONSE_BYTES - 1);
        let mut calls = 0;
        assert_eq!(server.accept_pending(1, |_| {
            calls += 1;
            response.clone()
        }), 1);
        assert_eq!(calls, 1);
        let mut received = Vec::new();
        let mut chunk = [0; 16384];
        let deadline = Instant::now() + Duration::from_secs(2);
        loop {
            match client.read(&mut chunk) {
                Ok(0) => break,
                Ok(n) => received.extend_from_slice(&chunk[..n]),
                Err(error) if error.kind() == io::ErrorKind::WouldBlock => (),
                Err(error) => return Err(error.into()),
            }
            server.accept_pending(0, |_| panic!("request dispatched twice"));
            assert!(Instant::now() < deadline, "response did not finish");
        }
        assert_eq!(received.len(), MAX_RESPONSE_BYTES);
        assert_eq!(&received[..received.len() - 1], response.as_bytes());
        assert_eq!(received.last(), Some(&b'\n'));
        assert!(!server.has_pending());
        Ok(())
    }

    #[test]
    fn accept_pending_respects_the_client_batch_limit() -> TestResult {
        let directory = TestDir::new()?;
        let server = IpcServer::bind(directory.socket())?;
        let mut clients = Vec::new();
        for _ in 0..3 {
            let mut client = UnixStream::connect(server.path())?;
            client.set_read_timeout(Some(Duration::from_secs(2)))?;
            client.write_all(b"status\n")?;
            clients.push(client);
        }
        let mut dispatched = 0;
        assert_eq!(
            server.accept_pending(2, |_| {
                dispatched += 1;
                json_ok_message("ready")
            }),
            2
        );
        assert_eq!(dispatched, 2);
        assert_eq!(server.accept_pending(2, |_| json_ok_message("ready")), 1);
        for mut client in clients {
            let mut response = String::new();
            client.read_to_string(&mut response)?;
            assert_eq!(response, "{\"ok\":true,\"message\":\"ready\"}\n");
        }
        Ok(())
    }

    #[test]
    fn binding_preserves_active_sockets_regular_files_and_symlinks() -> TestResult {
        let directory = TestDir::new()?;
        let path = directory.socket();
        let server = IpcServer::bind(path.clone())?;
        let error = IpcServer::bind(path.clone())
            .err()
            .ok_or("active socket replaced")?;
        assert_eq!(error.kind(), io::ErrorKind::AddrInUse);
        drop(server);
        fs::write(&path, "keep")?;
        assert!(IpcServer::bind(path.clone()).is_err());
        assert_eq!(fs::read_to_string(&path)?, "keep");
        fs::remove_file(&path)?;
        std::os::unix::fs::symlink(directory.0.join("missing"), &path)?;
        assert!(IpcServer::bind(path.clone()).is_err());
        assert!(fs::symlink_metadata(path)?.file_type().is_symlink());
        Ok(())
    }

    #[test]
    fn binding_replaces_a_stale_socket() -> TestResult {
        let directory = TestDir::new()?;
        let path = directory.socket();
        drop(UnixListener::bind(&path)?);
        let server = IpcServer::bind(path.clone())?;
        assert!(path.exists());
        drop(server);
        assert!(!path.exists());
        Ok(())
    }

    #[test]
    fn invalid_utf8_and_unknown_requests_do_not_reach_the_handler() -> TestResult {
        let directory = TestDir::new()?;
        let server = IpcServer::bind(directory.socket())?;
        for request in [&b"\xff\n"[..], &b"unknown\n"[..]] {
            let mut client = UnixStream::connect(server.path())?;
            client.set_read_timeout(Some(Duration::from_secs(2)))?;
            client.write_all(request)?;
            assert_eq!(
                server.accept_pending(1, |_| panic!("invalid request dispatched")),
                1
            );
            let mut response = String::new();
            client.read_to_string(&mut response)?;
            assert!(response.starts_with("{\"ok\":false,\"error\":"));
            assert!(response.ends_with("}\n"));
        }
        Ok(())
    }

    #[test]
    fn server_caps_handler_responses() -> TestResult {
        let directory = TestDir::new()?;
        let server = IpcServer::bind(directory.socket())?;
        let path = directory.socket();
        let client = thread::spawn(move || send_request(&path, &IpcRequest::Status));
        serve_one(&server, |_| "x".repeat(MAX_RESPONSE_BYTES + 1));
        assert_eq!(
            client.join().map_err(|_| "client panicked")??,
            r#"{"ok":false,"error":"response too large"}"#
        );
        Ok(())
    }

    #[test]
    fn client_rejects_oversized_responses_and_invalid_actions() -> TestResult {
        let directory = TestDir::new()?;
        let path = directory.socket();
        assert!(send_request(&path, &IpcRequest::Action("a\nreload".into())).is_err());
        let listener = UnixListener::bind(&path)?;
        let peer = thread::spawn(move || -> io::Result<()> {
            let (mut stream, _) = listener.accept()?;
            stream.set_read_timeout(Some(Duration::from_secs(2)))?;
            stream.set_write_timeout(Some(Duration::from_secs(2)))?;
            let mut request = String::new();
            (&mut stream)
                .take(MAX_REQUEST_BYTES as u64)
                .read_to_string(&mut request)?;
            assert_eq!(request, "status\n");
            stream.write_all(&vec![b'x'; MAX_RESPONSE_BYTES + 1])
        });
        assert!(send_request(&path, &IpcRequest::Status).is_err());
        peer.join().map_err(|_| "peer panicked")??;
        Ok(())
    }

    #[test]
    fn client_rejects_response_closed_before_terminator() -> TestResult {
        let directory = TestDir::new()?;
        let path = directory.socket();
        let listener = UnixListener::bind(&path)?;
        let peer = thread::spawn(move || -> io::Result<()> {
            let (mut stream, _) = listener.accept()?;
            stream.set_read_timeout(Some(Duration::from_secs(2)))?;
            let mut request = String::new();
            stream.read_to_string(&mut request)?;
            assert_eq!(request, "status\n");
            stream.write_all(b"{\"ok\":true")
        });
        let result = send_request(&path, &IpcRequest::Status);
        peer.join().map_err(|_| "peer panicked")??;
        assert_eq!(result, Err("incomplete IPC response".into()));
        Ok(())
    }

    #[test]
    fn subscriber_does_not_deliver_a_truncated_event() -> TestResult {
        let directory = TestDir::new()?;
        let path = directory.socket();
        let listener = UnixListener::bind(&path)?;
        let peer = thread::spawn(move || -> io::Result<()> {
            let (mut stream, _) = listener.accept()?;
            stream.set_read_timeout(Some(Duration::from_secs(2)))?;
            let mut request = String::new();
            BufReader::new(&mut stream).read_line(&mut request)?;
            assert_eq!(request, "subscribe\n");
            stream.write_all(b"{\"ok\":true,\"subscribed\":true}\n{\"event\":")
        });
        let mut lines = Vec::new();
        let result = subscribe_stream(&path, |line| {
            lines.push(line.to_owned());
            true
        });
        peer.join().map_err(|_| "peer panicked")??;
        assert_eq!(result, Err("incomplete IPC event".into()));
        assert_eq!(lines, vec!["{\"ok\":true,\"subscribed\":true}".to_owned()]);
        Ok(())
    }

    #[test]
    fn ipc_event_json_serialization() {
        assert_eq!(
            IpcEvent::Workspace { workspace: 3 }.to_json(),
            r#"{"event":"workspace","workspace":3}"#
        );
        assert_eq!(
            IpcEvent::Focus { app_id: Some("a\"b".into()), title: None }.to_json(),
            r#"{"event":"focus","app_id":"a\"b","title":null}"#
        );
        assert_eq!(
            IpcEvent::Lock { locked: true }.to_json(),
            r#"{"event":"lock","locked":true}"#
        );
        assert_eq!(
            IpcEvent::WindowsChanged { count: 2 }.to_json(),
            r#"{"event":"windows_changed","count":2}"#
        );
        assert_eq!(
            IpcEvent::OutputsChanged { count: 1 }.to_json(),
            r#"{"event":"outputs_changed","count":1}"#
        );
        assert_eq!(IpcEvent::ConfigReloaded.to_json(), r#"{"event":"config_reloaded"}"#);
        assert_eq!(
            IpcEvent::Input(input_facts()).to_json(),
            r#"{"event":"input","tablet_mode":true,"touch_present":true,"pointing":"touch","text_input_active":false}"#
        );
        assert_eq!(
            IpcEvent::StickyKeys(sticky_keys()).to_json(),
            r#"{"event":"sticky_keys","enabled":true,"latched":["shift"],"locked":["ctrl"]}"#
        );
        // Always all three members, also when nothing is held or it is off.
        assert_eq!(
            IpcEvent::StickyKeys(sticky_keys().without_modifiers()).to_json(),
            r#"{"event":"sticky_keys","enabled":true,"latched":[],"locked":[]}"#
        );
        assert_eq!(
            IpcEvent::StickyKeys(crate::a11y_keys::StickySnapshot::default()).to_json(),
            r#"{"event":"sticky_keys","enabled":false,"latched":[],"locked":[]}"#
        );
        assert_eq!(
            IpcEvent::MouseKeys(mouse_keys()).to_json(),
            r#"{"event":"mouse_keys","enabled":true,"button":"right","held":["right"]}"#
        );
        assert_eq!(
            IpcEvent::MouseKeys(Default::default()).to_json(),
            r#"{"event":"mouse_keys","enabled":false,"button":"left","held":[]}"#
        );
    }

    #[test]
    fn subscribe_receives_broadcast_events_and_prunes_closed_subscribers() -> TestResult {
        let directory = TestDir::new()?;
        let server = IpcServer::bind(directory.socket())?;
        let mut kept = UnixStream::connect(server.path())?;
        kept.set_read_timeout(Some(Duration::from_secs(2)))?;
        kept.write_all(b"subscribe\n")?;
        let dropped = {
            let mut client = UnixStream::connect(server.path())?;
            client.write_all(b"subscribe\n")?;
            client
        };
        assert_eq!(
            server.accept_pending(2, |_| panic!("subscribe must not reach the handler")),
            2
        );
        assert_eq!(server.subscriber_count(), 2);
        drop(dropped);
        let mut reader = BufReader::new(kept.try_clone()?);
        let mut line = String::new();
        reader.read_line(&mut line)?;
        assert_eq!(line, "{\"ok\":true,\"subscribed\":true}\n");
        // The first write to a closed peer may succeed; a later one fails.
        for _ in 0..4 {
            server.broadcast(&IpcEvent::Workspace { workspace: 4 });
            thread::sleep(Duration::from_millis(5));
        }
        assert_eq!(server.subscriber_count(), 1);
        line.clear();
        reader.read_line(&mut line)?;
        assert_eq!(line, "{\"event\":\"workspace\",\"workspace\":4}\n");
        Ok(())
    }

    #[test]
    fn subscribe_is_bounded_and_client_helper_streams_lines() -> TestResult {
        let directory = TestDir::new()?;
        let server = IpcServer::bind(directory.socket())?;
        let path = directory.socket();
        let client = thread::spawn(move || {
            let mut lines = Vec::new();
            subscribe_stream(&path, |line| {
                lines.push(line.to_owned());
                lines.len() < 2
            })
            .map(|()| lines)
        });
        let deadline = Instant::now() + Duration::from_secs(3);
        while server.subscriber_count() == 0 {
            server.accept_pending(1, |_| panic!("subscribe must not reach the handler"));
            assert!(Instant::now() < deadline, "subscriber did not connect");
            thread::sleep(Duration::from_millis(1));
        }
        server.broadcast(&IpcEvent::ConfigReloaded);
        assert_eq!(
            client.join().map_err(|_| "client panicked")??,
            vec![
                r#"{"ok":true,"subscribed":true}"#.to_owned(),
                r#"{"event":"config_reloaded"}"#.to_owned()
            ]
        );
        // The helper hung up; fill every slot with live clients afterwards.
        server.broadcast(&IpcEvent::ConfigReloaded);
        server.broadcast(&IpcEvent::ConfigReloaded);
        let mut extra = Vec::new();
        for _ in 0..MAX_SUBSCRIBERS {
            let mut client = UnixStream::connect(server.path())?;
            client.write_all(b"subscribe\n")?;
            extra.push(client);
        }
        server.accept_pending(MAX_SUBSCRIBERS, |_| panic!("unexpected"));
        assert_eq!(server.subscriber_count(), MAX_SUBSCRIBERS);
        let mut overflow = UnixStream::connect(server.path())?;
        overflow.set_read_timeout(Some(Duration::from_secs(2)))?;
        overflow.write_all(b"subscribe\n")?;
        server.accept_pending(1, |_| panic!("unexpected"));
        let mut response = String::new();
        overflow.read_to_string(&mut response)?;
        assert!(response.contains("too many subscribers"), "{response}");
        Ok(())
    }
}
