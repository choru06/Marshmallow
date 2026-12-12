// SPDX-License-Identifier: GPL-3.0-or-later
//! ext-workspace-v1: one group of nine numbered workspaces per screen.
//! Each display shows its own workspace, so every mapped output gets a
//! group with its own active workspace. Workspace ids name the output
//! ("marshmallow:<output>:<number>") so they stay stable across sessions.
//! Only activation is supported. Requests take effect at manager.commit.

use smithay::{
    output::Output,
    reexports::{
        wayland_protocols::ext::workspace::v1::server::{
            ext_workspace_manager_v1::{self as manager, ExtWorkspaceManagerV1},
            ext_workspace_group_handle_v1::{self as group, ExtWorkspaceGroupHandleV1},
            ext_workspace_handle_v1::{self as workspace, ExtWorkspaceHandleV1},
        },
        wayland_server::{protocol::wl_output::WlOutput, Client, DataInit, Dispatch,
            DisplayHandle, GlobalDispatch, New, Resource},
    },
};
use crate::{state::State, wm::stack::{Screen, WORKSPACE_COUNT}};

const MAX_SUBSCRIBERS: usize = 32;

pub struct Subscription {
    manager: ExtWorkspaceManagerV1,
    groups: Vec<GroupSub>,
    pending: Option<(Screen, u8)>,
}

/// One screen's group as one client sees it.
struct GroupSub {
    screen: Screen,
    name: String,
    group: ExtWorkspaceGroupHandleV1,
    handles: Vec<(u8, ExtWorkspaceHandleV1)>,
    outputs: Vec<WlOutput>,
    active: u8,
}

pub struct WorkspaceData {
    manager: ExtWorkspaceManagerV1,
    screen: Screen,
    number: u8,
}

/// A screen that a mapped output shows, with the workspace it shows.
struct Shown {
    screen: Screen,
    name: String,
    outputs: Vec<Output>,
    active: u8,
}

fn flags(number: u8, active: u8) -> workspace::State {
    if number == active { workspace::State::Active } else { workspace::State::empty() }
}

/// Output names go into workspace ids, which clients parse. Connector
/// names ("eDP-1", "HDMI-A-1") pass; anything else gets no group.
fn valid_output_name(name: &str) -> bool {
    !name.is_empty() && name.len() <= 48
        && name.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.'))
}

fn workspace_id(output: &str, number: u8) -> String {
    format!("marshmallow:{output}:{number}")
}

fn announce(dh: &DisplayHandle, client: &Client, manager: &ExtWorkspaceManagerV1,
            shown: &Shown) -> Option<GroupSub> {
    let version = manager.version();
    let group = client.create_resource::<ExtWorkspaceGroupHandleV1, (), State>(dh, version, ()).ok()?;
    manager.workspace_group(&group);
    group.capabilities(group::GroupCapabilities::empty());
    let outputs: Vec<_> = shown.outputs.iter().flat_map(|output| output.client_outputs(client)).collect();
    for output in &outputs { group.output_enter(output); }
    let mut sub = GroupSub {
        screen: shown.screen,
        name: shown.name.clone(),
        group,
        handles: Vec::new(),
        outputs,
        active: shown.active,
    };
    for number in 1..=WORKSPACE_COUNT {
        let data = WorkspaceData { manager: manager.clone(), screen: shown.screen, number };
        let Ok(handle) = client.create_resource::<ExtWorkspaceHandleV1, WorkspaceData, State>(dh, version, data) else {
            sub.retire();
            return None;
        };
        manager.workspace(&handle);
        handle.id(workspace_id(&shown.name, number));
        handle.name(number.to_string());
        handle.coordinates(u32::from(number).to_ne_bytes().to_vec());
        handle.state(flags(number, shown.active));
        handle.capabilities(workspace::WorkspaceCapabilities::Activate);
        sub.group.workspace_enter(&handle);
        sub.handles.push((number, handle));
    }
    Some(sub)
}

impl GroupSub {
    fn matches(&self, shown: &Shown) -> bool {
        self.screen == shown.screen && self.name == shown.name
    }

    /// The screen's display left: its workspaces and then its group go.
    fn retire(&mut self) {
        for (_, handle) in self.handles.drain(..) {
            if handle.is_alive() {
                if self.group.is_alive() { self.group.workspace_leave(&handle); }
                handle.removed();
            }
        }
        if self.group.is_alive() { self.group.removed(); }
    }

    /// Bring outputs and the active workspace up to date. Returns whether
    /// anything was sent.
    fn update(&mut self, client: &Client, shown: &Shown) -> bool {
        let mut changed = false;
        self.handles.retain(|(_, handle)| handle.is_alive());
        if self.group.is_alive() {
            let current: Vec<_> = shown.outputs.iter().flat_map(|output| output.client_outputs(client)).collect();
            let group = &self.group;
            self.outputs.retain(|output| {
                let keep = output.is_alive() && current.contains(output);
                if !keep && output.is_alive() {
                    group.output_leave(output);
                    changed = true;
                }
                keep
            });
            for output in current {
                if !self.outputs.contains(&output) {
                    self.group.output_enter(&output);
                    self.outputs.push(output);
                    changed = true;
                }
            }
        }
        if shown.active != self.active {
            for (number, handle) in &self.handles {
                // Only the old and new active workspaces change state.
                // Keep the existing single done boundary across both.
                if *number == self.active || *number == shown.active {
                    handle.state(flags(*number, shown.active));
                }
            }
            self.active = shown.active;
            changed = true;
        }
        changed
    }
}

