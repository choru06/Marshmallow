// SPDX-License-Identifier: GPL-3.0-or-later
//! Multi-output ergonomics: window rescue, output focus and window moves.
use std::collections::HashSet;

use smithay::{
    desktop::layer_map_for_output,
    output::Output,
    reexports::wayland_protocols::xdg::shell::server::xdg_toplevel,
    utils::{Logical, Point, Rectangle, Size},
};

use super::{has_state, is_viewport_tile, ssd_client_rect, with_extra, Window};
use crate::wm::geometry::SnapSide;
use crate::ssd::{titlebar_rect, visual_frame_rect, window_has_ssd};
use crate::state::State;

pub(super) fn center_of(rect: Rectangle<i32, Logical>) -> Point<i32, Logical> {
    rect.loc + Point::from((rect.size.w / 2, rect.size.h / 2))
}

pub(super) fn contains(rect: &Rectangle<i32, Logical>, point: Point<f64, Logical>) -> bool {
    point.x >= f64::from(rect.loc.x)
        && point.y >= f64::from(rect.loc.y)
        && point.x < f64::from(rect.loc.x) + f64::from(rect.size.w)
        && point.y < f64::from(rect.loc.y) + f64::from(rect.size.h)
}

/// Squared distance from `point` to `rect` (zero inside it).
pub(super) fn distance_sq(rect: &Rectangle<i32, Logical>, point: Point<i32, Logical>) -> i64 {
    let dx = (rect.loc.x - point.x).max(point.x - (rect.loc.x + rect.size.w - 1)).max(0);
    let dy = (rect.loc.y - point.y).max(point.y - (rect.loc.y + rect.size.h - 1)).max(0);
    i64::from(dx) * i64::from(dx) + i64::from(dy) * i64::from(dy)
}

/// Put a window origin inside `area`, keeping the whole window visible when it
/// fits and pinning its top-left corner otherwise.
pub(super) fn clamp_into(
    location: Point<i32, Logical>,
    size: Size<i32, Logical>,
    area: Rectangle<i32, Logical>,
) -> Point<i32, Logical> {
    let max_x = area.loc.x + (area.size.w - size.w).max(0);
    let max_y = area.loc.y + (area.size.h - size.h).max(0);
    Point::from((location.x.clamp(area.loc.x, max_x), location.y.clamp(area.loc.y, max_y)))
}

/// Area of overlap between two rectangles, zero when they do not touch.
pub(super) fn overlap_area(a: Rectangle<i32, Logical>, b: Rectangle<i32, Logical>) -> i64 {
    a.intersection(b).map_or(0, |rect| i64::from(rect.size.w.max(0)) * i64::from(rect.size.h.max(0)))
}

/// The windows focus isolation acts on with several outputs: those of the
/// active workspace, visible or hidden, that belong to one output.
pub(super) struct IsolationScope {
    pub(super) output: Output,
    windows: HashSet<Window>,
}

impl IsolationScope {
    /// Whether `window` is inside the scope. Without a scope (a single
    /// output) every window is.
    pub(super) fn admits(scope: Option<&Self>, window: &Window) -> bool {
        scope.map_or(true, |scope| scope.windows.contains(window))
    }
}

impl State {
    /// Focus isolation acts on the output of the focused window, else on the
    /// output the user is working on. `None` while the layout has a single
    /// output: isolation then covers the whole workspace, as it always did.
    pub(super) fn focus_isolation_scope(&self) -> Option<IsolationScope> {
        if self.space.outputs().filter(|output| self.is_mapped_output(output)).count() < 2 {
            return None;
        }
        let output = self.focused_window()
            .map_or_else(|| self.focused_output(), |window| self.window_output(&window));
        // Hidden windows belong to the output they were hidden on, so a batch
        // moved by an output evacuation follows its windows.
        let windows = self.stack.all()
            .filter(|window| self.window_output(window) == output)
            .cloned()
            .collect();
        Some(IsolationScope { output, windows })
    }

    /// Global geometry of one output, empty when it is not mapped.
    pub(crate) fn output_rect(&self, output: &Output) -> Rectangle<i32, Logical> {
        self.space.output_geometry(output).unwrap_or_default()
    }

