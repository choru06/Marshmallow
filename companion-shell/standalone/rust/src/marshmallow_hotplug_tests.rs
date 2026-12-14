// SPDX-License-Identifier: MIT
//! Exercise the real publication cache and move checks with stand-in Wayland
//! proxies on a private socket pair. No compositor or display is required.
use super::*;
use std::os::unix::net::UnixStream;

struct Session {
    backend: MarshmallowBackend,
    feed: Feed,
    _peer: UnixStream,
}

impl Session {
    fn new() -> Self {
        let (client, peer) = UnixStream::pair().unwrap();
        let connection = Connection::from_socket(client).unwrap();
        let queue = connection.new_event_queue::<State>();
        let q = queue.handle();
        let registry = connection.display().get_registry(&q, ());
        let backend = MarshmallowBackend::new();
        let mut state = State::new(backend.serial.clone());
        state.manager = Some((10, registry.bind(10, 3, &q, ())));
        state.workspace_manager = Some((11, registry.bind(11, 1, &q, ())));
        state.membership_manager = Some((12, registry.bind(12, 1, &q, ())));
        let proxy: handle::ZwlrForeignToplevelHandleV1 = registry.bind(13, 3, &q, ());
        let data = Data { app: "editor".into(), active: true, ..Data::default() };
        state.windows.insert(
            proxy.id().protocol_id(),
            Entry { proxy, serial: 1, pending: data.clone(), current: Some(data) },
        );
        let mut entry = ListEntry::new();
        entry.pending.app = "editor".into();
        entry.pending.identifier = Some("editor".into());
        entry.done().unwrap();
        state.list_entries.insert(1, entry);
        state.membership_feed.begin(1, 1);
        state.membership_feed.member("editor".into(), 1);
        state.membership_feed.done();
        let feed = Feed { queue, state, connection, shared: backend.shared.clone(), _registry: registry };
        Self { backend, feed, _peer: peer }
    }

    fn registry_event(&mut self, event: wl_registry::Event) {
        let f = &mut self.feed;
        State::event(&mut f.state, &f._registry, event, &(), &f.connection, &f.queue.handle());
    }

    fn announce(&mut self, name: u32) -> wl_output::WlOutput {
        self.registry_event(wl_registry::Event::Global { name, interface: "wl_output".into(), version: 4 });
        self.feed.state.outputs[&name].0.clone()
    }

    fn commit_name(&mut self, name: u32, proxy: &wl_output::WlOutput, value: &str) {
        let f = &mut self.feed;
        for event in [wl_output::Event::Name { name: value.into() }, wl_output::Event::Done] {
            State::event(&mut f.state, proxy, event, &name, &f.connection, &f.queue.handle());
        }
    }

    fn workspace_event(&mut self, event: wm::Event) {
        let f = &mut self.feed;
        let manager = f.state.workspace_manager.as_ref().unwrap().1.clone();
        State::event(&mut f.state, &manager, event, &(), &f.connection, &f.queue.handle());
    }

    fn display(&mut self, name: u32, output_name: &str) -> wl_output::WlOutput {
        let output = self.announce(name);
        self.commit_name(name, &output, output_name);
        let q = self.feed.queue.handle();
        let proxy: Group = self.feed._registry.bind(100 + name, 1, &q, ());
        let key = proxy.id().protocol_id();
        self.workspace_event(wm::Event::WorkspaceGroup { workspace_group: proxy.clone() });
        State::event(
            &mut self.feed.state,
            &proxy,
            wg::Event::OutputEnter { output: output.clone() },
            &(),
            &self.feed.connection,
            &q,
        );
        let group = self.feed.state.workspace_groups.get_mut(&key).unwrap();
        for n in 1..=9 {
            let id = name * 10 + n;
            group.members.insert(id);
            self.feed.state.workspace_rows.insert(
                id,
                Row {
                    proxy: Some(self.feed._registry.bind(200 + id, 1, &q, ())),
                    id: Some(format!("marshmallow:{output_name}:{n}")),
                    name: Some(n.to_string()),
                    active: Some(n == 1),
                    can_activate: Some(true),
                },
            );
        }
        self.workspace_event(wm::Event::Done);
        output
    }

    fn enter_group(&mut self, output: wl_output::WlOutput) {
        let f = &mut self.feed;
        let group = f.state.workspace_groups.values().next().unwrap().proxy.clone().unwrap();
        State::event(
            &mut f.state,
            &group,
            wg::Event::OutputEnter { output },
            &(),
            &f.connection,
            &f.queue.handle(),
        );
        self.workspace_event(wm::Event::Done);
    }

