// SPDX-License-Identifier: GPL-3.0-or-later
//! wlr-layer-shell: configure, map and unmap the bar, dock, sheets and wallpaper.
//!
//! Only layers with committed buffers enter Smithay's LayerMap. A configured
//! but invisible layer must not reserve desktop space or receive input.
//
// Handler wiring originated in Smithay's anvil `shell/mod.rs` (MIT); see
// PROVENANCE.md. Mapping lifecycle policy is implemented locally.

use smithay::{
    backend::renderer::utils::with_renderer_surface_state,
    delegate_layer_shell,
    desktop::{layer_map_for_output, LayerSurface, PopupManager},
    output::Output,
    reexports::{
        wayland_protocols_wlr::layer_shell::v1::server::zwlr_layer_surface_v1,
        wayland_server::{protocol::{wl_output::WlOutput, wl_surface::WlSurface}, Resource},
    },
    utils::{IsAlive, Logical, Serial, Size, SERIAL_COUNTER},
    wayland::{
        compositor::{with_states, BufferAssignment, SurfaceAttributes},
        shell::{
            wlr_layer::{
                Anchor, ExclusiveZone, KeyboardInteractivity, Layer, LayerSurface as WlrLayerSurface,
                LayerSurfaceCachedState, LayerSurfaceConfigure, LayerSurfaceData,
                WlrLayerShellHandler, WlrLayerShellState,
            },
            xdg::PopupSurface,
        },
    },
};
use tracing::{debug, warn};

use crate::state::State;

/// A layer protocol object outlives its mapped buffer and its configure epoch.
pub(crate) struct LayerEntry {
    pub(super) surface: LayerSurface,
    pub(super) output: Output,
    initial_layer: Layer,
    mapped: bool,
    /// Earliest configure that can authorize a buffer in this mapping epoch.
    first_configure: Option<Serial>,
    /// The client named this output. Such a surface stays with its output;
    /// one that named none follows the layout when its output goes away.
    named_output: bool,
    /// Name of the output this surface was moved off, while it is away.
    home: Option<String>,
}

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
        // A surface that names no output opens where the user is working,
        // as the protocol suggests, not always on the primary output.
        let output = wl_output.as_ref().and_then(Output::from_resource)
            .unwrap_or_else(|| self.focused_output());
        if has_buffer(surface.wl_surface()) || has_pending_buffer(surface.wl_surface()) {
            surface.shell_surface().post_error(
                zwlr_layer_surface_v1::Error::InvalidSurfaceState,
                "a layer surface must be created without a buffer",
            );
            return;
        }
        debug!(namespace, ?layer, "new unmapped layer surface");
        self.layer_surfaces.push(LayerEntry {
            surface: LayerSurface::new(surface, namespace),
            output,
            initial_layer: layer,
            mapped: false,
            first_configure: None,
            named_output: wl_output.is_some(),
            home: None,
        });
    }

    fn new_popup(&mut self, _parent: WlrLayerSurface, popup: PopupSurface) {
        // xdg-shell already registered this parentless popup. PopupManager's
        // commit hook attaches it after this request supplies the layer parent.
        self.unconstrain_popup(&popup);
    }

    fn ack_configure(&mut self, surface: WlSurface, configure: LayerSurfaceConfigure) {
        let Some(entry) = self.layer_surfaces.iter().find(|entry| entry.surface.wl_surface() == &surface) else {
            return;
        };
        // Smithay 0.7 retains pending configure serials after a null-buffer
        // unmap. Its accepted serial must also belong to our current epoch.
        if !entry.first_configure.is_some_and(|first| configure.serial.is_no_older_than(&first)) {
            entry.surface.layer_surface().shell_surface().post_error(
                zwlr_layer_surface_v1::Error::InvalidSurfaceState,
                "configure belongs to an unmapped layer surface",
            );
        }
    }

    fn layer_destroyed(&mut self, surface: WlrLayerSurface) {
        self.remove_layer_surface(surface.wl_surface());
    }
}
delegate_layer_shell!(State);

