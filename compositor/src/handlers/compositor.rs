// SPDX-License-Identifier: GPL-3.0-or-later
//! wl_compositor / wl_subcompositor / wl_shm and the per-commit dispatch.
//
// Adapted from Smithay's smallvil `handlers/compositor.rs` and anvil
// `shell/mod.rs` (MIT); see PROVENANCE.md.

use smithay::{
    backend::renderer::utils::on_commit_buffer_handler,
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

    fn destroyed(&mut self, surface: &WlSurface) {
        if matches!(&self.cursor_status, CursorImageStatus::Surface(cursor) if cursor == surface) {
            let status = CursorImageStatus::default_named();
            self.backend.update_cursor(&status);
            self.cursor_status = status;
            self.needs_redraw = true;
        }
        if self.dnd_icon.as_ref() == Some(surface) {
            self.dnd_icon = None;
            self.needs_redraw = true;
        }
        if self.lock_wl_surface() == Some(surface) {
            // Surface loss leaves the session locked with a black fallback.
            self.lock_surface = None;
            self.cancel_session_input();
            self.update_focus();
            self.refresh_workspace_pointer();
            self.needs_redraw = true;
        } else {
            self.cancel_touch_on_surface_destruction(surface);
            if self.lock_wl_surface().is_some_and(|root| self.surface_belongs_to_root(surface, root)) {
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