    /// Area of one output left after its layer-shell exclusive zones, in
    /// global coordinates. A disabled output still has a mode but no desktop area.
    pub(crate) fn output_usable_area(&self, output: &Output) -> Rectangle<i32, Logical> {
        let Some(geometry) = self.space.output_geometry(output) else { return Rectangle::default() };
        let mut zone = layer_map_for_output(output).non_exclusive_zone();
        zone.loc += geometry.loc;
        zone
    }

    /// Usable (non-exclusive) area of one output in global coordinates,
    /// falling back to the whole output when panels leave nothing.
    pub(super) fn usable_area_of(&self, output: &Output) -> Rectangle<i32, Logical> {
        let geometry = self.output_rect(output);
        let zone = self.output_usable_area(output);
        if zone.size.w <= 0 || zone.size.h <= 0 { geometry } else { zone }
    }

    pub(super) fn is_mapped_output(&self, output: &Output) -> bool {
        self.space.output_geometry(output).is_some()
    }

    /// The mapped output that shows most of `rect`. When two outputs show
    /// the same amount, or none shows any of it, the output nearest to its
    /// centre (the one containing the centre, if any). Remaining ties go to
    /// the earlier output in mapping order.
    pub(crate) fn output_for_rect(&self, rect: Rectangle<i32, Logical>) -> Option<Output> {
        let center = center_of(rect);
        let mut best: Option<(Output, i64, i64)> = None;
        for output in self.space.outputs() {
            let Some(geometry) = self.space.output_geometry(output) else { continue };
            let overlap = overlap_area(geometry, rect);
            let distance = distance_sq(&geometry, center);
            let better = match &best {
                None => true,
                Some((_, best_overlap, best_distance)) => {
                    overlap > *best_overlap || (overlap == *best_overlap && distance < *best_distance)
                }
            };
            if better {
                best = Some((output.clone(), overlap, distance));
            }
        }
        best.map(|(output, _, _)| output)
    }

    /// The output a window belongs to. A window on screen belongs to the
    /// output that shows most of it; a window hidden on another workspace or
    /// minimized to the output it was hidden on; a window that is not on
    /// screen yet to the output chosen when it was created. Falls back to the
    /// primary output.
    pub(crate) fn window_output(&self, window: &Window) -> Output {
        if let Some(output) = self.known_window_output(window) {
            return output;
        }
        // A window that was shown once and is waiting to be shown again
        // opens where a new window would.
        if self.unmapped.contains(window) {
            return self.new_window_output(window);
        }
        self.layout_primary()
    }

    /// The output a window is on, was hidden on, or was assigned when it was
    /// created. Never consults the pointer or other windows. A tile of a
    /// scrolling layout belongs to the output whose layout it is in, even
    /// while it is parked outside that output.
    fn known_window_output(&self, window: &Window) -> Option<Output> {
        if is_viewport_tile(window) {
            return Some(self.snap_output_of(window));
        }
        let rect = self.space.element_geometry(window).or_else(|| {
            with_extra(window, |extra| extra.minimized_at)
                .map(|location| Rectangle::new(location, window.geometry().size))
        });
        if let Some(output) = rect.and_then(|rect| self.output_for_rect(rect)) {
            return Some(output);
        }
        with_extra(window, |extra| extra.placement_output.clone())
            .filter(|output| self.is_mapped_output(output))
    }

    /// Global geometry of the output a window belongs to.
    pub(crate) fn window_output_geometry(&self, window: &Window) -> Rectangle<i32, Logical> {
        self.output_rect(&self.window_output(window))
    }

    /// Usable area of the output a window belongs to.
    pub(crate) fn window_usable_area(&self, window: &Window) -> Rectangle<i32, Logical> {
        self.output_usable_area(&self.window_output(window))
    }

