// SPDX-License-Identifier: MIT
//! Native Marshmallow compositor backend combining wlr-foreign-toplevel-management
//! window controls with ext-workspace-v1 workspace telemetry and switching.
use crate::{
    ext_workspace::{self, Group, Handle, Manager as WorkspaceManager, Published, Row},
    invalid,
    wayland_outputs::{self, OutputState},
    WindowBackend,
};
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, BTreeSet},
    io::{self, BufRead, BufReader, Read},
    sync::{
        atomic::{AtomicU64, Ordering},
        Arc, Mutex,
    },
};
use wayland_client::{
    protocol::{wl_output, wl_registry, wl_seat},
    Connection, Dispatch, EventQueue, Proxy, QueueHandle, WEnum,
};
use wayland_protocols::ext::workspace::v1::client::{
    ext_workspace_group_handle_v1 as wg, ext_workspace_handle_v1 as wh,
    ext_workspace_manager_v1 as wm,
};
use wayland_protocols_wlr::foreign_toplevel::v1::client::{
    zwlr_foreign_toplevel_handle_v1 as handle, zwlr_foreign_toplevel_manager_v1 as manager,
};

const MAX_WINDOWS: usize = 4096;

fn transport(error: impl std::fmt::Display) -> io::Error {
    io::Error::other(error.to_string())
}

fn unavailable() -> io::Error {
    io::Error::new(
        io::ErrorKind::PermissionDenied,
        "marshmallow foreign toplevel manager unavailable",
    )
}

#[derive(Clone, Default)]
struct Data {
    app: String,
    title: String,
    outputs: BTreeSet<u32>,
    active: bool,
    minimized: bool,
    maximized: bool,
    fullscreen: bool,
}

#[derive(Clone)]
struct Entry {
    proxy: handle::ZwlrForeignToplevelHandleV1,
    serial: u64,
    pending: Data,
    current: Option<Data>,
}

#[derive(Default)]
struct Shared {
    connection: Option<Connection>,
    windows: BTreeMap<u32, Entry>,
    outputs: BTreeMap<u32, String>,
    seats: Vec<wl_seat::WlSeat>,
    manager_version: u32,
    displays: Option<Vec<Value>>,
    workspaces: Option<Published>,
}

struct State {
    manager: Option<(u32, manager::ZwlrForeignToplevelManagerV1)>,
    windows: BTreeMap<u32, Entry>,
    outputs: BTreeMap<u32, (wl_output::WlOutput, OutputState)>,
    seats: BTreeMap<u32, wl_seat::WlSeat>,
    serial: Arc<AtomicU64>,
    workspace_manager: Option<(u32, WorkspaceManager)>,
    workspace_group: Option<Group>,
    workspace_rows: BTreeMap<u32, Row>,
    workspace_members: BTreeSet<u32>,
    workspace_published: Option<Published>,
    workspace_failed: bool,
}

impl State {
    fn new(serial: Arc<AtomicU64>) -> Self {
        Self {
            manager: None,
            windows: BTreeMap::new(),
            outputs: BTreeMap::new(),
            seats: BTreeMap::new(),
            serial,
            workspace_manager: None,
            workspace_group: None,
            workspace_rows: BTreeMap::new(),
            workspace_members: BTreeSet::new(),
            workspace_published: None,
            workspace_failed: false,
        }
    }

    fn retire_workspace(&mut self, request_stop: bool) {
        self.workspace_failed = true;
        self.workspace_published = None;
        self.workspace_members.clear();
        if let Some(group) = self.workspace_group.take() {
            if group.is_alive() {
                group.destroy();
            }
        }
        for row in std::mem::take(&mut self.workspace_rows).into_values() {
            if let Some(handle) = row.proxy {
                if handle.is_alive() {
                    handle.destroy();
                }
            }
        }
        if let Some((_, manager)) = self.workspace_manager.take() {
            if request_stop && manager.is_alive() {
                manager.stop();
            }
        }
    }
}