impl State {
    pub fn handle_layer_commit(&mut self, surface: &WlSurface) {
        let Some(index) = self.layer_surfaces.iter().position(|entry| entry.surface.wl_surface() == surface) else {
            return;
        };
        let layer = self.layer_surfaces[index].surface.clone();
        let output = self.layer_surfaces[index].output.clone();
        let buffered = has_buffer(surface);

        if !buffered && self.layer_surfaces[index].mapped {
            self.layer_surfaces[index].mapped = false;
            self.layer_surfaces[index].first_configure = None;
            layer_map_for_output(&output).unmap_layer(&layer);
            self.release_layer_input(surface);
            reset_layer_state(surface, self.layer_surfaces[index].initial_layer);
            self.layers_changed();
            self.refresh_workspace_pointer();
            return;
        }

        if !buffered {
            // Arrange only the pending layer's configure size. Temporarily
            // mapping it would also resize other layers and maximized windows.
            let cached = layer.cached_state();
            let bounds = if cached.exclusive_zone == ExclusiveZone::DontCare {
                self.space.output_geometry(&output).unwrap_or_default().size
            } else {
                layer_map_for_output(&output).non_exclusive_zone().size
            };
            if cached.size.w < 0 || cached.size.h < 0 {
                layer.layer_surface().shell_surface().post_error(
                    zwlr_layer_surface_v1::Error::InvalidSize,
                    "layer dimensions exceed the supported coordinate range",
                );
                return;
            }
            layer.layer_surface().with_pending_state(|state| {
                state.size = Some(unmapped_configure_size(bounds, &cached));
            });
            let serial = layer.layer_surface().send_pending_configure();
            if self.layer_surfaces[index].first_configure.is_none() {
                self.layer_surfaces[index].first_configure = serial;
            }
            return;
        }

        let first = self.layer_surfaces[index].first_configure;
        let valid_ack = with_states(surface, |states| {
            states.data_map.get::<LayerSurfaceData>().and_then(|data| data.lock().ok())
                .is_some_and(|data| data.configured && first.zip(data.configure_serial)
                    .is_some_and(|(first, ack)| ack.is_no_older_than(&first)))
        });
        if !valid_ack {
            layer.layer_surface().shell_surface().post_error(
                zwlr_layer_surface_v1::Error::InvalidSurfaceState,
                "a layer buffer requires an acknowledged configure from the current mapping",
            );
            return;
        }
        {
            let mut map = layer_map_for_output(&output);
            if self.layer_surfaces[index].mapped {
                map.arrange();
            } else if let Err(err) = map.map_layer(&layer) {
                warn!(%err, "cannot map layer surface");
                return;
            } else {
                self.layer_surfaces[index].mapped = true;
            }
        }
        if layer.cached_state().keyboard_interactivity == KeyboardInteractivity::None
            && self.requested_layer.as_ref() == Some(surface)
        {
            self.requested_layer = None;
        }
        self.layers_changed();
        self.refresh_workspace_pointer();
    }

    /// `from` left the layout: surfaces that named no output move to `to`
    /// and remember where they came from. Surfaces that named `from` stay
    /// with it and are hidden while it is away.
    pub(crate) fn move_layer_surfaces(&mut self, from: &Output, to: &Output) {
        if from == to { return; }
        let mut moved = false;
        for entry in self.layer_surfaces.iter_mut().filter(|entry| entry.output == *from && !entry.named_output) {
            if move_layer_entry(entry, to) {
                if entry.home.is_none() { entry.home = Some(from.name()); }
                moved = true;
            }
        }
        if moved { self.layers_changed(); }
    }

    /// `output` joined the layout again: surfaces that were moved off it
    /// go back.
    pub(crate) fn return_layer_surfaces(&mut self, output: &Output) {
        let name = output.name();
        let mut moved = false;
        for entry in self.layer_surfaces.iter_mut().filter(|entry| entry.home.as_deref() == Some(name.as_str())) {
            entry.home = None;
            if entry.output != *output && move_layer_entry(entry, output) {
                moved = true;
            }
        }
        if moved { self.layers_changed(); }
    }

    /// Covers wl_surface destruction even while its layer protocol object lives.
    pub(crate) fn remove_layer_surface(&mut self, surface: &WlSurface) {
        let Some(index) = self.layer_surfaces.iter().position(|entry| entry.surface.wl_surface() == surface) else {
            return;
        };
        let entry = self.layer_surfaces.remove(index);
        if entry.mapped {
            layer_map_for_output(&entry.output).unmap_layer(&entry.surface);
        }
        self.release_layer_input(surface);
        self.layers_changed();
        self.refresh_workspace_pointer();
    }

    /// Fallback cleanup for a disconnected client; no allocation on live frames.
    pub(crate) fn refresh_layer_surfaces(&mut self) {
        if !self.layer_surfaces.iter().any(|entry| !entry.surface.alive()) {
            return;
        }
        let dead: Vec<_> = self.layer_surfaces.iter().filter(|entry| !entry.surface.alive())
            .map(|entry| entry.surface.wl_surface().clone()).collect();
        for surface in dead {
            self.remove_layer_surface(&surface);
        }
    }

