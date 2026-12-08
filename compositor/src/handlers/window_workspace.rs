// SPDX-License-Identifier: GPL-3.0-or-later
//! Optional membership extension. No title matching, polling or shell commands.
use smithay::reexports::wayland_server::{Client, DataInit, Dispatch, DisplayHandle, GlobalDispatch, New, Resource};
use crate::{state::{is_trusted, State}, wm::stack::WORKSPACE_COUNT};
use std::collections::BTreeMap;
use smithay::desktop::Window;

mod protocol {
    use wayland_server;
    pub mod __interfaces {
        wayland_scanner::generate_interfaces!("../protocols/marshmallow-window-workspace-v1.xml");
    }
    use self::__interfaces::*;
    wayland_scanner::generate_server_code!("../protocols/marshmallow-window-workspace-v1.xml");
}
pub use protocol::marshmallow_window_workspace_manager_v1::MarshmallowWindowWorkspaceManagerV1 as Manager;
use protocol::marshmallow_window_workspace_manager_v1::Request;

const MAX_ROWS: usize = 4096;
const MAX_SUBSCRIBERS: usize = 32;

fn valid_identifier(id: &str) -> bool {
    !id.is_empty() && id.len() <= 32 && id.bytes().all(|b| (0x20..=0x7e).contains(&b))
}
fn number(n: u32) -> Option<u8> {
    u8::try_from(n).ok().filter(|v| (1..=WORKSPACE_COUNT).contains(v))
}
// Both the read-only advertisement and a mutation use the same complete,
// unique inventory. An unavailable snapshot cannot authorize a move.
fn inventory<T, R>(
    entries: impl IntoIterator<Item = (Option<String>, u8, T)>,
    mut row: impl FnMut(u32, T) -> R,
) -> Option<BTreeMap<String, R>> {
    let mut rows = BTreeMap::new();
    for (id, workspace, window) in entries {
        let id = id?;
        let workspace = number(u32::from(workspace))?;
        if !valid_identifier(&id) || rows.len() >= MAX_ROWS {
            return None;
        }
        if rows.insert(id, row(u32::from(workspace), window)).is_some() {
            return None;
        }
    }
    Some(rows)
}
fn snapshot<'a, R>(
    state: &'a State,
    row: impl FnMut(u32, &'a Window) -> R,
) -> Option<BTreeMap<String, R>> {
    inventory(
        state.stack.all_with_workspace().map(|(window, workspace)| {
            (State::foreign_identifier(window), workspace, window)
        }),
        row,
    )
}
fn target<'a, T>(rows: &'a BTreeMap<String, (u32, T)>, identifier: &str, source: u8) -> Option<&'a T> {
    rows.get(identifier).filter(|(workspace, _)| *workspace == u32::from(source)).map(|(_, window)| window)
}
/// Only wire-visible state is cached; no Window/Wayland resource is retained.
#[derive(PartialEq, Eq)]
pub(crate) struct Publication {
    rows: Option<BTreeMap<String, u32>>,
    can_move: bool,
}

impl Publication {
    fn current(state: &State) -> Self {
        let rows = snapshot(state, |workspace, _| workspace);
        Self { can_move: rows.is_some() && state.config.workspace_window_control, rows }
    }

    fn unavailable() -> Self {
        Self { rows: None, can_move: false }
    }

    fn send(&self, manager: &Manager) {
        manager.begin(u32::from(self.rows.is_some()), u32::from(self.can_move));
        if let Some(rows) = &self.rows {
            for (id, workspace) in rows {
                manager.member(id.clone(), *workspace);
            }
        }
        manager.done();
    }
}

impl State {
    pub(crate) fn prune_membership_subscribers(&mut self) {
        self.membership_subscribers.retain(|manager| manager.is_alive());
        if self.membership_subscribers.is_empty() {
            self.membership_publication = None;
        }
    }

    pub fn refresh_membership_subscribers(&mut self) {
        self.prune_membership_subscribers();
        if !self.membership_subscribers.is_empty() {
            self.publish_membership_changes();
        }
    }

    fn publish_membership_changes(&mut self) {
        let next = Publication::current(self);
        // The capability is part of the snapshot. Invalid/empty inventories
        // are distinct, and a capability-only change is still observable.
        if self.membership_publication.as_ref() == Some(&next) { return; }
        for manager in &self.membership_subscribers {
            next.send(manager);
        }
        self.membership_publication = Some(next);
    }
}

impl GlobalDispatch<Manager, ()> for State {
    fn can_view(client: Client, _: &()) -> bool {
        is_trusted(&client)
    }

    fn bind(state: &mut Self, _: &DisplayHandle, _: &Client, resource: New<Manager>, _: &(), init: &mut DataInit<'_, Self>) {
        let manager = init.init(resource, ());
        state.prune_membership_subscribers();
        if state.membership_subscribers.len() >= MAX_SUBSCRIBERS {
            Publication::unavailable().send(&manager);
            return;
        }
        // Bring existing observers up to date before sharing their snapshot
        // with a new observer. Never suppress its initial begin/member/done.
        state.publish_membership_changes();
        if let Some(publication) = &state.membership_publication {
            publication.send(&manager);
        }
        state.membership_subscribers.push(manager);
    }
}

