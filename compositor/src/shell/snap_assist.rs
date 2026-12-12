// SPDX-License-Identifier: GPL-3.0-or-later
//! Seat and window lifecycle for explicitly accepted snap suggestions.

use smithay::{
    desktop::Window,
    output::Output,
    reexports::wayland_server::Resource,
    utils::{Logical, Point},
    wayland::keyboard_shortcuts_inhibit::KeyboardShortcutsInhibitorSeat,
};

use crate::{
    state::State,
    wm::{
        geometry::{snap_rect, SizeLimits, SnapSide},
        snap_assist::{self, Candidate, Card, Rect, Suggestion},
    },
};

use super::{window_frame_limits, window_is_fullscreen, with_extra, Hit};

/// The snapped window the chooser fills around. `output` is the output the
/// anchor is snapped on: the chooser divides, draws and places only there.
#[derive(PartialEq)]
struct Anchor {
    window: Window,
    side: SnapSide,
    output: Output,
    usable: Rect,
}

/// The anchor keeps keyboard focus until an explicit confirmation.
pub(crate) struct SnapAssist {
    anchor: Anchor,
    selected: Suggestion<Window>,
    cards: Vec<Card<Window>>,
}

impl State {
    pub(crate) fn clear_snap_assist(&mut self) {
        self.assist_pointer.cancel();
        self.assist_touch.cancel();
        if self.snap_assist.take().is_some() {
            self.needs_redraw = true;
        }
    }

    /// End chooser-owned input and retain its late releases for the dispatcher.
    pub(crate) fn abandon_snap_assist(&mut self) {
        self.clear_snap_assist();
        self.assist_pointer.abandon();
        self.assist_touch.abandon();
    }

    pub(super) fn clear_snap_assist_for(&mut self, window: &Window) {
        if self.snap_assist.as_ref().is_some_and(|session| {
            &session.anchor.window == window
                || &session.selected.window == window
                || session
                    .cards
                    .iter()
                    .any(|card| &card.choice.window == window)
        }) {
            self.clear_snap_assist();
        }
    }

    /// The chooser's output left the layout: nothing is left to draw or
    /// place there, so the offer ends instead of moving to another output.
    pub(super) fn clear_snap_assist_on(&mut self, output: &Output) {
        if self
            .snap_assist
            .as_ref()
            .is_some_and(|session| session.anchor.output == *output)
        {
            self.clear_snap_assist();
        }
    }

    fn assist_anchor(&self) -> Option<Anchor> {
        if !self.can_toggle_desktop()
            || self.seat.keyboard_shortcuts_inhibited()
            || self.overview.is_some()
            || self.overview_exit.is_some()
            || self.drag_snap.is_some()
            || self.touch_input.has_contacts()
            || self
                .seat
                .get_touch()
                .is_some_and(|touch| touch.is_grabbed())
        {
            return None;
        }
        let window = self.focused_window()?;
        if !window.toplevel()?.wl_surface().is_alive() || !self.stack.is_visible(&window) {
            return None;
        }
        let side = with_extra(&window, |extra| extra.placement.side())?;
        // The chooser opens on the output the anchor is snapped on. A
        // fullscreen window only hides the chooser on its own output.
        let output = self.snap_output_of(&window);
        if !self.is_mapped_output(&output) || self.fullscreen_window_on(&output).is_some() {
            return None;
        }
        Some(Anchor {
            window,
            side,
            usable: self.snap_area_on(&output, side),
            output,
        })
    }

    pub(crate) fn can_offer_snap_assist(&self) -> bool {
        self.assist_anchor().is_some()
    }

    fn assist_occupied<'a>(&'a self, output: &'a Output, usable: Rect) -> impl Iterator<Item = Rect> + 'a {
        self.stack
            .visible_bottom_to_top()
            .filter_map(move |window| {
                let side = with_extra(window, |extra| extra.placement.side())?;
                // Snaps on other outputs do not occupy this output's regions.
                if self.snap_output_of(window) != *output {
                    return None;
                }
                // Reserve the requested snap geometry while the previous buffer is still attached.
                snap_rect(usable, side, SizeLimits::default())
                    .or_else(|| self.space.element_geometry(window).map(|rect| {
                        crate::ssd::visual_frame_rect(rect,
                            crate::ssd::window_has_ssd(window, window_is_fullscreen(window)))
                    }))
            })
    }

    /// A floating window that shows on the anchor's output, even partly.
    /// Accepting it moves it onto that output.
    fn assist_candidate(&self, window: &Window, usable: Rect) -> Option<Candidate<Window>> {
        if !self.can_move_floating(window) || !window.toplevel()?.wl_surface().is_alive() {
            return None;
        }
        let source = self.space.element_geometry(window)?;
        let source = crate::ssd::visual_frame_rect(source,
            crate::ssd::window_has_ssd(window, window_is_fullscreen(window)));
        if !snap_assist::overlaps(source, usable) {
            return None;
        }
        Some(Candidate {
            window: window.clone(),
            source,
            limits: window_frame_limits(window),
        })
    }

