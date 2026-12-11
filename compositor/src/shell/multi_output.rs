// SPDX-License-Identifier: GPL-3.0-or-later
//! Multi-output ergonomics: window rescue, output focus and window moves.
use smithay::{
    desktop::layer_map_for_output,
    output::Output,
    reexports::wayland_protocols::xdg::shell::server::xdg_toplevel,
    utils::{Logical, Point, Rectangle, Size},
};

use super::{has_state, ssd_client_rect, Window};
use crate::ssd::{titlebar_rect, visual_frame_rect, window_has_ssd};
use crate::state::State;

fn center_of(rect: Rectangle<i32, Logical>) -> Point<i32, Logical> {
    rect.loc + Point::from((rect.size.w / 2, rect.size.h / 2))
}

fn contains(rect: &Rectangle<i32, Logical>, point: Point<f64, Logical>) -> bool {
    point.x >= f64::from(rect.loc.x)
        && point.y >= f64::from(rect.loc.y)
        && point.x < f64::from(rect.loc.x) + f64::from(rect.size.w)
        && point.y < f64::from(rect.loc.y) + f64::from(rect.size.h)
}

/// Squared distance from `point` to `rect` (zero inside it).
fn distance_sq(rect: &Rectangle<i32, Logical>, point: Point<i32, Logical>) -> i64 {
    let dx = (rect.loc.x - point.x).max(point.x - (rect.loc.x + rect.size.w - 1)).max(0);
    let dy = (rect.loc.y - point.y).max(point.y - (rect.loc.y + rect.size.h - 1)).max(0);
    i64::from(dx) * i64::from(dx) + i64::from(dy) * i64::from(dy)
}

/// Put a window origin inside `area`, keeping the whole window visible when it
/// fits and pinning its top-left corner otherwise.
fn clamp_into(
    location: Point<i32, Logical>,
    size: Size<i32, Logical>,
    area: Rectangle<i32, Logical>,
) -> Point<i32, Logical> {
    let max_x = area.loc.x + (area.size.w - size.w).max(0);
    let max_y = area.loc.y + (area.size.h - size.h).max(0);
    Point::from((location.x.clamp(area.loc.x, max_x), location.y.clamp(area.loc.y, max_y)))
}

impl State {
    /// Usable (non-exclusive) area of one output in global coordinates.
    fn usable_area_of(&self, output: &Output) -> Rectangle<i32, Logical> {
        let geometry = self.space.output_geometry(output).unwrap_or_default();
        let mut zone = layer_map_for_output(output).non_exclusive_zone();
        zone.loc += geometry.loc;
        if zone.size.w <= 0 || zone.size.h <= 0 { geometry } else { zone }
    }

    /// Mapped outputs in a stable left-to-right, top-to-bottom, name order.
    fn ordered_outputs(&self) -> Vec<(Output, Rectangle<i32, Logical>)> {
        let mut outputs: Vec<_> = self
            .space
            .outputs()
            .filter_map(|output| Some((output.clone(), self.space.output_geometry(output)?)))
            .collect();
        outputs.sort_by_cached_key(|(output, rect)| (rect.loc.x, rect.loc.y, output.name()));
        outputs
    }

    /// Output-switching actions need an unlocked session and two outputs.
    pub(crate) fn can_switch_outputs(&self) -> bool {
        !self.lock.is_locked()
            && self.overview.is_none()
            && self.overview_exit.is_none()
            && self.space.outputs().filter(|output| self.space.output_geometry(output).is_some()).count() >= 2
    }