impl Dispatch<wl_registry::WlRegistry, ()> for State {
    fn event(
        s: &mut Self,
        r: &wl_registry::WlRegistry,
        e: wl_registry::Event,
        _: &(),
        _: &Connection,
        q: &QueueHandle<Self>,
    ) {
        match e {
            wl_registry::Event::Global {
                name,
                interface,
                version,
            } => match interface.as_str() {
                "zwlr_foreign_toplevel_manager_v1" if s.manager.is_none() && version >= 1 => {
                    s.manager = Some((
                        name,
                        r.bind::<manager::ZwlrForeignToplevelManagerV1, _, _>(
                            name,
                            version.min(3),
                            q,
                            (),
                        ),
                    ));
                }
                "ext_workspace_manager_v1"
                    if s.workspace_manager.is_none() && !s.workspace_failed && version >= 1 =>
                {
                    s.workspace_manager =
                        Some((name, r.bind::<WorkspaceManager, _, _>(name, 1, q, ())));
                }
                "wl_output" if version >= 4 => {
                    s.outputs.insert(
                        name,
                        (
                            r.bind::<wl_output::WlOutput, _, _>(name, 4, q, name),
                            OutputState::default(),
                        ),
                    );
                }
                "wl_seat" if version >= 1 => {
                    s.seats.insert(
                        name,
                        r.bind::<wl_seat::WlSeat, _, _>(name, version.min(7), q, ()),
                    );
                }
                _ => (),
            },
            wl_registry::Event::GlobalRemove { name } => {
                if s.manager.as_ref().is_some_and(|(id, _)| *id == name) {
                    s.manager = None;
                    s.windows.clear();
                }
                if s.workspace_manager
                    .as_ref()
                    .is_some_and(|(id, _)| *id == name)
                {
                    s.retire_workspace(true);
                }
                if let Some((output, _)) = s.outputs.remove(&name) {
                    output.release();
                }
                if let Some(seat) = s.seats.remove(&name) {
                    if seat.version() >= 5 {
                        seat.release();
                    }
                }
            }
            _ => (),
        }
    }
}

impl Dispatch<wl_output::WlOutput, u32> for State {
    fn event(
        s: &mut Self,
        _: &wl_output::WlOutput,
        e: wl_output::Event,
        name: &u32,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let Some((_, v)) = s.outputs.get_mut(name) {
            v.event(e);
        }
    }
}

impl Dispatch<wl_seat::WlSeat, ()> for State {
    fn event(
        _: &mut Self,
        _: &wl_seat::WlSeat,
        _: wl_seat::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
    }
}

impl Dispatch<manager::ZwlrForeignToplevelManagerV1, ()> for State {
    fn event(
        s: &mut Self,
        _: &manager::ZwlrForeignToplevelManagerV1,
        e: manager::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match e {
            manager::Event::Toplevel { toplevel } => {
                let id = toplevel.id().protocol_id();
                if s.windows.len() >= MAX_WINDOWS {
                    toplevel.destroy();
                    return;
                }
                let serial = s.serial.fetch_add(1, Ordering::Relaxed);
                s.windows.insert(
                    id,
                    Entry {
                        proxy: toplevel,
                        serial,
                        pending: Data::default(),
                        current: None,
                    },
                );
            }
            manager::Event::Finished => {
                s.manager = None;
                s.windows.clear();
            }
            _ => (),
        }
    }
    wayland_client::event_created_child!(
        State,
        manager::ZwlrForeignToplevelManagerV1,
        [0 => (handle::ZwlrForeignToplevelHandleV1, ())]
    );
}