    pub(crate) fn next_snap_assist(&mut self) {
        let Some(anchor) = self.assist_anchor() else {
            self.clear_snap_assist();
            return;
        };
        let occupied: Vec<_> = self.assist_occupied(&anchor.output, anchor.usable).collect();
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
        self.assist_pointer.cancel();
        self.assist_touch.cancel();
        let selected = choices[index].clone();
        let cards = snap_assist::cards(&choices, &selected);
        self.snap_assist = Some(SnapAssist {
            anchor,
            selected,
            cards,
        });
        self.needs_redraw = true;
    }

    fn valid_snap_assist(&self) -> Option<&SnapAssist> {
        let session = self.snap_assist.as_ref()?;
        let anchor = self.assist_anchor()?;
        if anchor != session.anchor {
            return None;
        }
        let selected = &session.selected;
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
            || self
                .assist_occupied(&anchor.output, anchor.usable)
                .any(|rect| snap_assist::overlaps(selected.target, rect))
        {
            return None;
        }
        // Cards on the active page all share this destination. Check the
        // selected window even if the target is too small to show cards.
        let valid = std::iter::once(selected)
            .chain(
                session
                    .cards
                    .iter()
                    .filter(|card| !card.selected)
                    .map(|card| &card.choice),
            )
            .all(|choice| {
                self.assist_candidate(&choice.window, anchor.usable)
                    .is_some_and(|candidate| {
                        candidate.source == choice.source
                            && snap_rect(anchor.usable, choice.side, candidate.limits)
                                == Some(choice.target)
                    })
            });
        valid.then_some(session)
    }

    pub(crate) fn validate_snap_assist(&mut self) {
        if self.snap_assist.is_some() && self.valid_snap_assist().is_none() {
            self.clear_snap_assist();
        }
    }

    #[cfg(test)]
    pub(crate) fn snap_assist_preview(&self) -> Option<(Rect, Rect)> {
        self.snap_assist_scene()
            .map(|(source, target, _)| (source, target))
    }

    pub(crate) fn snap_assist_scene(&self) -> Option<(Rect, Rect, &[Card<Window>])> {
        let session = self.valid_snap_assist()?;
        Some((
            session.selected.source,
            session.selected.target,
            &session.cards,
        ))
    }

    /// The chooser as drawn on `output`: only the output the anchor is
    /// snapped on shows the outlines and cards.
    pub(crate) fn snap_assist_scene_on(&self, output: &Output) -> Option<(Rect, Rect, &[Card<Window>])> {
        if self.snap_assist.as_ref()?.anchor.output != *output {
            return None;
        }
        self.snap_assist_scene()
    }

    /// Shell layers sit above the chooser in both rendering and hit testing.
    pub(crate) fn assist_card_at(&self, point: Point<f64, Logical>) -> Option<Card<Window>> {
        let card = self
            .valid_snap_assist()?
            .cards
            .iter()
            .find(|card| snap_assist::contains(card.rect, point))?;
        if self
            .hit_test(point)
            .is_some_and(|(hit, _, _)| matches!(hit, Hit::Layer(_) | Hit::Lock))
        {
            return None;
        }
        Some(card.clone())
    }

    pub(crate) fn accept_assist_card(&mut self, card: Card<Window>) {
        let selected = self.valid_snap_assist().and_then(|session| {
            session
                .cards
                .iter()
                .find(|current| **current == card)
                .map(|current| {
                    (session.anchor.window.clone(), session.anchor.output.clone(), current.choice.clone())
                })
        });
        self.accept_assist_choice(selected);
    }

    pub(crate) fn accept_snap_assist(&mut self) {
        let selected = self.valid_snap_assist().map(|session| {
            (session.anchor.window.clone(), session.anchor.output.clone(), session.selected.clone())
        });
        self.accept_assist_choice(selected);
    }

    fn accept_assist_choice(&mut self, choice: Option<(Window, Output, Suggestion<Window>)>) {
        self.clear_snap_assist();
        let Some((anchor, output, selected)) = choice else {
            return;
        };
        // The shared snap path records the original floating geometry and
        // moves a window that is partly on another output onto the anchor's.
        if self.apply_snap_on(&selected.window, selected.side, None, Some(&output)) {
            self.snap_groups
                .link(self.stack.active_workspace(), &anchor, &selected.window);
            self.activate_window(&selected.window);
            self.refresh_workspace_pointer();
        }
    }
}