    /// Where a new window should open: next to its parent, else on the output
    /// under the pointer, else on the output of the focused window, else on
    /// the primary output.
    pub(crate) fn new_window_output(&self, window: &Window) -> Output {
        let parent = window
            .toplevel()
            .and_then(|toplevel| toplevel.parent())
            .and_then(|surface| self.window_for_surface(&surface))
            .filter(|parent| parent != window && self.stack.contains(parent));
        if let Some(output) = parent.and_then(|parent| self.known_window_output(&parent)) {
            return output;
        }
        self.focused_output_except(Some(window))
    }

    /// The output the user is working on: the one under the pointer, else
    /// the one holding the focused window, else the primary output. Surfaces
    /// that leave the choice to the compositor open here.
    pub(crate) fn focused_output(&self) -> Output {
        self.focused_output_except(None)
    }

    fn focused_output_except(&self, window: Option<&Window>) -> Output {
        let pointer_output = self
            .seat
            .get_pointer()
            .and_then(|pointer| self.output_at(pointer.current_location()).cloned())
            .filter(|output| self.is_mapped_output(output));
        if let Some(output) = pointer_output {
            return output;
        }
        self.focused_window()
            .filter(|focused| Some(focused) != window)
            .and_then(|focused| self.known_window_output(&focused))
            .unwrap_or_else(|| self.layout_primary())
    }

    /// Choose and remember the output a window that is not on screen yet
    /// opens on, so its first configure and its placement agree.
    pub(crate) fn remember_new_window_output(&self, window: &Window) -> Output {
        let output = self.new_window_output(window);
        self.remember_window_output(window, &output);
        output
    }

    /// Open a window that is not on screen yet on `output`, for a client
    /// that asked for fullscreen on a given output before its first map.
    pub(crate) fn remember_window_output(&self, window: &Window, output: &Output) {
        with_extra(window, |extra| extra.placement_output = Some(output.clone()));
        if let Some(toplevel) = window.toplevel() {
            crate::handlers::set_tree_scale(toplevel.wl_surface(), output.current_scale().fractional_scale());
        }
    }

    /// The output chosen for a window that is about to be shown. Uses the
    /// remembered choice while that output still exists.
    pub(crate) fn placement_output_for(&self, window: &Window) -> Output {
        with_extra(window, |extra| extra.placement_output.clone())
            .filter(|output| self.is_mapped_output(output))
            .unwrap_or_else(|| self.new_window_output(window))
    }

    /// Forget the creation-time output once the window is on screen.
    pub(crate) fn forget_new_window_output(&self, window: &Window) {
        with_extra(window, |extra| extra.placement_output = None);
    }

    /// Usable areas of the extra outputs, in `extra_outputs` order, to
    /// notice exclusive-zone changes on any output.
    pub(crate) fn extra_usable_areas(&self) -> Vec<Rectangle<i32, Logical>> {
        self.extra_outputs.iter().map(|extra| self.output_usable_area(&extra.output)).collect()
    }

    /// Snaps, auto-tiles and workspace arrangements remember their output.
    /// If it disappears, scrolling tiles join the primary layout and other
    /// snaps follow the window.
    pub(crate) fn snap_output_of(&self, window: &Window) -> Output {
        match with_extra(window, |extra| extra.snap_output.clone()) {
            None => self.layout_primary(),
            Some(output) if self.is_mapped_output(&output) => output,
            Some(_) if is_viewport_tile(window) => self.layout_primary(),
            Some(_) => self.window_output(window),
        }
    }

    /// The output whose auto-tiling or workspace arrangement a window joins:
    /// the output its tile is on while it is tiled, else the output the
    /// window is on. A tile's remembered output does not flip while its
    /// client is still resizing.
    pub(crate) fn auto_tile_output_of(&self, window: &Window) -> Output {
        if self.is_snapped(window) {
            self.snap_output_of(window)
        } else {
            self.window_output(window)
        }
    }

    /// Visible windows a workspace arrangement on `output` lays out, topmost
    /// first, at most `limit`. With one output these are the topmost
    /// visible windows of the workspace.
    pub(crate) fn arrangement_candidates(&self, output: &Output, limit: usize) -> Vec<Window> {
        self.stack
            .visible_bottom_to_top()
            .rev()
            .filter(|window| self.auto_tile_output_of(window) == *output)
            .take(limit)
            .cloned()
            .collect()
    }

