// SPDX-License-Identifier: GPL-3.0-or-later
//! Smithay protocol handlers that need little or no compositor policy.
//!
//! Larger handlers live in the submodules: surfaces and buffers
//! (`compositor`), xdg-shell (`xdg`), layer-shell (`layer`) and
//! ext-session-lock (`lock`).
//
// Handler wiring follows Smithay's anvil `state.rs` (MIT); see PROVENANCE.md.

mod compositor;
mod drm_syncobj;
pub(crate) mod background_effect;
mod activation;
pub(crate) mod layer;
mod lock;
mod popup;
pub(crate) mod text_input_v1;
mod xdg;

use std::{os::fd::OwnedFd, sync::Arc};

use smithay::{
    delegate_alpha_modifier, delegate_content_type, delegate_cursor_shape, delegate_data_control,
    delegate_data_device, delegate_ext_data_control, delegate_foreign_toplevel_list,
    delegate_fractional_scale, delegate_idle_inhibit, delegate_idle_notify,
    delegate_keyboard_shortcuts_inhibit, delegate_output,
    delegate_presentation, delegate_primary_selection, delegate_relative_pointer, delegate_pointer_gestures, delegate_seat, delegate_security_context,
    delegate_single_pixel_buffer, delegate_text_input_manager, delegate_viewporter,
    delegate_virtual_keyboard_manager, delegate_xdg_dialog, delegate_xdg_foreign, delegate_xdg_system_bell,
    delegate_xdg_toplevel_icon, delegate_xdg_toplevel_tag,
    backend::renderer::utils::RendererSurfaceStateUserData,
    desktop::{find_popup_root_surface, layer_map_for_output, utils::with_surfaces_surface_tree, PopupKind, PopupManager},
    input::{pointer::CursorImageStatus, Seat, SeatHandler, SeatState},
    reexports::{
        wayland_protocols::xdg::shell::server::xdg_toplevel::XdgToplevel,
        wayland_server::{
            protocol::{wl_data_source::WlDataSource, wl_surface::WlSurface},
            Resource,
        },
    },
    utils::{Logical, Rectangle},
    wayland::{
        compositor::with_states,
        foreign_toplevel_list::{ForeignToplevelListHandler, ForeignToplevelListState},
        fractional_scale::{with_fractional_scale, FractionalScaleHandler},
        idle_inhibit::IdleInhibitHandler,
        idle_notify::{IdleNotifierHandler, IdleNotifierState},
        input_method::{InputMethodHandler, PopupSurface as ImePopupSurface},
        keyboard_shortcuts_inhibit::{
            KeyboardShortcutsInhibitHandler, KeyboardShortcutsInhibitState, KeyboardShortcutsInhibitor,
        },
        output::OutputHandler,
        security_context::{SecurityContext, SecurityContextHandler, SecurityContextListenerSource},
        selection::{
            data_device::{
                set_data_device_focus, ClientDndGrabHandler, DataDeviceHandler, DataDeviceState,
                ServerDndGrabHandler,
            },
            ext_data_control::{
                DataControlHandler as ExtDataControlHandler, DataControlState as ExtDataControlState,
            },
            primary_selection::{set_primary_focus, PrimarySelectionHandler, PrimarySelectionState},
            wlr_data_control::{
                DataControlHandler as WlrDataControlHandler, DataControlState as WlrDataControlState,
            },
            SelectionHandler,
        },
        shell::xdg::{dialog::XdgDialogHandler, ToplevelSurface},
        xdg_foreign::{XdgForeignHandler, XdgForeignState},
        xdg_system_bell::XdgSystemBellHandler,
        xdg_toplevel_icon::XdgToplevelIconHandler,
        xdg_toplevel_tag::XdgToplevelTagHandler,
    },
};
use tracing::{debug, warn};

use crate::state::{ClientState, State};

impl SeatHandler for State {
    type KeyboardFocus = WlSurface;
    type PointerFocus = WlSurface;
    type TouchFocus = WlSurface;

    fn seat_state(&mut self) -> &mut SeatState<State> {
        &mut self.seat_state
    }

