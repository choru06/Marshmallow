// SPDX-License-Identifier: GPL-3.0-or-later
//! wl_compositor / wl_subcompositor / wl_shm and the per-commit dispatch.
//
// Adapted from Smithay's smallvil `handlers/compositor.rs` and anvil
// `shell/mod.rs` (MIT); see PROVENANCE.md.

use smithay::{
    backend::{allocator::dmabuf::Dmabuf, renderer::utils::on_commit_buffer_handler},
    delegate_compositor, delegate_shm,
    input::pointer::CursorImageStatus,
    reexports::{
        calloop::Interest,
        wayland_server::{
            protocol::{wl_buffer, wl_surface::WlSurface},
            Client, Resource,
        },
    },
    wayland::{
        buffer::BufferHandler,
        compositor::{
            add_blocker, add_pre_commit_hook, get_parent, is_sync_subsurface, with_states,
            BufferAssignment, CompositorClientState, CompositorHandler, CompositorState,
            SurfaceAttributes,
        },
        dmabuf::get_dmabuf,
        drm_syncobj::DrmSyncobjCachedState,
        shm::{ShmHandler, ShmState},
    },
};

use crate::state::{ClientState, State};

impl State {
    pub(crate) fn cancel_lost_lock_input(&mut self) {
        self.cancel_session_input();
        // The seat was explicitly cleared. Restore its focus even if the
        // surviving lock surface is still the cached WM target.
        self.focus = None;
    }

    pub(super) fn retire_lock_surface(&mut self, root: &WlSurface) -> bool {
        if self.lock_surface.as_ref().is_some_and(|lock| lock.wl_surface() == root) {
            self.lock_surface = None;
            self.primary_dirty = true;
        } else if let Some(extra) = self.extra_outputs.iter_mut()
            .find(|extra| extra.lock_surface.as_ref().is_some_and(|lock| lock.wl_surface() == root))
        {
            extra.lock_surface = None;
            extra.dirty = true;
        } else {
            return false;
        }
        self.cancel_lost_lock_input();
        self.update_focus();
        self.refresh_workspace_pointer();
        self.needs_redraw = true;
        true
    }
}

#[cfg(test)]
mod multi_output_tests {
    use crate::{backend::headless, test_support::TestServer};
    use smithay::input::pointer::CursorImageStatus;

    #[test]
    fn destroying_secondary_lock_surface_cancels_input_without_losing_primary() {
        let mut server = TestServer::new();
        let mut locker = server.connect();
        let primary_output = locker.data.output.clone().unwrap();
        let outputs = headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)])
            .expect("second output");
        server.state.add_extra_outputs(outputs);
        server.roundtrip(&mut locker);
        let secondary_output = locker.data.output.clone().unwrap();
        let qh = locker.queue.handle();
        let lock = locker.data.lock_manager.as_ref().unwrap().lock(&qh, ());
        server.roundtrip(&mut locker);
        let primary = locker.data.compositor.as_ref().unwrap().create_surface(&qh, ());
        let primary_role = lock.get_lock_surface(&primary, &primary_output, &qh, ());
        let secondary = locker.data.compositor.as_ref().unwrap().create_surface(&qh, ());
        let secondary_role = lock.get_lock_surface(&secondary, &secondary_output, &qh, ());
        server.roundtrip(&mut locker);
        let server_primary = server.surface(&locker, &primary);
        assert!(server.state.extra_outputs[0].lock_surface.is_some());
        server.state.cursor_status = CursorImageStatus::Surface(server_primary.clone());

        secondary_role.destroy();
        secondary.destroy();
        server.roundtrip(&mut locker);
        assert!(server.state.lock.is_locked());
        assert_eq!(server.state.lock_surface.as_ref().map(|surface| surface.wl_surface()), Some(&server_primary));
        assert!(server.state.extra_outputs[0].lock_surface.is_none());
        assert!(matches!(server.state.cursor_status, CursorImageStatus::Named(_)));
        drop(primary_role);
    }
}

/// Event-source callback that releases the client's blocked commits. `M`
/// is the source's metadata: `Dmabuf` for implicit fences, `()` for syncobj.
fn clear_blocker<M>(client: Client) -> impl FnMut((), &mut M, &mut State) -> std::io::Result<()> {
    move |_, _, state| {
        let dh = state.display_handle.clone();
        state.client_compositor_state(&client).blocker_cleared(state, &dh);
        Ok(())
    }
}

/// Returned for clients inserted without [`ClientState`]; never expected in
/// practice because every insertion path attaches one.
static FALLBACK_CLIENT_STATE: std::sync::OnceLock<CompositorClientState> = std::sync::OnceLock::new();

impl CompositorHandler for State {
    fn compositor_state(&mut self) -> &mut CompositorState {
        &mut self.compositor_state
    }