impl Dispatch<handle::ZwlrForeignToplevelHandleV1, ()> for State {
    fn event(
        s: &mut Self,
        p: &handle::ZwlrForeignToplevelHandleV1,
        e: handle::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let id = p.id().protocol_id();
        if matches!(e, handle::Event::Closed) {
            s.windows.remove(&id);
            p.destroy();
            return;
        }
        let Some(w) = s.windows.get_mut(&id) else {
            return;
        };
        match e {
            handle::Event::Title { title } => {
                w.pending.title = title.chars().filter(|c| !c.is_control()).take(512).collect();
            }
            handle::Event::AppId { app_id } => {
                w.pending.app = app_id.chars().filter(|c| !c.is_control()).take(256).collect();
            }
            handle::Event::State { state } => {
                let (active, minimized, maximized, fullscreen) = window_state(&state);
                w.pending.active = active;
                w.pending.minimized = minimized;
                w.pending.maximized = maximized;
                w.pending.fullscreen = fullscreen;
            }
            handle::Event::OutputEnter { output } => {
                w.pending.outputs.insert(output.id().protocol_id());
            }
            handle::Event::OutputLeave { output } => {
                w.pending.outputs.remove(&output.id().protocol_id());
            }
            handle::Event::Done => w.current = Some(w.pending.clone()),
            _ => (),
        }
    }
}

impl Dispatch<WorkspaceManager, ()> for State {
    fn event(
        s: &mut Self,
        proxy: &WorkspaceManager,
        e: wm::Event,
        _: &(),
        conn: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if !s
            .workspace_manager
            .as_ref()
            .is_some_and(|(_, manager)| manager == proxy)
        {
            match e {
                wm::Event::WorkspaceGroup { workspace_group } => {
                    if workspace_group.is_alive() {
                        workspace_group.destroy();
                    }
                }
                wm::Event::Workspace { workspace } => {
                    if workspace.is_alive() {
                        workspace.destroy();
                    }
                }
                _ => (),
            }
            return;
        }
        match e {
            wm::Event::WorkspaceGroup { workspace_group } => {
                if s.workspace_group.is_some() {
                    s.workspace_failed = true;
                    workspace_group.destroy();
                } else {
                    s.workspace_group = Some(workspace_group);
                }
            }
            wm::Event::Workspace { workspace } => {
                let id = workspace.id().protocol_id();
                if s.workspace_rows.len() >= 9 || s.workspace_rows.contains_key(&id) {
                    s.workspace_failed = true;
                    workspace.destroy();
                } else {
                    s.workspace_rows.insert(
                        id,
                        Row {
                            proxy: Some(workspace),
                            ..Row::default()
                        },
                    );
                }
            }
            wm::Event::Done => {
                s.workspace_published = if s.workspace_failed || s.workspace_group.is_none() {
                    None
                } else {
                    ext_workspace::publish(proxy, &s.workspace_rows, &s.workspace_members, conn)
                };
            }
            wm::Event::Finished => {
                s.retire_workspace(false);
                return;
            }
            _ => (),
        }
        if s.workspace_failed {
            s.retire_workspace(true);
        }
    }
    wayland_client::event_created_child!(
        State,
        WorkspaceManager,
        [0 => (Group, ()), 1 => (Handle, ())]
    );
}

impl Dispatch<Group, ()> for State {
    fn event(
        s: &mut Self,
        proxy: &Group,
        e: wg::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if s.workspace_group.as_ref() != Some(proxy) {
            return;
        }
        match e {
            wg::Event::WorkspaceEnter { workspace } => {
                s.workspace_members.insert(workspace.id().protocol_id());
            }
            wg::Event::WorkspaceLeave { workspace } => {
                s.workspace_members.remove(&workspace.id().protocol_id());
            }
            wg::Event::Removed => {
                s.workspace_group = None;
                s.workspace_published = None;
                proxy.destroy();
            }
            _ => (),
        }
    }
}