    fn focus_changed(&mut self, seat: &Seat<Self>, focused: Option<&WlSurface>) {
        let dh = &self.display_handle;
        let client = focused.and_then(|surface| dh.get_client(surface.id()).ok());
        set_data_device_focus(dh, seat, client.clone());
        set_primary_focus(dh, seat, client);
        self.text_input_v1_focus_changed(focused);
    }

    fn cursor_image(&mut self, _seat: &Seat<Self>, image: CursorImageStatus) {
        // This callback may run inside Smithay's pointer lock. Do not query
        // pointer location here; the input/render path updates the gallery.
        if self.overview.is_some() { return; }
        self.cursor_status = image;
        self.update_pointer_cursor();
        self.needs_redraw = true;
    }
}
delegate_seat!(State);
delegate_relative_pointer!(State);
delegate_pointer_gestures!(State);

impl SelectionHandler for State {
    type SelectionUserData = ();
}

impl DataDeviceHandler for State {
    fn data_device_state(&self) -> &DataDeviceState {
        &self.data_device_state
    }
}

impl ClientDndGrabHandler for State {
    fn started(&mut self, source: Option<WlDataSource>, icon: Option<WlSurface>, _seat: Seat<Self>) {
        self.dnd_icon = icon;
        self.toplevel_drags.drag_started(source.as_ref());
        self.needs_redraw = true;
    }

    // Smithay calls this for every end of a client drag (drop, cancel or a
    // replaced grab), inside its pointer lock.
    fn dropped(&mut self, _target: Option<WlSurface>, _validated: bool, _seat: Seat<Self>) {
        self.dnd_icon = None;
        self.toplevel_drags.drag_ended();
        self.needs_redraw = true;
    }
}

// The compositor never starts drag-and-drop itself.
impl ServerDndGrabHandler for State {
    fn send(&mut self, _mime_type: String, _fd: OwnedFd, _seat: Seat<Self>) {}
}
delegate_data_device!(State);

impl PrimarySelectionHandler for State {
    fn primary_selection_state(&self) -> &PrimarySelectionState {
        &self.primary_selection_state
    }
}
delegate_primary_selection!(State);

impl WlrDataControlHandler for State {
    fn data_control_state(&self) -> &WlrDataControlState {
        &self.wlr_data_control_state
    }
}
delegate_data_control!(State);

impl ExtDataControlHandler for State {
    fn data_control_state(&self) -> &ExtDataControlState {
        &self.ext_data_control_state
    }
}
delegate_ext_data_control!(State);

impl OutputHandler for State {}
delegate_output!(State);

delegate_presentation!(State);
smithay::delegate_fifo!(State);
smithay::delegate_commit_timing!(State);
delegate_viewporter!(State);
delegate_single_pixel_buffer!(State);
delegate_cursor_shape!(State);
delegate_alpha_modifier!(State);
delegate_content_type!(State);
delegate_text_input_manager!(State);
delegate_virtual_keyboard_manager!(State);

// Tablet events are independent of the mouse cursor. App-requested tablet
// cursor images need a separate render path, not a mutation of wl_pointer.
impl smithay::wayland::tablet_manager::TabletSeatHandler for State {}
smithay::delegate_tablet_manager!(State);

/// Toolkits can request fractional scale before assigning the surface a
/// role. Update the client as soon as that role determines its output.
pub(crate) fn set_tree_scale(surface: &WlSurface, scale: f64) {
    with_surfaces_surface_tree(surface, |_, data| {
        with_fractional_scale(data, |fractional| fractional.set_preferred_scale(scale));
    });
}

impl FractionalScaleHandler for State {
    fn new_fractional_scale(&mut self, surface: WlSurface) {
        let scale = self.fractional_scale_for_surface(&surface);
        with_states(&surface, |states| {
            with_fractional_scale(states, |fractional| fractional.set_preferred_scale(scale));
        });
    }
}