    /// Area a snap on `output` divides. Each output lays out its own
    /// scrolling layout in its own usable area too.
    pub(crate) fn snap_area_on(&self, output: &Output, _side: SnapSide) -> Rectangle<i32, Logical> {
        self.output_usable_area(output)
    }

    /// The output whose scrolling layout keyboard, gesture and pointer
    /// actions move: the output of the focused window, else the primary
    /// output. With one output this is always the primary output.
    pub(crate) fn viewport_output(&self) -> Output {
        self.focused_window()
            .map_or_else(|| self.layout_primary(), |window| self.window_output(&window))
    }

    /// Usable area of the scrolling layout `viewport_output` names.
    pub(crate) fn viewport_area(&self) -> Rectangle<i32, Logical> {
        self.output_usable_area(&self.viewport_output())
    }

    /// Layout candidates of the active workspace that are on `output`, in
    /// layout order. `None` when the workspace has too many windows.
    pub(crate) fn layout_candidates_on(&self, output: &Output) -> Option<Vec<Window>> {
        let windows = self.stack.layout_candidates()?;
        Some(windows.into_iter().filter(|window| self.window_output(window) == *output).collect())
    }

    /// Transient scroll offset of `output`'s scrolling layout. A slide,
    /// swipe or reorder drag moves only the layout it was started on; every
    /// other output's layout is at rest.
    pub(crate) fn viewport_offset_on(&self, output: &Output) -> i32 {
        let moving = match &self.viewport_motion_output {
            Some(moving) => moving == output,
            None => *output == self.layout_primary(),
        };
        if moving { self.viewport_offset() } else { 0 }
    }

    /// Usable area of the scrolling layout `window` is a tile of, if any.
    pub(crate) fn viewport_tile_area(&self, window: &Window) -> Option<Rectangle<i32, Logical>> {
        is_viewport_tile(window).then(|| self.output_usable_area(&self.snap_output_of(window)))
    }

    /// Visible tiles of the scrolling layouts of outputs other than the
    /// primary one, with the usable area and transient offset of their
    /// layout. Rendering and hit testing clip and move these tiles with
    /// their own layout; everything else uses the primary values. Empty
    /// with one output.
    pub(crate) fn secondary_strips(&self) -> Vec<(Window, Rectangle<i32, Logical>, i32)> {
        let primary = self.layout_primary();
        self.stack
            .visible_bottom_to_top()
            .filter(|window| is_viewport_tile(window))
            .filter_map(|window| {
                let output = self.snap_output_of(window);
                (output != primary)
                    .then(|| (window.clone(), self.output_usable_area(&output), self.viewport_offset_on(&output)))
            })
            .collect()
    }

    /// Move a scrolling layout tile into `output`'s scrolling layout. Its
    /// old layout closes the gap and the new one shows it.
    fn move_tile_to_output(&mut self, window: &Window, output: &Output) {
        if !self.stack.viewport_enabled() || !self.can_toggle_auto_layout() {
            return;
        }
        self.cancel_viewport_slide();
        // The next layout pass puts the tile into `output`'s layout and
        // records that output; the move lasts only for this pass.
        self.viewport_tile_move = Some((window.clone(), output.clone()));
        self.request_auto_layout();
        self.refresh_auto_layout();
        self.viewport_tile_move = None;
        // The window now belongs to another output with its own bounds.
        self.refresh_toplevel_bounds();
        self.refresh_workspace_pointer();
        self.needs_redraw = true;
    }

    /// The output a drag snap lands on: the one under the pointer, else the
    /// output of the dragged window.
    pub(crate) fn drag_snap_output(&self) -> Output {
        let Some(drag) = self.drag_snap.as_ref() else {
            return self.layout_primary();
        };
        self.output_at(drag.pointer)
            .cloned()
            .unwrap_or_else(|| self.window_output(&drag.window))
    }

