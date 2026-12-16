// SPDX-License-Identifier: MIT
//! Native Marshmallow compositor backend combining wlr-foreign-toplevel-management
//! window controls with ext-workspace-v1 workspace telemetry and switching.
use crate::{
    ext_workspace::{self, Group, GroupRow, Handle, Manager as WorkspaceManager, Published, Row},
    invalid,
    wayland_outputs::{self, OutputState},
    window_workspace::{self, Manager as MembershipManager},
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
use wayland_protocols::ext::foreign_toplevel_list::v1::client::{
    ext_foreign_toplevel_handle_v1 as list_handle,
    ext_foreign_toplevel_list_v1 as list,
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

impl Data {
    fn output<'a>(&self, names: &'a BTreeMap<u32, String>) -> Option<&'a str> {
        // Count entered resources before resolving names. A second output
        // awaiting wl_output.done still makes the placement ambiguous.
        if self.outputs.len() != 1 {
            return None;
        }
        names.get(self.outputs.first()?).map(String::as_str)
    }

    fn workspace_ref(&self, workspaces: &Published, output: Option<&str>, number: u8) -> Option<String> {
        // The single-group compatibility path accepts hidden windows (no
        // outputs), but never a span or an output still awaiting its name.
        if !self.outputs.is_empty() && output.is_none() {
            return None;
        }
        workspaces.reference(output, number)
    }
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
    joined: Option<BTreeMap<u64, (String, u8)>>,
    moves: Option<MoveAuthority>,
}