impl State {
    /// Preferred scale of the output a surface lives on: its mapped window's
    /// highest-scale output, its chosen initial output, or its layer's output.
    pub(crate) fn fractional_scale_for_surface(&self, surface: &WlSurface) -> f64 {
        let mut root = surface.clone();
        while let Some(parent) = smithay::wayland::compositor::get_parent(&root) {
            root = parent;
        }
        if let Some(parent) = self.popups.find_popup(&root)
            .and_then(|popup| find_popup_root_surface(&popup).ok())
        {
            root = parent;
        }
        if let Some((output, _)) = self.lock_surfaces_by_output().find(|(_, lock)| *lock == &root) {
            return output.current_scale().fractional_scale();
        }
        // Space's output-enter cache is refreshed after dispatch. A client may
        // request fractional scale in the same dispatch that moves its window.
        let window_scale = self.window_for_surface(&root).and_then(|window| {
            if self.unmapped.contains(&window) {
                return Some(self.placement_output_for(&window).current_scale().fractional_scale());
            }
            let bbox = self.space.element_bbox(&window)?;
            self.space
                .outputs()
                .filter(|output| self.space.output_geometry(output)
                    .is_some_and(|geometry| geometry.intersection(bbox).is_some()))
                .map(|output| output.current_scale().fractional_scale())
                .fold(None::<f64>, |max, scale| Some(max.map_or(scale, |max| max.max(scale))))
        });
        let layer_scale = || {
            self.layer_surfaces
                .iter()
                .find(|entry| entry.surface.wl_surface() == &root)
                .map(|entry| entry.output.current_scale().fractional_scale())
        };
        window_scale
            .or_else(layer_scale)
            .unwrap_or_else(|| self.layout_primary().current_scale().fractional_scale())
    }
}
delegate_fractional_scale!(State);

impl InputMethodHandler for State {
    fn new_popup(&mut self, surface: ImePopupSurface) {
        self.remember_input_method_popup(&surface);
        if let Err(err) = self.popups.track_popup(PopupKind::from(surface)) {
            warn!(%err, "cannot track input-method popup");
        }
    }

    fn dismiss_popup(&mut self, surface: ImePopupSurface) {
        if let Some(parent) = surface.get_parent().map(|parent| parent.surface.clone()) {
            let _ = PopupManager::dismiss_popup(&parent, &PopupKind::from(surface));
        }
    }

    fn popup_repositioned(&mut self, _surface: ImePopupSurface) {
        self.needs_redraw = true;
    }

    fn parent_geometry(&self, parent: &WlSurface) -> Rectangle<i32, Logical> {
        self.surface_geometry(parent).unwrap_or_default()
    }
}
// text_input_v1 wraps the input-method dispatch to bridge text-input v1.

impl KeyboardShortcutsInhibitHandler for State {
    fn keyboard_shortcuts_inhibit_state(&mut self) -> &mut KeyboardShortcutsInhibitState {
        &mut self.keyboard_shortcuts_inhibit_state
    }

    fn new_inhibitor(&mut self, inhibitor: KeyboardShortcutsInhibitor) {
        // Remote desktop and VM viewers ask for this; quitting the compositor
        // stays possible because `Quit` ignores inhibitors.
        // The overview temporarily clears actual wl_keyboard focus, so
        // seat.keyboard_shortcuts_inhibited() alone cannot observe a newly
        // activated inhibitor on the previously focused client.
        self.close_overview();
        inhibitor.activate();
        self.needs_redraw |= self.config.drag_snap_zones && self.drag_snap.is_some();
    }

    fn inhibitor_destroyed(&mut self, _inhibitor: KeyboardShortcutsInhibitor) {
        // Custom zone selection can resume without another pointer or key event.
        self.needs_redraw |= self.config.drag_snap_zones && self.drag_snap.is_some();
    }
}
delegate_keyboard_shortcuts_inhibit!(State);

impl IdleNotifierHandler for State {
    fn idle_notifier_state(&mut self) -> &mut IdleNotifierState<Self> {
        &mut self.idle_notifier_state
    }
}
delegate_idle_notify!(State);

impl IdleInhibitHandler for State {
    fn inhibit(&mut self, surface: WlSurface) {
        let count = self.idle_inhibitors.entry(surface).or_default();
        *count = count.saturating_add(1);
        self.refresh_idle_inhibition();
    }

    fn uninhibit(&mut self, surface: WlSurface) {
        if let Some(count) = self.idle_inhibitors.get_mut(&surface) {
            *count = count.saturating_sub(1);
            if *count == 0 {
                self.idle_inhibitors.remove(&surface);
            }
        }
        self.refresh_idle_inhibition();
    }
}
delegate_idle_inhibit!(State);

