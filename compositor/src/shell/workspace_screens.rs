//! Each output ("screen") shows its own workspace. The stack keeps one
//! active workspace per screen; this module maps outputs to screens and keeps
//! every window's screen in step with the output it is on.

use smithay::{
    output::Output,
    utils::{Logical, Rectangle},
};

use super::{is_viewport_tile, with_extra, Window};
use crate::wm::geometry::place_new_window;
use crate::state::State;
use crate::wm::stack::{Screen, MAX_SCREENS};

impl State {
    /// The screen of an output. An output seen for the first time gets the
    /// next free screen; past the limit outputs share the last one.
    pub(crate) fn screen_of_output(&mut self, output: &Output) -> Screen {
        let name = output.name();
        if let Some(index) = self.screen_names.iter().position(|other| *other == name) {
            return index as Screen;
        }
        if self.screen_names.len() < MAX_SCREENS {
            self.screen_names.push(name);
            return (self.screen_names.len() - 1) as Screen;
        }
        (MAX_SCREENS - 1) as Screen
    }

    /// The screen of an output without registering a new one. An unknown
    /// output counts as the layout screen.
    pub(crate) fn known_screen_of_output(&self, output: &Output) -> Screen {
        let name = output.name();
        self.screen_names
            .iter()
            .position(|other| *other == name)
            .map(|index| index as Screen)
            .unwrap_or_else(|| self.stack.layout_screen())
    }

    /// The mapped output that shows `screen`, if any.
    pub(crate) fn output_of_screen(&self, screen: Screen) -> Option<Output> {
        let name = self.screen_names.get(screen as usize)?;
        self.space
            .outputs()
            .find(|output| output.name() == *name && self.is_mapped_output(output))
            .cloned()
    }

    /// The screen the user is working on: the one under the pointer, else the
    /// one holding the focused window, else the layout screen.
    pub(crate) fn focused_screen(&self) -> Screen {
        self.known_screen_of_output(&self.focused_output())
    }

    /// The screen a window belongs to.
    pub(crate) fn window_screen(&self, window: &Window) -> Screen {
        self.stack.screen_of(window).unwrap_or_else(|| self.stack.layout_screen())
    }

    /// Where windows shown on `screen` are placed.
    pub(crate) fn screen_usable_area(&self, screen: Screen) -> Rectangle<i32, Logical> {
        match self.output_of_screen(screen) {
            Some(output) => self.usable_area_of(&output),
            None => self.usable_area(),
        }
    }

    /// Give the primary role to the screen of the primary output.
    pub(crate) fn sync_layout_screen(&mut self) -> bool {
        let primary = self.layout_primary();
        let screen = self.screen_of_output(&primary);
        self.stack.set_layout_screen(screen)
    }

    /// Bring every window's screen in step with the output it is on. A window
    /// that is shown and crosses to another output takes the workspace that
    /// output shows; a hidden one keeps its number. A hidden window moved off
    /// an output that left the layout stays with that output's screen, so it
    /// comes back with it. Runs once per event-loop pass and before every
    /// workspace change.
    pub(crate) fn reconcile_window_screens(&mut self) {
        let outputs: Vec<Output> = self
            .space
            .outputs()
            .filter(|output| self.is_mapped_output(output))
            .cloned()
            .collect();
        if outputs.is_empty() {
            return;
        }
        let mut changed = self.sync_layout_screen();
        // The overview lays windows out itself; settle once it closes.
        if self.overview.is_some() || self.overview_exit.is_some() {
            if changed { self.request_auto_layout(); }
            return;
        }
        let screens: Vec<(Output, Screen)> = outputs
            .into_iter()
            .map(|output| {
                let screen = self.screen_of_output(&output);
                (output, screen)
            })
            .collect();
        let windows: Vec<Window> = self.stack.all_with_workspace().map(|(window, _)| window.clone()).collect();
        let mut shown = Vec::new();
        let mut hidden = Vec::new();
        for window in windows {
            let in_space = self.space.element_geometry(&window);
            let rect = in_space.or_else(|| {
                with_extra(&window, |extra| extra.minimized_at)
                    .map(|location| Rectangle::new(location, window.geometry().size))
            });
            let Some(rect) = rect else { continue };
            // A parked scrolling tile may overlap another output without
            // ever leaving its own strip or workspace.
            let output = if is_viewport_tile(&window) {
                self.snap_output_of(&window)
            } else {
                let Some(output) = self.output_for_rect(rect) else { continue };
                output
            };
            let Some(screen) = screens.iter().find(|(other, _)| *other == output).map(|(_, screen)| *screen) else {
                continue;
            };
            let current = self.stack.screen_of(&window);
            if current == Some(screen) {
                continue;
            }
            let follow = in_space.is_some() && self.stack.is_visible(&window);
            // Hidden windows moved off an output that left wait for it to
            // return; the ones on screen join the output they were moved to,
            // and a hidden window already brought home joins that output.
            let home_present = current.is_some_and(|current| screens.iter().any(|(_, other)| *other == current));
            let in_exile = with_extra(&window, |extra| extra.output_home.is_some());
            if !home_present && !follow && in_exile {
                continue;
            }
            if !self.stack.assign_screen(&window, screen, follow) {
                continue;
            }
            changed = true;
            let visible = self.stack.is_visible(&window);
            if visible && in_space.is_none() {
                shown.push(window);
            } else if !visible && in_space.is_some() {
                hidden.push(window);
            }
        }
        for window in hidden {
            self.hide_workspace_window(&window);
        }
        for window in shown {
            let screen = self.window_screen(&window);
            let usable = self.screen_usable_area(screen);
            let location = with_extra(&window, |extra| extra.minimized_at.take())
                .unwrap_or_else(|| place_new_window(usable, window.geometry().size, &[]));
            self.space.map_element(window, location, false);
        }
        if changed {
            self.sync_space();
            self.update_focus();
            self.refresh_membership_subscribers();
            self.request_auto_layout();
        }
    }
}
