// SPDX-License-Identifier: GPL-3.0-or-later
//! Keeps the focused floating window clear of an on-screen keyboard.
//!
//! An on-screen keyboard is a layer-shell surface like any panel, so its
//! exclusive zone already re-fits maximized, snapped and fullscreen windows.
//! A floating window keeps its place, which can leave the text being typed
//! underneath the keys. When a keyboard appears or grows, or keyboard focus
//! moves to another window while one is shown, the focused floating window
//! moves up by the hidden height and returns once nothing hides its old
//! place. A window the user moved, resized or changed since is left alone.
//! The arithmetic and the per-window memory are in `rules`.

use std::{cell::RefCell, sync::Mutex};

use smithay::{
    desktop::{layer_map_for_output, Window},
    output::Output,
    reexports::wayland_protocols::xdg::shell::server::xdg_toplevel,
    utils::{Logical, Point, Rectangle, Size},
    wayland::shell::wlr_layer::Anchor,
};

use crate::state::State;

mod rules;

use rules::{Lift, Placement, Rect, Step};

/// Memory of one lifted window. It lives with the window, so a window that
/// closes takes it along.
struct Remembered(RefCell<Option<Lift>>);

/// The keyboard last seen on an output, to tell a new or larger keyboard
/// from one that merely redraws its keys.
struct SeenKeyboard(Mutex<Option<Rect>>);

/// What a window has to work with on its output.
struct Surroundings {
    /// The keyboard shown there, clipped to the output.
    keyboard: Option<Rect>,
    /// That keyboard is new or larger since the last look.
    grew: bool,
    /// Area left by exclusive zones, the keyboard's own included.
    area: Option<Rectangle<i32, Logical>>,
}

fn to_rect(rect: Rectangle<i32, Logical>) -> Rect {
    Rect { x: rect.loc.x, y: rect.loc.y, w: rect.size.w, h: rect.size.h }
}

fn remembered(window: &Window) -> Option<Lift> {
    window.user_data().get::<Remembered>().and_then(|memory| *memory.0.borrow())
}

fn remember(window: &Window, lift: Option<Lift>) {
    let data = window.user_data();
    if lift.is_some() {
        data.insert_if_missing(|| Remembered(RefCell::new(None)));
    }
    if let Some(memory) = data.get::<Remembered>() {
        *memory.0.borrow_mut() = lift;
    }
}

/// Record the keyboard now shown on `output`. True when it is new or larger.
fn note_keyboard(output: &Output, keyboard: Option<Rect>) -> bool {
    let seen = output.user_data().get_or_insert_threadsafe(|| SeenKeyboard(Mutex::new(None)));
    let Ok(mut previous) = seen.0.lock() else {
        return false;
    };
    let grew = rules::keyboard_grew(*previous, keyboard);
    *previous = keyboard;
    grew
}

/// Highest y the top of `window` may take inside `area`. A server-side
/// titlebar is drawn above the client area and has to stay inside as well.
fn top_limit(window: &Window, area: Rectangle<i32, Logical>) -> i32 {
    crate::shell::ssd_client_rect(window, area, false).loc.y
}

impl State {
    /// The on-screen keyboard shown on `output`, in global coordinates.
    fn osk_rect(&self, output: &Output) -> Option<Rect> {
        let bounds = self.space.output_geometry(output)?;
        let map = layer_map_for_output(output);
        let keyboard = map
            .layers()
            .filter(|layer| rules::is_keyboard_namespace(layer.namespace()))
            .filter(|layer| {
                // Moving a window up does not clear a keyboard docked to the top edge.
                let anchor = layer.cached_state().anchor;
                anchor.contains(Anchor::BOTTOM) && !anchor.contains(Anchor::TOP)
            })
            .filter_map(|layer| {
                let mut rect = map.layer_geometry(layer)?;
                rect.loc += bounds.loc;
                // A keyboard that slid off its output hides nothing.
                to_rect(rect).intersection(to_rect(bounds))
            })
            .min_by_key(|rect| rect.y);
        keyboard
    }

    /// Keyboard and usable area on the output that shows `rect`.
    fn osk_surroundings(&self, rect: Rect, keyboards: &[(Output, Option<Rect>, bool)]) -> Surroundings {
        let bounds = Rectangle::new(Point::from((rect.x, rect.y)), Size::from((rect.w, rect.h)));
        let Some(output) = self.output_for_rect(bounds) else {
            return Surroundings { keyboard: None, grew: false, area: None };
        };
        let (keyboard, grew) = keyboards
            .iter()
            .find(|(candidate, ..)| *candidate == output)
            .map_or((None, false), |(_, keyboard, grew)| (*keyboard, *grew));
        let usable = self.output_usable_area(&output);
        // Panels can leave nothing; the output itself is the limit then.
        let area = if usable.size.w > 0 && usable.size.h > 0 { usable } else { self.output_rect(&output) };
        Surroundings { keyboard, grew, area: Some(area) }
    }