impl State {
    /// Only mapped surfaces in the active workspace may inhibit idle.
    /// Reconcile dead clients even without an explicit inhibitor destroy.
    pub(crate) fn refresh_idle_inhibition(&mut self) {
        self.idle_inhibitors.retain(|surface, count| surface.is_alive() && *count > 0);
        if self.idle_inhibitors.is_empty() || self.lock.is_locked() {
            self.idle_notifier_state.set_is_inhibited(false);
            return;
        }

        let mut inhibited = false;
        let mut visit = |surface: &WlSurface, data: &smithay::wayland::compositor::SurfaceData| {
            if !inhibited && self.idle_inhibitors.contains_key(surface) {
                inhibited = data.data_map.get::<RendererSurfaceStateUserData>()
                    .and_then(|state| state.lock().ok())
                    .is_some_and(|state| state.buffer().is_some());
            }
        };
        // A powered-down head may remain in Space. Use current geometry,
        // since output-enter events can lag a window move by a dispatch.
        let active: Vec<_> = self.space.outputs()
            .filter(|output| !self.output_power.is_off(&output.name())
                && !self.output_backend(output).is_some_and(|backend| backend.parked()))
            .filter_map(|output| Some((output, self.space.output_geometry(output)?)))
            .collect();
        for window in self.stack.visible_bottom_to_top() {
            if self.space.element_bbox(window).is_some_and(|bounds|
                active.iter().any(|(_, area)| area.intersection(bounds).is_some()))
            {
                window.with_surfaces(&mut visit);
            }
        }
        for (output, _) in active {
            for layer in layer_map_for_output(output).layers() {
                layer.with_surfaces(&mut visit);
            }
        }
        self.idle_notifier_state.set_is_inhibited(inhibited);
    }
}

impl ForeignToplevelListHandler for State {
    fn foreign_toplevel_list_state(&mut self) -> &mut ForeignToplevelListState {
        &mut self.foreign_toplevel_state
    }
}
delegate_foreign_toplevel_list!(State);

impl XdgForeignHandler for State {
    fn xdg_foreign_state(&mut self) -> &mut XdgForeignState {
        &mut self.xdg_foreign_state
    }
}
delegate_xdg_foreign!(State);

impl XdgSystemBellHandler for State {
    fn ring(&mut self, _surface: Option<WlSurface>) {
        debug!("system bell");
    }
}
delegate_xdg_system_bell!(State);

impl XdgToplevelIconHandler for State {
    /// The icon (or its removal) becomes current with the next surface
    /// commit; the paints pick it up from there.
    fn set_icon(&mut self, _toplevel: XdgToplevel, wl_surface: WlSurface) {
        crate::toplevel_icon::icon_set(&wl_surface);
    }
}
delegate_xdg_toplevel_icon!(State);

impl XdgToplevelTagHandler for State {}
delegate_xdg_toplevel_tag!(State);

/// xdg-dialog-v1: Smithay stores the modal hint on the toplevel's role data,
/// where `shell::transient` reads it. Focus is re-evaluated on each change.
impl XdgDialogHandler for State {
    fn modal_changed(&mut self, toplevel: ToplevelSurface, is_modal: bool) {
        debug!(is_modal, "xdg dialog modal hint");
        self.toplevel_modal_changed(&toplevel);
    }
}
delegate_xdg_dialog!(State);

impl SecurityContextHandler for State {
    fn context_created(&mut self, source: SecurityContextListenerSource, context: SecurityContext) {
        let result = self.loop_handle.insert_source(source, move |stream, _, state| {
            let client_state = ClientState {
                security_context: Some(context.clone()),
                ..ClientState::default()
            };
            if let Err(err) = state
                .display_handle
                .insert_client(stream, Arc::new(client_state))
            {
                warn!(%err, "cannot add sandboxed client");
            }
        });
        if let Err(err) = result {
            warn!(%err, "cannot listen on security-context socket");
        }
    }
}
delegate_security_context!(State);

pub mod workspace;

pub mod window_workspace;
pub mod group_control;
pub mod screencopy;
pub mod image_copy_capture;
pub mod foreign_toplevel;
pub mod output_management;
pub mod output_power;
pub mod gamma_control;
pub(crate) mod toplevel_drag;
