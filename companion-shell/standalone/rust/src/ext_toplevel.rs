// SPDX-License-Identifier: MIT
//! Read-only standard Wayland foreign-toplevel-list adapter.
use crate::{invalid, WindowBackend, ext_workspace::{self, Group, Handle, Manager, Published, Row}};
use wayland_protocols::ext::workspace::v1::client::{ext_workspace_manager_v1 as wm, ext_workspace_group_handle_v1 as wg, ext_workspace_handle_v1 as wh};
use wayland_client::WEnum;
use crate::window_workspace::{self, Manager as MembershipManager};
use serde_json::{json, Value};
use std::{
    collections::{BTreeMap, BTreeSet},
    io::{self, BufRead, BufReader, Read},
    sync::{Arc, Mutex, atomic::{AtomicU64, Ordering}},
};
use wayland_client::{Connection, Dispatch, EventQueue, Proxy, QueueHandle, protocol::wl_registry};
use wayland_protocols::ext::foreign_toplevel_list::v1::client::{
    ext_foreign_toplevel_list_v1 as list, ext_foreign_toplevel_handle_v1 as handle,
};

const MAX_WINDOWS: usize = 4096;
fn transport(error: impl std::fmt::Display) -> io::Error { io::Error::other(error.to_string()) }
fn unavailable() -> io::Error {
    io::Error::new(io::ErrorKind::PermissionDenied, "ext foreign toplevel list unavailable")
}

#[derive(Clone, Default)]
struct Data { app: String, title: String, identifier: Option<String> }
struct Entry { serial: u64, pending: Data, current: Option<Data> }
impl Entry {
    fn new(serial: u64) -> Self { Self { serial, pending: Data::default(), current: None } }
    fn done(&mut self) -> io::Result<()> {
        if !self.pending.identifier.as_deref().is_some_and(valid_identifier) { return Err(invalid()); }
        self.current = Some(self.pending.clone());
        Ok(())
    }
}
fn valid_identifier(id: &str) -> bool {
    !id.is_empty() && id.len() <= 32 && id.bytes().all(|b| (0x20..=0x7e).contains(&b))
}
fn snapshot(entries: &BTreeMap<u32, Entry>) -> io::Result<Value> {
    let mut identifiers = BTreeSet::new();
    let mut rows = BTreeMap::new();
    for entry in entries.values() {
        let Some(data) = &entry.current else { continue; };
        if !identifiers.insert(data.identifier.as_deref().ok_or_else(invalid)?) { return Err(invalid()); }
        let app = data.app.strip_suffix(".desktop").unwrap_or(&data.app).to_owned();
        // The protocol has no focus, output, workspace or window actions.
        rows.insert(entry.serial, json!({"id":format!("ext-toplevel:{}",entry.serial),
            "appId":app,"title":data.title,"active":false,"output":null,"workspace":null}));
    }
    Ok(json!({"version":1,"backend":"ext-toplevel","ok":true,"appIdExact":true,
        "windows":rows.into_values().collect::<Vec<_>>(),"outputs":[],"capabilities":["window-list"]}))
}

struct State {
    manager: Option<(u32, list::ExtForeignToplevelListV1)>,
    entries: BTreeMap<u32, Entry>,
    serial: Arc<AtomicU64>,
    failed: bool,
    workspace_manager: Option<(u32, Manager)>,
    workspace_group: Option<Group>,
    workspace_rows: BTreeMap<u32, Row>,
    workspace_members: BTreeSet<u32>,
    workspace_published: Option<Published>,
    workspace_failed: bool,
    membership_manager: Option<(u32, MembershipManager)>,
    membership_feed: window_workspace::Feed,
}
impl State {
    fn new(serial: Arc<AtomicU64>) -> Self {
        Self { manager: None, entries: BTreeMap::new(), serial, failed: false,
            workspace_manager: None, workspace_group: None, workspace_rows: BTreeMap::new(),
            workspace_members: BTreeSet::new(), workspace_published: None, workspace_failed: false,
            membership_manager: None, membership_feed: window_workspace::Feed::default() }
    }

    fn retire_membership(&mut self) {
        self.membership_feed = window_workspace::Feed::default();
        if let Some((_, manager)) = self.membership_manager.take() {
            // Global removal does not destroy previously bound objects.
            // Release the server subscription before accepting a replacement.
            if manager.is_alive() { manager.destroy(); }
        }
    }