    fn window_output(&mut self, event: handle::Event) {
        let f = &mut self.feed;
        let proxy = f.state.windows.values().next().unwrap().proxy.clone();
        for event in [event, handle::Event::Done] {
            State::event(&mut f.state, &proxy, event, &(), &f.connection, &f.queue.handle());
        }
    }

    fn window(&self) -> Value {
        self.feed.update().unwrap();
        self.backend.snapshot().unwrap()["windows"][0].clone()
    }

    fn move_from(&self, prefix: &str) -> io::Result<()> {
        self.backend.move_to_workspace_checked(
            "marshmallow:1",
            Some(&format!("{prefix}:1")),
            &format!("{prefix}:2"),
        )
    }
}

#[test]
fn hotplug_never_guesses_an_output_or_retargets_a_workspace_move() {
    let mut session = Session::new();
    let first = session.display(1, "DP-1");
    let second = session.display(2, "DP-2");
    let pending = session.announce(3);
    session.window_output(handle::Event::OutputEnter { output: first.clone() });
    session.window_output(handle::Event::OutputEnter { output: pending.clone() });
    let spanning = session.window();
    assert_eq!(
        (&spanning["output"], spanning.get("workspaceRef"), session.move_from("marshmallow:DP-1").is_ok()),
        (&Value::Null, None, false),
        "a pending second output must not authorize DP-1",
    );
    session.commit_name(3, &pending, "DP-3");
    assert!(session.window()["output"].is_null());
    assert!(session.move_from("marshmallow:DP-1").is_err());

    // On unplug, output_leave may never arrive for the released object.
    session.registry_event(wl_registry::Event::GlobalRemove { name: 3 });
    let single = session.window();
    assert_eq!(single["output"], "DP-1");
    assert_eq!(single["workspaceRef"], "marshmallow:DP-1:1");
    assert_eq!(session.feed.state.windows.values().next().unwrap().pending.outputs.len(), 1);
    session.move_from("marshmallow:DP-1").unwrap();

    // Reuse of a registry name does not transfer the old proxy's events.
    let replacement = session.announce(3);
    session.commit_name(3, &pending, "retired");
    assert!(!session.feed.state.output_names().values().any(|name| name == "retired"));
    session.commit_name(3, &replacement, "DP-4");
    assert_eq!(session.window()["output"], "DP-1");
    session.move_from("marshmallow:DP-1").unwrap();

    // Same workspace number, but no longer the display the user saw.
    session.window_output(handle::Event::OutputLeave { output: first });
    session.window_output(handle::Event::OutputEnter { output: second });
    assert_eq!(session.window()["workspaceRef"], "marshmallow:DP-2:1");
    assert!(session.move_from("marshmallow:DP-1").is_err());
    session.move_from("marshmallow:DP-2").unwrap();
}

#[test]
fn single_group_does_not_authorize_a_window_spanning_a_new_display() {
    let mut session = Session::new();
    let first = session.display(1, "DP-1");
    // Hidden windows have no visible output on a single settled display.
    assert_eq!(session.window()["workspaceRef"], "marshmallow:1");
    session.move_from("marshmallow").unwrap();
    session.window_output(handle::Event::OutputEnter { output: first });
    assert_eq!(session.window()["workspaceRef"], "marshmallow:1");
    session.move_from("marshmallow").unwrap();

    let extra = session.announce(2);
    session.window_output(handle::Event::OutputEnter { output: extra.clone() });
    assert_eq!(
        (session.window().get("workspaceRef").cloned(), session.move_from("marshmallow").is_ok()),
        (None, false)
    );
    session.commit_name(2, &extra, "DP-2");
    assert!(session.window().get("workspaceRef").is_none());
    assert!(session.move_from("marshmallow").is_err());
}

#[test]
fn a_new_group_retires_cached_single_display_authority_before_done() {
    let mut session = Session::new();
    let first = session.display(1, "DP-1");
    session.window_output(handle::Event::OutputEnter { output: first });
    assert_eq!(session.window()["workspaceRef"], "marshmallow:1");
    let group = session.feed._registry.bind(102, 1, &session.feed.queue.handle(), ());
    session.workspace_event(wm::Event::WorkspaceGroup { workspace_group: group });
    assert_eq!(
        (session.window().get("workspaceRef").cloned(), session.move_from("marshmallow").is_ok()),
        (None, false)
    );
}

