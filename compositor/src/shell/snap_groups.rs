// SPDX-License-Identifier: GPL-3.0-or-later
//! Apply session-local snap group actions to the active workspace.

use smithay::{
    desktop::Window,
    reexports::wayland_server::Resource,
    wayland::keyboard_shortcuts_inhibit::KeyboardShortcutsInhibitorSeat,
};
use tracing::debug;

use crate::{
    config::SnapGroupAction,
    state::State,
    wm::{focus::FocusTarget, geometry::snap_rect, snap_groups::connected_members},
};

use super::{has_state, window_frame_limits, with_extra, xdg_toplevel};

impl State {
    fn snap_group_input_available(&self) -> bool {
        self.can_toggle_desktop()
            && !self.seat.keyboard_shortcuts_inhibited()
            && self.overview.is_none()
            && self.overview_exit.is_none()
            && self.top_fullscreen_window().is_none()
            && self.drag_snap.is_none()
            && !self.assist_pointer.active()
            && !self.assist_touch.active()
            && !self.touch_input.has_contacts()
            && !self
                .seat
                .get_touch()
                .is_some_and(|touch| touch.is_grabbed())
            && !matches!(
                self.focus.as_ref(),
                Some(FocusTarget::Layer(_) | FocusTarget::Lock(_))
            )
    }

    pub(crate) fn can_snap_group_action(&self, action: SnapGroupAction) -> bool {
        if !self.snap_group_input_available() {
            return false;
        }
        match action {
            SnapGroupAction::Next => self.next_visible_group().is_some(),
            SnapGroupAction::Minimize | SnapGroupAction::Dissolve => {
                self.focused_group_member().is_some()
            }
            SnapGroupAction::Restore => self.snap_groups.has_hidden(self.stack.active_workspace()),
            SnapGroupAction::Create => self.snap_groups.can_create(
                self.stack.active_workspace(),
                &self.manual_group_members(),
            ),
            SnapGroupAction::MoveToWorkspace(destination) => self.focused_window().is_some_and(
                |window| self.snap_groups.movable_group(&self.stack, &window, destination).is_some(),
            ),
        }
    }

    pub(crate) fn snap_group_action(&mut self, action: SnapGroupAction) {
        if !self.snap_group_input_available() {
            return;
        }
        match action {
            SnapGroupAction::Next => self.raise_next_snap_group(),
            SnapGroupAction::Minimize => self.minimize_snap_group(),
            SnapGroupAction::Restore => self.restore_snap_group(),
            SnapGroupAction::Create => {
                let members = self.manual_group_members();
                self.snap_groups.create(self.stack.active_workspace(), members);
            }
            SnapGroupAction::MoveToWorkspace(destination) => {
                self.move_snap_group_to_workspace(destination);
            }
            SnapGroupAction::Dissolve => {
                if let Some(window) = self.focused_group_member() {
                    self.snap_groups.dissolve(&window);
                }
            }
        }
    }

    fn manual_group_members(&self) -> Vec<Window> {
        let Some(anchor) = self.focused_window() else {
            return Vec::new();
        };
        if self.snap_groups.group_of(&anchor).is_some() {
            return Vec::new();
        }
        // Only snaps on the anchor's output can form a group with it.
        let output = self.snap_output_of(&anchor);
        let candidates: Vec<_> = self
            .stack
            .visible_bottom_to_top()
            .rev()
            .filter_map(|window| {
                if self.snap_groups.group_of(window).is_some()
                    || !window.toplevel()?.wl_surface().is_alive()
                    || has_state(window, xdg_toplevel::State::Maximized)
                    || has_state(window, xdg_toplevel::State::Fullscreen)
                {
                    return None;
                }
                let side = with_extra(window, |extra| extra.placement.side())?;
                if self.snap_output_of(window) != output {
                    return None;
                }
                // Use the snap target even when a client has not committed its
                // resized buffer yet, as for region occupancy in Snap Assist.
                let rect = snap_rect(self.snap_area_on(&output, side), side, window_frame_limits(window))?;
                Some((window, rect))
            })
            .collect();
        connected_members(&anchor, &candidates)
    }

    fn move_snap_group_to_workspace(&mut self, destination: u8) {
        let Some(anchor) = self.focused_window() else {
            return;
        };
        let Some(group) = self.snap_groups.movable_group(&self.stack, &anchor, destination) else {
            return;
        };
        let source = group.workspace;
        let count = group.members.len();
        let visible: Vec<_> = self
            .stack
            .visible_bottom_to_top()
            .filter(|window| group.members.contains(window))
            .cloned()
            .collect();
        if !self.snap_groups.move_with_stack(&mut self.stack, &anchor, destination) {
            return;
        }
        for window in &visible {
            self.hide_workspace_window(window);
        }
        self.sync_space();
        self.update_focus();
        self.refresh_workspace_pointer();
        self.refresh_membership_subscribers();
        debug!(source, destination, count, "snap group moved");
    }

    fn focused_group_member(&self) -> Option<Window> {
        self.focused_window().filter(|window| {
            self.stack.is_visible(window) && self.snap_groups.group_of(window).is_some()
        })
    }

    fn next_visible_group(&self) -> Option<Vec<Window>> {
        self.snap_groups.next_visible(
            self.stack.active_workspace(),
            self.focused_window().as_ref(),
            |window| self.stack.is_visible(window),
        )
    }

    fn raise_next_snap_group(&mut self) {
        let Some(members) = self.next_visible_group() else {
            return;
        };
        let ordered: Vec<_> = self
            .stack
            .visible_bottom_to_top()
            .filter(|window| members.contains(window))
            .cloned()
            .collect();
        for window in &ordered {
            self.stack.raise(window);
        }
        self.requested_layer = None;
        self.sync_space();
        self.update_focus();
        self.refresh_workspace_pointer();
    }

    fn minimize_snap_group(&mut self) {
        let Some(anchor) = self.focused_window() else {
            return;
        };
        let Some(group) = self.snap_groups.group_of(&anchor) else {
            return;
        };
        let visible: Vec<_> = self
            .stack
            .visible_bottom_to_top()
            .filter(|window| group.members.contains(window))
            .cloned()
            .collect();
        let mut hidden = Vec::new();
        for window in visible {
            if self.stack.minimize(&window) {
                self.hide_workspace_window(&window);
                hidden.push(window);
            }
        }
        self.snap_groups.record_hidden(&anchor, &hidden);
        self.sync_space();
        self.update_focus();
        self.refresh_workspace_pointer();
    }

    fn restore_snap_group(&mut self) {
        let workspace = self.stack.active_workspace();
        let batch = self.snap_groups.take_latest_hidden(workspace);
        if batch.is_empty() {
            return;
        }
        // Restoring bottom to top keeps the relative order of the hidden batch.
        for window in &batch {
            if self.stack.workspace_of(window) == Some(workspace) {
                self.restore_stacked_window(window);
            }
        }
        self.requested_layer = None;
        self.refit_windows();
        self.update_focus();
        self.refresh_workspace_pointer();
    }
}