    fn retire_workspace(&mut self, request_stop: bool) {
        self.workspace_failed = true;
        self.workspace_published = None;
        self.workspace_members.clear();
        if let Some(group) = self.workspace_group.take() {
            if group.is_alive() { group.destroy(); }
        }
        for row in std::mem::take(&mut self.workspace_rows).into_values() {
            if let Some(handle) = row.proxy {
                if handle.is_alive() { handle.destroy(); }
            }
        }
        if let Some((_, manager)) = self.workspace_manager.take() {
            // finished itself is a destructor; only request stop while the
            // manager remains live. Child handles have separate lifetimes.
            if request_stop && manager.is_alive() { manager.stop(); }
        }
    }
}

impl Dispatch<wl_registry::WlRegistry, ()> for State {
    fn event(s: &mut Self, registry: &wl_registry::WlRegistry, e: wl_registry::Event, _: &(), _: &Connection, q: &QueueHandle<Self>) {
        match e {
            wl_registry::Event::Global { name, interface, version }
                if interface == "ext_foreign_toplevel_list_v1" && version >= 1 && s.manager.is_none() => {
                    s.manager = Some((name, registry.bind::<list::ExtForeignToplevelListV1, _, _>(name, 1, q, ())));
                }
            wl_registry::Event::Global { name, interface, version }
                if interface == "ext_workspace_manager_v1" && version >= 1 && s.workspace_manager.is_none() && !s.workspace_failed => {
                    s.workspace_manager = Some((name, registry.bind::<Manager, _, _>(name, 1, q, ())));
                }
            wl_registry::Event::Global { name, interface, version }
                if interface == "marshmallow_window_workspace_manager_v1" && version >= 1 && s.membership_manager.is_none() => {
                    s.membership_manager = Some((name, registry.bind::<MembershipManager, _, _>(name, 1, q, ())));
                }
            wl_registry::Event::GlobalRemove { name } if s.membership_manager.as_ref().is_some_and(|(id,_)| *id == name) => {
                s.retire_membership();
            }
            wl_registry::Event::GlobalRemove { name } if s.workspace_manager.as_ref().is_some_and(|(id,_)| *id == name) => {
                s.retire_workspace(true);
            }
            wl_registry::Event::GlobalRemove { name } if s.manager.as_ref().is_some_and(|(id,_)| *id == name) => {
                s.manager = None; s.entries.clear(); s.failed = true;
            }
            _ => ()
        }
    }
}
impl Dispatch<list::ExtForeignToplevelListV1, ()> for State {
    fn event(s: &mut Self, _: &list::ExtForeignToplevelListV1, e: list::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        match e {
            list::Event::Toplevel { toplevel } => {
                let id = toplevel.id().protocol_id();
                if s.entries.len() >= MAX_WINDOWS || s.entries.contains_key(&id) {
                    s.failed = true; return;
                }
                let mut serial = s.serial.load(Ordering::Relaxed);
                loop {
                    let Some(next) = serial.checked_add(1) else { s.failed = true; return; };
                    match s.serial.compare_exchange_weak(serial, next, Ordering::Relaxed, Ordering::Relaxed) {
                        Ok(_) => break,
                        Err(current) => serial = current,
                    }
                }
                s.entries.insert(id, Entry::new(serial));
            }
            list::Event::Finished => { s.manager = None; s.entries.clear(); s.failed = true; }
            _ => ()
        }
    }
    wayland_client::event_created_child!(State,list::ExtForeignToplevelListV1,[0=>(handle::ExtForeignToplevelHandleV1,())]);
}
impl Dispatch<handle::ExtForeignToplevelHandleV1, ()> for State {
    fn event(s: &mut Self, proxy: &handle::ExtForeignToplevelHandleV1, e: handle::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        let id = proxy.id().protocol_id();
        if matches!(e, handle::Event::Closed) { s.entries.remove(&id); proxy.destroy(); return; }
        let Some(entry) = s.entries.get_mut(&id) else { return; };
        match e {
            handle::Event::Title { title } => entry.pending.title = title.chars().filter(|c| !c.is_control()).take(512).collect(),
            handle::Event::AppId { app_id } => entry.pending.app = app_id.chars().filter(|c| !c.is_control()).take(256).collect(),
            handle::Event::Identifier { identifier } => {
                if !valid_identifier(&identifier) || entry.pending.identifier.as_ref().is_some_and(|old| old != &identifier) { s.failed = true; }
                else { entry.pending.identifier = Some(identifier); }
            }
            handle::Event::Done => { if entry.done().is_err() { s.failed = true; } }
            _ => ()
        }
    }
}

