// SPDX-License-Identifier: GPL-3.0-or-later
//! Optional membership extension. No title matching, polling or shell commands.
use smithay::reexports::wayland_server::{Client, DataInit, Dispatch, DisplayHandle, GlobalDispatch, New, Resource};
use crate::{state::{is_trusted, State}, wm::stack::WORKSPACE_COUNT};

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
fn snapshot(state: &State) -> Option<Vec<(String, u32)>> {
    let mut rows = Vec::new();
    let mut ids = std::collections::BTreeSet::new();
    for (window, workspace) in state.stack.all_with_workspace() {
        let id = State::foreign_identifier(window)?;
        if !valid_identifier(&id) || rows.len() >= MAX_ROWS || !ids.insert(id.clone()) {
            return None;
        }
        rows.push((id, u32::from(workspace)));
    }
    Some(rows)
}
fn send(manager: &Manager, rows: Option<&[(String, u32)]>, can_move: bool) {
    manager.begin(u32::from(rows.is_some()), u32::from(rows.is_some() && can_move));
    if let Some(rows) = rows {
        for (id, workspace) in rows {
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
            send(manager, rows.as_deref(), self.config.workspace_window_control);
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
        send(&manager, snapshot(state).as_deref(), state.config.workspace_window_control);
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
                let window = state.stack.all_with_workspace().find_map(|(window, workspace)|
                    (workspace == source && State::foreign_identifier(window).as_deref() == Some(identifier.as_str()))
                        .then(|| window.clone()));
                if let Some(window) = window { state.move_window_to_workspace(&window, destination); }
            }
            Request::Destroy => state.membership_subscribers.retain(|manager| manager != resource),
        }
    }
}