#[test]
fn late_enters_cannot_rebind_an_unplugged_output_or_unsettle_live_groups() {
    let mut session = Session::new();
    let first = session.display(1, "DP-1");
    session.display(2, "DP-2");
    session.window_output(handle::Event::OutputEnter { output: first });
    let retired = session.announce(3);
    session.registry_event(wl_registry::Event::GlobalRemove { name: 3 });
    session.window_output(handle::Event::OutputEnter { output: retired.clone() });
    let f = &mut session.feed;
    let q = f.queue.handle();
    let group = f.state.workspace_groups.values().next().unwrap().proxy.clone().unwrap();
    State::event(&mut f.state, &group, wg::Event::OutputEnter { output: retired }, &(), &f.connection, &q);
    assert_eq!(
        (f.state.windows.values().next().unwrap().pending.outputs.len(), f.state.workspace_settled),
        (1, true)
    );
    assert_eq!(session.window()["workspaceRef"], "marshmallow:DP-1:1");
    session.move_from("marshmallow:DP-1").unwrap();
}

fn plain_actions(session: &Session) -> (bool, bool) {
    let action = |verb: &str, targets: Value| {
        let mut request = json!({
            "version": 1, "requestId": 42, "sessionEpoch": 1, "verb": verb,
            "targets": targets, "workspaceRef": "marshmallow:2"
        });
        if verb == "move-workspace-ref" {
            request["sourceWorkspaceRef"] = json!("marshmallow:1");
        }
        crate::session_action_reply(&session.backend, &request, || 1)["ok"] == true
    };
    (
        action("move-workspace-ref", json!([{"id": "marshmallow:1", "appId": "editor"}])),
        action("focus-workspace", json!([])),
    )
}

#[test]
fn plain_actions_wait_for_the_windows_display_to_join_the_group() {
    let mut session = Session::new();
    let first = session.display(1, "DP-1");
    session.window_output(handle::Event::OutputEnter { output: first.clone() });
    assert_eq!(session.window()["workspaceRef"], "marshmallow:1");
    assert_eq!(plain_actions(&session), (true, true));

    // A parked display can retain its wl_output global with no group.
    let extra = session.announce(2);
    session.commit_name(2, &extra, "DP-2");
    assert_eq!(session.window()["workspaceRef"], "marshmallow:1");
    assert_eq!(plain_actions(&session), (true, true));

    // wlr sends placement before ext-workspace has announced the new group.
    session.window_output(handle::Event::OutputLeave { output: first });
    session.window_output(handle::Event::OutputEnter { output: extra.clone() });
    let row = session.window();
    assert_eq!(row["output"], "DP-2");
    assert_eq!(
        (row.get("workspaceRef"), plain_actions(&session), session.move_from("marshmallow").is_ok()),
        (None, (false, false), false)
    );

    // A screen can legitimately cover two displays, but the group must say so.
    session.enter_group(extra);
    assert_eq!(session.window()["workspaceRef"], "marshmallow:1");
    assert_eq!(plain_actions(&session), (true, true));
}

#[test]
fn removing_the_only_named_display_retires_plain_actions_until_rebound() {
    let mut session = Session::new();
    let first = session.display(1, "DP-1");
    session.window_output(handle::Event::OutputEnter { output: first });
    assert_eq!(session.window()["workspaceRef"], "marshmallow:1");
    session.registry_event(wl_registry::Event::GlobalRemove { name: 1 });
    assert_eq!(
        (session.window().get("workspaceRef").cloned(), plain_actions(&session)),
        (None, (false, false))
    );

    let output = session.announce(1);
    session.enter_group(output.clone());
    assert!(session.window().get("workspaceRef").is_none());
    // The name can arrive after workspace.done. No further group event is due.
    session.commit_name(1, &output, "DP-1");
    assert_eq!(session.window()["workspaceRef"], "marshmallow:1");
    assert_eq!(plain_actions(&session), (true, true));
}

#[test]
fn a_legacy_plain_group_needs_no_output_association() {
    let mut session = Session::new();
    let first = session.display(1, "DP-1");
    let state = &mut session.feed.state;
    for row in state.workspace_rows.values_mut() {
        row.id = Some(format!("marshmallow:{}", row.name.as_deref().unwrap()));
    }
    state.workspace_groups.values_mut().next().unwrap().outputs.clear();
    session.workspace_event(wm::Event::Done);
    assert_eq!(session.window()["workspaceRef"], "marshmallow:1");
    session.window_output(handle::Event::OutputEnter { output: first });
    assert_eq!(session.window()["workspaceRef"], "marshmallow:1");
    assert_eq!(plain_actions(&session), (true, true));
}