    /// Pull floating windows that no output shows enough of back into the
    /// nearest output. Reachable, fixed (snapped/maximized/fullscreen) and
    /// hidden windows are left untouched.
    pub(crate) fn rescue_offscreen_windows(&mut self) {
        let geometries: Vec<Rectangle<i32, Logical>> =
            self.space.outputs().filter_map(|output| self.space.output_geometry(output)).collect();
        if geometries.is_empty() {
            return;
        }
        let usable_areas: Vec<_> = self.space.outputs()
            .filter(|output| self.space.output_geometry(output).is_some())
            .map(|output| self.usable_area_of(output)).collect();
        let windows: Vec<Window> = self.stack.visible_bottom_to_top().cloned().collect();
        let mut moved = false;
        for window in windows {
            let Some(toplevel) = window.toplevel() else { continue };
            if self.is_snapped(&window)
                || has_state(&window, xdg_toplevel::State::Maximized)
                || has_state(&window, xdg_toplevel::State::Fullscreen)
            {
                continue;
            }
            let Some(rect) = self.space.element_geometry(&window) else { continue };
            let ssd = window_has_ssd(&window, false);
            let need_w = rect.size.w.clamp(1, 64);
            let need_h = rect.size.h.clamp(1, 32);
            let reachable = if ssd {
                let titlebar = titlebar_rect(rect);
                usable_areas.iter().any(|area| {
                    area.intersection(titlebar).is_some_and(|visible| {
                        visible.size.w >= need_w && visible.size.h >= titlebar.size.h.min(area.size.h.max(1))
                    })
                })
            } else { geometries.iter().any(|output| {
                output.intersection(rect).is_some_and(|o| o.size.w >= need_w && o.size.h >= need_h)
            }) };
            if reachable {
                continue;
            }
            let center = center_of(visual_frame_rect(rect, ssd));
            let Some(nearest) = geometries
                .iter()
                .min_by_key(|output| (distance_sq(output, center), output.loc.x, output.loc.y))
                .copied()
            else {
                continue;
            };
            let area = self
                .space
                .outputs()
                .find(|output| self.space.output_geometry(output) == Some(nearest))
                .map_or(nearest, |output| self.usable_area_of(output));
            let area = ssd_client_rect(&window, area, false);
            let size = Size::from((rect.size.w.min(area.size.w), rect.size.h.min(area.size.h)));
            if size != rect.size {
                toplevel.with_pending_state(|state| state.size = Some(size));
                toplevel.send_pending_configure();
            }
            let origin = clamp_into(rect.loc, size, area);
            let Some(current) = self.space.element_location(&window) else { continue };
            crate::grabs::clear_resize_tracking(&window);
            self.space.map_element(window.clone(), current + (origin - rect.loc), false);
            moved = true;
        }
        if moved {
            self.sync_space();
            self.refresh_workspace_pointer();
            self.needs_redraw = true;
        }
    }

    /// Move pointer focus to the next/previous output (cyclic) and focus its
    /// topmost window.
    pub fn focus_output(&mut self, next: bool) {
        if !self.can_switch_outputs() {
            return;
        }
        let outputs = self.ordered_outputs();
        let Some(pointer) = self.seat.get_pointer() else { return };
        let focused_center = self
            .focused_window()
            .and_then(|window| self.space.element_geometry(&window))
            .map(|rect| center_of(rect).to_f64());
        let current = outputs
            .iter()
            .position(|(_, rect)| contains(rect, pointer.current_location()))
            .or_else(|| focused_center.and_then(|c| outputs.iter().position(|(_, rect)| contains(rect, c))))
            .unwrap_or(0);
        let len = outputs.len();
        let target = if next { (current + 1) % len } else { (current + len - 1) % len };
        let target_rect = outputs[target].1;
        let candidate = self
            .stack
            .visible_bottom_to_top()
            .rev()
            .find(|window| {
                self.space
                    .element_geometry(window)
                    .is_some_and(|rect| contains(&target_rect, center_of(rect).to_f64()))
            })
            .cloned();
        let center = Point::<f64, Logical>::from((
            f64::from(target_rect.loc.x) + f64::from(target_rect.size.w) / 2.0,
            f64::from(target_rect.loc.y) + f64::from(target_rect.size.h) / 2.0,
        ));
        let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
        self.on_pointer_motion(center, time);
        if let Some(window) = candidate {
            self.activate_window(&window);
        }
        self.needs_redraw = true;
    }

    /// Move the focused floating window to the next/previous output, keeping
    /// its offset inside the target output's usable area.
    pub fn move_focused_to_output(&mut self, next: bool) {
        if !self.can_switch_outputs() {
            return;
        }
        let Some(window) = self.focused_window() else { return };
        // Snapped, maximized and fullscreen windows are laid out against the
        // primary output; leave them to their own placement logic.
        if !self.can_move_floating(&window) {
            return;
        }
        let Some(rect) = self.space.element_geometry(&window) else { return };
        let Some(location) = self.space.element_location(&window) else { return };
        let outputs = self.ordered_outputs();
        let center = center_of(rect);
        let Some(current) = (0..outputs.len()).min_by_key(|&i| distance_sq(&outputs[i].1, center)) else {
            return;
        };
        let len = outputs.len();
        let target = if next { (current + 1) % len } else { (current + len - 1) % len };
        let area = ssd_client_rect(&window, self.usable_area_of(&outputs[target].0), false);
        let wanted = outputs[target].1.loc + (rect.loc - outputs[current].1.loc);
        let delta = clamp_into(wanted, rect.size, area) - rect.loc;
        let pointer_inside = self
            .seat
            .get_pointer()
            .map(|pointer| pointer.current_location())
            .filter(|point| contains(&visual_frame_rect(rect, window_has_ssd(&window, false)), *point));
        crate::grabs::clear_resize_tracking(&window);
        self.clear_drag_snap_for(&window);
        self.space.map_element(window, location + delta, false);
        self.sync_space();
        if let Some(point) = pointer_inside {
            let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
            self.on_pointer_motion(point + delta.to_f64(), time);
        } else {
            self.refresh_workspace_pointer();
        }
        self.needs_redraw = true;
    }
}