    /// The drag-snap drop zone a secondary output draws: the same candidate
    /// the drop applies (edge or custom zone), only while it lies on that
    /// output.
    pub(crate) fn drag_snap_scene_on(&self, output: &Output) -> Option<(Window, Rectangle<i32, Logical>)> {
        let area = self.space.output_geometry(output)?;
        self.drop_preview_scene().filter(|(_, rect)| area.intersection(*rect).is_some())
    }

    /// The fullscreen window shown on `output`: the topmost window on that
    /// output, or one of its visible ancestors, when it is fullscreen there.
    /// Always-on-top pins never mask a fullscreen window beneath them. With
    /// one output this is `top_fullscreen_window`.
    pub(crate) fn fullscreen_window_on(&self, output: &Output) -> Option<Window> {
        let on_output = |window: &&Window| self.window_output(window) == *output;
        let top = self
            .stack
            .visible_bottom_to_top()
            .rev()
            .filter(on_output)
            .find(|window| !self.stack.is_pinned(window))
            .or_else(|| self.stack.visible_bottom_to_top().rev().find(on_output))?;
        std::iter::once(top)
            .chain(self.stack.ancestors(top).take_while(|ancestor| self.stack.is_visible(ancestor)))
            .find(|window| has_state(window, xdg_toplevel::State::Fullscreen) && on_output(window))
            .cloned()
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
        let target_output = &outputs[target].0;
        let candidate = self
            .stack
            .visible_bottom_to_top()
            .rev()
            .find(|window| {
                // A parked scrolling layout tile may lie over another output.
                if is_viewport_tile(window) {
                    return self.window_output(window) == *target_output;
                }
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
        if is_viewport_tile(&window) {
            let outputs = self.ordered_outputs();
            let current = self.window_output(&window);
            let Some(index) = outputs.iter().position(|(output, _)| *output == current) else { return };
            let len = outputs.len();
            let target = if next { (index + 1) % len } else { (index + len - 1) % len };
            let target = outputs[target].0.clone();
            self.move_tile_to_output(&window, &target);
            return;
        }
        if self.is_auto_tile(&window) {
            self.move_auto_tile_to_output(window, next);
            return;
        }
        // Other snapped, maximized and fullscreen windows keep their own
        // placement logic.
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
        // Floating members of its modal group on the same output move by the
        // same offset, so a dialog centred on its parent stays centred.
        // Tiled, maximized and fullscreen members keep their place.
        let target_usable = self.usable_area_of(&outputs[target].0);
        let followers: Vec<_> = self
            .modal_group(&window)
            .into_iter()
            .filter(|member| *member != window && self.can_move_floating(member))
            .filter_map(|member| {
                let rect = self.space.element_geometry(&member)?;
                let location = self.space.element_location(&member)?;
                let center = center_of(rect);
                let output = (0..outputs.len()).min_by_key(|&i| distance_sq(&outputs[i].1, center))?;
                if output != current {
                    return None;
                }
                let area = ssd_client_rect(&member, target_usable, false);
                let shift = clamp_into(rect.loc + delta, rect.size, area) - rect.loc;
                Some((member, location + shift))
            })
            .collect();
        crate::grabs::clear_resize_tracking(&window);
        self.clear_drag_snap_for(&window);
        self.space.map_element(window, location + delta, false);
        for (member, location) in followers {
            crate::grabs::clear_resize_tracking(&member);
            self.clear_drag_snap_for(&member);
            self.space.map_element(member, location, false);
        }
        self.sync_space();
        // The window now belongs to another output with its own bounds.
        self.refresh_toplevel_bounds();
        if let Some(point) = pointer_inside {
            let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
            self.on_pointer_motion(point + delta.to_f64(), time);
        } else {
            self.refresh_workspace_pointer();
        }
        // A floating window of an auto-tiled workspace joins the tiling of
        // the output it moved to.
        self.request_auto_layout();
        self.needs_redraw = true;
    }

    /// A window that auto-tiling placed: tiled on a workspace whose
    /// automatic layout tiles each output on its own.
    fn is_auto_tile(&self, window: &Window) -> bool {
        self.stack.auto_layout_enabled()
            && !self.stack.viewport_enabled()
            && self.stack.is_visible(window)
            && self.is_snapped(window)
            && !with_extra(window, |extra| extra.rule_floating)
            && window.toplevel().is_some_and(|toplevel| toplevel.parent().is_none())
    }

    /// Move an auto-tiled window to the next/previous output. It leaves the
    /// tiling of its output and joins the tiling of the other one, and both
    /// outputs are tiled again.
    fn move_auto_tile_to_output(&mut self, window: Window, next: bool) {
        if !self.can_arrange_workspace() {
            return;
        }
        let outputs = self.ordered_outputs();
        let from = self.auto_tile_output_of(&window);
        let Some(current) = outputs.iter().position(|(output, _)| *output == from) else { return };
        let len = outputs.len();
        let target = if next { (current + 1) % len } else { (current + len - 1) % len };
        let (output, rect) = outputs[target].clone();
        let pointer_inside = self.space.element_geometry(&window).and_then(|frame| {
            let frame = visual_frame_rect(frame, window_has_ssd(&window, false));
            self.seat.get_pointer().map(|pointer| pointer.current_location()).filter(|point| contains(&frame, *point))
        });
        // Fill the target output until the next plan gives the window its
        // place among the tiles there.
        if !self.apply_snap_placement_on(&window, SnapSide::Fill, None, false, Some(&output)) {
            return;
        }
        // The floating geometry to restore travels with the window.
        let by = rect.loc - outputs[current].1.loc;
        with_extra(&window, |extra| extra.placement.shift_original(by));
        self.sync_space();
        self.refresh_toplevel_bounds();
        self.request_auto_layout();
        self.refresh_auto_layout();
        let moved = pointer_inside.and_then(|_| self.space.element_geometry(&window));
        if let Some(frame) = moved {
            let frame = visual_frame_rect(frame, window_has_ssd(&window, false));
            let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
            self.on_pointer_motion(center_of(frame).to_f64(), time);
        } else {
            self.refresh_workspace_pointer();
        }
        self.needs_redraw = true;
    }

    /// An overlay's remembered output while that output is still in the
    /// layout, otherwise the output that holds the primary role.
    fn overlay_host(&self, remembered: Option<&Output>) -> Output {
        remembered.filter(|output| self.is_mapped_output(output)).cloned()
            .unwrap_or_else(|| self.layout_primary())
    }

    /// The one output that draws the Alt+Tab HUD: the output under the
    /// pointer when it opened. `None` while it is closed or hidden.
    pub(crate) fn switcher_host(&self) -> Option<Output> {
        if self.switcher.is_none() || self.lock.is_locked() || self.overview.is_some() {
            return None;
        }
        Some(self.overlay_host(self.switcher_output.as_ref()))
    }

    /// The one output that draws the OSD: the output under the pointer when
    /// it appeared. `None` while there is no OSD or the session is locked.
    pub(crate) fn osd_host(&self) -> Option<Output> {
        if self.osd.is_none() || self.lock.is_locked() {
            return None;
        }
        Some(self.overlay_host(self.osd_output.as_ref()))
    }

    /// Whether `output` draws the Alt+Tab HUD.
    pub(crate) fn switcher_on(&self, output: &Output) -> bool {
        self.switcher_host().as_ref() == Some(output)
    }

    /// The usable area of `output` when it draws the OSD, `None` otherwise.
    pub(crate) fn osd_area_on(&self, output: &Output) -> Option<Rectangle<i32, Logical>> {
        (self.osd_host().as_ref() == Some(output)).then(|| self.output_usable_area(output))
    }

    /// An overlay whose output left the layout moves to the output that
    /// holds the primary role and stays there, even if its own output
    /// comes back while it is still visible.
    pub(super) fn rehome_overlays(&mut self) {
        let primary = self.layout_primary();
        if self.osd_output.as_ref().is_some_and(|output| !self.is_mapped_output(output)) {
            self.osd_output = Some(primary.clone());
        }
        if self.switcher_output.as_ref().is_some_and(|output| !self.is_mapped_output(output)) {
            self.switcher_output = Some(primary);
        }
    }
}
