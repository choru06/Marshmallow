// SPDX-License-Identifier: GPL-3.0-or-later
//! Seat and window lifecycle for explicitly accepted snap suggestions.

use smithay::{
    desktop::Window, reexports::wayland_server::Resource,
    wayland::keyboard_shortcuts_inhibit::KeyboardShortcutsInhibitorSeat,
};

use crate::{
    state::State,
    wm::{
        geometry::{snap_rect, SizeLimits, SnapSide},
        snap_assist::{self, Candidate, Rect, Suggestion},
    },
};

use super::{window_size_limits, with_extra};

#[derive(PartialEq, Eq)]
struct Anchor {
    window: Window,
    side: SnapSide,
    usable: Rect,
}

/// The anchor keeps keyboard focus until an explicit confirmation.
pub(crate) struct SnapAssist {
    anchor: Anchor,
    selected: Suggestion<Window>,
}

impl State {
    pub(crate) fn clear_snap_assist(&mut self) {
        if self.snap_assist.take().is_some() {
            self.needs_redraw = true;
        }
    }

    pub(super) fn clear_snap_assist_for(&mut self, window: &Window) {
        if self.snap_assist.as_ref().is_some_and(|session| {
            &session.anchor.window == window || &session.selected.window == window
        }) {
            self.clear_snap_assist();
        }
    }

    fn assist_anchor(&self) -> Option<Anchor> {
        if !self.can_toggle_desktop()
            || self.seat.keyboard_shortcuts_inhibited()
            || self.drag_snap.is_some()
            || self.top_fullscreen_window().is_some()
        {
            return None;
        }
        let window = self.focused_window()?;
        if !window.toplevel()?.wl_surface().is_alive() || !self.stack.is_visible(&window) {
            return None;
        }
        let side = with_extra(&window, |extra| extra.placement.side())?;
        Some(Anchor {
            window,
            side,
            usable: self.usable_area(),
        })
    }

    pub(crate) fn can_offer_snap_assist(&self) -> bool {
        self.assist_anchor().is_some()
    }

    fn assist_occupied(&self, usable: Rect) -> impl Iterator<Item = Rect> + '_ {
        self.stack
            .visible_bottom_to_top()
            .filter_map(move |window| {
                let side = with_extra(window, |extra| extra.placement.side())?;
                // Reserve the requested snap geometry while the previous buffer is still attached.
                snap_rect(usable, side, SizeLimits::default())
                    .or_else(|| self.space.element_geometry(window))
            })
    }

    fn assist_candidate(&self, window: &Window, usable: Rect) -> Option<Candidate<Window>> {
        if !self.can_move_floating(window) || !window.toplevel()?.wl_surface().is_alive() {
            return None;
        }
        let source = self.space.element_geometry(window)?;
        if !snap_assist::overlaps(source, usable) {
            return None;
        }
        Some(Candidate {
            window: window.clone(),
            source,
            limits: window_size_limits(window),
        })
    }

    pub(crate) fn next_snap_assist(&mut self) {
        let Some(anchor) = self.assist_anchor() else {
            self.clear_snap_assist();
            return;
        };
        let occupied: Vec<_> = self.assist_occupied(anchor.usable).collect();
        let sides = snap_assist::family(anchor.side, self.config.snap_zones.values().copied());
        let targets = snap_assist::vacant(anchor.usable, sides, &occupied);
        let candidates: Vec<_> = self
            .stack
            .visible_bottom_to_top()
            .rev()
            .filter_map(|window| self.assist_candidate(window, anchor.usable))
            .take(snap_assist::MAX_CANDIDATES)
            .collect();
        let choices = snap_assist::suggestions(anchor.usable, &targets, &candidates);
        if choices.is_empty() {
            self.clear_snap_assist();
            return;
        }
        let previous = self
            .snap_assist
            .as_ref()
            .filter(|session| session.anchor == anchor)
            .and_then(|session| {
                choices
                    .iter()
                    .position(|choice| choice == &session.selected)
            });
        let index = previous.map_or(0, |index| (index + 1) % choices.len());
        self.snap_assist = choices
            .into_iter()
            .nth(index)
            .map(|selected| SnapAssist { anchor, selected });
        self.needs_redraw = true;
    }

    fn valid_snap_assist(&self) -> Option<&SnapAssist> {
        let session = self.snap_assist.as_ref()?;
        let anchor = self.assist_anchor()?;
        if anchor != session.anchor {
            return None;
        }
        let selected = &session.selected;
        let candidate = self.assist_candidate(&selected.window, anchor.usable)?;
        // A live editor profile can remove an offered zone without moving the anchor.
        let target_exists = match selected.side {
            SnapSide::Zone(zone) => self
                .config
                .snap_zones
                .values()
                .any(|current| *current == zone),
            _ => true,
        };
        if !target_exists
            || candidate.source != selected.source
            || snap_rect(anchor.usable, selected.side, candidate.limits) != Some(selected.target)
            || self
                .assist_occupied(anchor.usable)
                .any(|rect| snap_assist::overlaps(selected.target, rect))
        {
            return None;
        }
        Some(session)
    }

    pub(crate) fn validate_snap_assist(&mut self) {
        if self.snap_assist.is_some() && self.valid_snap_assist().is_none() {
            self.clear_snap_assist();
        }
    }

    /// Source and destination overlays are purely visual; no input is grabbed.
    pub(crate) fn snap_assist_preview(&self) -> Option<(Rect, Rect)> {
        let selected = &self.valid_snap_assist()?.selected;
        Some((selected.source, selected.target))
    }

    pub(crate) fn accept_snap_assist(&mut self) {
        let selected = self
            .valid_snap_assist()
            .map(|session| session.selected.clone());
        self.clear_snap_assist();
        let Some(selected) = selected else {
            return;
        };
        // The shared snap path records the original floating geometry.
        self.apply_snap(&selected.window, selected.side, None);
        if self.is_snapped(&selected.window) {
            self.activate_window(&selected.window);
            self.refresh_workspace_pointer();
        }
    }
}
