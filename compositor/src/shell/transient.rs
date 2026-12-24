// SPDX-License-Identifier: GPL-3.0-or-later
//! xdg-shell parent lifecycle. Parent changes are immediate protocol state;
//! they do not imply a workspace move or minimize action. Only a child that
//! xdg-dialog-v1 marks modal redirects its parent's activation to itself.

use smithay::{
    desktop::{find_popup_root_surface, Window},
    reexports::wayland_server::protocol::wl_surface::WlSurface,
    wayland::{
        compositor::{get_parent, with_states},
        shell::xdg::{ToplevelSurface, XdgToplevelSurfaceData},
    },
};

use crate::state::State;

fn set_protocol_parent(toplevel: &ToplevelSurface, parent: Option<WlSurface>) {
    with_states(toplevel.wl_surface(), |states| {
        if let Some(data) = states.data_map.get::<XdgToplevelSurfaceData>() {
            if let Ok(mut attributes) = data.lock() {
                attributes.parent = parent;
            }
        }
    });
}

/// The client's xdg-dialog-v1 modal hint, as Smithay stores it. The hint
/// only matters for a toplevel with a parent (see `Stack::modal_target`).
pub(super) fn window_is_modal(window: &Window) -> bool {
    window.toplevel().is_some_and(|toplevel| {
        with_states(toplevel.wl_surface(), |states| {
            states
                .data_map
                .get::<XdgToplevelSurfaceData>()
                .and_then(|data| data.lock().ok().map(|attributes| attributes.modal))
                .unwrap_or(false)
        })
    })
}

impl State {
    /// The window that receives activation meant for `window`: its mapped
    /// modal dialog (nested modals included) while it is blocked, otherwise
    /// `window` itself.
    pub(crate) fn modal_target(&self, window: &Window) -> Window {
        self.stack.modal_target(window, window_is_modal)
    }

    /// Whether `surface` (a toplevel, or a subsurface or popup rooted at
    /// one) belongs to a window blocked by its mapped modal dialog. Such a
    /// window gets no new pointer button, scroll or touch-down events.
    pub(crate) fn input_blocked_by_modal(&self, surface: &WlSurface) -> bool {
        let mut root = surface.clone();
        while let Some(parent) = get_parent(&root) {
            root = parent;
        }
        let root = self
            .popups
            .find_popup(&root)
            .and_then(|popup| find_popup_root_surface(&popup).ok())
            .unwrap_or(root);
        self.window_for_surface(&root)
            .is_some_and(|window| self.modal_target(&window) != window)
    }

    /// A toplevel's xdg-dialog-v1 modal hint changed. A newly modal dialog
    /// takes keyboard focus from its blocked parent immediately.
    pub(crate) fn toplevel_modal_changed(&mut self, toplevel: &ToplevelSurface) {
        let Some(window) = self.window_for_surface(toplevel.wl_surface()) else {
            return;
        };
        if self.stack.contains(&window) {
            self.update_focus();
        }
    }

    /// Smithay validates cycles but does not apply the mapped-parent rule or
    /// compositor stacking policy. Keep its protocol state and our stack equal.
    pub(crate) fn toplevel_parent_changed(&mut self, window: &Window) {
        let Some(toplevel) = window.toplevel() else {
            return;
        };
        let requested = toplevel.parent();
        let parent = requested
            .as_ref()
            .and_then(|surface| self.window_for_surface(surface))
            .filter(|parent| self.stack.contains(parent));
        if requested.is_some() && parent.is_none() {
            set_protocol_parent(toplevel, None);
        }
        if self.stack.set_parent(window, parent.as_ref()) {
            self.sync_space();
            self.update_focus_after_window_lifecycle();
        }
    }

    /// xdg_toplevel.set_parent specifies that children inherit the disappearing
    /// parent's parent, and a later remap must not revive the old relationship.
    pub(super) fn detach_transient_parent(&mut self, window: &Window) {
        let Some(toplevel) = window.toplevel() else {
            return;
        };
        let surface = toplevel.wl_surface();
        let parent = toplevel.parent().filter(|parent| {
            self.window_for_surface(parent)
                .is_some_and(|window| self.stack.contains(&window))
        });
        let parent_window = parent
            .as_ref()
            .and_then(|parent| self.window_for_surface(parent));
        let children: Vec<_> = self
            .xdg_shell_state
            .toplevel_surfaces()
            .iter()
            .filter(|child| child.parent().as_ref() == Some(surface))
            .cloned()
            .collect();
        for child in children {
            set_protocol_parent(&child, parent.clone());
            if let Some(window) = self.window_for_surface(child.wl_surface()) {
                self.stack.set_parent(&window, parent_window.as_ref());
            }
        }
        set_protocol_parent(toplevel, None);
    }
}