struct State {
    manager: Option<(u32, manager::ZwlrForeignToplevelManagerV1)>,
    windows: BTreeMap<u32, Entry>,
    outputs: BTreeMap<u32, (wl_output::WlOutput, OutputState)>,
    seats: BTreeMap<u32, wl_seat::WlSeat>,
    serial: Arc<AtomicU64>,
    workspace_manager: Option<(u32, WorkspaceManager)>,
    /// One group per display, keyed by protocol id.
    workspace_groups: BTreeMap<u32, GroupRow>,
    workspace_order: u64,
    workspace_rows: BTreeMap<u32, Row>,
    workspace_published: Option<Published>,
    /// The groups and rows stand at a done boundary.
    workspace_settled: bool,
    workspace_failed: bool,
    list_manager: Option<(u32, list::ExtForeignToplevelListV1)>,
    list_entries: BTreeMap<u32, ListEntry>,
    list_failed: bool,
    membership_manager: Option<(u32, MembershipManager)>,
    membership_feed: window_workspace::Feed,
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
            workspace_groups: BTreeMap::new(),
            workspace_order: 0,
            workspace_rows: BTreeMap::new(),
            workspace_published: None,
            workspace_settled: false,
            workspace_failed: false,
            list_manager: None,
            list_entries: BTreeMap::new(),
            list_failed: false,
            membership_manager: None,
            membership_feed: window_workspace::Feed::default(),
        }
    }

    fn retire_membership(&mut self) {
        self.membership_feed = window_workspace::Feed::default();
        if let Some((_, manager)) = self.membership_manager.take() {
            // Global removal does not destroy previously bound objects.
            // Release the server subscription before accepting a replacement.
            if manager.is_alive() {
                manager.destroy();
            }
        }
    }

    fn retire_workspace(&mut self, request_stop: bool) {
        self.workspace_failed = true;
        self.workspace_published = None;
        self.workspace_settled = false;
        for group in std::mem::take(&mut self.workspace_groups).into_values() {
            if let Some(group) = group.proxy {
                if group.is_alive() {
                    group.destroy();
                }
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

    fn owns_output(&self, output: &wl_output::WlOutput) -> bool {
        output.data::<u32>()
            .and_then(|name| self.outputs.get(name))
            .is_some_and(|(bound, _)| bound == output)
    }

    /// wl_output protocol ids and their names.
    fn output_names(&self) -> BTreeMap<u32, String> {
        self.outputs
            .values()
            .filter_map(|(output, data)| {
                data.name()
                    .map(|name| (output.id().protocol_id(), name.to_owned()))
            })
            .collect()
    }

    fn current_workspaces(
        &self,
        connection: &Connection,
        names: &BTreeMap<u32, String>,
    ) -> Option<Published> {
        // A display's name can arrive after the done that settled its group.
        let published = self.workspace_published.clone()
            .or_else(|| self.publish_workspaces(connection))?;
        if self.workspace_groups.len() == 1 {
            // Publication hides the connector in single-group references.
            // Recheck even a cached group: wlr placement and registry changes
            // may arrive before the corresponding ext-workspace batch.
            let group = self.workspace_groups.values().next()?;
            let id = self.workspace_rows.get(group.members.first()?)?.id.as_deref()?;
            if let (Some(display), _) = ext_workspace::parse_id(id)? {
                let attached = group.outputs.iter().any(|id| {
                    names.get(id).is_some_and(|name| name == display)
                });
                let outside = self.windows.values().filter_map(|w| w.current.as_ref())
                    .any(|window| !window.outputs.is_subset(&group.outputs));
                if !attached || outside {
                    return None;
                }
            }
        }
        Some(published)
    }

    fn publish_workspaces(&self, connection: &Connection) -> Option<Published> {
        if self.workspace_failed || !self.workspace_settled || self.workspace_groups.is_empty() {
            return None;
        }
        let (_, manager) = self.workspace_manager.as_ref()?;
        ext_workspace::publish_groups(
            manager,
            &self.workspace_groups,
            &self.workspace_rows,
            &self.output_names(),
            connection,
        )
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
                "ext_foreign_toplevel_list_v1"
                    if s.list_manager.is_none() && version >= 1 =>
                {
                    s.list_manager = Some((
                        name,
                        r.bind::<list::ExtForeignToplevelListV1, _, _>(name, 1, q, ()),
                    ));
                }
                "marshmallow_window_workspace_manager_v1"
                    if s.membership_manager.is_none() && version >= 1 =>
                {
                    s.membership_manager = Some((
                        name,
                        r.bind::<MembershipManager, _, _>(name, 1, q, ()),
                    ));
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
                if s.list_manager.as_ref().is_some_and(|(id, _)| *id == name) {
                    s.list_manager = None;
                    s.list_entries.clear();
                    s.list_failed = true;
                }
                if s
                    .membership_manager
                    .as_ref()
                    .is_some_and(|(id, _)| *id == name)
                {
                    s.retire_membership();
                }
                if s.workspace_manager
                    .as_ref()
                    .is_some_and(|(id, _)| *id == name)
                {
                    s.retire_workspace(true);
                }
                if let Some((output, _)) = s.outputs.remove(&name) {
                    // A released output may not get output_leave. Forget its
                    // protocol id before it can be reused for another display.
                    let id = output.id().protocol_id();
                    for window in s.windows.values_mut() {
                        window.pending.outputs.remove(&id);
                        if let Some(current) = window.current.as_mut() {
                            current.outputs.remove(&id);
                        }
                    }
                    for group in s.workspace_groups.values_mut() {
                        group.outputs.remove(&id);
                    }
                    s.workspace_published = None;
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
        proxy: &wl_output::WlOutput,
        e: wl_output::Event,
        name: &u32,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        wayland_outputs::owned_output_event(s.outputs.get_mut(name), proxy, e);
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

impl Dispatch<list::ExtForeignToplevelListV1, ()> for State {
    fn event(
        s: &mut Self,
        _: &list::ExtForeignToplevelListV1,
        e: list::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match e {
            list::Event::Toplevel { toplevel } => {
                let id = toplevel.id().protocol_id();
                if s.list_entries.len() >= MAX_WINDOWS || s.list_entries.contains_key(&id) {
                    s.list_failed = true;
                    return;
                }
                s.list_entries.insert(id, ListEntry::new());
            }
            list::Event::Finished => {
                s.list_manager = None;
                s.list_entries.clear();
                s.list_failed = true;
            }
            _ => (),
        }
    }
    wayland_client::event_created_child!(
        State,
        list::ExtForeignToplevelListV1,
        [0 => (list_handle::ExtForeignToplevelHandleV1, ())]
    );
}

impl Dispatch<list_handle::ExtForeignToplevelHandleV1, ()> for State {
    fn event(
        s: &mut Self,
        proxy: &list_handle::ExtForeignToplevelHandleV1,
        e: list_handle::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let id = proxy.id().protocol_id();
        if matches!(e, list_handle::Event::Closed) {
            s.list_entries.remove(&id);
            proxy.destroy();
            return;
        }
        let Some(entry) = s.list_entries.get_mut(&id) else {
            return;
        };
        match e {
            list_handle::Event::Title { title } => {
                entry.pending.title =
                    title.chars().filter(|c| !c.is_control()).take(512).collect();
            }
            list_handle::Event::AppId { app_id } => {
                entry.pending.app =
                    app_id.chars().filter(|c| !c.is_control()).take(256).collect();
            }
            list_handle::Event::Identifier { identifier } => {
                if !valid_identifier(&identifier)
                    || entry
                        .pending
                        .identifier
                        .as_ref()
                        .is_some_and(|old| old != &identifier)
                {
                    s.list_failed = true;
                } else {
                    entry.pending.identifier = Some(identifier);
                }
            }
            list_handle::Event::Done => {
                if entry.done().is_err() {
                    s.list_failed = true;
                }
            }
            _ => (),
        }
    }
}

impl Dispatch<MembershipManager, ()> for State {
    fn event(
        s: &mut Self,
        proxy: &MembershipManager,
        event: window_workspace::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if !s
            .membership_manager
            .as_ref()
            .is_some_and(|(_, manager)| manager == proxy)
        {
            return;
        }
        match event {
            window_workspace::Event::Begin { available, can_move } => {
                s.membership_feed.begin(available, can_move);
            }
            window_workspace::Event::Member { identifier, workspace } => {
                s.membership_feed.member(identifier, workspace);
            }
            window_workspace::Event::Done => s.membership_feed.done(),
        }
    }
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
        if matches!(&e, handle::Event::OutputEnter { output } | handle::Event::OutputLeave { output }
            if !s.owns_output(output))
        {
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
                let id = workspace_group.id().protocol_id();
                // A cached single-display view must not authorize plain moves
                // once the topology has started changing, even before done.
                s.workspace_published = None;
                s.workspace_settled = false;
                if s.workspace_groups.len() >= ext_workspace::MAX_GROUPS
                    || s.workspace_groups.contains_key(&id)
                {
                    s.workspace_failed = true;
                    workspace_group.destroy();
                } else {
                    s.workspace_order += 1;
                    s.workspace_groups.insert(
                        id,
                        GroupRow {
                            proxy: Some(workspace_group),
                            order: s.workspace_order,
                            ..GroupRow::default()
                        },
                    );
                }
            }
            wm::Event::Workspace { workspace } => {
                let id = workspace.id().protocol_id();
                s.workspace_published = None;
                s.workspace_settled = false;
                if s.workspace_rows.len() >= 9 * ext_workspace::MAX_GROUPS
                    || s.workspace_rows.contains_key(&id)
                {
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
                s.workspace_settled = true;
                s.workspace_published = s.publish_workspaces(conn);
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
        if matches!(&e, wg::Event::OutputEnter { output } | wg::Event::OutputLeave { output }
            if !s.owns_output(output))
        {
            return;
        }
        let key = proxy.id().protocol_id();
        // A numeric object ID is not a proxy lifetime. Ignore queued events
        // from a retired group rather than mutating a replacement.
        let Some(group) = s
            .workspace_groups
            .get_mut(&key)
            .filter(|group| group.proxy.as_ref() == Some(proxy))
        else {
            return;
        };
        s.workspace_published = None;
        s.workspace_settled = false;
        match e {
            wg::Event::WorkspaceEnter { workspace } => {
                group.members.insert(workspace.id().protocol_id());
            }
            wg::Event::WorkspaceLeave { workspace } => {
                group.members.remove(&workspace.id().protocol_id());
            }
            wg::Event::OutputEnter { output } => {
                group.outputs.insert(output.id().protocol_id());
            }
            wg::Event::OutputLeave { output } => {
                group.outputs.remove(&output.id().protocol_id());
            }
            wg::Event::Removed => {
                s.workspace_groups.remove(&key);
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
        s.workspace_settled = false;
        if matches!(e, wh::Event::Removed) {
            s.workspace_rows.remove(&key);
            for group in s.workspace_groups.values_mut() {
                group.members.remove(&key);
            }
            s.workspace_published = None;
            proxy.destroy();
            return;
        }
        let Some(row) = s.workspace_rows.get_mut(&key) else {
            return;
        };
        match e {
            wh::Event::Id { id } => {
                if row.id.is_some() || ext_workspace::parse_id(&id).is_none() {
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

#[derive(Clone, Default)]
struct ListData {
    app: String,
    title: String,
    identifier: Option<String>,
}

struct ListEntry {
    pending: ListData,
    current: Option<ListData>,
}

impl ListEntry {
    fn new() -> Self {
        Self {
            pending: ListData::default(),
            current: None,
        }
    }

    fn done(&mut self) -> io::Result<()> {
        if !self
            .pending
            .identifier
            .as_deref()
            .is_some_and(valid_identifier)
        {
            return Err(invalid());
        }
        self.current = Some(self.pending.clone());
        Ok(())
    }
}

fn valid_identifier(id: &str) -> bool {
    !id.is_empty() && id.len() <= 32 && id.bytes().all(|b| (0x20..=0x7e).contains(&b))
}

/// Join wlr-foreign-toplevel windows to ext-foreign-toplevel-list
/// identifiers and membership rows.
///
/// wlr-foreign-toplevel-management carries no stable window identifier,
/// so the join key is the (app_id, title) pair the compositor reports
/// identically on both protocols. All three inventories must agree
/// exactly — same count, unique pairs, unique identifiers, and every
/// identifier covered by a membership row — otherwise membership stays
/// unavailable rather than guessing a window's workspace.
fn join_membership(
    windows: &[(u64, String, String)],
    listed: &[(String, String, String)],
    membership: &window_workspace::Membership,
) -> Option<BTreeMap<u64, (String, u8)>> {
    if windows.len() != listed.len() || listed.len() != membership.rows.len() {
        return None;
    }
    let mut identifiers = BTreeSet::new();
    let mut by_identity: BTreeMap<(String, String), &str> = BTreeMap::new();
    for (identifier, app, title) in listed {
        if !identifiers.insert(identifier.as_str()) {
            return None;
        }
        if by_identity
            .insert((app.clone(), title.clone()), identifier)
            .is_some()
        {
            return None;
        }
    }
    let mut joined = BTreeMap::new();
    let mut seen_windows = BTreeSet::new();
    for (serial, app, title) in windows {
        // Two windows sharing one (app_id, title) pair can never be told
        // apart across the two protocols.
        if !seen_windows.insert((app, title)) {
            return None;
        }
        let identifier = by_identity.get(&(app.clone(), title.clone()))?;
        let workspace = membership.rows.get(*identifier)?;
        joined.insert(*serial, (identifier.to_string(), *workspace));
    }
    if joined.len() != windows.len() {
        return None;
    }
    Some(joined)
}

struct MoveAuthority {
    manager: MembershipManager,
    connection: Connection,
    targets: BTreeMap<u64, (String, u8)>,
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
        shared.outputs = self.state.output_names();
        shared.displays =
            wayland_outputs::details(self.state.outputs.values().map(|(_, data)| data));
        shared.seats = self.state.seats.values().cloned().collect();
        shared.manager_version = self
            .state
            .manager
            .as_ref()
            .map(|(_, p)| p.version())
            .unwrap_or(0);
        shared.workspaces = self.state.current_workspaces(&self.connection, &shared.outputs);
        // The foreign identifier only arrives over
        // ext-foreign-toplevel-list-v1, while window actions use the wlr
        // handles. Join the three inventories strictly; any disagreement
        // leaves membership unavailable instead of guessing.
        let membership = self.state.membership_feed.current.clone();
        let joined = if self.state.list_failed {
            None
        } else {
            membership.as_ref().and_then(|membership| {
                let windows: Vec<_> = self
                    .state
                    .windows
                    .values()
                    .filter_map(|w| {
                        w.current
                            .as_ref()
                            .map(|d| (w.serial, d.app.clone(), d.title.clone()))
                    })
                    .collect();
                let listed: Vec<_> = self
                    .state
                    .list_entries
                    .values()
                    .filter_map(|entry| {
                        entry.current.as_ref().and_then(|d| {
                            Some((
                                d.identifier.clone()?,
                                d.app.clone(),
                                d.title.clone(),
                            ))
                        })
                    })
                    .collect();
                join_membership(&windows, &listed, membership)
            })
        };
        shared.moves = match (&joined, &membership) {
            (Some(targets), Some(membership)) if membership.can_move => self
                .state
                .membership_manager
                .as_ref()
                .map(|(_, manager)| MoveAuthority {
                    manager: manager.clone(),
                    connection: self.connection.clone(),
                    targets: targets.clone(),
                }),
            _ => None,
        };
        shared.joined = joined;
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
                let output = d.output(&s.outputs);
                let mut row = json!({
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
                });
                if let Some((_, number)) = s
                    .joined
                    .as_ref()
                    .and_then(|joined| joined.get(&w.serial))
                {
                    // With several displays the reference names the
                    // window's display; a window spanning two has none.
                    if let Some(reference) = s
                        .workspaces
                        .as_ref()
                        .and_then(|ws| d.workspace_ref(ws, output, *number))
                    {
                        row["workspaceRef"] = json!(reference);
                    }
                }
                Some(row)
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
        if s.workspaces.is_some() && s.joined.is_some() {
            caps.push("window-workspace-membership");
            if s.moves.is_some() {
                caps.push("window-move-workspace-ref");
            }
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
            // The display the user works on is the active window's.
            let focus = result["windows"]
                .as_array()
                .and_then(|rows| rows.iter().find(|row| row["active"] == true))
                .and_then(|row| row["output"].as_str())
                .map(str::to_owned);
            result["workspaces"] = workspaces.rows(focus.as_deref());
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

    fn move_to_workspace_checked(&self, id: &str, source: Option<&str>, destination: &str) -> io::Result<()> {
        let serial = parse_id(id).ok_or_else(invalid)?;
        let s = self.shared.lock().map_err(|_| invalid())?;
        let authority = s.moves.as_ref().ok_or_else(invalid)?;
        let (identifier, number) = authority.targets.get(&serial).ok_or_else(invalid)?;
        let (source_output, _) =
            source.and_then(ext_workspace::parse_id).ok_or_else(invalid)?;
        let (destination_output, destination) =
            ext_workspace::parse_id(destination).ok_or_else(invalid)?;
        // A window can cross displays without changing its workspace number
        // between the action snapshot and dispatch. Recheck under this lock.
        let window = s
            .windows
            .values()
            .find(|w| w.serial == serial && w.proxy.is_alive())
            .and_then(|w| w.current.as_ref())
            .ok_or_else(invalid)?;
        let workspaces = s.workspaces.as_ref().ok_or_else(invalid)?;
        if source_output != destination_output
            || window.workspace_ref(workspaces, window.output(&s.outputs), *number).as_deref() != source
        {
            return Err(invalid());
        }
        window_workspace::move_window(
            &authority.manager,
            &authority.connection,
            identifier,
            *number,
            destination,
        )
    }
}

#[cfg(test)]
#[path = "marshmallow_hotplug_tests.rs"]
mod hotplug_tests;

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
    fn membership_join_requires_all_three_inventories_to_agree() {
        let membership = |rows: &[(&str, u8)]| window_workspace::Membership {
            rows: rows
                .iter()
                .map(|(id, workspace)| (id.to_string(), *workspace))
                .collect(),
            can_move: true,
        };
        let windows = vec![
            (1, "editor".to_string(), "Notes".to_string()),
            (2, "browser".to_string(), "Web".to_string()),
        ];
        let listed = vec![
            ("aaa".to_string(), "editor".to_string(), "Notes".to_string()),
            ("bbb".to_string(), "browser".to_string(), "Web".to_string()),
        ];
        let joined = join_membership(
            &windows,
            &listed,
            &membership(&[("aaa", 1), ("bbb", 2)]),
        )
        .unwrap();
        assert_eq!(joined[&1], ("aaa".to_string(), 1));
        assert_eq!(joined[&2], ("bbb".to_string(), 2));
        // Empty inventories join to an empty membership.
        assert_eq!(
            join_membership(&[], &[], &membership(&[])),
            Some(BTreeMap::new())
        );
        // Any count mismatch, duplicate identity, or uncovered identifier
        // leaves membership unavailable instead of guessing.
        assert!(
            join_membership(&windows[..1], &listed, &membership(&[("aaa", 1), ("bbb", 2)]))
                .is_none()
        );
        assert!(
            join_membership(&windows, &listed[..1], &membership(&[("aaa", 1)])).is_none()
        );
        assert!(join_membership(&windows, &listed, &membership(&[("aaa", 1)])).is_none());
        assert!(
            join_membership(
                &windows,
                &listed,
                &membership(&[("aaa", 1), ("bbb", 2), ("ccc", 3)])
            )
            .is_none()
        );
        let duplicate_identity = vec![
            ("aaa".to_string(), "editor".to_string(), "Notes".to_string()),
            ("bbb".to_string(), "editor".to_string(), "Notes".to_string()),
        ];
        assert!(
            join_membership(&windows, &duplicate_identity, &membership(&[("aaa", 1), ("bbb", 2)]))
                .is_none()
        );
        let duplicate_identifier = vec![
            ("aaa".to_string(), "editor".to_string(), "Notes".to_string()),
            ("aaa".to_string(), "browser".to_string(), "Web".to_string()),
        ];
        assert!(
            join_membership(&windows, &duplicate_identifier, &membership(&[("aaa", 1)]))
                .is_none()
        );
        let swapped_titles = vec![
            ("aaa".to_string(), "editor".to_string(), "Web".to_string()),
            ("bbb".to_string(), "browser".to_string(), "Notes".to_string()),
        ];
        assert!(
            join_membership(&windows, &swapped_titles, &membership(&[("aaa", 1), ("bbb", 2)]))
                .is_none()
        );
        // Two windows with the same app and title can never be told apart.
        let twins = vec![
            (1, "editor".to_string(), "Notes".to_string()),
            (2, "editor".to_string(), "Notes".to_string()),
        ];
        assert!(
            join_membership(&twins, &listed, &membership(&[("aaa", 1), ("bbb", 2)])).is_none()
        );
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
