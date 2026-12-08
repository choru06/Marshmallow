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
fn inventory<T>(entries: impl IntoIterator<Item = (Option<String>, u8, T)>) -> Option<BTreeMap<String, (u32, T)>> {
    let mut rows = BTreeMap::new();
    for (id, workspace, window) in entries {
        let id = id?;
        if !valid_identifier(&id) || rows.len() >= MAX_ROWS
            || rows.insert(id, (u32::from(number(u32::from(workspace))?), window)).is_some()
        {
            return None;
        }
    }
    Some(rows)
}
fn snapshot(state: &State) -> Option<BTreeMap<String, (u32, &Window)>> {
    inventory(state.stack.all_with_workspace().map(|(window, workspace)|
        (State::foreign_identifier(window), workspace, window)))
}
fn target<'a, T>(rows: &'a BTreeMap<String, (u32, T)>, identifier: &str, source: u8) -> Option<&'a T> {
    rows.get(identifier).filter(|(workspace, _)| *workspace == u32::from(source)).map(|(_, window)| window)
}
fn send(manager: &Manager, rows: Option<&BTreeMap<String, (u32, &Window)>>, can_move: bool) {
    manager.begin(u32::from(rows.is_some()), u32::from(rows.is_some() && can_move));
    if let Some(rows) = rows {
        for (id, (workspace, _)) in rows {
            manager.member(id.clone(), *workspace);
        }
    }
    manager.done();
}

impl State {
    pub fn refresh_membership_subscribers(&mut self) {
        self.membership_subscribers.retain(|manager| manager.is_alive());
        if self.membership_subscribers.is_empty() { return; }
        let rows = snapshot(self);
        for manager in &self.membership_subscribers {
            send(manager, rows.as_ref(), self.config.workspace_window_control);
        }
    }
}

impl GlobalDispatch<Manager, ()> for State {
    fn can_view(client: Client, _: &()) -> bool {
        is_trusted(&client)
    }

    fn bind(state: &mut Self, _: &DisplayHandle, _: &Client, resource: New<Manager>, _: &(), init: &mut DataInit<'_, Self>) {
        let manager = init.init(resource, ());
        state.membership_subscribers.retain(|manager| manager.is_alive());
        if state.membership_subscribers.len() >= MAX_SUBSCRIBERS {
            send(&manager, None, false);
            return;
        }
        send(&manager, snapshot(state).as_ref(), state.config.workspace_window_control);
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
                let window = snapshot(state).and_then(|rows|
                    target(&rows, &identifier, source).map(|window| (**window).clone()));
                if let Some(window) = window { state.move_window_to_workspace(&window, destination); }
            }
            Request::Destroy => state.membership_subscribers.retain(|manager| manager != resource),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_a_complete_unique_inventory_authorizes_a_target() {
        let valid = || vec![(Some("first".to_owned()), 1, 10), (Some("second".to_owned()), 2, 20)];
        let rows = inventory(valid()).unwrap();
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
            assert!(inventory(entries).is_none());
        }
    }

    #[test]
    fn inventory_limit_never_authorizes_a_partial_snapshot() {
        let entries = || (0..MAX_ROWS).map(|i| (Some(format!("window-{i}")), 1, i));
        let full = inventory(entries()).unwrap();
        assert_eq!(full.len(), MAX_ROWS);
        assert_eq!(target(&full, "window-0", 1), Some(&0));
        assert!(inventory(entries().chain(std::iter::once((Some("extra".into()), 1, MAX_ROWS)))).is_none());
        assert!(inventory::<usize>(std::iter::empty()).unwrap().is_empty());
    }
}