impl Dispatch<Manager, ()> for State {
    fn event(s: &mut Self, proxy: &Manager, e: wm::Event, _: &(), conn: &Connection, _: &QueueHandle<Self>) {
        if !s.workspace_manager.as_ref().is_some_and(|(_, manager)| manager == proxy) {
            // stop is asynchronous. The retired manager can announce more
            // children before finished; destroy them without adopting them.
            match e {
                wm::Event::WorkspaceGroup { workspace_group } => {
                    if workspace_group.is_alive() { workspace_group.destroy(); }
                }
                wm::Event::Workspace { workspace } => {
                    if workspace.is_alive() { workspace.destroy(); }
                }
                _ => ()
            }
            return;
        }
        match e {
            wm::Event::WorkspaceGroup { workspace_group } => {
                if s.workspace_group.is_some() {
                    s.workspace_failed = true;
                    workspace_group.destroy();
                } else { s.workspace_group = Some(workspace_group); }
            }
            wm::Event::Workspace { workspace } => {
                let id = workspace.id().protocol_id();
                if s.workspace_rows.len() >= 9 || s.workspace_rows.contains_key(&id) {
                    s.workspace_failed = true;
                    workspace.destroy();
                } else { s.workspace_rows.insert(id, Row {proxy:Some(workspace),..Row::default()}); }
            }
            wm::Event::Done => {
                s.workspace_published = if s.workspace_failed || s.workspace_group.is_none() { None }
                    else { ext_workspace::publish(proxy,&s.workspace_rows,&s.workspace_members,conn) };
            }
            wm::Event::Finished => { s.retire_workspace(false); return; }
            _ => ()
        }
        if s.workspace_failed { s.retire_workspace(true); }
    }
    wayland_client::event_created_child!(State,Manager,[0=>(Group,()),1=>(Handle,())]);
}
impl Dispatch<Group, ()> for State {
    fn event(s: &mut Self, proxy: &Group, e: wg::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if s.workspace_group.as_ref() != Some(proxy) { return; }
        match e {
            wg::Event::WorkspaceEnter { workspace } => { s.workspace_members.insert(workspace.id().protocol_id()); }
            wg::Event::WorkspaceLeave { workspace } => { s.workspace_members.remove(&workspace.id().protocol_id()); }
            wg::Event::Removed => { s.workspace_group = None; s.workspace_published = None; proxy.destroy(); }
            _ => ()
        }
    }
}
impl Dispatch<Handle, ()> for State {
    fn event(s: &mut Self, proxy: &Handle, e: wh::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        let key = proxy.id().protocol_id();
        // A numeric object ID is not a proxy lifetime. Ignore queued events
        // from a retired handle rather than mutating a replacement row.
        if !s.workspace_rows.get(&key).and_then(|row| row.proxy.as_ref()).is_some_and(|handle| handle == proxy) {
            return;
        }
        if matches!(e, wh::Event::Removed) {
            s.workspace_rows.remove(&key);
            s.workspace_members.remove(&key);
            s.workspace_published = None;
            proxy.destroy(); return;
        }
        let Some(row) = s.workspace_rows.get_mut(&key) else { return; };
        match e {
            wh::Event::Id { id } => { if row.id.is_some() || ext_workspace::number(&id).is_none() { s.workspace_failed = true; } else { row.id = Some(id); } }
            wh::Event::Name { name } => { if name.len() > 256 { s.workspace_failed = true; } else { row.name = Some(name); } }
            wh::Event::State { state: WEnum::Value(flags) } => {
                row.active = Some(flags.contains(wh::State::Active));
                if flags.contains(wh::State::Hidden) { s.workspace_failed = true; }
            }
            wh::Event::Capabilities { capabilities: WEnum::Value(flags) } => {
                row.can_activate = Some(flags.contains(wh::WorkspaceCapabilities::Activate));
            }
            wh::Event::State { .. } | wh::Event::Capabilities { .. } => { s.workspace_failed = true; }
            _ => ()
        }
        if s.workspace_failed { s.retire_workspace(true); }
    }
}