    fn client_compositor_state<'a>(&self, client: &'a Client) -> &'a CompositorClientState {
        match client.get_data::<ClientState>() {
            Some(state) => &state.compositor_state,
            None => FALLBACK_CLIENT_STATE.get_or_init(CompositorClientState::default),
        }
    }

    fn new_surface(&mut self, surface: &WlSurface) {
        // Wait for dmabuf contents to be ready before applying a commit, so a
        // slow GPU client cannot make us sample an unfinished buffer. With
        // explicit sync the commit's acquire point is the readiness signal;
        // otherwise the dmabuf's implicit fences are.
        add_pre_commit_hook::<Self, _>(surface, |state, _dh, surface| {
            state.watch_timed_commit(surface);
            let (dmabuf, acquire_point) = with_states(surface, |data| {
                let acquire_point = data
                    .cached_state
                    .get::<DrmSyncobjCachedState>()
                    .pending()
                    .acquire_point
                    .clone();
                let dmabuf = data.cached_state
                    .get::<SurfaceAttributes>()
                    .pending()
                    .buffer
                    .as_ref()
                    .and_then(|assignment| match assignment {
                        BufferAssignment::NewBuffer(buffer) => get_dmabuf(buffer).cloned().ok(),
                        BufferAssignment::Removed => None,
                    });
                (dmabuf, acquire_point)
            });
            // Smithay rejects sync points on a non-dmabuf buffer with a
            // protocol error, so only dmabuf commits need a blocker.
            let Some(dmabuf) = dmabuf else {
                return;
            };
            let Some(client) = surface.client() else {
                return;
            };
            // An explicit acquire point replaces the implicit fence: drivers
            // without implicit sync (NVIDIA's) leave the dmabuf fences empty.
            if let Some(point) = acquire_point {
                match point.generate_blocker() {
                    Ok((blocker, source)) => {
                        if state.loop_handle.insert_source(source, clear_blocker::<()>(client.clone())).is_ok() {
                            add_blocker(surface, blocker);
                            return;
                        }
                    }
                    // Fall back to the implicit fence below rather than
                    // applying the commit unguarded.
                    Err(err) => tracing::warn!(%err, "cannot wait on syncobj acquire point"),
                }
            }
            let Ok((blocker, source)) = dmabuf.generate_blocker(Interest::READ) else {
                return;
            };
            if state.loop_handle.insert_source(source, clear_blocker::<Dmabuf>(client)).is_ok() {
                add_blocker(surface, blocker);
            }
        });
    }

    fn commit(&mut self, surface: &WlSurface) {
        // Read the assignment without consuming it. On a root null commit,
        // copy the previous renderer-owned content before Smithay clears it.
        let removing = with_states(surface, |data| {
            matches!(data.cached_state.get::<SurfaceAttributes>().current().buffer.as_ref(), Some(BufferAssignment::Removed))
        });
        let snapshot_window = removing.then(|| self.window_for_surface(surface)).flatten();
        if let Some(window) = snapshot_window {
            self.prepare_close_snapshot(&window);
        } else if self.prepared_close.is_some() {
            // A newer client commit, including a subsurface detach, makes
            // an explicit close capture stale.
            let mut root = surface.clone();
            while let Some(parent) = get_parent(&root) { root = parent; }
            self.discard_prepared_close(&root);
        }
        on_commit_buffer_handler::<Self>(surface);
        if !is_sync_subsurface(surface) {
            let mut root = surface.clone();
            while let Some(parent) = get_parent(&root) {
                root = parent;
            }
            if let Some(window) = self.window_for_surface(&root) {
                window.on_commit();
            }
        }
        self.popups.commit(surface);
        self.handle_xdg_commit(surface);
        self.handle_layer_commit(surface);
        self.handle_resize_commit(surface);
        self.watch_fifo_barrier(surface);
        if self.lock.is_locked() && self.lock_surfaces_by_output().any(|(_, root)| root == surface) {
            self.update_focus();
            self.refresh_workspace_pointer();
        }
        self.needs_redraw = true;
    }

    fn destroyed(&mut self, surface: &WlSurface) {
        if matches!(&self.cursor_status, CursorImageStatus::Surface(cursor) if cursor == surface) {
            let status = CursorImageStatus::default_named();
            self.cursor_status = status;
            self.update_pointer_cursor();
            self.needs_redraw = true;
        }
        if self.dnd_icon.as_ref() == Some(surface) {
            self.dnd_icon = None;
            self.needs_redraw = true;
        }
        // Compare stored roots directly: a wl_surface can already be dead when
        // this callback runs, and lock_wl_surface filters dead resources.
        if !self.retire_lock_surface(surface) {
            self.cancel_touch_on_surface_destruction(surface);
            let lock_roots = self.lock_surface.as_ref().into_iter()
                .chain(self.extra_outputs.iter().filter_map(|extra| extra.lock_surface.as_ref()));
            if lock_roots.map(|lock| lock.wl_surface())
                .any(|root| self.surface_belongs_to_root(surface, root)) {
                self.needs_redraw = true;
            }
        }
        // Smithay detaches subsurfaces after this callback. Layer cleanup must
        // still be able to recognize descendants when it cancels their grabs.
        self.remove_layer_surface(surface);
    }
}
delegate_compositor!(State);

impl BufferHandler for State {
    fn buffer_destroyed(&mut self, _buffer: &wl_buffer::WlBuffer) {}
}

impl ShmHandler for State {
    fn shm_state(&self) -> &ShmState {
        &self.shm_state
    }
}
delegate_shm!(State);