impl State {
    /// Every screen a mapped output shows, in output order. Outputs past the
    /// screen limit share a screen and so a group.
    fn shown_screens(&mut self) -> Vec<Shown> {
        let mut outputs: Vec<Output> = self.outputs()
            .filter(|output| self.space.output_geometry(output).is_some())
            .cloned()
            .collect();
        if outputs.is_empty() {
            // Nothing is mapped (for example while every display is off):
            // keep the primary output's group rather than none.
            outputs.push(self.output.clone());
        }
        let mut shown: Vec<Shown> = Vec::new();
        for output in outputs {
            let screen = self.screen_of_output(&output);
            if let Some(entry) = shown.iter_mut().find(|entry| entry.screen == screen) {
                entry.outputs.push(output);
                continue;
            }
            let name = output.name();
            if !valid_output_name(&name) { continue; }
            shown.push(Shown { screen, name, outputs: vec![output], active: self.stack.active_on(screen) });
        }
        shown
    }

    pub fn refresh_workspace_subscribers(&mut self) {
        if self.workspace_subscribers.is_empty() { return; }
        let shown = self.shown_screens();
        let dh = self.display_handle.clone();
        self.workspace_subscribers.retain_mut(|sub| {
            let Some(client) = sub.manager.client() else { return false; };
            if !sub.manager.is_alive() { return false; }
            let mut changed = false;
            sub.groups.retain_mut(|group| {
                let keep = shown.iter().any(|entry| group.matches(entry));
                if !keep {
                    group.retire();
                    changed = true;
                }
                keep
            });
            for entry in &shown {
                if let Some(group) = sub.groups.iter_mut().find(|group| group.matches(entry)) {
                    changed |= group.update(&client, entry);
                    continue;
                }
                let Some(group) = announce(&dh, &client, &sub.manager, entry) else {
                    sub.manager.finished();
                    return false;
                };
                sub.groups.push(group);
                changed = true;
            }
            if sub.pending.is_some_and(|(screen, _)| !sub.groups.iter().any(|group| group.screen == screen)) {
                sub.pending = None;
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
        if state.workspace_subscribers.len() >= MAX_SUBSCRIBERS {
            manager.finished();
            return;
        }
        let mut groups: Vec<GroupSub> = Vec::new();
        for entry in state.shown_screens() {
            let Some(group) = announce(dh, client, &manager, &entry) else {
                for group in &mut groups { group.retire(); }
                manager.finished();
                return;
            };
            groups.push(group);
        }
        manager.done();
        state.workspace_subscribers.push(Subscription { manager, groups, pending: None });
    }
}

impl Dispatch<ExtWorkspaceManagerV1, ()> for State {
    fn request(state: &mut Self, _: &Client, resource: &ExtWorkspaceManagerV1,
               request: manager::Request, _: &(), _: &DisplayHandle, _: &mut DataInit<'_, Self>) {
        match request {
            manager::Request::Commit => {
                let target = state.workspace_subscribers.iter_mut()
                    .find(|sub| &sub.manager == resource).and_then(|sub| sub.pending.take());
                if let Some((screen, number)) = target {
                    // Same lock, shortcut-inhibition and grab policy as keyboard
                    // switching; only that screen changes.
                    state.switch_workspace_on(screen, number);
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
    fn request(state: &mut Self, _: &Client, resource: &ExtWorkspaceGroupHandleV1,
               request: group::Request, _: &(), _: &DisplayHandle, _: &mut DataInit<'_, Self>) {
        // Fixed workspace count; create is not advertised.
        if let group::Request::Destroy = request {
            for sub in &mut state.workspace_subscribers {
                sub.groups.retain(|group| &group.group != resource);
            }
        }
    }
}

impl Dispatch<ExtWorkspaceHandleV1, WorkspaceData> for State {
    fn request(state: &mut Self, _: &Client, resource: &ExtWorkspaceHandleV1,
               request: workspace::Request, data: &WorkspaceData, _: &DisplayHandle, _: &mut DataInit<'_, Self>) {
        if let Some(sub) = state.workspace_subscribers.iter_mut().find(|sub| sub.manager == data.manager) {
            match request {
                workspace::Request::Activate if sub.groups.iter()
                    .any(|group| group.handles.iter().any(|(_, handle)| handle == resource)) => {
                    sub.pending = Some((data.screen, data.number));
                }
                workspace::Request::Destroy => {
                    // Destroy retires the client's proxy, not the numbered
                    // workspace. Keep the already received activation queued
                    // on its manager until commit (or manager stop).
                    for group in &mut sub.groups {
                        group.handles.retain(|(_, handle)| handle != resource);
                    }
                }
                _ => {}
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn workspace_ids_name_the_output() {
        assert_eq!(workspace_id("eDP-1", 3), "marshmallow:eDP-1:3");
        for name in ["eDP-1", "HDMI-A-1", "DP-2", "HEADLESS-1", "winit", "pointer.test_1"] {
            assert!(valid_output_name(name), "{name}");
        }
        let long = "x".repeat(49);
        for name in ["", "DP 1", "DP:1", "DP-1\n", long.as_str()] {
            assert!(!valid_output_name(name), "{name:?}");
        }
    }
}