impl Dispatch<Manager, ()> for State {
    fn request(state: &mut Self, _: &Client, resource: &Manager, request: Request,
               _: &(), _: &DisplayHandle, _: &mut DataInit<'_, Self>) {
        match request {
            Request::MoveWindow { identifier, expected_source, destination } => {
                if !state.config.workspace_window_control || !valid_identifier(&identifier)
                    || !state.membership_subscribers.contains(resource) { return; }
                let (Some(source), Some(destination)) = (number(expected_source), number(destination)) else { return; };
                if source == destination { return; }
                // Do not pick a first match from an ambiguous or truncated
                // inventory, even for a previously valid identifier.
                let window = snapshot(state, |workspace, window| (workspace, window)).and_then(|rows|
                    target(&rows, &identifier, source).map(|window| (**window).clone()));
                if let Some(window) = window { state.move_window_to_workspace(&window, destination); }
            }
            Request::Destroy => {
                state.membership_subscribers.retain(|manager| manager != resource);
                state.prune_membership_subscribers();
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn window_row<T>(workspace: u32, window: T) -> (u32, T) {
        (workspace, window)
    }

    #[test]
    fn only_a_complete_unique_inventory_authorizes_a_target() {
        let valid = || vec![(Some("first".to_owned()), 1, 10), (Some("second".to_owned()), 2, 20)];
        let rows = inventory(valid(), window_row).unwrap();
        assert_eq!(target(&rows, "first", 1), Some(&10));
        assert_eq!(target(&rows, "first", 2), None);
        assert_eq!(target(&rows, "missing", 1), None);
        for invalid in [
            (None, 1, 30),
            (Some("first".into()), 1, 30),
            (Some("first".into()), 2, 30),
            (Some("".into()), 1, 30),
            (Some("bad\nidentifier".into()), 1, 30),
            (Some("invalid workspace".into()), 0, 30),
            (Some("invalid workspace".into()), WORKSPACE_COUNT + 1, 30),
        ] {
            let mut entries = valid();
            entries.push(invalid);
            assert!(inventory(entries, window_row).is_none());
        }
    }

    #[test]
    fn unchanged_publications_are_suppressed_but_each_new_subscriber_gets_initial_state() {
        use crate::test_support::TestServer;

        let mut server = TestServer::new();
        let mut first = server.connect();
        let first_manager = first.watch_workspace_membership();
        server.roundtrip(&mut first);
        assert_eq!(first.data.membership_snapshots, vec![Vec::<(String, u32)>::new()]);
        assert_eq!(first.data.membership_flags, vec![(1, 0)]);

        let window = server.window(&mut first, 100, 100);
        server.roundtrip(&mut first);
        let mapped = first.data.membership_snapshots.last().unwrap().clone();
        assert_eq!(mapped.len(), 1);
        assert_eq!(mapped[0].1, 1);
        let before = first.data.membership_snapshots.len();
        for _ in 0..32 {
            server.state.refresh_membership_subscribers();
        }
        server.roundtrip(&mut first);
        assert_eq!(first.data.membership_snapshots.len(), before);

        let mut second = server.connect();
        let second_manager = second.watch_workspace_membership();
        server.roundtrip(&mut second);
        server.roundtrip(&mut first);
        assert_eq!(second.data.membership_snapshots, vec![mapped.clone()]);
        assert_eq!(first.data.membership_snapshots.len(), before);

        server.state.config.workspace_window_control = true;
        server.state.refresh_membership_subscribers();
        server.roundtrip(&mut first);
        server.roundtrip(&mut second);
        assert_eq!(first.data.membership_snapshots.len(), before + 1);
        assert_eq!(second.data.membership_snapshots.len(), 2);
        assert_eq!(first.data.membership_flags.last(), Some(&(1, 1)));
        assert_eq!(second.data.membership_flags.last(), Some(&(1, 1)));

        assert!(server.state.move_window_to_workspace(&window.window, 2));
        server.roundtrip(&mut first);
        server.roundtrip(&mut second);
        assert_eq!(first.data.membership_snapshots.last().unwrap()[0].1, 2);
        assert_eq!(second.data.membership_snapshots.last().unwrap()[0].1, 2);

        first_manager.destroy();
        second_manager.destroy();
        server.roundtrip(&mut first);
        server.roundtrip(&mut second);
        assert!(server.state.membership_subscribers.is_empty());
        assert!(server.state.membership_publication.is_none());
        let before_rebind = first.data.membership_snapshots.len();
        let _new_manager = first.watch_workspace_membership();
        server.roundtrip(&mut first);
        assert_eq!(first.data.membership_snapshots.len(), before_rebind + 1);
        assert_eq!(first.data.membership_snapshots.last().unwrap()[0].1, 2);

        drop(first);
        server.roundtrip(&mut second);
        assert!(server.state.membership_subscribers.is_empty());
        assert!(server.state.membership_publication.is_none());
    }

    #[test]
    fn inventory_limit_never_authorizes_a_partial_snapshot() {
        let entries = || (0..MAX_ROWS).map(|i| (Some(format!("window-{i}")), 1, i));
        let full = inventory(entries(), window_row).unwrap();
        assert_eq!(full.len(), MAX_ROWS);
        assert_eq!(target(&full, "window-0", 1), Some(&0));
        let over_limit = entries().chain(std::iter::once((Some("extra".into()), 1, MAX_ROWS)));
        assert!(inventory(over_limit, window_row).is_none());
        assert!(inventory(std::iter::empty(), window_row::<usize>).unwrap().is_empty());
    }
}