impl Dispatch<Handle, ()> for State {
    fn event(
        s: &mut Self,
        proxy: &Handle,
        e: wh::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let key = proxy.id().protocol_id();
        if !s
            .workspace_rows
            .get(&key)
            .and_then(|row| row.proxy.as_ref())
            .is_some_and(|handle| handle == proxy)
        {
            return;
        }
        if matches!(e, wh::Event::Removed) {
            s.workspace_rows.remove(&key);
            s.workspace_members.remove(&key);
            s.workspace_published = None;
            proxy.destroy();
            return;
        }
        let Some(row) = s.workspace_rows.get_mut(&key) else {
            return;
        };
        match e {
            wh::Event::Id { id } => {
                if row.id.is_some() || ext_workspace::number(&id).is_none() {
                    s.workspace_failed = true;
                } else {
                    row.id = Some(id);
                }
            }
            wh::Event::Name { name } => {
                if name.len() > 256 {
                    s.workspace_failed = true;
                } else {
                    row.name = Some(name);
                }
            }
            wh::Event::State {
                state: WEnum::Value(flags),
            } => {
                row.active = Some(flags.contains(wh::State::Active));
                if flags.contains(wh::State::Hidden) {
                    s.workspace_failed = true;
                }
            }
            wh::Event::Capabilities {
                capabilities: WEnum::Value(flags),
            } => {
                row.can_activate = Some(flags.contains(wh::WorkspaceCapabilities::Activate));
            }
            _ => (),
        }
    }
}

fn window_state(state: &[u8]) -> (bool, bool, bool, bool) {
    let (mut active, mut minimized, mut maximized, mut fullscreen) = (false, false, false, false);
    for bytes in state.chunks_exact(4) {
        let Ok(raw) = <[u8; 4]>::try_from(bytes) else {
            continue;
        };
        match u32::from_ne_bytes(raw) {
            0 => maximized = true,
            1 => minimized = true,
            2 => active = true,
            3 => fullscreen = true,
            _ => (),
        }
    }
    (active, minimized, maximized, fullscreen)
}

fn parse_id(id: &str) -> Option<u64> {
    id.strip_prefix("marshmallow:")
        .filter(|s| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit()))
        .and_then(|s| s.parse().ok())
        .filter(|n| *n > 0)
}

fn validate_action(verb: &str, id: &str, workspace: Option<i64>) -> io::Result<()> {
    if workspace.is_none()
        && [
            "activate",
            "close",
            "minimize",
            "restore",
            "maximize",
            "unmaximize",
            "fullscreen",
            "unfullscreen",
        ]
        .contains(&verb)
        && parse_id(id).is_some()
    {
        Ok(())
    } else {
        Err(invalid())
    }
}

pub struct MarshmallowBackend {
    shared: Arc<Mutex<Shared>>,
    serial: Arc<AtomicU64>,
}

impl Default for MarshmallowBackend {
    fn default() -> Self {
        Self::new()
    }
}

impl MarshmallowBackend {
    pub fn new() -> Self {
        Self {
            shared: Arc::new(Mutex::new(Shared::default())),
            serial: Arc::new(AtomicU64::new(1)),
        }
    }
}

struct Feed {
    queue: EventQueue<State>,
    state: State,
    connection: Connection,
    shared: Arc<Mutex<Shared>>,
    _registry: wl_registry::WlRegistry,
}

impl Feed {
    fn update(&self) -> io::Result<()> {
        if self.state.manager.is_none() {
            return Err(unavailable());
        }
        let mut shared = self.shared.lock().map_err(|_| invalid())?;
        shared.connection = Some(self.connection.clone());
        shared.windows = self.state.windows.clone();
        shared.outputs = self
            .state
            .outputs
            .values()
            .filter_map(|(output, data)| {
                data.name()
                    .map(|name| (output.id().protocol_id(), name.to_owned()))
            })
            .collect();
        shared.displays =
            wayland_outputs::details(self.state.outputs.values().map(|(_, data)| data));
        shared.seats = self.state.seats.values().cloned().collect();
        shared.manager_version = self
            .state
            .manager
            .as_ref()
            .map(|(_, p)| p.version())
            .unwrap_or(0);
        shared.workspaces = self.state.workspace_published.clone();
        Ok(())
    }
}

impl Drop for Feed {
    fn drop(&mut self) {
        if let Ok(mut s) = self.shared.lock() {
            *s = Shared::default();
        }
    }
}