impl Dispatch<MembershipManager, ()> for State {
    fn event(s: &mut Self, proxy: &MembershipManager, event: window_workspace::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if !s.membership_manager.as_ref().is_some_and(|(_, manager)| manager == proxy) { return; }
        match event {
            window_workspace::Event::Begin { available, can_move } => s.membership_feed.begin(available, can_move),
            window_workspace::Event::Member { identifier, workspace } => s.membership_feed.member(identifier, workspace),
            window_workspace::Event::Done => s.membership_feed.done(),
        }
    }
}

struct MoveAuthority {
    manager: MembershipManager,
    connection: Connection,
    targets: BTreeMap<String, (String, u8)>,
}
fn join_membership(entries: &BTreeMap<u32, Entry>, membership: &window_workspace::Membership)
    -> Option<BTreeMap<String, (String, u8)>> {
    if entries.len() != membership.rows.len() { return None; }
    let mut targets = BTreeMap::new();
    let mut ids = BTreeSet::new();
    for entry in entries.values() {
        let id = entry.current.as_ref()?.identifier.as_ref()?;
        if !ids.insert(id.clone()) { return None; }
        let number = *membership.rows.get(id)?;
        targets.insert(format!("ext-toplevel:{}",entry.serial), (id.clone(),number));
    }
    Some(targets)
}
struct Snapshot { value: Value, workspace: Option<Published>, moves: Option<MoveAuthority> }
pub struct ExtToplevelBackend { shared: Arc<Mutex<Option<Snapshot>>>, serial: Arc<AtomicU64> }
impl ExtToplevelBackend {
    pub fn new() -> Self { Self { shared: Arc::new(Mutex::new(None)), serial: Arc::new(AtomicU64::new(1)) } }
}
struct Feed { queue: EventQueue<State>, state: State, shared: Arc<Mutex<Option<Snapshot>>>, _registry: wl_registry::WlRegistry }
impl Feed {
    fn update(&self) -> io::Result<()> {
        if self.state.manager.is_none() { return Err(unavailable()); }
        if self.state.failed { return Err(invalid()); }
        let mut value = snapshot(&self.state.entries)?;
        let workspace = self.state.workspace_published.clone();
        if let Some(ws) = &workspace {
            value["workspaces"] = ws.rows.clone();
            let mut caps = vec![json!("window-list"),json!("workspace-list")];
            if ws.can_activate { caps.push(json!("workspace-focus")); }
            value["capabilities"] = json!(caps);
        }
        let mut moves = None;
        if let (Some(ws), Some((_, manager)), Some(membership)) =
            (&workspace, &self.state.membership_manager, &self.state.membership_feed.current) {
            if let Some(targets) = join_membership(&self.state.entries, membership) {
                if let Some(rows) = value["windows"].as_array_mut() {
                    for row in rows {
                        if let Some((_, number)) = row["id"].as_str().and_then(|id| targets.get(id)) {
                            row["workspaceRef"] = json!(format!("marshmallow:{number}"));
                        }
                    }
                }
                if let Some(caps) = value["capabilities"].as_array_mut() {
                    caps.push(json!("window-workspace-membership"));
                    if membership.can_move {
                        caps.push(json!("window-move-workspace-ref"));
                        moves = Some(MoveAuthority { manager:manager.clone(), connection:ws.connection.clone(), targets });
                    }
                }
            }
        }
        *self.shared.lock().map_err(|_| invalid())? = Some(Snapshot { value, workspace, moves });
        Ok(())
    }
}
impl Drop for Feed {
    fn drop(&mut self) { if let Ok(mut value) = self.shared.lock() { *value = None; } }
}
impl Read for Feed {
    fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> {
        if bytes.is_empty() { return Ok(0); }
        loop {
            let n = self.queue.blocking_dispatch(&mut self.state).map_err(transport)?;
            self.update()?;
            if n > 0 { bytes[0] = b'\n'; return Ok(1); }
        }
    }
}
impl WindowBackend for ExtToplevelBackend {
    fn name(&self) -> &'static str { "ext-toplevel" }
    fn validate_action(&self, _: &str, _: &str, _: Option<i64>) -> io::Result<()> { Err(invalid()) }
    fn snapshot(&self) -> io::Result<Value> {
        self.shared.lock().map_err(|_| invalid())?.as_ref().map(|v| v.value.clone()).ok_or_else(unavailable)
    }
    fn focus_workspace(&self, id: &str) -> io::Result<()> {
        let shared = self.shared.lock().map_err(|_| invalid())?;
        shared.as_ref().and_then(|v| v.workspace.as_ref()).ok_or_else(unavailable)?.focus(id)
    }
    fn move_to_workspace_checked(&self, id: &str, source: Option<&str>, destination: &str) -> io::Result<()> {
        let shared = self.shared.lock().map_err(|_| invalid())?;
        let authority = shared.as_ref().and_then(|v| v.moves.as_ref()).ok_or_else(unavailable)?;
        let (identifier, number) = authority.targets.get(id).ok_or_else(invalid)?;
        if source.and_then(ext_workspace::number) != Some(*number) { return Err(invalid()); }
        let destination = ext_workspace::number(destination).ok_or_else(invalid)?;
        window_workspace::move_window(&authority.manager, &authority.connection, identifier, *number, destination)
    }
    fn next_change(&self, reader: &mut dyn BufRead) -> io::Result<()> { reader.read_exact(&mut [0u8; 1]) }
    fn subscribe(&self) -> io::Result<Box<dyn BufRead>> {
        let connection = Connection::connect_to_env().map_err(transport)?;
        let mut queue = connection.new_event_queue::<State>();
        let registry = connection.display().get_registry(&queue.handle(), ());
        let mut state = State::new(self.serial.clone());
        queue.roundtrip(&mut state).map_err(transport)?;
        if state.manager.is_none() { return Err(unavailable()); }
        queue.roundtrip(&mut state).map_err(transport)?;
        let feed = Feed { queue, state, shared: self.shared.clone(), _registry: registry };
        feed.update()?;
        Ok(Box::new(BufReader::new(feed)))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn membership_global_removal_releases_proxy_and_rejects_retired_events() {
        use std::os::unix::net::UnixStream;
        // A private socket pair: no compositor, real Wayland client proxies.
        let (client, _peer) = UnixStream::pair().unwrap();
        let conn = Connection::from_socket(client).unwrap();
        let queue = conn.new_event_queue::<State>();
        let q = queue.handle();
        let registry = conn.display().get_registry(&q, ());
        let mut state = State::new(Arc::new(AtomicU64::new(1)));
        let registry_event = |state: &mut State, event| {
            <State as Dispatch<wl_registry::WlRegistry, ()>>::event(state, &registry, event, &(), &conn, &q);
        };
        for name in 1..=40 {
            registry_event(&mut state, wl_registry::Event::Global {
                name, interface: "marshmallow_window_workspace_manager_v1".into(), version: 1,
            });
            let manager = state.membership_manager.as_ref().unwrap().1.clone();
            state.membership_feed.begin(1, 1);
            state.membership_feed.member("first".into(), 1);
            state.membership_feed.done();
            assert!(state.membership_feed.current.is_some());
            state.membership_feed.begin(1, 1);
            registry_event(&mut state, wl_registry::Event::GlobalRemove { name });
            assert!(!manager.is_alive(), "removed global still owns a live manager");
            assert!(state.membership_manager.is_none());
            assert!(state.membership_feed.current.is_none());
            // Late done cannot publish the old pending snapshot.
            <State as Dispatch<MembershipManager, ()>>::event(&mut state, &manager,
                window_workspace::Event::Done, &(), &conn, &q);
            assert!(state.membership_feed.current.is_none());
        }
        conn.flush().unwrap();
    }

    #[test]
    fn retired_workspace_manager_cannot_adopt_late_children() {
        use std::os::unix::net::UnixStream;
        let (client, _peer) = UnixStream::pair().unwrap();
        let conn = Connection::from_socket(client).unwrap();
        let queue = conn.new_event_queue::<State>();
        let q = queue.handle();
        let registry = conn.display().get_registry(&q, ());
        let mut state = State::new(Arc::new(AtomicU64::new(1)));
        let manager = registry.bind::<Manager, _, _>(1, 1, &q, ());
        state.workspace_manager = Some((1, manager.clone()));
        // Stand-in proxies on the isolated connection; real protocol
        // children are normally announced by the server, not registry-bound.
        let group = registry.bind::<Group, _, _>(2, 1, &q, ());
        let handle = registry.bind::<Handle, _, _>(3, 1, &q, ());
        let id = handle.id().protocol_id();
        state.workspace_group = Some(group.clone());
        state.workspace_rows.insert(id, Row { proxy: Some(handle.clone()), ..Row::default() });
        state.workspace_members.insert(id);
        <State as Dispatch<wl_registry::WlRegistry, ()>>::event(&mut state, &registry,
            wl_registry::Event::GlobalRemove { name: 1 }, &(), &conn, &q);
        assert!(state.workspace_failed);
        assert!(state.workspace_manager.is_none());
        assert!(state.workspace_group.is_none());
        assert!(state.workspace_rows.is_empty());
        assert!(state.workspace_members.is_empty());
        assert!(state.workspace_published.is_none());
        assert!(!group.is_alive());
        assert!(!handle.is_alive());

        let late = registry.bind::<Handle, _, _>(4, 1, &q, ());
        <State as Dispatch<Manager, ()>>::event(&mut state, &manager, wm::Event::Workspace {
            workspace: late.clone(),
        }, &(), &conn, &q);
        assert!(!late.is_alive());
        <State as Dispatch<Manager, ()>>::event(&mut state, &manager, wm::Event::Done, &(), &conn, &q);
        assert!(state.workspace_published.is_none());
        assert!(state.workspace_rows.is_empty());
        conn.flush().unwrap();
    }

    #[test]
    fn publishes_only_committed_properties_and_never_invents_capabilities() {
        let mut entry = Entry::new(42);
        entry.pending.identifier = Some("opaque-id".into());
        entry.pending.app = "Firefox.desktop".into();
        let mut entries = BTreeMap::from([(1, entry)]);
        assert_eq!(snapshot(&entries).unwrap()["windows"], json!([]));
        entries.get_mut(&1).unwrap().done().unwrap();
        entries.get_mut(&1).unwrap().pending.title = "new".into();
        let v = snapshot(&entries).unwrap();
        assert_eq!(v["capabilities"], json!(["window-list"]));
        assert_eq!(v["windows"], json!([{"id":"ext-toplevel:42","appId":"Firefox","title":"","active":false,"output":null,"workspace":null}]));
        entries.get_mut(&1).unwrap().done().unwrap();
        assert_eq!(snapshot(&entries).unwrap()["windows"][0]["title"], "new");
        entries.clear();
        assert_eq!(snapshot(&entries).unwrap()["windows"], json!([]));
    }
    #[test]
    fn membership_joins_by_foreign_identifier_not_title_or_app_id() {
        let mut entries = BTreeMap::new();
        for (key, serial, id) in [(1, 41, "alpha"), (2, 42, "beta")] {
            let mut entry = Entry::new(serial);
            entry.pending.identifier = Some(id.into());
            entry.pending.app = "same.desktop".into();
            entry.pending.title = "same".into();
            entry.done().unwrap();
            entries.insert(key, entry);
        }
        let mut membership = window_workspace::Membership {
            rows:BTreeMap::from([("alpha".into(),1),("beta".into(),2)]),can_move:true,
        };
        let joined = join_membership(&entries,&membership).unwrap();
        assert_eq!(joined["ext-toplevel:41"], ("alpha".into(),1));
        assert_eq!(joined["ext-toplevel:42"], ("beta".into(),2));
        membership.rows.remove("alpha");
        membership.rows.insert("stale".into(),1);
        assert!(join_membership(&entries,&membership).is_none());
        entries.remove(&1);
        assert!(join_membership(&entries,&membership).is_none());
        membership.rows.remove("stale");
        assert_eq!(join_membership(&entries,&membership).unwrap().len(),1);
    }

    #[test]
    fn refuses_invalid_or_duplicate_identifiers_and_actions() {
        for id in ["", "é", "\n"] { assert!(!valid_identifier(id)); }
        assert!(!valid_identifier(&"a".repeat(33)));
        assert!(Entry::new(1).done().is_err());
        let mut entries = BTreeMap::new();
        for id in [1,2] {
            let mut e = Entry::new(id as u64);
            e.pending.identifier = Some("same".into()); e.done().unwrap();
            entries.insert(id, e);
        }
        assert!(snapshot(&entries).is_err());
        let backend = ExtToplevelBackend::new();
        assert!(backend.snapshot().is_err());
        assert!(backend.validate_action("activate", "ext-toplevel:42", None).is_err());
        assert!(backend.dispatch("close", "ext-toplevel:42", None).is_err());
    }
}
