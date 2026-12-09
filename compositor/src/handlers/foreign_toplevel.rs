// SPDX-License-Identifier: GPL-3.0-or-later
//! Trusted wlr-foreign-toplevel-management subscriptions and window controls.

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
struct Flags {
    maximized: bool,
    minimized: bool,
    activated: bool,
    fullscreen: bool,
}

fn encode_state_bytes(flags: Flags) -> Vec<u8> {
    [
        flags.maximized,
        flags.minimized,
        flags.activated,
        flags.fullscreen,
    ]
    .into_iter()
    .zip(0u32..)
    .filter(|(enabled, _)| *enabled)
    .flat_map(|(_, value)| value.to_le_bytes())
    .collect()
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct Snapshot<O> {
    title: String,
    app_id: String,
    flags: Flags,
    outputs: Vec<O>,
}

#[derive(Debug, Default, PartialEq, Eq)]
struct Changes {
    title: bool,
    app_id: bool,
    flags: bool,
    outputs: bool,
}

impl<O: PartialEq> Snapshot<O> {
    fn changes(&self, previous: Option<&Self>) -> Changes {
        let Some(previous) = previous else {
            return Changes {
                title: true,
                app_id: true,
                flags: true,
                outputs: true,
            };
        };
        Changes {
            title: self.title != previous.title,
            app_id: self.app_id != previous.app_id,
            flags: self.flags != previous.flags,
            outputs: self.outputs.len() != previous.outputs.len()
                || self
                    .outputs
                    .iter()
                    .any(|output| !previous.outputs.contains(output)),
        }
    }
}

use crate::state::State;
use smithay::{
    desktop::Window,
    output::Output,
    reexports::{
        wayland_protocols::xdg::shell::server::xdg_toplevel,
        wayland_protocols_wlr::foreign_toplevel::v1::server::{
            zwlr_foreign_toplevel_handle_v1::{self as handle, ZwlrForeignToplevelHandleV1},
            zwlr_foreign_toplevel_manager_v1::{self as manager, ZwlrForeignToplevelManagerV1},
        },
        wayland_server::{
            backend::ObjectId, protocol::wl_output::WlOutput, Client, DataInit, Dispatch,
            DisplayHandle, GlobalDispatch, New, Resource,
        },
    },
};
use std::collections::HashMap;

struct Entry {
    window: Window,
    handle: ZwlrForeignToplevelHandleV1,
    snapshot: Snapshot<WlOutput>,
}

struct Subscription {
    manager: ZwlrForeignToplevelManagerV1,
    handles: HashMap<ObjectId, Entry>,
    // A client's Destroy retires its handle, not the underlying window.
    // Remember it until unmap so refresh never reannounces that same lifetime.
    retired: Vec<Window>,
}

/// Per-compositor subscriptions; initialize this alongside the other protocol states.
#[derive(Default)]
pub struct WlrForeignToplevelState {
    subscribers: Vec<Subscription>,
}

/// Identifies the owning subscription; requests also match the exact handle resource.
pub struct HandleData {
    manager: ZwlrForeignToplevelManagerV1,
}

/// Publish version 3 to trusted clients only (see `GlobalDispatch::can_view`).
pub fn register(dh: &DisplayHandle) {
    dh.create_global::<State, ZwlrForeignToplevelManagerV1, _>(3, ());
}

struct WindowSnapshot {
    window: Window,
    title: String,
    app_id: String,
    flags: Flags,
    visible: bool,
}

impl WindowSnapshot {
    fn for_client(&self, outputs: &[WlOutput], version: u32) -> Snapshot<WlOutput> {
        let mut flags = self.flags;
        // Fullscreen was added in version 2, including its state enum entry.
        flags.fullscreen &= version >= 2;
        Snapshot {
            title: self.title.clone(),
            app_id: self.app_id.clone(),
            flags,
            outputs: if self.visible {
                outputs.to_vec()
            } else {
                Vec::new()
            },
        }
    }
}

fn send_changes(
    handle: &ZwlrForeignToplevelHandleV1,
    next: &Snapshot<WlOutput>,
    previous: Option<&Snapshot<WlOutput>>,
) {
    let changes = next.changes(previous);
    if changes == Changes::default() {
        return;
    }
    if changes.title {
        handle.title(next.title.clone());
    }
    if changes.app_id {
        handle.app_id(next.app_id.clone());
    }
    if changes.flags {
        handle.state(encode_state_bytes(next.flags));
    }
    if changes.outputs {
        if let Some(previous) = previous {
            for output in &previous.outputs {
                if output.is_alive() && !next.outputs.contains(output) {
                    handle.output_leave(output);
                }
            }
        }
        for output in &next.outputs {
            if previous.map_or(true, |old| !old.outputs.contains(output)) {
                handle.output_enter(output);
            }
        }
    }
    handle.done();
}

impl Subscription {
    fn refresh(&mut self, dh: &DisplayHandle, windows: &[WindowSnapshot], output: &Output) -> bool {
        if !self.manager.is_alive() {
            return false;
        }
        let Some(client) = self.manager.client() else {
            return false;
        };
        self.retired
            .retain(|window| windows.iter().any(|row| &row.window == window));
        self.handles.retain(|_, entry| {
            if !windows.iter().any(|row| row.window == entry.window) {
                if entry.handle.is_alive() {
                    entry.handle.closed();
                }
                return false;
            }
            if !entry.handle.is_alive() {
                self.retired.push(entry.window.clone());
                return false;
            }
            true
        });
        let outputs: Vec<_> = output
            .client_outputs(&client)
            .filter(Resource::is_alive)
            .collect();
        for row in windows {
            if self.retired.contains(&row.window) {
                continue;
            }
            let next = row.for_client(&outputs, self.manager.version());
            if let Some(entry) = self
                .handles
                .values_mut()
                .find(|entry| entry.window == row.window)
            {
                send_changes(&entry.handle, &next, Some(&entry.snapshot));
                entry.snapshot = next;
            } else {
                let Ok(handle) = client
                    .create_resource::<ZwlrForeignToplevelHandleV1, HandleData, State>(
                        dh,
                        self.manager.version(),
                        HandleData {
                            manager: self.manager.clone(),
                        },
                    )
                else {
                    // A partially initialized subscription must not remain live.
                    for entry in self.handles.values() {
                        if entry.handle.is_alive() {
                            entry.handle.closed();
                        }
                    }
                    self.manager.finished();
                    return false;
                };
                self.manager.toplevel(&handle);
                send_changes(&handle, &next, None);
                self.handles.insert(
                    handle.id(),
                    Entry {
                        window: row.window.clone(),
                        handle,
                        snapshot: next,
                    },
                );
            }
        }
        true
    }
}

impl State {
    /// Reconcile after window, focus, lock, workspace, output or committed XDG state changes.
    pub fn refresh_wlr_foreign_toplevels(&mut self) {
        let focused = self.focused_window();
        let windows: Vec<_> = self
            .stack
            .all_with_workspace()
            .map(|(window, _)| {
                let (title, app_id) = crate::shell::title_and_app_id(window);
                let flags = Flags {
                    maximized: window.toplevel().is_some_and(|toplevel| {
                        toplevel
                            .current_state()
                            .states
                            .contains(xdg_toplevel::State::Maximized)
                    }),
                    minimized: self.stack.is_minimized(window),
                    activated: !self.lock.is_locked() && focused.as_ref() == Some(window),
                    fullscreen: window.toplevel().is_some_and(|toplevel| {
                        toplevel
                            .current_state()
                            .states
                            .contains(xdg_toplevel::State::Fullscreen)
                    }),
                };
                WindowSnapshot {
                    window: window.clone(),
                    title,
                    app_id,
                    flags,
                    visible: self.stack.is_visible(window),
                }
            })
            .collect();
        self.wlr_foreign_toplevel
            .subscribers
            .retain_mut(|sub| sub.refresh(&self.display_handle, &windows, &self.output));
    }
}

impl GlobalDispatch<ZwlrForeignToplevelManagerV1, ()> for State {
    fn can_view(client: Client, _: &()) -> bool {
        crate::state::is_trusted(&client)
    }

    fn bind(
        state: &mut Self,
        _: &DisplayHandle,
        _: &Client,
        resource: New<ZwlrForeignToplevelManagerV1>,
        _: &(),
        init: &mut DataInit<'_, Self>,
    ) {
        let manager = init.init(resource, ());
        state.refresh_wlr_foreign_toplevels();
        if state.wlr_foreign_toplevel.subscribers.len() >= 32 {
            manager.finished();
            return;
        }
        state.wlr_foreign_toplevel.subscribers.push(Subscription {
            manager,
            handles: HashMap::new(),
            retired: Vec::new(),
        });
        state.refresh_wlr_foreign_toplevels();
    }
}

impl Dispatch<ZwlrForeignToplevelManagerV1, ()> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        resource: &ZwlrForeignToplevelManagerV1,
        request: manager::Request,
        _: &(),
        _: &DisplayHandle,
        _: &mut DataInit<'_, Self>,
    ) {
        if matches!(request, manager::Request::Stop) {
            state
                .wlr_foreign_toplevel
                .subscribers
                .retain(|sub| &sub.manager != resource);
            resource.finished();
        }
    }
}

