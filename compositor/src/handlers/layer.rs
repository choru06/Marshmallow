// SPDX-License-Identifier: GPL-3.0-or-later
//! wlr-layer-shell: the Marshmallow bar, dock, sheets and wallpaper.
//
// Commit handling adapted from Smithay's anvil `shell/mod.rs` (MIT); see
// PROVENANCE.md.

use smithay::{
    delegate_layer_shell,
    desktop::{layer_map_for_output, LayerSurface, PopupKind, WindowSurfaceType},
    output::Output,
    reexports::wayland_server::protocol::{wl_output::WlOutput, wl_surface::WlSurface},
    wayland::{
        compositor::with_states,
        shell::{
            wlr_layer::{Layer, LayerSurface as WlrLayerSurface, LayerSurfaceData, WlrLayerShellHandler, WlrLayerShellState},
            xdg::PopupSurface,
        },
    },
};
use tracing::{debug, warn};

use crate::state::State;

impl WlrLayerShellHandler for State {
    fn shell_state(&mut self) -> &mut WlrLayerShellState {
        &mut self.layer_shell_state
    }

    fn new_layer_surface(
        &mut self,
        surface: WlrLayerSurface,
        wl_output: Option<WlOutput>,
        layer: Layer,
        namespace: String,
    ) {
        let output = wl_output
            .as_ref()
            .and_then(Output::from_resource)
            .unwrap_or_else(|| self.output.clone());
        debug!(namespace, ?layer, "new layer surface");
        let mut map = layer_map_for_output(&output);
        if let Err(err) = map.map_layer(&LayerSurface::new(surface, namespace)) {
            warn!(%err, "cannot map layer surface");
        }
    }

    fn new_popup(&mut self, _parent: WlrLayerSurface, popup: PopupSurface) {
        if let Err(err) = self.popups.track_popup(PopupKind::Xdg(popup)) {
            warn!(%err, "cannot track layer popup");
        }
    }

    fn layer_destroyed(&mut self, surface: WlrLayerSurface) {
        for output in self.outputs() {
            let mut map = layer_map_for_output(output);
            let layer = map
                .layers()
                .find(|layer| layer.layer_surface() == &surface)
                .cloned();
            if let Some(layer) = layer {
                map.unmap_layer(&layer);
            }
        }
        if self.requested_layer.as_ref() == Some(surface.wl_surface()) {
            self.requested_layer = None;
        }
        self.layers_changed();
    }
}
delegate_layer_shell!(State);

impl State {
    pub fn handle_layer_commit(&mut self, surface: &WlSurface) {
        let is_layer = self.outputs().any(|output| {
            let mut map = layer_map_for_output(output);
            let Some(layer) = map
                .layer_for_surface(surface, WindowSurfaceType::TOPLEVEL)
                .cloned()
            else {
                return false;
            };
            // Re-arranging also sends any configure caused by size/anchor changes.
            map.arrange();
            let initial_configure_sent = with_states(surface, |states| {
                states
                    .data_map
                    .get::<LayerSurfaceData>()
                    .and_then(|data| data.lock().ok().map(|data| data.initial_configure_sent))
                    .unwrap_or(true)
            });
            if !initial_configure_sent {
                layer.layer_surface().send_configure();
            }
            true
        });
        if is_layer {
            self.layers_changed();
        }
    }
}
