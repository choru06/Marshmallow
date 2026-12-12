// SPDX-License-Identifier: GPL-3.0-or-later
//! ext-workspace-v1: fixed numbered workspaces on the stage-0 output.
//! Only activation is supported. Requests take effect at manager.commit.

use smithay::reexports::{
    wayland_protocols::ext::workspace::v1::server::{
        ext_workspace_manager_v1::{self as manager, ExtWorkspaceManagerV1},
        ext_workspace_group_handle_v1::{self as group, ExtWorkspaceGroupHandleV1},
        ext_workspace_handle_v1::{self as workspace, ExtWorkspaceHandleV1},
    },
    wayland_server::{protocol::wl_output::WlOutput, Client, DataInit, Dispatch,
        DisplayHandle, GlobalDispatch, New, Resource},
};
use crate::{state::State, wm::stack::WORKSPACE_COUNT};

pub struct Subscription {
    manager: ExtWorkspaceManagerV1,
    group: ExtWorkspaceGroupHandleV1,
    handles: Vec<(u8, ExtWorkspaceHandleV1)>,
    outputs: Vec<WlOutput>,
    active: u8,
    pending: Option<u8>,
}

pub struct WorkspaceData {
    manager: ExtWorkspaceManagerV1,
    number: u8,
}

fn flags(number: u8, active: u8) -> workspace::State {
    if number == active { workspace::State::Active } else { workspace::State::empty() }
}

impl State {
    pub fn refresh_workspace_subscribers(&mut self) {
        if self.workspace_subscribers.is_empty() { return; }
        let active = self.stack.active_workspace();
        let outputs: Vec<_> = self.outputs().cloned().collect();
        self.workspace_subscribers.retain_mut(|sub| {
            let Some(client) = sub.manager.client() else { return false; };
            if !sub.manager.is_alive() { return false; }
            sub.handles.retain(|(_, handle)| handle.is_alive());
            let mut changed = false;
            if sub.group.is_alive() {
                sub.outputs.retain(|output| output.is_alive());
                for output in outputs.iter().flat_map(|output| output.client_outputs(&client)) {
                    if !sub.outputs.contains(&output) {
                        sub.group.output_enter(&output);
                        sub.outputs.push(output);
                        changed = true;
                    }
                }
            }
            if active != sub.active {
                for (number, handle) in &sub.handles {
                    // Only the old and new active workspaces change state.
                    // Keep the existing single done boundary across both.
                    if *number == sub.active || *number == active {
                        handle.state(flags(*number, active));
                    }
                }
                sub.active = active;
                changed = true;
            }
            if changed { sub.manager.done(); }
            true
        });
    }
}

impl GlobalDispatch<ExtWorkspaceManagerV1, ()> for State {
    fn bind(state: &mut Self, dh: &DisplayHandle, client: &Client,
            resource: New<ExtWorkspaceManagerV1>, _: &(), init: &mut DataInit<'_, Self>) {
        let manager = init.init(resource, ());
        state.refresh_workspace_subscribers();
        if state.workspace_subscribers.len() >= 32 {
            manager.finished();
            return;
        }
        let Ok(group) = client.create_resource::<ExtWorkspaceGroupHandleV1, (), Self>(dh, 1, ()) else {
            manager.finished();
            return;
        };
        manager.workspace_group(&group);
        group.capabilities(group::GroupCapabilities::empty());
        let outputs: Vec<_> = state.outputs().flat_map(|output| output.client_outputs(client)).collect();
        for output in &outputs { group.output_enter(output); }
        let active = state.stack.active_workspace();
        let mut handles = Vec::new();
        for number in 1..=WORKSPACE_COUNT {
            let Ok(handle) = client.create_resource::<ExtWorkspaceHandleV1, WorkspaceData, Self>(
                dh, 1, WorkspaceData { manager: manager.clone(), number }
            ) else {
                manager.finished();
                return;
            };
            manager.workspace(&handle);
            handle.id(format!("marshmallow:{number}"));
            handle.name(number.to_string());
            handle.coordinates(u32::from(number).to_ne_bytes().to_vec());
            handle.state(flags(number, active));
            handle.capabilities(workspace::WorkspaceCapabilities::Activate);
            group.workspace_enter(&handle);
            handles.push((number, handle));
        }
        manager.done();
        state.workspace_subscribers.push(Subscription { manager, group, handles, outputs, active, pending: None });
    }
}

impl Dispatch<ExtWorkspaceManagerV1, ()> for State {
    fn request(state: &mut Self, _: &Client, resource: &ExtWorkspaceManagerV1,
               request: manager::Request, _: &(), _: &DisplayHandle, _: &mut DataInit<'_, Self>) {
        match request {
            manager::Request::Commit => {
                let target = state.workspace_subscribers.iter_mut()
                    .find(|sub| &sub.manager == resource).and_then(|sub| sub.pending.take());
                if let Some(number) = target {
                    // Same lock, shortcut-inhibition and grab policy as keyboard switching.
                    state.switch_workspace(number);
                }
                state.refresh_workspace_subscribers();
            }
            manager::Request::Stop => {
                state.workspace_subscribers.retain(|sub| &sub.manager != resource);
                resource.finished();
            }
            _ => {}
        }
    }
}

impl Dispatch<ExtWorkspaceGroupHandleV1, ()> for State {
    fn request(_: &mut Self, _: &Client, _: &ExtWorkspaceGroupHandleV1,
               _: group::Request, _: &(), _: &DisplayHandle, _: &mut DataInit<'_, Self>) {
        // Fixed workspace count; create is not advertised.
    }
}

impl Dispatch<ExtWorkspaceHandleV1, WorkspaceData> for State {
    fn request(state: &mut Self, _: &Client, resource: &ExtWorkspaceHandleV1,
               request: workspace::Request, data: &WorkspaceData, _: &DisplayHandle, _: &mut DataInit<'_, Self>) {
        if let Some(sub) = state.workspace_subscribers.iter_mut().find(|sub| sub.manager == data.manager) {
            match request {
                workspace::Request::Activate if sub.handles.iter().any(|(_, handle)| handle == resource) => {
                    sub.pending = Some(data.number);
                }
                workspace::Request::Destroy => {
                    // Destroy retires the client's proxy, not the numbered
                    // workspace. Keep the already received activation queued
                    // on its manager until commit (or manager stop).
                    sub.handles.retain(|(_, handle)| handle != resource);
                }
                _ => {}
            }
        }
    }
}