    /// Location and size of a window the compositor may move on its own: on
    /// screen, floating, and not in the middle of a drag or resize.
    fn osk_placement(&self, window: &Window) -> Option<Placement> {
        let resizing = window.toplevel().is_some_and(|toplevel| {
            toplevel.with_pending_state(|pending| pending.states.contains(xdg_toplevel::State::Resizing))
        });
        let dragged = self.drag_snap.as_ref().is_some_and(|drag| &drag.window == window);
        if resizing
            || dragged
            || !self.stack.is_visible(window)
            || self.is_snapped(window)
            || crate::shell::window_is_maximized(window)
            || crate::shell::window_is_fullscreen(window)
        {
            return None;
        }
        let location = self.space.element_location(window)?;
        let size = window.geometry().size;
        Some(((location.x, location.y), (size.w, size.h)))
    }

    /// Re-evaluate which window the keyboard pushes. Runs when layer surfaces
    /// change and, with `focus_changed`, when keyboard focus moved. Pointer
    /// focus is left to the caller: refreshing it here could hand focus to
    /// the window that just slid under the pointer, and move that one next.
    pub(crate) fn refresh_osk_avoidance(&mut self, focus_changed: bool) {
        let outputs: Vec<Output> = self.space.outputs().cloned().collect();
        let keyboards: Vec<(Output, Option<Rect>, bool)> = outputs
            .into_iter()
            .map(|output| {
                let keyboard = self.osk_rect(&output);
                let grew = note_keyboard(&output, keyboard);
                (output, keyboard, grew)
            })
            .collect();
        let focused = self.focused_window();
        let lifted: Vec<(Window, Lift)> = self
            .stack
            .all()
            .chain(self.unmapped.iter())
            .filter_map(|window| remembered(window).map(|lift| (window.clone(), lift)))
            .collect();
        let mut moved = false;
        for (window, lift) in lifted {
            // Focus on a panel or the lock screen is no reason to send the
            // window down and bring it back a moment later.
            let wanted = focused.as_ref().map_or(true, |focused| *focused == window);
            let around = self.osk_surroundings(lift.original_rect(), &keyboards);
            let area_top = around.area.map_or(lift.original.1, |area| top_limit(&window, area));
            match rules::next_step(&lift, self.osk_placement(&window), wanted, area_top, around.keyboard) {
                Step::Keep => {}
                Step::Forget => remember(&window, None),
                Step::MoveTo(y) => {
                    let target = (lift.moved.0, y);
                    self.space.map_element(window.clone(), target, false);
                    remember(&window, Some(Lift { moved: target, ..lift }));
                    moved = true;
                }
                Step::Restore => {
                    let origin: Point<i32, Logical> = Point::from(lift.original);
                    let size: Size<i32, Logical> = Size::from(lift.size);
                    // With the keyboard still up (focus moved on) the old
                    // place can lie beneath it. Keep the titlebar reachable,
                    // as for any other unfocused floating window.
                    let home = around.area.map_or(origin, |area| {
                        crate::shell::keep_window_reachable(&window, origin, size, area)
                    });
                    self.space.map_element(window.clone(), home, false);
                    remember(&window, None);
                    moved = true;
                }
            }
        }
        if let Some(window) = focused {
            moved |= self.lift_above_osk(&window, focus_changed, &keyboards);
        }
        if moved {
            self.sync_space();
        }
    }

    /// Move the newly focused window, or the focused window under a keyboard
    /// that just appeared or grew, clear of that keyboard and remember where
    /// it came from. A keyboard that merely redraws never moves a window the
    /// user placed over it on purpose.
    fn lift_above_osk(&mut self, window: &Window, focus_changed: bool, keyboards: &[(Output, Option<Rect>, bool)]) -> bool {
        if remembered(window).is_some() {
            return false;
        }
        let Some((location, size)) = self.osk_placement(window) else {
            return false;
        };
        let rect = Rect { x: location.0, y: location.1, w: size.0, h: size.1 };
        let around = self.osk_surroundings(rect, keyboards);
        let (Some(keyboard), Some(area)) = (around.keyboard, around.area) else {
            return false;
        };
        if !focus_changed && !around.grew {
            return false;
        }
        let Some(y) = rules::lifted_y(rect, top_limit(window, area), keyboard) else {
            return false;
        };
        // The last commit of a finished resize must not pull the window back.
        crate::grabs::clear_resize_tracking(window);
        let target = (location.0, y);
        self.space.map_element(window.clone(), target, false);
        remember(window, Some(Lift { original: location, moved: target, size }));
        true
    }

    /// Drop the memory of windows that are no longer where the compositor
    /// left them: moved, resized, maximized, snapped, fullscreen, minimized,
    /// on another workspace or unmapped. Runs after every stacking or
    /// geometry change and costs one lookup per window when nothing is lifted.
    pub(crate) fn forget_displaced_osk_lifts(&self) {
        for window in self.stack.all().chain(self.unmapped.iter()) {
            if remembered(window).is_some_and(|lift| !lift.untouched(self.osk_placement(window))) {
                remember(window, None);
            }
        }
    }
}

#[cfg(test)]
mod tests;