    fn release_layer_input(&mut self, surface: &WlSurface) {
        if self.requested_layer.as_ref() == Some(surface) {
            self.requested_layer = None;
        }
        // A popup grab may keep the keyboard focused even after its parent
        // leaves the layer map. Release only grabs rooted in this layer.
        if let Some(keyboard) = self.seat.get_keyboard() {
            let owns_grab = keyboard.grab_start_data().and_then(|start| start.focus)
                .is_some_and(|focus| self.surface_belongs_to_root(&focus, surface));
            let owns_focus = keyboard.current_focus()
                .is_some_and(|focus| self.surface_belongs_to_root(&focus, surface));
            if owns_grab {
                keyboard.unset_grab(self);
            }
            if owns_focus {
                keyboard.set_focus(self, None, SERIAL_COUNTER.next_serial());
                self.focus = None;
            }
        }
        if let Some(pointer) = self.seat.get_pointer() {
            let owned_start = pointer.grab_start_data().filter(|start| start.focus.as_ref()
                .is_some_and(|(focus, _)| self.surface_belongs_to_root(focus, surface)));
            if let Some(start) = owned_start {
                let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
                self.drain_pointer_grab(start, SERIAL_COUNTER.next_serial(), time);
            }
        }
        self.cancel_touch_on_hidden_root(surface);
        let popups: Vec<_> = PopupManager::popups_for_surface(surface).collect();
        for (popup, _) in popups {
            let _ = PopupManager::dismiss_popup(surface, &popup);
        }
    }
}

/// Put one layer surface on another output's layer map. A mapped surface
/// is mapped there right away; arranging it sends the new size.
/// Returns false, leaving the surface where it was, when it cannot move.
fn move_layer_entry(entry: &mut LayerEntry, to: &Output) -> bool {
    if entry.mapped {
        layer_map_for_output(&entry.output).unmap_layer(&entry.surface);
        if let Err(err) = layer_map_for_output(to).map_layer(&entry.surface) {
            warn!(%err, "cannot move layer surface to another output");
            if let Err(err) = layer_map_for_output(&entry.output).map_layer(&entry.surface) {
                warn!(%err, "cannot put layer surface back on its output");
            }
            return false;
        }
    }
    entry.output = to.clone();
    true
}

fn has_buffer(surface: &WlSurface) -> bool {
    with_renderer_surface_state(surface, |state| state.buffer().is_some()).unwrap_or(false)
}

fn has_pending_buffer(surface: &WlSurface) -> bool {
    with_states(surface, |states| {
        matches!(states.cached_state.get::<SurfaceAttributes>().pending().buffer.as_ref(),
            Some(BufferAssignment::NewBuffer(_)))
    })
}

fn reset_layer_state(surface: &WlSurface, initial_layer: Layer) {
    with_states(surface, |states| {
        if let Some(mut attributes) = states.data_map.get::<LayerSurfaceData>().and_then(|data| data.lock().ok()) {
            attributes.configured = false;
            attributes.configure_serial = None;
            attributes.initial_configure_sent = false;
            attributes.server_pending = None;
            attributes.last_acked = None;
            attributes.current = Default::default();
        }
        let reset = LayerSurfaceCachedState { layer: initial_layer, ..Default::default() };
        let mut cached = states.cached_state.get::<LayerSurfaceCachedState>();
        *cached.pending() = reset;
        *cached.current() = reset;
    });
}

/// Size-only arrangement for an unmapped layer. Use wide intermediate math so
/// extreme client margins cannot overflow before the result is bounded.
fn unmapped_configure_size(bounds: Size<i32, Logical>, state: &LayerSurfaceCachedState) -> Size<i32, Logical> {
    let axis = |extent: i32, requested: i32, first: bool, last: bool, before: i32, after: i32| {
        let available = (i64::from(extent)
            - if first { i64::from(before) } else { 0 }
            - if last { i64::from(after) } else { 0 }).clamp(1, i64::from(i32::MAX)) as i32;
        if first && last || requested == 0 { available } else { requested.clamp(1, available) }
    };
    (
        axis(bounds.w, state.size.w, state.anchor.contains(Anchor::LEFT), state.anchor.contains(Anchor::RIGHT),
            state.margin.left, state.margin.right),
        axis(bounds.h, state.size.h, state.anchor.contains(Anchor::TOP), state.anchor.contains(Anchor::BOTTOM),
            state.margin.top, state.margin.bottom),
    ).into()
}