impl Dispatch<ZwlrForeignToplevelHandleV1, HandleData> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        resource: &ZwlrForeignToplevelHandleV1,
        request: handle::Request,
        data: &HandleData,
        _: &DisplayHandle,
        _: &mut DataInit<'_, Self>,
    ) {
        // Destroy is object cleanup, including while locked; it never changes a window.
        if matches!(request, handle::Request::Destroy) {
            if let Some(sub) = state
                .wlr_foreign_toplevel
                .subscribers
                .iter_mut()
                .find(|sub| sub.manager == data.manager)
            {
                if let Some(entry) = sub.handles.remove(&resource.id()) {
                    sub.retired.push(entry.window);
                }
            }
            return;
        }
        if state.lock.is_locked() {
            return;
        }
        let window = state
            .wlr_foreign_toplevel
            .subscribers
            .iter()
            .find(|sub| sub.manager == data.manager && sub.manager.is_alive())
            .and_then(|sub| sub.handles.get(&resource.id()))
            .filter(|entry| &entry.handle == resource && state.stack.contains(&entry.window))
            .map(|entry| entry.window.clone());
        let Some(window) = window else {
            return;
        };
        match request {
            handle::Request::Activate { seat: _ } => state.activate_window(&window),
            handle::Request::SetMinimized => state.minimize(&window),
            handle::Request::UnsetMinimized => state.restore(&window),
            handle::Request::SetMaximized => state.set_maximized(&window, true),
            handle::Request::UnsetMaximized => state.set_maximized(&window, false),
            handle::Request::SetFullscreen { output: _ } => state.set_fullscreen(&window, true),
            handle::Request::UnsetFullscreen => state.set_fullscreen(&window, false),
            handle::Request::Close => {
                if let Some(toplevel) = window.toplevel() {
                    toplevel.send_close();
                }
            }
            handle::Request::SetRectangle { .. } => return,
            _ => return,
        }
        state.refresh_wlr_foreign_toplevels();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn state_array_has_little_endian_protocol_discriminants() {
        assert!(encode_state_bytes(Flags::default()).is_empty());
        for (flags, value) in [
            (
                Flags {
                    maximized: true,
                    ..Flags::default()
                },
                0u32,
            ),
            (
                Flags {
                    minimized: true,
                    ..Flags::default()
                },
                1,
            ),
            (
                Flags {
                    activated: true,
                    ..Flags::default()
                },
                2,
            ),
            (
                Flags {
                    fullscreen: true,
                    ..Flags::default()
                },
                3,
            ),
        ] {
            assert_eq!(encode_state_bytes(flags), value.to_le_bytes());
        }
        assert_eq!(
            encode_state_bytes(Flags {
                maximized: true,
                minimized: true,
                activated: true,
                fullscreen: true,
            }),
            vec![0, 0, 0, 0, 1, 0, 0, 0, 2, 0, 0, 0, 3, 0, 0, 0]
        );
    }

    fn snapshot() -> Snapshot<u32> {
        Snapshot {
            title: "Editor".into(),
            app_id: "editor".into(),
            flags: Flags::default(),
            outputs: vec![1, 2],
        }
    }

    #[test]
    fn initial_snapshot_publishes_every_property_and_unchanged_snapshot_is_silent() {
        let current = snapshot();
        assert_eq!(
            current.changes(None),
            Changes {
                title: true,
                app_id: true,
                flags: true,
                outputs: true
            }
        );
        assert_eq!(current.changes(Some(&current)), Changes::default());
    }

    #[test]
    fn snapshot_diff_is_selective_and_output_order_is_irrelevant() {
        let previous = snapshot();
        let mut next = previous.clone();
        next.title = "Updated".into();
        assert_eq!(
            next.changes(Some(&previous)),
            Changes {
                title: true,
                ..Changes::default()
            }
        );
        next = previous.clone();
        next.app_id = "new-app".into();
        assert_eq!(
            next.changes(Some(&previous)),
            Changes {
                app_id: true,
                ..Changes::default()
            }
        );
        next = previous.clone();
        next.flags.activated = true;
        assert_eq!(
            next.changes(Some(&previous)),
            Changes {
                flags: true,
                ..Changes::default()
            }
        );
        next = previous.clone();
        next.outputs.reverse();
        assert_eq!(next.changes(Some(&previous)), Changes::default());
        next.outputs = vec![2, 3];
        assert_eq!(
            next.changes(Some(&previous)),
            Changes {
                outputs: true,
                ..Changes::default()
            }
        );
    }
}