impl Read for Feed {
    fn read(&mut self, b: &mut [u8]) -> io::Result<usize> {
        if b.is_empty() {
            return Ok(0);
        }
        loop {
            let count = self
                .queue
                .blocking_dispatch(&mut self.state)
                .map_err(transport)?;
            self.update()?;
            if count > 0 {
                b[0] = b'\n';
                return Ok(1);
            }
        }
    }
}

impl WindowBackend for MarshmallowBackend {
    fn name(&self) -> &'static str {
        "marshmallow"
    }

    fn subscribe(&self) -> io::Result<Box<dyn BufRead>> {
        let connection = Connection::connect_to_env().map_err(transport)?;
        let mut queue = connection.new_event_queue::<State>();
        let registry = connection.display().get_registry(&queue.handle(), ());
        let mut state = State::new(self.serial.clone());
        queue.roundtrip(&mut state).map_err(transport)?;
        if state.manager.is_none() {
            return Err(unavailable());
        }
        queue.roundtrip(&mut state).map_err(transport)?;
        let feed = Feed {
            queue,
            state,
            connection,
            shared: self.shared.clone(),
            _registry: registry,
        };
        feed.update()?;
        Ok(Box::new(BufReader::new(feed)))
    }

    fn next_change(&self, r: &mut dyn BufRead) -> io::Result<()> {
        r.read_exact(&mut [0u8; 1])
    }

    fn snapshot(&self) -> io::Result<Value> {
        let s = self.shared.lock().map_err(|_| invalid())?;
        if s.connection.is_none() {
            return Err(unavailable());
        }
        let active = s
            .windows
            .values()
            .filter(|w| w.current.as_ref().is_some_and(|d| d.active))
            .map(|w| w.serial)
            .min();
        let rows: Vec<_> = s
            .windows
            .values()
            .filter_map(|w| {
                let d = w.current.as_ref()?;
                let app = d.app.strip_suffix(".desktop").unwrap_or(&d.app).to_owned();
                let outputs: BTreeSet<_> = d
                    .outputs
                    .iter()
                    .filter_map(|id| s.outputs.get(id))
                    .collect();
                let output = if outputs.len() == 1 {
                    outputs.iter().next().copied()
                } else {
                    None
                };
                Some(json!({
                    "id": format!("marshmallow:{}", w.serial),
                    "appId": app,
                    "title": d.title,
                    "output": output,
                    "workspace": null,
                    "active": active == Some(w.serial),
                    "minimized": d.minimized,
                    "minimizable": true,
                    "maximized": d.maximized,
                    "fullscreen": d.fullscreen,
                }))
            })
            .collect();
        let mut caps = vec![
            "window-list",
            "active-window",
            "output-list",
            "window-close",
            "window-minimize",
            "window-maximize",
        ];
        if s.manager_version >= 2 {
            caps.push("window-fullscreen");
        }
        if s.seats.len() == 1 {
            caps.push("window-focus");
        }
        let outputs: BTreeSet<_> = s.outputs.values().collect();
        let mut result = json!({
            "version": 1,
            "backend": "marshmallow",
            "ok": true,
            "appIdExact": true,
            "windows": rows,
            "outputs": outputs,
            "capabilities": caps,
        });
        if let Some(displays) = &s.displays {
            result["displays"] = json!(displays);
            if let Some(list) = result["capabilities"].as_array_mut() {
                list.push(json!("display-details"));
            }
        }
        if let Some(workspaces) = &s.workspaces {
            result["workspaces"] = workspaces.rows.clone();
            if let Some(list) = result["capabilities"].as_array_mut() {
                list.push(json!("workspace-list"));
                if workspaces.can_activate {
                    list.push(json!("workspace-focus"));
                }
            }
        }
        Ok(result)
    }

    fn validate_action(&self, verb: &str, id: &str, workspace: Option<i64>) -> io::Result<()> {
        validate_action(verb, id, workspace)
    }

    fn dispatch(&self, verb: &str, id: &str, workspace: Option<i64>) -> io::Result<()> {
        validate_action(verb, id, workspace)?;
        let serial = parse_id(id).ok_or_else(invalid)?;
        let s = self.shared.lock().map_err(|_| invalid())?;
        let entry = s
            .windows
            .values()
            .find(|w| w.serial == serial && w.current.is_some() && w.proxy.is_alive())
            .ok_or_else(invalid)?;
        match verb {
            "activate" if s.seats.len() == 1 => entry.proxy.activate(&s.seats[0]),
            "close" => entry.proxy.close(),
            "minimize" => entry.proxy.set_minimized(),
            "restore" => entry.proxy.unset_minimized(),
            "maximize" => entry.proxy.set_maximized(),
            "unmaximize" => entry.proxy.unset_maximized(),
            "fullscreen" if entry.proxy.version() >= 2 => entry.proxy.set_fullscreen(None),
            "unfullscreen" if entry.proxy.version() >= 2 => entry.proxy.unset_fullscreen(),
            _ => return Err(invalid()),
        }
        s.connection
            .as_ref()
            .ok_or_else(invalid)?
            .flush()
            .map_err(transport)
    }

    fn focus_workspace(&self, id: &str) -> io::Result<()> {
        let s = self.shared.lock().map_err(|_| invalid())?;
        let workspaces = s.workspaces.as_ref().ok_or_else(invalid)?;
        workspaces.focus(id)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ids_require_a_positive_bounded_decimal_serial() {
        assert_eq!(parse_id("marshmallow:1"), Some(1));
        assert_eq!(
            parse_id("marshmallow:18446744073709551615"),
            Some(u64::MAX)
        );
        for id in [
            "",
            "marshmallow:",
            "marshmallow:0",
            "marshmallow:-1",
            "marshmallow:+1",
            "marshmallow:18446744073709551616",
            "labwc:1",
            "marshmallow:1;exec",
            "marshmallow:1\n",
            "marshmallow:１",
        ] {
            assert_eq!(parse_id(id), None, "{id:?}");
        }
    }

    #[test]
    fn state_flags_decode_little_endian_and_ignore_unknown_and_partial_values() {
        assert_eq!(window_state(&[0, 0, 0, 0]), (false, false, true, false));
        assert_eq!(window_state(&[1, 0, 0, 0]), (false, true, false, false));
        assert_eq!(window_state(&[2, 0, 0, 0]), (true, false, false, false));
        assert_eq!(window_state(&[3, 0, 0, 0]), (false, false, false, true));
        assert_eq!(
            window_state(&[0, 0, 0, 0, 1, 0, 0, 0, 2, 0, 0, 0, 3, 0, 0, 0]),
            (true, true, true, true)
        );
        assert_eq!(
            window_state(&[99, 0, 0, 0, 2, 0, 0]),
            (false, false, false, false)
        );
        assert_eq!(window_state(&[]), (false, false, false, false));
    }

    #[test]
    fn actions_reject_other_backends_workspace_arguments_and_unknown_verbs() {
        let backend = MarshmallowBackend::new();
        assert_eq!(backend.name(), "marshmallow");
        for verb in [
            "activate",
            "close",
            "minimize",
            "restore",
            "maximize",
            "unmaximize",
            "fullscreen",
            "unfullscreen",
        ] {
            assert!(backend.validate_action(verb, "marshmallow:7", None).is_ok());
            assert!(backend
                .validate_action(verb, "marshmallow:7", Some(1))
                .is_err());
            assert!(backend.validate_action(verb, "labwc:7", None).is_err());
        }
        for verb in ["exec", "move-workspace", "focus-workspace", "", "close\n"] {
            assert!(backend
                .validate_action(verb, "marshmallow:7", None)
                .is_err());
        }
        assert!(backend.dispatch("close", "marshmallow:7", None).is_err());
        assert!(backend.focus_workspace("marshmallow:1").is_err());
        assert!(backend.snapshot().is_err());
    }
}
