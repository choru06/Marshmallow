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

use crate::{state::State, wm::geometry::ViewportClip};
use smithay::{
    desktop::Window,
    output::Output,
    utils::{Logical, Rectangle},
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
    outputs: Vec<Output>,
}

// Positive-area overlap in widened coordinates. A shared boundary alone
// never makes a window visible on the neighbouring output.
fn overlaps_visible_area(
    bounds: Rectangle<i32, Logical>,
    clip: ViewportClip,
    output: Rectangle<i32, Logical>,
) -> bool {
    let axes = |rect: Rectangle<i32, Logical>| {
        let x = i64::from(rect.loc.x);
        let y = i64::from(rect.loc.y);
        (x, y, x + i64::from(rect.size.w), y + i64::from(rect.size.h))
    };
    let (mut l, mut t, mut r, mut b) = axes(bounds);
    let (ol, ot, or, ob) = axes(output);
    l = l.max(ol); t = t.max(ot); r = r.min(or); b = b.min(ob);
    match clip {
        ViewportClip::Hidden => return false,
        ViewportClip::Unrestricted => {}
        ViewportClip::Cell(cell) => {
            let (cl, ct, cr, cb) = axes(cell);
            l = l.max(cl); t = t.max(ct); r = r.min(cr); b = b.min(cb);
        }
    }
    r > l && b > t
}

fn window_outputs(state: &State, window: &Window, usable: Rectangle<i32, Logical>) -> Vec<Output> {
    if !state.stack.is_visible(window) { return Vec::new(); }
    let Some(bounds) = state.space.element_bbox(window) else { return Vec::new(); };
    // Advertise committed placement rather than transient Overview thumbnails,
    // fades or viewport slide offsets. Parked viewport cells are clipped.
    let clip = crate::shell::viewport_clip(window, usable, 0);
    if clip == ViewportClip::Hidden { return Vec::new(); }
    state.outputs().filter(|output| state.space.output_geometry(output)
        .is_some_and(|geometry| overlaps_visible_area(bounds, clip, geometry)))
        .cloned().collect()
}

impl WindowSnapshot {
    fn for_client(&self, client: &Client, version: u32) -> Snapshot<WlOutput> {
        let mut flags = self.flags;
        // Fullscreen was added in version 2, including its state enum entry.
        flags.fullscreen &= version >= 2;
        Snapshot {
            title: self.title.clone(),
            app_id: self.app_id.clone(),
            flags,
            // Each subscriber may bind a different subset of output resources.
            outputs: self.outputs.iter().flat_map(|output| output.client_outputs(client))
                .filter(Resource::is_alive).collect(),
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
    fn refresh(&mut self, dh: &DisplayHandle, windows: &[WindowSnapshot]) -> bool {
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
        for row in windows {
            if self.retired.contains(&row.window) {
                continue;
            }
            let next = row.for_client(&client, self.manager.version());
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
        if self.wlr_foreign_toplevel.subscribers.is_empty() { return; }
        let focused = self.focused_window();
        let usable = self.usable_area();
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
                    outputs: window_outputs(self, window, usable),
                }
            })
            .collect();
        self.wlr_foreign_toplevel
            .subscribers
            .retain_mut(|sub| sub.refresh(&self.display_handle, &windows));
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
            handle::Request::SetFullscreen { output } => {
                let output = output.as_ref().and_then(smithay::output::Output::from_resource);
                state.set_fullscreen_on(&window, true, output.as_ref());
            }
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
    fn output_membership_intersects_bounds_clip_and_output() {
        let rect = |x, y, w, h| Rectangle::new((x,y).into(), (w,h).into());
        let bounds = rect(750, 10, 100, 80);
        let primary = rect(0, 0, 800, 600);
        let secondary = rect(800, 0, 640, 480);
        assert!(overlaps_visible_area(bounds, ViewportClip::Unrestricted, primary));
        assert!(overlaps_visible_area(bounds, ViewportClip::Unrestricted, secondary));
        assert!(!overlaps_visible_area(bounds, ViewportClip::Hidden, primary));
        let clip = ViewportClip::Cell(rect(0, 0, 800, 600));
        assert!(overlaps_visible_area(bounds, clip, primary));
        assert!(!overlaps_visible_area(bounds, clip, secondary));
        assert!(!overlaps_visible_area(rect(800, 10, 100, 80), ViewportClip::Unrestricted, primary));
        assert!(!overlaps_visible_area(rect(799, 10, 0, 80), ViewportClip::Unrestricted, primary));
        assert!(overlaps_visible_area(rect(-100, -20, 120, 40), ViewportClip::Unrestricted, primary));
        assert!(overlaps_visible_area(rect(i32::MAX - 5, 0, 20, 10), ViewportClip::Unrestricted,
            rect(i32::MAX - 2, 0, 10, 10)));
    }

    #[test]
    fn mapped_window_membership_follows_secondary_and_shared_edge() {
        use crate::{backend::headless, test_support::TestServer};
        let mut server = TestServer::new();
        let extra = headless::virtual_outputs(&server.state.output, &[((640,480),60_000)]).unwrap();
        server.state.add_extra_outputs(extra);
        let mut client = server.connect();
        let window = server.window(&mut client, 100, 80);
        let primary = server.state.output.clone();
        let secondary = server.state.extra_outputs[0].output.clone();
        let right = server.state.space.output_geometry(&secondary).unwrap().loc.x;
        let outputs = |state: &State| window_outputs(state, &window.window, state.usable_area());
        for (x, expected) in [(100, vec![primary.clone()]),
            (right-50, vec![primary.clone(), secondary.clone()]),
            (right, vec![secondary.clone()]), (right+640, vec![])] {
            server.state.space.map_element(window.window.clone(), (x,40), false);
            assert_eq!(outputs(&server.state), expected);
        }
        server.state.space.map_element(window.window.clone(), (right,40), false);
        server.state.minimize(&window.window);
        assert!(outputs(&server.state).is_empty());
    }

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
