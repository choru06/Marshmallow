// SPDX-License-Identifier: GPL-3.0-or-later
//! wl_compositor / wl_subcompositor / wl_shm and the per-commit dispatch.
//
// Adapted from Smithay's smallvil `handlers/compositor.rs` and anvil
// `shell/mod.rs` (MIT); see PROVENANCE.md.

use smithay::{
    backend::renderer::utils::on_commit_buffer_handler,
    delegate_compositor, delegate_shm,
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
        shm::{ShmHandler, ShmState},
    },
};

use crate::state::{ClientState, State};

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
        // slow GPU client cannot make us sample an unfinished buffer.
        add_pre_commit_hook::<Self, _>(surface, |state, _dh, surface| {
            let dmabuf = with_states(surface, |data| {
                data.cached_state
                    .get::<SurfaceAttributes>()
                    .pending()
                    .buffer
                    .as_ref()
                    .and_then(|assignment| match assignment {
                        BufferAssignment::NewBuffer(buffer) => get_dmabuf(buffer).cloned().ok(),
                        BufferAssignment::Removed => None,
                    })
            });
            let Some(dmabuf) = dmabuf else {
                return;
            };
            let Ok((blocker, source)) = dmabuf.generate_blocker(Interest::READ) else {
                return;
            };
            let Some(client) = surface.client() else {
                return;
            };
            let inserted = state.loop_handle.insert_source(source, move |_, _, state| {
                let dh = state.display_handle.clone();
                state
                    .client_compositor_state(&client)
                    .blocker_cleared(state, &dh);
                Ok(())
            });
            if inserted.is_ok() {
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
        self.needs_redraw = true;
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
