// SPDX-License-Identifier: GPL-3.0-or-later
//! Window-management glue: applies the pure rules in `crate::wm` to Smithay's
//! `Space`, xdg toplevel state, keyboard focus and the foreign-toplevel list.

use std::cell::RefCell;

use smithay::{
    desktop::{
        find_popup_root_surface, layer_map_for_output, space::SpaceElement, Space, Window,
        WindowSurfaceType,
    },
    reexports::{
        wayland_protocols::xdg::shell::server::xdg_toplevel,
        wayland_server::{protocol::wl_surface::WlSurface, Resource},
    },
    utils::{Logical, Point, Rectangle, SERIAL_COUNTER},
    wayland::{
        compositor::{get_parent, with_states},
        foreign_toplevel_list::ForeignToplevelHandle,
        keyboard_shortcuts_inhibit::KeyboardShortcutsInhibitorSeat,
        seat::WaylandFocus,
        shell::{
            wlr_layer::{KeyboardInteractivity, Layer},
            xdg::{SurfaceCachedState, XdgToplevelSurfaceData},
        },
    },
};
use tracing::{debug, info, warn};

use crate::{
    config::{Action, AppWindowAction},
    group_session::{self, Member, Snapshot},
    state::State,
    wm::{
        focus::{choose_focus, directional_focus, FocusDirection, FocusInputs, FocusTarget, Interactivity, LayerCandidate, LayerLevel},
        geometry::{drag_snap_target, drag_zone_target, fit_size, floating_anchor_origin, keep_reachable, place_new_window, smart_dialog_origin, smart_place_new_window, snap_rect, FloatingAnchor, PlacementMemory, SizeLimits, SnapSide, SMART_PLACEMENT_LIMIT},
        keyboard_geometry::{nudge, preset_geometry},
        batch_layout::{assign_zones, BatchLayout, MAX_BATCH_WINDOWS},
        stack::{raise_suffix_start, DesktopChange, WorkspaceTarget},
    },
};

pub(crate) mod snap_assist;
mod snap_groups;
mod transient;

/// Compositor-side bookkeeping attached to each window's user data.
#[derive(Debug, Default)]
struct WindowExtra {
    /// Original floating geometry, preserved across snap/maximize/fullscreen.
    placement: PlacementMemory,
    /// The current snap was created by an explicit workspace arrangement.
    batch_arranged: bool,
    /// Where the window was when minimized or hidden on another workspace.
    minimized_at: Option<Point<i32, Logical>>,
    /// Entry in ext-foreign-toplevel-list while the window is mapped.
    foreign: Option<ForeignToplevelHandle>,
}

fn with_extra<T>(window: &Window, f: impl FnOnce(&mut WindowExtra) -> T) -> T {
    let data = window.user_data();
    data.insert_if_missing(|| RefCell::new(WindowExtra::default()));
    match data.get::<RefCell<WindowExtra>>() {
        Some(extra) => f(&mut extra.borrow_mut()),
        // Unreachable after `insert_if_missing`; fall back to a throwaway value.
        None => f(&mut WindowExtra::default()),
    }
}

/// Geometry for the workspace minimap, without mapping or configuring a
/// hidden client. Space locations and minimized_at both refer to the window
/// geometry origin (not the raw wl_surface origin).
pub(crate) fn overview_window_geometry(space: &Space<Window>, window: &Window) -> Option<Rectangle<i32, Logical>> {
    let location = space.element_location(window)
        .or_else(|| with_extra(window, |extra| extra.minimized_at))?;
    let size = window.geometry().size;
    (size.w > 0 && size.h > 0).then(|| Rectangle::new(location, size))
}

pub(crate) fn title_and_app_id(window: &Window) -> (String, String) {
    let Some(toplevel) = window.toplevel() else {
        return Default::default();
    };
    with_states(toplevel.wl_surface(), |states| {
        states
            .data_map
            .get::<XdgToplevelSurfaceData>()
            .and_then(|data| data.lock().ok())
            .map(|data| {
                (
                    data.title.clone().unwrap_or_default(),
                    data.app_id.clone().unwrap_or_default(),
                )
            })
            .unwrap_or_default()
    })
}

fn has_state(window: &Window, state: xdg_toplevel::State) -> bool {
    window
        .toplevel()
        .is_some_and(|toplevel| toplevel.with_pending_state(|pending| pending.states.contains(state)))
}

pub(crate) fn window_size_limits(window: &Window) -> SizeLimits {
    window.wl_surface().map(|surface| {
        with_states(&surface, |states| {
            let mut cached = states.cached_state.get::<SurfaceCachedState>();
            let current = cached.current();
            SizeLimits { min: current.min_size, max: current.max_size }
        })
    }).unwrap_or_default()
}

// Advertise tiled edges so client-side decorations can adapt to the split.
fn set_tiled(window: &Window, tiled: bool) {
    if let Some(toplevel) = window.toplevel() {
        toplevel.with_pending_state(|state| {
            for edge in [
                xdg_toplevel::State::TiledLeft, xdg_toplevel::State::TiledRight,
                xdg_toplevel::State::TiledTop, xdg_toplevel::State::TiledBottom,
            ] {
                if tiled { state.states.set(edge); } else { state.states.unset(edge); }
            }
        });
    }
}

fn layer_level(layer: Layer) -> LayerLevel {
    match layer {
        Layer::Background => LayerLevel::Background,
        Layer::Bottom => LayerLevel::Bottom,
        Layer::Top => LayerLevel::Top,
        Layer::Overlay => LayerLevel::Overlay,
    }
}

fn interactivity(value: KeyboardInteractivity) -> Interactivity {
    match value {
        KeyboardInteractivity::Exclusive => Interactivity::Exclusive,
        KeyboardInteractivity::OnDemand => Interactivity::OnDemand,
        KeyboardInteractivity::None => Interactivity::None,
    }
}

/// What lies under a point, in hit-testing order.
#[derive(Debug, Clone)]
pub enum Hit {
    Window(Window),
    Layer(WlSurface),
    Lock,
}

impl State {
    pub fn output_geometry(&self) -> Rectangle<i32, Logical> {
        self.space.output_geometry(&self.output).unwrap_or_default()
    }

    pub fn output_at(&self, point: Point<f64, Logical>) -> Option<&smithay::output::Output> {
        self.outputs().find(|output| self.space.output_geometry(output).is_some_and(|rect| {
            point.x >= f64::from(rect.loc.x) && point.y >= f64::from(rect.loc.y)
                && point.x < f64::from(rect.loc.x) + f64::from(rect.size.w)
                && point.y < f64::from(rect.loc.y) + f64::from(rect.size.h)
        }))
    }

    pub fn usable_area_at(&self, point: Point<f64, Logical>) -> Rectangle<i32, Logical> {
        let output = self.output_at(point).unwrap_or(&self.output);
        let mut zone = layer_map_for_output(output).non_exclusive_zone();
        zone.loc += self.space.output_geometry(output).unwrap_or_default().loc;
        zone
    }

    /// Output area left after layer-shell exclusive zones.
    pub fn usable_area(&self) -> Rectangle<i32, Logical> {
        let mut zone = layer_map_for_output(&self.output).non_exclusive_zone();
        zone.loc += self.output_geometry().loc;
        zone
    }

    pub fn window_for_surface(&self, surface: &WlSurface) -> Option<Window> {
        self.stack
            .all()
            .chain(self.unmapped.iter())
            .find(|window| window.wl_surface().as_deref() == Some(surface))
            .cloned()
    }

    /// Geometry of a toplevel window or layer surface in global coordinates.
    pub fn surface_geometry(&self, surface: &WlSurface) -> Option<Rectangle<i32, Logical>> {
        if let Some(window) = self.window_for_surface(surface) {
            return self.space.element_geometry(&window);
        }
        self.outputs().find_map(|output| {
            let map = layer_map_for_output(output);
            let layer = map.layer_for_surface(surface, WindowSurfaceType::TOPLEVEL)?;
            let mut geometry = map.layer_geometry(layer)?;
            geometry.loc += self.space.output_geometry(output)?.loc;
            Some(geometry)
        })
    }

    pub fn top_fullscreen_window(&self) -> Option<Window> {
        let top = self.stack.top_visible()?;
        std::iter::once(top).chain(self.stack.ancestors(top)
            .take_while(|ancestor| self.stack.is_visible(ancestor)))
            .find(|window| has_state(window, xdg_toplevel::State::Fullscreen)).cloned()
    }

    /// Makes the Space's z-order match the stack without replaying raises
    /// for windows whose relative order can stay unchanged.
    pub(crate) fn sync_space(&mut self) {
        // Geometry changes still need a frame even if stacking is unchanged.
        self.needs_redraw = true;
        if self.space.elements().eq(self.stack.visible_bottom_to_top()) {
            return;
        }
        let visible: Vec<_> = self.stack.visible_bottom_to_top().collect();
        // Smithay sorts by z-index on insertion. The subsequence optimization
        // assumes a single z-index, as used by stage-0 xdg windows.
        let uniform = visible.first().map_or(true, |first| {
            visible.iter().all(|window| window.z_index() == first.z_index())
        });
        let start = if uniform {
            raise_suffix_start(self.space.elements(), &visible)
        } else {
            0
        };
        // Clone only windows that will actually be raised, then release the
        // stack borrow before mutating Space. Never activate via Space.
        let raises: Vec<Window> = visible.into_iter().skip(start).cloned().collect();
        for window in &raises {
            self.space.raise_element(window, false);
        }
    }

    pub fn map_window(&mut self, window: Window) {
        self.unmapped.retain(|other| other != &window);
        let (title, app_id) = title_and_app_id(&window);
        let parent_surface = window.toplevel().and_then(|toplevel| toplevel.parent());
        let parent = parent_surface.as_ref().and_then(|surface| self.window_for_surface(surface))
            .filter(|parent| self.stack.contains(parent));
        let parent_workspace = parent_surface.as_ref()
            .map(|_| parent.as_ref().and_then(|parent| self.stack.workspace_of(parent)));
        let active = self.stack.active_workspace();
        let workspace = self.config.initial_workspace(&app_id, parent_workspace, active);
        let output = self.output_geometry();
        let usable = self.usable_area();
        let location = if has_state(&window, xdg_toplevel::State::Fullscreen) {
            output.loc
        } else if has_state(&window, xdg_toplevel::State::Maximized) {
            usable.loc
        } else if self.config.smart_placement {
            let size = window.geometry().size;
            let dialog_origin = parent.as_ref()
                .filter(|parent| self.stack.workspace_of(parent) == Some(workspace)
                    && !self.stack.is_minimized(parent))
                .and_then(|parent| self.window_geometry_for_restore(parent))
                .and_then(|geometry| smart_dialog_origin(usable, size, geometry));
            dialog_origin.unwrap_or_else(|| {
                let occupied: Vec<_> = self.stack.non_minimized_in_workspace(workspace)
                    .rev()
                    .filter_map(|other| self.window_geometry_for_restore(other))
                    .take(SMART_PLACEMENT_LIMIT)
                    .collect();
                smart_place_new_window(usable, size, &occupied)
            })
        } else {
            let occupied: Vec<_> = self
                .stack
                .non_minimized_in_workspace(workspace)
                .filter_map(|other| {
                    if workspace == active {
                        self.space.element_location(other)
                    } else {
                        with_extra(other, |extra| extra.minimized_at)
                    }
                })
                .collect();
            place_new_window(usable, window.geometry().size, &occupied)
        };
        self.stack.push(window.clone());
        self.stack.set_parent(&window, parent.as_ref());
        if workspace != active {
            // Set membership before publishing the foreign handle. Never map
            // a background window into Space even for a single frame.
            self.stack.move_to_workspace(&window, workspace);
            with_extra(&window, |extra| extra.minimized_at = Some(location));
        } else {
            self.stack.raise(&window);
            self.requested_window_focus = None;
            self.space.map_element(window.clone(), location, false);
        }
        self.publish_toplevel(&window);
        debug!(title, app_id, workspace, x = location.x, y = location.y, "window mapped");
        if workspace == active {
            self.sync_space();
        }
        self.update_focus_after_window_lifecycle();
    }

    /// Resolves ownership by surface tree, including popups and subsurfaces.
    pub(crate) fn surface_belongs_to_root(&self, candidate: &WlSurface, root: &WlSurface) -> bool {
        let mut surface = candidate.clone();
        while let Some(parent) = get_parent(&surface) {
            surface = parent;
        }
        surface == *root
            || self.popups.find_popup(&surface)
                .and_then(|popup| find_popup_root_surface(&popup).ok())
                .as_ref() == Some(root)
    }

    fn cancel_window_touch(&mut self, window: &Window) {
        if let Some(surface) = window.wl_surface() {
            self.cancel_touch_on_hidden_root(&surface);
        }
    }

    /// The client removed its buffer; it may map again later.
    pub fn unmap_window(&mut self, window: &Window) {
        self.detach_transient_parent(window);
        if let Some(surface) = window.wl_surface() {
            self.dismiss_root_popups(&surface);
        }
        self.cancel_window_touch(window);
        self.snap_groups.detach(window);
        self.clear_snap_assist_for(window);
        crate::grabs::clear_resize_tracking(window);
        self.clear_drag_snap_for(window);
        if self.is_snapped(window) {
            with_extra(window, |extra| {
                extra.placement = PlacementMemory::default();
                extra.batch_arranged = false;
            });
            set_tiled(window, false);
            if let Some(toplevel) = window.toplevel() {
                toplevel.with_pending_state(|state| state.size = None);
            }
        }
        self.space.unmap_elem(window);
        self.stack.remove(window);
        self.retract_toplevel(window);
        if !self.unmapped.contains(window) {
            self.unmapped.push(window.clone());
        }
        self.sync_space();
        self.update_focus_after_window_lifecycle();
    }

    pub fn remove_window(&mut self, window: &Window) {
        self.detach_transient_parent(window);
        if let Some(surface) = window.wl_surface() {
            self.dismiss_root_popups(&surface);
            self.cancel_touch_on_removed_root(&surface);
        }
        self.snap_groups.detach(window);
        self.clear_snap_assist_for(window);
        crate::grabs::clear_resize_tracking(window);
        self.clear_drag_snap_for(window);
        self.space.unmap_elem(window);
        self.stack.remove(window);
        self.unmapped.retain(|other| other != window);
        self.retract_toplevel(window);
        self.sync_space();
        self.update_focus_after_window_lifecycle();
    }

    /// Ordinary map/unmap/destruction changes the logical top window,
    /// not the modal's ownership of input. A lock or keyboard layer still
    /// overrides it in update_focus. External activation/workspace changes
    /// use the original focus path and are not silently accepted.
    fn update_focus_after_window_lifecycle(&mut self) {
        let previous = self.overview_editing;
        self.overview_editing |= self.overview.is_some();
        self.update_focus();
        self.overview_editing = previous;
        self.reconcile_overview_windows(None);
    }

    fn publish_toplevel(&mut self, window: &Window) {
        let (title, app_id) = title_and_app_id(window);
        let handle = self
            .foreign_toplevel_state
            .new_toplevel::<State>(title, app_id);
        handle.send_done();
        with_extra(window, |extra| extra.foreign = Some(handle));
        self.refresh_membership_subscribers();
    }

    fn retract_toplevel(&mut self, window: &Window) {
        if let Some(handle) = with_extra(window, |extra| extra.foreign.take()) {
            handle.send_closed();
            self.foreign_toplevel_state.remove_toplevel(&handle);
            self.refresh_membership_subscribers();
        }
    }

    pub fn refresh_toplevel_info(&mut self, window: &Window) {
        let (title, app_id) = title_and_app_id(window);
        self.refresh_overview_metadata(window, &title, &app_id);
        with_extra(window, |extra| {
            if let Some(handle) = &extra.foreign {
                handle.send_title(&title);
                handle.send_app_id(&app_id);
                handle.send_done();
            }
        });
    }

    /// Raises a window and gives it keyboard focus (click, activation).
    pub fn activate_window(&mut self, window: &Window) {
        if self.lock.is_locked() {
            return;
        }
        let Some(workspace) = self.stack.workspace_of(window) else { return; };
        let switched = workspace != self.stack.active_workspace();
        if switched {
            // Only existing activation-policy-approved requests reach here.
            if !self.switch_workspace(workspace) {
                return;
            }
        }
        self.requested_window_focus = Some(window.clone());
        if self.stack.is_minimized(window) {
            self.restore(window);
            if switched { self.refresh_workspace_pointer(); }
            return;
        }
        if self.stack.raise(window) {
            self.requested_layer = None;
            self.sync_space();
            self.update_focus();
            if switched { self.refresh_workspace_pointer(); }
        }
    }

    /// Hide a window in Space without changing its stack/minimized state.
    fn hide_workspace_window(&mut self, window: &Window) {
        // Move-and-follow remaps the moved window in the same transaction.
        if !self.stack.is_visible(window) {
            if let Some(surface) = window.wl_surface() {
                self.dismiss_root_popups(&surface);
            }
            self.cancel_window_touch(window);
        }
        crate::grabs::clear_resize_tracking(window);
        if let Some(location) = self.space.element_location(window) {
            with_extra(window, |extra| extra.minimized_at = Some(location));
        }
        self.space.unmap_elem(window);
    }

    pub fn switch_workspace(&mut self, workspace: u8) -> bool {
        if !self.can_toggle_desktop() || self.seat.keyboard_shortcuts_inhibited() {
            return false;
        }
        let old: Vec<_> = self.stack.visible_bottom_to_top().cloned().collect();
        if !self.stack.switch_workspace(workspace) {
            return false;
        }
        self.finish_workspace_switch(workspace, old);
        true
    }

    /// Commit one visible-set change after the stack transaction is complete.
    /// Move-and-follow passes the pre-move snapshot so no intermediate source
    /// focus or membership notification is emitted.
    fn finish_workspace_switch(&mut self, workspace: u8, old: Vec<Window>) {
        self.auto_restore = None;
        self.requested_window_focus = None;
        self.clear_drag_snap();
        for window in old {
            self.hide_workspace_window(&window);
        }
        let usable = self.usable_area();
        let new: Vec<_> = self.stack.visible_bottom_to_top().cloned().collect();
        for window in new {
            let location = with_extra(&window, |extra| extra.minimized_at.take())
                .unwrap_or_else(|| place_new_window(usable, window.geometry().size, &[]));
            self.space.map_element(window, location, false);
        }
        self.requested_layer = None;
        self.refit_windows();
        self.update_focus();
        self.refresh_workspace_pointer();
        debug!(workspace, "workspace switched");
    }

    /// New navigation actions share eligibility between key filtering and
    /// execution. Existing workspace shortcuts retain their behavior.
    pub(crate) fn workspace_navigation_target(&self, target: WorkspaceTarget, follow: bool) -> Option<u8> {
        if !self.can_toggle_desktop() || self.seat.keyboard_shortcuts_inhibited()
            || self.overview.is_some()
            || matches!(self.focus.as_ref(), Some(FocusTarget::Layer(_) | FocusTarget::Lock(_)))
        {
            return None;
        }
        if follow && !self.focused_window().is_some_and(|window| self.stack.is_visible(&window)) {
            return None;
        }
        self.stack.resolve_workspace(target)
    }

    pub(crate) fn navigate_workspace(&mut self, target: WorkspaceTarget, follow: bool) {
        let Some(workspace) = self.workspace_navigation_target(target, follow) else { return; };
        if !follow {
            self.switch_workspace(workspace);
            return;
        }
        let Some(window) = self.focused_window() else { return; };
        let old: Vec<_> = self.stack.visible_bottom_to_top().cloned().collect();
        if !self.stack.move_visible_to_workspace(&window, workspace) {
            return;
        }
        self.snap_groups.detach(&window);
        // The resolver and move policy both guarantee a different valid
        // workspace. No external event can interleave these stack mutations.
        self.stack.switch_workspace(workspace);
        self.finish_workspace_switch(workspace, old);
        self.refresh_membership_subscribers();
    }

    pub fn move_focused_to_workspace(&mut self, workspace: u8) {
        let Some(window) = self.focused_window() else { return; };
        if self.stack.is_visible(&window) {
            self.move_window_to_workspace(&window, workspace);
        }
    }

    pub fn move_window_to_workspace(&mut self, window: &Window, workspace: u8) -> bool {
        if !self.can_toggle_desktop() || self.seat.keyboard_shortcuts_inhibited() {
            return false;
        }
        let was_visible = self.stack.is_visible(window);
        let moved = if was_visible {
            self.stack.move_visible_to_workspace(window, workspace)
        } else {
            self.stack.move_to_workspace(window, workspace)
        };
        if !moved {
            return false;
        }
        self.snap_groups.detach(window);
        self.clear_drag_snap_for(window);
        if was_visible {
            self.hide_workspace_window(window);
        } else if self.stack.is_visible(window) {
            let usable = self.usable_area();
            let location = with_extra(window, |extra| extra.minimized_at.take())
                .unwrap_or_else(|| place_new_window(usable, window.geometry().size, &[]));
            self.space.map_element(window.clone(), location, false);
        }
        self.refit_windows();
        self.update_focus();
        self.refresh_workspace_pointer();
        self.refresh_membership_subscribers();
        debug!(workspace, "window moved to workspace");
        true
    }

    pub(crate) fn foreign_identifier(window: &Window) -> Option<String> {
        with_extra(window, |extra| extra.foreign.as_ref().map(|handle| handle.identifier()))
    }

    /// Switch immediately among visible windows. Never take focus away from
    /// a lock or layer surface, and do not implicitly restore minimized apps.
    pub fn cycle_windows(&mut self, reverse: bool) {
        if self.lock.is_locked() || self.focused_window().is_none() {
            return;
        }
        if self.stack.cycle_visible(reverse) {
            self.requested_window_focus = None;
            self.sync_space();
            self.update_focus();
        }
    }

    /// Shared eligibility and target calculation for key filtering and execution.
    /// Do not escape modal input ownership, fullscreen, or the current workspace.
    pub(crate) fn directional_focus_target(&self, direction: FocusDirection) -> Option<Window> {
        if !self.can_toggle_desktop() || self.seat.keyboard_shortcuts_inhibited()
            || self.overview.is_some() || self.top_fullscreen_window().is_some()
        {
            return None;
        }
        let source = self.focused_window()?;
        let geometry = self.space.element_geometry(&source)?;
        let candidates = self.stack.visible_bottom_to_top().rev()
            .filter(|window| *window != &source)
            .filter_map(|window| self.space.element_geometry(window).map(|rect| (window.clone(), rect)));
        directional_focus(geometry, self.output_geometry(), candidates, direction)
    }

    pub(crate) fn focus_direction(&mut self, direction: FocusDirection) {
        if let Some(target) = self.directional_focus_target(direction) {
            self.activate_window(&target);
            self.refresh_workspace_pointer();
        }
    }

    /// Collect targets from live xdg app IDs on the current workspace.
    /// App IDs are client-supplied grouping labels, never security identities.
    /// Empty IDs deliberately do not form a group.
    fn app_window_targets(&self, action: AppWindowAction) -> Option<(Window, Vec<Window>)> {
        if !self.can_toggle_desktop() || self.seat.keyboard_shortcuts_inhibited() || self.overview.is_some() {
            return None;
        }
        let anchor = self.focused_window()?;
        if !self.stack.is_visible(&anchor) {
            return None;
        }
        let (_, app_id) = title_and_app_id(&anchor);
        if app_id.is_empty() {
            return None;
        }
        let same = |window: &Window| title_and_app_id(window).1 == app_id;
        let targets: Vec<Window> = match action {
            AppWindowAction::Cycle { .. } => {
                let windows: Vec<_> = self.stack.visible_bottom_to_top().filter(|w| same(w)).cloned().collect();
                if windows.len() < 2 { return None; }
                windows
            }
            AppWindowAction::SwitchOther => self.stack.visible_bottom_to_top().rev()
                .find(|w| {
                    let (_, candidate) = title_and_app_id(w);
                    !candidate.is_empty() && candidate != app_id
                }).cloned().into_iter().collect(),
            AppWindowAction::MinimizePeers => self.stack.visible_bottom_to_top()
                .filter(|w| *w != &anchor && same(w)).cloned().collect(),
            AppWindowAction::RestoreRecent => self.stack.minimized_recent_first()
                .find(|w| same(w)).cloned().into_iter().collect(),
            AppWindowAction::RestoreAll => self.stack.minimized_recent_first()
                .filter(|w| same(w)).cloned().collect(),
        };
        (!targets.is_empty()).then_some((anchor, targets))
    }

    pub(crate) fn can_app_window_action(&self, action: AppWindowAction) -> bool {
        self.app_window_targets(action).is_some()
    }

    pub(crate) fn app_window_action(&mut self, action: AppWindowAction) {
        let Some((anchor, targets)) = self.app_window_targets(action) else { return; };
        self.clear_snap_assist();
        match action {
            AppWindowAction::Cycle { reverse } => {
                if self.stack.cycle_visible_matching(reverse, |window| targets.contains(window)) {
                    self.requested_window_focus = None;
                    self.sync_space();
                    self.update_focus();
                }
            }
            AppWindowAction::SwitchOther => self.activate_window(&targets[0]),
            AppWindowAction::MinimizePeers => {
                for window in &targets {
                    self.minimize_individual_window(window);
                }
                self.needs_redraw = true;
                self.update_focus();
            }
            AppWindowAction::RestoreRecent => self.restore(&targets[0]),
            AppWindowAction::RestoreAll => {
                // Restore least recent first, and keep the original active
                // window on top. No intermediate keyboard focus changes.
                for window in targets.iter().rev() {
                    self.restore_stacked_window(window);
                }
                self.stack.raise(&anchor);
                self.requested_window_focus = Some(anchor);
                self.refit_windows();
                self.update_focus();
            }
        }
        self.refresh_workspace_pointer();
    }

    /// Re-evaluates the focus policy and applies the result if it changed.
    pub fn update_focus(&mut self) {
        self.refresh_popup_grab();
        let mut layers: Vec<LayerCandidate<WlSurface>> = Vec::new();
        for output in self.outputs() {
            layers.extend(layer_map_for_output(output).layers().map(|layer| LayerCandidate {
                id: layer.wl_surface().clone(),
                level: layer_level(layer.layer()),
                interactivity: interactivity(layer.cached_state().keyboard_interactivity),
            }));
        }
        let top = self.stack.top_visible();
        let preferred = self.requested_window_focus.as_ref()
            .filter(|window| self.stack.is_visible(window)
                && top.is_some_and(|top| self.stack.same_transient_family(window, top)))
            .cloned();
        if preferred.is_none() {
            self.requested_window_focus = None;
        }
        let top_window = preferred.as_ref().or(top)
            .and_then(|window| window.wl_surface().map(|surface| surface.into_owned()));
        let target = choose_focus(&FocusInputs {
            locked: self.lock.is_locked(),
            lock_surface: self.lock_wl_surface().cloned(),
            layers: &layers,
            requested_layer: self.requested_layer.clone(),
            top_window,
        });
        if target == self.focus {
            return;
        }
        let target_surface = target.as_ref().map(|target| match target {
            FocusTarget::Lock(surface) | FocusTarget::Layer(surface) | FocusTarget::Window(surface) => surface,
        });
        // A menu must not keep input ownership after focus leaves its root.
        let popup_root = self.popup_grab.as_ref()
            .filter(|grab| grab.keyboard_grab_start_data().focus.as_ref() != target_surface)
            .map(|grab| grab.keyboard_grab_start_data().focus.clone());
        match popup_root {
            Some(Some(root)) => self.dismiss_root_popups(&root),
            Some(None) => self.dismiss_popup_grab(),
            None => {}
        }
        debug!(?target, "keyboard focus");
        let keep_overview = self.overview_editing && self.overview.is_some()
            && !self.lock.is_locked() && !matches!(&target, Some(FocusTarget::Layer(_) | FocusTarget::Lock(_)));
        self.clear_snap_assist();
        self.focus = target.clone();
        if !keep_overview { self.close_overview(); }
        if self.drag_snap.as_ref().is_some_and(|drag| self.focused_window().as_ref() != Some(&drag.window)) {
            self.clear_drag_snap();
        }

        let focused_window = match &target {
            Some(FocusTarget::Window(surface)) => Some(surface.clone()),
            _ => None,
        };
        for window in self.stack.all() {
            let active = window.wl_surface().as_deref() == focused_window.as_ref();
            if window.set_activated(active) {
                if let Some(toplevel) = window.toplevel() {
                    if toplevel.is_initial_configure_sent() {
                        toplevel.send_pending_configure();
                    }
                }
            }
        }

        let surface = target.map(|target| match target {
            FocusTarget::Lock(surface) | FocusTarget::Layer(surface) | FocusTarget::Window(surface) => surface,
        });
        if !keep_overview {
            if let Some(keyboard) = self.seat.get_keyboard() {
                keyboard.set_focus(self, surface, SERIAL_COUNTER.next_serial());
            }
        }
    }

    /// Layer surfaces changed: exclusive zones and focus may have changed too.
    pub fn layers_changed(&mut self) {
        let usable = self.usable_area();
        if usable != self.usable_area {
            self.clear_snap_assist();
            self.usable_area = usable;
            self.refit_windows();
        }
        self.needs_redraw = true;
        self.update_focus();
    }

    /// The output changed size.
    pub fn output_layout_changed(&mut self) {
        self.clear_snap_assist();
        self.close_overview();
        for output in self.outputs() {
            layer_map_for_output(output).arrange();
        }
        if let Some(surface) = &self.lock_surface {
            self.configure_lock_surface(surface);
        }
        for extra in &self.extra_outputs {
            if let (Some(surface), Some(geometry)) = (&extra.lock_surface, self.space.output_geometry(&extra.output)) {
                let size = geometry.size;
                surface.with_pending_state(|state| {
                    state.size = Some((size.w.max(1) as u32, size.h.max(1) as u32).into());
                });
                surface.send_configure();
            }
        }
        self.usable_area = self.usable_area();
        self.refit_windows();
        self.refresh_workspace_pointer();
        self.needs_redraw = true;
    }

    /// Re-applies maximized/fullscreen geometry and keeps floating windows reachable.
    fn refit_windows(&mut self) {
        let usable = self.usable_area;
        let output = self.output_geometry();
        let windows: Vec<Window> = self.stack.visible_bottom_to_top().cloned().collect();
        for window in windows {
            let Some(toplevel) = window.toplevel() else {
                continue;
            };
            let snap = with_extra(&window, |extra| extra.placement.side());
            if let Some(side) = snap {
                if let Some(rect) = snap_rect(usable, side, window_size_limits(&window)) {
                    toplevel.with_pending_state(|state| state.size = Some(rect.size));
                    toplevel.send_pending_configure();
                    self.space.map_element(window.clone(), rect.loc, false);
                } else {
                    // A smaller output or larger client minimum can invalidate
                    // the split; fall back to reachable floating geometry.
                    self.unsnap_window(&window);
                }
                continue;
            }
            let target = if has_state(&window, xdg_toplevel::State::Fullscreen) {
                Some(output)
            } else if has_state(&window, xdg_toplevel::State::Maximized) {
                Some(usable)
            } else {
                None
            };
            match target {
                Some(rect) => {
                    toplevel.with_pending_state(|state| state.size = Some(rect.size));
                    toplevel.send_pending_configure();
                    self.space.map_element(window.clone(), rect.loc, false);
                }
                None => {
                    if let Some(location) = self.space.element_location(&window) {
                        let size = window.geometry().size;
                        let center = (location + Point::from((size.w / 2, size.h / 2))).to_f64();
                        let area = if self.extra_outputs.is_empty() { usable } else { self.usable_area_at(center) };
                        let clamped = keep_reachable(location, size, area);
                        if clamped != location {
                            self.space.map_element(window.clone(), clamped, false);
                        }
                    }
                }
            }
        }
        self.sync_space();
    }

    // A hidden client can still send maximize/fullscreen requests. Update its
    // remembered position, not Space, until an explicit restore.
    fn move_or_remember(&mut self, window: &Window, location: Point<i32, Logical>) {
        if !self.stack.is_visible(window) {
            with_extra(window, |extra| extra.minimized_at = Some(location));
        } else {
            self.space.map_element(window.clone(), location, false);
        }
    }

    fn window_geometry_for_restore(&self, window: &Window) -> Option<Rectangle<i32, Logical>> {
        self.space.element_geometry(window).or_else(|| {
            with_extra(window, |extra| extra.minimized_at)
                .map(|location| Rectangle::new(location, window.geometry().size))
        })
    }

    /// Size hints are double-buffered xdg state. Reconcile a mapped window
    /// only after its commit; compatible commits never send a configure.
    /// Hidden windows update their restore memory without being mapped.
    pub(crate) fn reconcile_committed_snap_limits(&mut self, window: &Window) {
        let Some(side) = with_extra(window, |extra| extra.placement.side()) else {
            return;
        };
        if snap_rect(self.usable_area(), side, window_size_limits(window)).is_some() {
            return;
        }
        self.clear_snap_assist_for(window);
        self.clear_drag_snap_for(window);
        crate::grabs::clear_resize_tracking(window);
        self.unsnap_window(window);
        if self.stack.is_visible(window) {
            self.sync_space();
            self.refresh_workspace_pointer();
        }
    }

    pub fn is_snapped(&self, window: &Window) -> bool {
        with_extra(window, |extra| extra.placement.side().is_some())
    }

    /// A move grab must not remap a window that closed, hid or became fixed.
    pub fn can_move_floating(&self, window: &Window) -> bool {
        !self.lock.is_locked()
            && self.stack.is_visible(window)
            && self.space.element_location(window).is_some()
            && !self.is_snapped(window)
            && !has_state(window, xdg_toplevel::State::Maximized)
            && !has_state(window, xdg_toplevel::State::Fullscreen)
    }

    /// Shared eligibility and target calculation for key filtering and execution.
    /// Never change placement of a fixed, hidden or grabbed window.
    pub(crate) fn floating_anchor_target(
        &self,
        anchor: FloatingAnchor,
    ) -> Option<(Window, Point<i32, Logical>)> {
        if !self.can_toggle_desktop() || self.seat.keyboard_shortcuts_inhibited() {
            return None;
        }
        let window = self.focused_window()?;
        if !self.can_move_floating(&window) {
            return None;
        }
        let origin = floating_anchor_origin(self.usable_area(), window.geometry().size, anchor)?;
        Some((window, origin))
    }

    pub(crate) fn place_focused_floating(&mut self, anchor: FloatingAnchor) {
        let Some((window, origin)) = self.floating_anchor_target(anchor) else {
            return;
        };
        // An outstanding final resize commit must not pull the window back
        // towards the previous resize origin.
        crate::grabs::clear_resize_tracking(&window);
        if self.space.element_location(&window) == Some(origin) {
            return;
        }
        self.clear_drag_snap_for(&window);
        self.space.map_element(window, origin, false);
        self.sync_space();
        self.refresh_workspace_pointer();
    }

    /// The same eligibility and geometry policy applies to key filtering
    /// and execution. Fixed placements and modal input retain ownership.
    pub(crate) fn keyboard_geometry_target(&self, action: Action) -> Option<(Window, Rectangle<i32, Logical>)> {
        if !self.can_toggle_desktop() || self.seat.keyboard_shortcuts_inhibited() || self.overview.is_some() {
            return None;
        }
        let window = self.focused_window()?;
        if !self.can_move_floating(&window) {
            return None;
        }
        let current = self.space.element_geometry(&window)?;
        let area = self.usable_area();
        let target = match action {
            Action::NudgeFloating { direction, fine } => nudge(current, area, direction, if fine { 8 } else { 32 })?,
            Action::PresetFloating(preset) => preset_geometry(current, area, preset, window_size_limits(&window))?,
            _ => return None,
        };
        Some((window, target))
    }

    pub(crate) fn apply_keyboard_geometry(&mut self, action: Action) {
        let resize = matches!(&action, Action::PresetFloating(_));
        let Some((window, target)) = self.keyboard_geometry_target(action) else {
            return;
        };
        crate::grabs::clear_resize_tracking(&window);
        self.clear_drag_snap_for(&window);
        if resize {
            if let Some(toplevel) = window.toplevel() {
                // Absolute sizes, not deltas from a possibly stale client buffer.
                // A new preset can supersede one that has not been committed.
                toplevel.with_pending_state(|pending| pending.size = Some(target.size));
                toplevel.send_pending_configure();
            }
        }
        if self.space.element_location(&window) != Some(target.loc) {
            self.space.map_element(window, target.loc, false);
        }
        self.sync_space();
        self.refresh_workspace_pointer();
    }

    fn batch_input_available(&self) -> bool {
        self.can_toggle_desktop() && !self.seat.keyboard_shortcuts_inhibited()
            && self.overview.is_none() && self.overview_exit.is_none()
            && self.top_fullscreen_window().is_none()
            && !self.touch_input.has_contacts()
            && !self.seat.get_touch().is_some_and(|touch| touch.is_grabbed())
            && !self.assist_pointer.active()
            && self.focused_window().is_some()
    }

    fn batch_owns(window: &Window) -> bool {
        with_extra(window, |extra| extra.batch_arranged && extra.placement.side().is_some())
    }

    /// Preflight every visible window before changing any state. The action
    /// is rejected instead of covering an unrelated fixed or transient window.
    pub(crate) fn batch_layout_plan(&self, layout: BatchLayout) -> Option<Vec<(Window, SnapSide)>> {
        if !self.batch_input_available() {
            return None;
        }
        let focused = self.focused_window()?;
        let mut windows: Vec<_> = self.stack.visible_bottom_to_top().rev()
            .take(MAX_BATCH_WINDOWS + 1).cloned().collect();
        let area = self.usable_area();
        let index = windows.iter().position(|window| window == &focused)?;
        let focused = windows.remove(index);
        windows.insert(0, focused);

        for window in &windows {
            let toplevel = window.toplevel()?;
            if !toplevel.wl_surface().is_alive() || toplevel.parent().is_some()
                || self.space.element_geometry(window).is_none()
                || has_state(window, xdg_toplevel::State::Fullscreen)
                || has_state(window, xdg_toplevel::State::Maximized)
                || !(self.can_move_floating(window) || Self::batch_owns(window))
            {
                return None;
            }
        }
        let limits: Vec<_> = windows.iter().map(window_size_limits).collect();
        let sides = assign_zones(layout, area, &limits)?;
        Some(windows.into_iter().zip(sides).collect())
    }

    pub(crate) fn arrange_windows(&mut self, layout: BatchLayout) {
        let Some(plan) = self.batch_layout_plan(layout) else { return; };
        self.clear_snap_assist();
        self.clear_drag_snap();
        for (window, side) in plan {
            // apply_snap normally toggles an identical snap off; an explicit
            // batch layout is idempotent and retains original geometry.
            if with_extra(&window, |extra| extra.placement.side()) == Some(side) {
                self.snap_groups.detach(&window);
            } else {
                self.apply_snap(&window, side, None);
            }
            with_extra(&window, |extra| extra.batch_arranged = true);
        }
        self.refresh_workspace_pointer();
    }

    pub(crate) fn can_restore_arranged_windows(&self) -> bool {
        self.batch_input_available() && self.stack.visible_bottom_to_top().any(Self::batch_owns)
    }

    pub(crate) fn restore_arranged_windows(&mut self) {
        if !self.can_restore_arranged_windows() {
            return;
        }
        let windows: Vec<_> = self.stack.visible_bottom_to_top()
            .filter(|window| Self::batch_owns(window)).cloned().collect();
        self.clear_snap_assist();
        self.clear_drag_snap();
        for window in windows {
            self.unsnap_window(&window);
        }
        self.sync_space();
        self.refresh_workspace_pointer();
    }

    pub fn clear_drag_snap(&mut self) {
        if self.drag_snap.take().is_some() {
            self.needs_redraw = true;
        }
    }

    fn clear_drag_snap_for(&mut self, window: &Window) {
        if self.drag_snap.as_ref().is_some_and(|drag| &drag.window == window) {
            self.clear_drag_snap();
        }
    }

    pub fn drag_snap_candidate(&self, window: &Window) -> Option<(SnapSide, Rectangle<i32, Logical>)> {
        let drag = self.drag_snap.as_ref()?;
        if !self.config.drag_snap || &drag.window != window || !self.can_move_floating(window)
            || self.focused_window().as_ref() != Some(window)
        {
            return None;
        }
        let usable = self.usable_area();
        let limits = window_size_limits(window);
        let custom_mode = self.config.drag_snap_zones && !self.config.snap_zones.is_empty()
            && self.seat.get_keyboard().is_some_and(|keyboard| {
                let mods = keyboard.modifier_state();
                mods.shift && !mods.ctrl && !mods.alt && !mods.logo
            });
        if custom_mode {
            // Shift is an explicit mode switch: gaps and incompatible zones
            // stay floating, never fall back to an unrelated edge snap.
            if self.seat.keyboard_shortcuts_inhibited() {
                return None;
            }
            return drag_zone_target(usable, drag.start, drag.pointer,
                self.config.snap_zones.values().copied(), limits);
        }
        drag_snap_target(self.output_geometry(), usable, drag.start, drag.pointer, limits)
    }

    pub fn snap_preview_rect(&self) -> Option<Rectangle<i32, Logical>> {
        let drag = self.drag_snap.as_ref()?;
        self.drag_snap_candidate(&drag.window).map(|(_, rect)| rect)
    }

    pub fn floating_drag_geometry(&self, window: &Window) -> Option<Rectangle<i32, Logical>> {
        with_extra(window, |extra| extra.placement.original())
            .map(|rect| self.reachable_restore_rect(window, rect))
            .or_else(|| self.window_geometry_for_restore(window))
    }

    pub fn snap_window(&mut self, window: &Window, side: SnapSide) {
        self.snap_window_with_assist(window, side, None);
    }

    pub fn snap_window_from_drag(&mut self, window: &Window, side: SnapSide, original: Rectangle<i32, Logical>) {
        if self.can_move_floating(window) && self.focused_window().as_ref() == Some(window) {
            self.snap_window_with_assist(window, side, Some(original));
        }
    }

    fn snap_window_with_assist(&mut self, window: &Window, side: SnapSide, original: Option<Rectangle<i32, Logical>>) {
        self.clear_snap_assist();
        self.apply_snap(window, side, original);
        if self.config.auto_snap_assist
            && with_extra(window, |extra| extra.placement.side()) == Some(side)
            && self.focused_window().as_ref() == Some(window)
        {
            // A drag drop can arrive inside Smithay's pointer grab lock.
            // The chooser queries seat ownership, so offer it after dispatch.
            let window = window.clone();
            self.loop_handle.insert_idle(move |state| {
                if state.config.auto_snap_assist
                    && state.snap_assist.is_none()
                    && state.focused_window().as_ref() == Some(&window)
                    && with_extra(&window, |extra| extra.placement.side()) == Some(side)
                {
                    state.next_snap_assist();
                }
            });
        }
    }

    /// Return true when the requested snap was installed.
    fn apply_snap(
        &mut self,
        window: &Window,
        side: SnapSide,
        original: Option<Rectangle<i32, Logical>>,
    ) -> bool {
        if self.lock.is_locked() || !self.stack.is_visible(window)
            || has_state(window, xdg_toplevel::State::Fullscreen)
        {
            return false;
        }
        let previous = with_extra(window, |extra| extra.placement.side());
        if previous == Some(side) {
            self.unsnap_window(window);
            self.sync_space();
            return false;
        }
        let Some(rect) = snap_rect(self.usable_area(), side, window_size_limits(window)) else {
            return false;
        };
        let Some(toplevel) = window.toplevel() else {
            return false;
        };
        self.snap_groups.detach(window);
        let current = original.or_else(|| self.window_geometry_for_restore(window));
        with_extra(window, |extra| {
            extra.placement.enter(current, Some(side));
            // An individual snap (including Snap Assist) supersedes the batch.
            extra.batch_arranged = false;
        });
        crate::grabs::clear_resize_tracking(window);
        set_tiled(window, true);
        toplevel.with_pending_state(|state| {
            state.states.unset(xdg_toplevel::State::Maximized);
            state.states.unset(xdg_toplevel::State::Resizing);
            state.size = Some(rect.size);
        });
        self.move_or_remember(window, rect.loc);
        toplevel.send_pending_configure();
        self.sync_space();
        true
    }

    fn reachable_restore_rect(&self, window: &Window, rect: Rectangle<i32, Logical>) -> Rectangle<i32, Logical> {
        let usable = self.usable_area();
        let size = fit_size(rect.size, usable);
        let size = window_size_limits(window).clamp(size.w, size.h);
        Rectangle::new(keep_reachable(rect.loc, size, usable), size)
    }

    // Return the requested floating geometry for the drag path as well.
    pub fn unsnap_window(&mut self, window: &Window) -> Option<Rectangle<i32, Logical>> {
        if !self.is_snapped(window) { return None; }
        let toplevel = window.toplevel()?;
        self.snap_groups.detach(window);
        let restore = with_extra(window, |extra| {
            extra.batch_arranged = false;
            extra.placement.restore()
        });
        set_tiled(window, false);
        let rect = restore.map(|rect| self.reachable_restore_rect(window, rect));
        toplevel.with_pending_state(|state| state.size = rect.map(|value| value.size));
        if let Some(rect) = rect {
            self.move_or_remember(window, rect.loc);
        }
        toplevel.send_pending_configure();
        self.needs_redraw = true;
        rect
    }

    pub fn restore_floating(&mut self, window: &Window) {
        if self.is_snapped(window) {
            self.unsnap_window(window);
            self.sync_space();
        } else if has_state(window, xdg_toplevel::State::Maximized)
            && !has_state(window, xdg_toplevel::State::Fullscreen)
        {
            self.set_maximized(window, false);
        }
    }

    pub fn set_maximized(&mut self, window: &Window, maximized: bool) {
        let Some(toplevel) = window.toplevel() else {
            return;
        };
        if maximized == has_state(window, xdg_toplevel::State::Maximized) {
            toplevel.send_pending_configure();
            return;
        }
        crate::grabs::clear_resize_tracking(window);
        if maximized {
            self.snap_groups.detach(window);
            self.clear_drag_snap_for(window);
            let usable = self.usable_area();
            let current = self.window_geometry_for_restore(window);
            with_extra(window, |extra| {
                extra.batch_arranged = false;
                extra.placement.enter(current, None);
            });
            set_tiled(window, false);
            toplevel.with_pending_state(|state| {
                state.states.set(xdg_toplevel::State::Maximized);
                state.size = Some(usable.size);
            });
            self.move_or_remember(window, usable.loc);
        } else {
            let restore = with_extra(window, |extra| extra.placement.restore())
                .map(|rect| self.reachable_restore_rect(window, rect));
            toplevel.with_pending_state(|state| {
                state.states.unset(xdg_toplevel::State::Maximized);
                state.size = restore.map(|rect| rect.size);
            });
            if let Some(rect) = restore {
                self.move_or_remember(window, rect.loc);
            }
        }
        toplevel.send_pending_configure();
        self.sync_space();
    }

    pub fn set_fullscreen(&mut self, window: &Window, fullscreen: bool) {
        let Some(toplevel) = window.toplevel() else {
            return;
        };
        if fullscreen == has_state(window, xdg_toplevel::State::Fullscreen) {
            toplevel.send_pending_configure();
            return;
        }
        crate::grabs::clear_resize_tracking(window);
        if fullscreen {
            self.snap_groups.detach(window);
            self.clear_drag_snap_for(window);
            let output = self.output_geometry();
            let current = self.window_geometry_for_restore(window);
            let was_maximized = has_state(window, xdg_toplevel::State::Maximized);
            with_extra(window, |extra| {
                extra.batch_arranged = false;
                extra.placement.enter(current, None);
            });
            set_tiled(window, false);
            toplevel.with_pending_state(|state| {
                state.states.set(xdg_toplevel::State::Fullscreen);
                if was_maximized {
                    state.states.unset(xdg_toplevel::State::Maximized);
                }
                state.size = Some(output.size);
            });
            self.move_or_remember(window, output.loc);
            if self.stack.is_visible(window) {
                self.stack.raise(window);
            }
        } else {
            let restore = with_extra(window, |extra| extra.placement.restore())
                .map(|rect| self.reachable_restore_rect(window, rect));
            toplevel.with_pending_state(|state| {
                state.states.unset(xdg_toplevel::State::Fullscreen);
                state.size = restore.map(|rect| rect.size);
            });
            if let Some(rect) = restore {
                self.move_or_remember(window, rect.loc);
            }
        }
        toplevel.send_pending_configure();
        self.sync_space();
        self.update_focus();
    }

    /// Do not interrupt a move, resize, or popup grab.
    pub fn can_toggle_desktop(&self) -> bool {
        !self.lock.is_locked()
            && !self.seat.get_pointer().is_some_and(|pointer| pointer.is_grabbed())
            && !self.seat.get_keyboard().is_some_and(|keyboard| keyboard.is_grabbed())
            && !self.touch_window_grab_active()
    }

    /// Show the desktop or restore the exact batch hidden by this action.
    pub fn toggle_desktop(&mut self) {
        if !self.can_toggle_desktop() {
            return;
        }
        match self.stack.toggle_desktop() {
            DesktopChange::Hidden(windows) => {
                for window in windows {
                    self.cancel_window_touch(&window);
                    let location = self.space.element_location(&window);
                    with_extra(&window, |extra| extra.minimized_at = location);
                    self.space.unmap_elem(&window);
                }
                self.needs_redraw = true;
            }
            DesktopChange::Restored(windows) => {
                let usable = self.usable_area();
                for window in windows {
                    let location = with_extra(&window, |extra| extra.minimized_at.take())
                        .unwrap_or_else(|| place_new_window(usable, window.geometry().size, &[]));
                    self.space.map_element(window, location, false);
                }
                // Layer exclusive zones or output size may have changed while
                // the batch was hidden. Keep restored windows reachable.
                self.refit_windows();
            }
        }
        // Update focus once after the whole batch, preserving layer precedence.
        self.update_focus();
    }

    /// Focus isolation is a reversible local window batch, not a modal input
    /// grab. Refuse it while a layer, lock, overview or client grab owns input.
    pub(crate) fn can_toggle_focus_isolation(&self) -> bool {
        self.can_toggle_desktop() && !self.seat.keyboard_shortcuts_inhibited()
            && self.overview.is_none()
            && !matches!(self.focus.as_ref(), Some(FocusTarget::Layer(_) | FocusTarget::Lock(_)))
            && self.stack.can_toggle_isolation(self.focused_window().as_ref())
    }

    pub(crate) fn toggle_focus_isolation(&mut self) {
        if !self.can_toggle_focus_isolation() {
            return;
        }
        let keep = self.focused_window();
        self.clear_snap_assist();
        self.clear_drag_snap();
        match self.stack.toggle_isolation(keep.as_ref()) {
            DesktopChange::Hidden(windows) => {
                for window in windows {
                    self.hide_workspace_window(&window);
                }
                self.needs_redraw = true;
            }
            DesktopChange::Restored(windows) => {
                let usable = self.usable_area();
                for window in windows {
                    let location = with_extra(&window, |extra| extra.minimized_at.take())
                        .unwrap_or_else(|| place_new_window(usable, window.geometry().size, &[]));
                    self.space.map_element(window, location, false);
                }
                // Refit only after the entire batch is back; the stack still
                // determines stacking and focus, not the remapping order.
                self.refit_windows();
            }
        }
        self.update_focus();
        self.refresh_workspace_pointer();
    }

    fn minimize_individual_window(&mut self, window: &Window) -> bool {
        self.snap_groups.forget_hidden(window);
        self.clear_drag_snap_for(window);
        if !self.stack.minimize(window) {
            return false;
        }
        self.hide_workspace_window(window);
        true
    }

    pub fn minimize(&mut self, window: &Window) {
        if self.minimize_individual_window(window) {
            self.needs_redraw = true;
            self.update_focus();
        }
    }

    /// Restore stack state, mapping it immediately only on the active workspace.
    /// Batch callers finish layout and focus after all windows have been mapped.
    fn restore_stacked_window(&mut self, window: &Window) -> bool {
        if !self.stack.restore(window) {
            return false;
        }
        self.snap_groups.forget_hidden(window);
        if !self.stack.is_visible(window) {
            return false;
        }
        let usable = self.usable_area();
        let location = with_extra(window, |extra| extra.minimized_at.take())
            .unwrap_or_else(|| place_new_window(usable, window.geometry().size, &[]));
        self.space.map_element(window.clone(), location, false);
        true
    }

    pub fn restore(&mut self, window: &Window) {
        if self.restore_stacked_window(window) {
            self.requested_window_focus = Some(window.clone());
            self.requested_layer = None;
            self.refit_windows();
            self.update_focus();
        }
    }

    pub fn focused_window(&self) -> Option<Window> {
        match &self.focus {
            Some(FocusTarget::Window(surface)) => self.window_for_surface(surface),
            _ => None,
        }
    }

    /// What is under `point`, honouring the render order (lock screen,
    /// overlay, fullscreen window, top, windows, bottom, background).
    pub fn hit_test(&self, point: Point<f64, Logical>) -> Option<(Hit, WlSurface, Point<f64, Logical>)> {
        let output = self.output_at(point)?;
        let output_loc = self.space.output_geometry(output)?.loc;
        if self.lock.is_locked() {
            let surface = if output == &self.output {
                self.lock_surface.as_ref()
            } else {
                self.extra_outputs.iter().find(|extra| &extra.output == output)?.lock_surface.as_ref()
            }?.wl_surface();
            if !surface.is_alive() { return None; }
            return Some((Hit::Lock, surface.clone(), output_loc.to_f64()));
        }
        let map = layer_map_for_output(output);
        let layer_hit = |layer: Layer| {
            let surface = map.layer_under(layer, point - output_loc.to_f64())?;
            let geometry = map.layer_geometry(surface)?;
            let layer_loc = geometry.loc + output_loc;
            surface
                .surface_under(point - layer_loc.to_f64(), WindowSurfaceType::ALL)
                .map(|(hit, offset)| {
                    (
                        Hit::Layer(surface.wl_surface().clone()),
                        hit,
                        (offset + layer_loc).to_f64(),
                    )
                })
        };
        let window_hit = |window: &Window| {
            let location = self.space.element_location(window)?;
            let render_location = location - window.geometry().loc;
            window
                .surface_under(point - render_location.to_f64(), WindowSurfaceType::ALL)
                .map(|(hit, offset)| (Hit::Window(window.clone()), hit, (offset + render_location).to_f64()))
        };

        if let Some(hit) = layer_hit(Layer::Overlay) {
            return Some(hit);
        }
        let fullscreen = if output == &self.output { self.top_fullscreen_window() } else { None };
        let fullscreen_windows = fullscreen.as_ref()
            .map_or_else(Vec::new, |root| self.stack.visible_transient_tree(root));
        if let Some(hit) = fullscreen_windows.iter().rev().find_map(|window| window_hit(window)) {
            return Some(hit);
        }
        if let Some(hit) = layer_hit(Layer::Top) {
            return Some(hit);
        }
        if let Some(hit) = self
            .stack
            .visible_bottom_to_top()
            .rev()
            .filter(|window| !fullscreen_windows.contains(window))
            .find_map(window_hit)
        {
            return Some(hit);
        }
        layer_hit(Layer::Bottom).or_else(|| layer_hit(Layer::Background))
    }

    /// Focus consequences of a click or tap at a hit target.
    pub fn focus_on_press(&mut self, hit: &Hit) {
        match hit {
            Hit::Window(window) => self.activate_window(window),
            Hit::Layer(surface) => {
                let wants_focus = self.outputs().any(|output| layer_map_for_output(output)
                    .layer_for_surface(surface, WindowSurfaceType::TOPLEVEL)
                    .is_some_and(|layer| {
                        layer.cached_state().keyboard_interactivity != KeyboardInteractivity::None
                    }));
                if wants_focus && surface.is_alive() {
                    self.requested_layer = Some(surface.clone());
                    self.update_focus();
                }
            }
            Hit::Lock => {}
        }
    }
}

impl State {
    /// Geometry in logical output coordinates, including inactive windows.
    pub(crate) fn overview_geometry(&self, window: &Window) -> Option<Rectangle<i32, Logical>> {
        if let Some(side) = with_extra(window, |extra| extra.placement.side()) {
            return snap_rect(self.usable_area(), side, window_size_limits(window));
        }
        overview_window_geometry(&self.space, window)
    }

    /// Raise only the visible members of a group after explicit overview
    /// selection; individually minimized members stay minimized.
    pub(crate) fn overview_activate_group(&mut self, anchor: &Window, workspace: u8) -> bool {
        if !self.group_control_safe() {
            return false;
        }
        let Some(group) = self.snap_groups.group_of(anchor) else {
            return false;
        };
        if group.workspace != workspace
            || group
                .members
                .iter()
                .any(|w| self.stack.workspace_of(w) != Some(workspace))
            || group.members.iter().all(|w| self.stack.is_minimized(w))
        {
            return false;
        }
        let members = group.members.clone();
        if workspace != self.stack.active_workspace() && !self.switch_workspace(workspace) {
            return false;
        }
        let ordered: Vec<_> = self
            .stack
            .visible_bottom_to_top()
            .filter(|w| members.contains(w))
            .cloned()
            .collect();
        for window in &ordered {
            self.stack.raise(window);
        }
        self.requested_window_focus = None;
        self.requested_layer = None;
        self.sync_space();
        self.update_focus();
        self.refresh_workspace_pointer();
        true
    }

    /// IPC can act under the shell layer, but never while another interaction owns input.
    pub(crate) fn group_control_safe(&self) -> bool {
        self.can_toggle_desktop()
            && !self.seat.keyboard_shortcuts_inhibited()
            && self.overview.is_none()
            && self.overview_exit.is_none()
            && self.drag_snap.is_none()
            && !self.assist_pointer.active()
            && !self.assist_touch.active()
            && !self.touch_input.has_contacts()
            && !self
                .seat
                .get_touch()
                .is_some_and(|touch| touch.is_grabbed())
    }

    fn group_actions_safe(&self) -> bool {
        self.group_control_safe()
            && !matches!(
                self.focus.as_ref(),
                Some(FocusTarget::Layer(_) | FocusTarget::Lock(_))
            )
    }

    /// Session/profile actions have owned names; ordinary group actions keep their Copy enum.
    pub(crate) fn can_snap_group_session_action(&self, action: &Action) -> bool {
        if !self.group_actions_safe() {
            return false;
        }
        match action {
            Action::SnapGroupSaveSession => {
                self.session_path(None).is_some()
                    && self
                        .focused_window()
                        .is_some_and(|window| self.snap_groups.group_of(&window).is_some())
            }
            Action::SnapGroupRestoreSession => self.session_path(None).is_some(),
            Action::SnapGroupSaveProfile(name) => {
                self.session_path(Some(name)).is_some()
                    && self
                        .focused_window()
                        .is_some_and(|window| self.snap_groups.group_of(&window).is_some())
            }
            Action::SnapGroupRestoreProfile(name) => self.session_path(Some(name)).is_some(),
            Action::SnapGroupLaunchProfile(name) => {
                self.session_path(Some(name)).is_some()
                    && self.config.snap_group_launch.contains_key(name)
            }
            _ => false,
        }
    }

    fn group_session_occupied(&self) -> Vec<Rectangle<i32, Logical>> {
        let usable = self.usable_area();
        self.stack
            .visible_bottom_to_top()
            .filter_map(|window| {
                let side = with_extra(window, |extra| extra.placement.side())?;
                snap_rect(usable, side, SizeLimits::default())
                    .or_else(|| self.space.element_geometry(window))
            })
            .collect()
    }

    fn session_snapshot(&self) -> Option<Snapshot> {
        let anchor = self.focused_window()?;
        self.session_snapshot_for(&anchor)
    }

    fn session_snapshot_for(&self, anchor: &Window) -> Option<Snapshot> {
        let group = self.snap_groups.group_of(anchor)?;
        let workspace = self.stack.active_workspace();
        if group.workspace != workspace || group.members.iter().any(|w| !self.stack.is_visible(w)) {
            return None;
        }
        let mut members = Vec::new();
        let mut placements = Vec::new();
        // Save bottom-to-top order, not group creation order.
        for window in self
            .stack
            .visible_bottom_to_top()
            .filter(|w| group.members.contains(w))
        {
            let (_, app_id) = title_and_app_id(window);
            if self
                .stack
                .all_with_workspace()
                .filter(|(w, _)| title_and_app_id(w).1 == app_id)
                .count()
                != 1
                || self
                    .unmapped
                    .iter()
                    .any(|w| title_and_app_id(w).1 == app_id)
            {
                return None;
            }
            let side = with_extra(window, |extra| extra.placement.side())?;
            placements.push((side, window_size_limits(window)));
            members.push(Member { app_id, side });
        }
        if !group_session::fits(self.usable_area(), &placements, &[]) {
            return None;
        }
        Snapshot::new(workspace, members).ok()
    }

    pub(crate) fn session_path(&self, name: Option<&str>) -> Option<std::path::PathBuf> {
        if !self.config.snap_group_session {
            return None;
        }
        let legacy = self.group_session_path.as_deref()?;
        match name {
            None => Some(legacy.to_owned()),
            Some(name) if self.config.snap_group_profiles.contains(name) => {
                group_session::profile_path(legacy, name)
            }
            _ => None,
        }
    }

    pub fn save_snap_group_session(&mut self, name: Option<&str>) {
        if !self.group_actions_safe() || !self.config.snap_group_session {
            return;
        }
        let Some(path) = self.session_path(name) else {
            return;
        };
        let Some(snapshot) = self.session_snapshot() else {
            warn!("snap group session not saved: requires visible members, unique app ids and compatible nonoverlapping geometry");
            return;
        };
        match group_session::save(&path, &snapshot) {
            Ok(()) => info!(
                profile = name.unwrap_or("legacy"),
                count = snapshot.members.len(),
                "snap group session saved"
            ),
            Err(err) => warn!(%err,"snap group session save failed"),
        }
    }

    /// Explicit IPC uses the top visible window under the shell layer. The
    /// preview token binds workspace, every member identity and saved geometry.
    pub(crate) fn group_control_target(&self) -> Option<(String, Snapshot)> {
        if !self.group_control_safe() || self.top_fullscreen_window().is_some() {
            return None;
        }
        let anchor = self.stack.top_visible()?;
        let snapshot = self.session_snapshot_for(anchor)?;
        let group = self.snap_groups.group_of(anchor)?;
        use std::hash::{Hash, Hasher};
        let mut hash = std::collections::hash_map::DefaultHasher::new();
        snapshot.encode().hash(&mut hash);
        State::foreign_identifier(anchor)?.hash(&mut hash);
        for window in &group.members {
            State::foreign_identifier(window)?.hash(&mut hash);
        }
        Some((format!("{:016x}", hash.finish()), snapshot))
    }

    pub(crate) fn control_save_group(
        &mut self,
        path: &std::path::Path,
        target: &str,
    ) -> Result<usize, &'static str> {
        let (token, snapshot) = self.group_control_target().ok_or("no-group")?;
        if token != target {
            return Err("stale-target");
        }
        group_session::save(path, &snapshot).map_err(|_| "save-failed")?;
        Ok(snapshot.members.len())
    }

    pub fn restore_snap_group_session(&mut self, name: Option<&str>) {
        if !self.group_actions_safe() || !self.config.snap_group_session {
            return;
        }
        let Some(path) = self.session_path(name) else {
            return;
        };
        let snapshot = match group_session::load(&path) {
            Ok(snapshot) => snapshot,
            Err(err) => {
                warn!(%err,"snap group session read failed");
                return;
            }
        };
        match self.control_restore_group(snapshot, false) {
            Ok(count) => info!(
                profile = name.unwrap_or("legacy"),
                count, "snap group session restored"
            ),
            Err(reason) => warn!(reason, "snap group session restore rejected"),
        }
    }

    /// Inspect all mapped and known unmapped windows; missing is retryable,
    /// but ambiguity or an ineligible mapped window ends the transaction.
    pub(crate) fn auto_restore_readiness(
        &self,
        snapshot: &Snapshot,
    ) -> Result<(usize, Vec<String>), &'static str> {
        if !self.group_control_safe() {
            return Err("busy");
        }
        if snapshot.workspace != self.stack.active_workspace()
            || self.top_fullscreen_window().is_some()
        {
            return Err("workspace-or-fullscreen");
        }
        let mapped: Vec<_> = self
            .stack
            .all_with_workspace()
            .map(|(w, _)| (title_and_app_id(w).1, w))
            .collect();
        let unmapped: Vec<_> = self
            .unmapped
            .iter()
            .map(|w| title_and_app_id(w).1)
            .collect();
        let mut ids = Vec::new();
        let mut placements = Vec::new();
        for member in &snapshot.members {
            let mut matches = mapped.iter().filter(|(id, _)| id == &member.app_id);
            let first = matches.next();
            let pending = unmapped.iter().filter(|id| *id == &member.app_id).count();
            if matches.next().is_some() || pending + (if first.is_some() { 1 } else { 0 }) > 1 {
                return Err("ambiguous-window");
            }
            let limits = if let Some((_, window)) = first {
                if !self.can_move_floating(window)
                    || window.toplevel().is_none()
                    || self.snap_groups.group_of(window).is_some()
                {
                    return Err("window-ineligible");
                }
                ids.push(State::foreign_identifier(window).ok_or("window-ineligible")?);
                window_size_limits(window)
            } else {
                SizeLimits::default()
            };
            placements.push((member.side, limits));
        }
        if !group_session::fits(
            self.usable_area(),
            &placements,
            &self.group_session_occupied(),
        ) {
            return Err("geometry-conflict");
        }
        Ok((ids.len(), ids))
    }

    pub(crate) fn control_restore_group(
        &mut self,
        snapshot: Snapshot,
        preserve_layer: bool,
    ) -> Result<usize, &'static str> {
        if !self.group_control_safe() {
            return Err("busy");
        }
        if snapshot.workspace != self.stack.active_workspace()
            || self.top_fullscreen_window().is_some()
        {
            return Err("workspace-or-fullscreen");
        }
        let windows: Vec<_> = self
            .stack
            .all_with_workspace()
            .map(|(w, _)| (title_and_app_id(w).1, w.clone()))
            .collect();
        if self.profile_has_unmapped_member(&snapshot) {
            return Err("pending-window");
        }
        let Some(matches) = snapshot.resolve(&windows) else {
            return Err("missing-or-ambiguous");
        };
        let mut placements = Vec::new();
        for (window, side) in &matches {
            if !self.can_move_floating(window)
                || window.toplevel().is_none()
                || self.snap_groups.group_of(window).is_some()
            {
                return Err("window-ineligible");
            }
            placements.push((*side, window_size_limits(window)));
        }
        if !group_session::fits(
            self.usable_area(),
            &placements,
            &self.group_session_occupied(),
        ) {
            return Err("geometry-conflict");
        }
        let members: Vec<_> = matches.iter().map(|(w, _)| w.clone()).collect();
        if !self.snap_groups.can_create(snapshot.workspace, &members) {
            return Err("group-capacity");
        }
        // All model/geometry checks precede the first mutation. No event
        // dispatch between members; app configure acknowledgements are async.
        self.clear_snap_assist();
        for (window, side) in &matches {
            self.apply_snap(window, *side, None);
            self.stack.raise(window);
        }
        let count = members.len();
        let created = self.snap_groups.create(snapshot.workspace, members);
        debug_assert!(created);
        self.requested_window_focus = None;
        if !preserve_layer {
            self.requested_layer = None;
        }
        self.sync_space();
        self.update_focus();
        self.refresh_workspace_pointer();
        Ok(count)
    }

    fn profile_has_unmapped_member(&self, snapshot: &Snapshot) -> bool {
        self.unmapped.iter().any(|w| {
            let (_, id) = title_and_app_id(w);
            snapshot.members.iter().any(|m| m.app_id == id)
        })
    }

    /// Launch and restore are deliberately separate explicit actions:
    /// applications can take time to map, or open several windows.
    pub fn launch_snap_group_profile(&mut self, name: &str) {
        if !self.group_actions_safe() {
            return;
        }
        let Some(path) = self.session_path(Some(name)) else {
            return;
        };
        let snapshot = match group_session::load(&path) {
            Ok(snapshot) => snapshot,
            Err(err) => {
                warn!(%err,"group profile launch: cannot read snapshot");
                return;
            }
        };
        match self.control_launch_group(name, snapshot) {
            Ok(count) => info!(profile = name, count, "group profile launch requested"),
            Err(reason) => warn!(reason, "group profile launch rejected"),
        }
    }

    pub(crate) fn control_launch_group(
        &mut self,
        name: &str,
        snapshot: Snapshot,
    ) -> Result<usize, &'static str> {
        if !self.group_control_safe() {
            return Err("busy");
        }
        let allowed = self
            .config
            .snap_group_launch
            .get(name)
            .ok_or("no-allowlist")?;
        if snapshot.workspace != self.stack.active_workspace()
            || self.top_fullscreen_window().is_some()
        {
            return Err("workspace-or-fullscreen");
        }
        let windows: Vec<_> = self
            .stack
            .all_with_workspace()
            .map(|(w, _)| (title_and_app_id(w).1, w.clone()))
            .collect();
        // Unmapped windows with a matching ID may already be starting. Do
        // not launch a duplicate, or proceed before those clients map.
        if self.profile_has_unmapped_member(&snapshot) {
            return Err("pending-window");
        }
        let ids: Vec<_> = windows.iter().map(|(id, _)| id.clone()).collect();
        let plan = match group_session::launch_plan(&snapshot, &ids, allowed) {
            Ok(plan) => plan,
            Err(_) => return Err("allowlist-or-ambiguous"),
        };
        let mut placements = Vec::new();
        for member in &snapshot.members {
            let limits =
                if let Some((_, window)) = windows.iter().find(|(id, _)| id == &member.app_id) {
                    if !self.can_move_floating(window)
                        || window.toplevel().is_none()
                        || self.snap_groups.group_of(window).is_some()
                    {
                        return Err("window-ineligible");
                    }
                    window_size_limits(window)
                } else {
                    SizeLimits::default()
                };
            placements.push((member.side, limits));
        }
        if !group_session::fits(
            self.usable_area(),
            &placements,
            &self.group_session_occupied(),
        ) {
            return Err("geometry-conflict");
        }
        let now = std::time::Instant::now();
        if !self.group_launch_throttle.ready(&plan, now) {
            return Err("launch-cooldown");
        }
        self.group_launch_throttle.record(&plan, now);
        for (_, argv) in &plan {
            crate::spawn::spawn(argv, &self.socket_name);
        }
        Ok(plan.len())
    }

    /// Move an entire group from any workspace, without switching the active
    /// workspace or changing individual minimization/hidden ownership.
    pub(crate) fn overview_move_group(
        &mut self,
        anchor: &Window,
        source: u8,
        destination: u8,
    ) -> bool {
        if !self.group_control_safe() {
            return false;
        }
        let Some(group) = self.snap_groups.group_of(anchor) else {
            return false;
        };
        if group.workspace != source {
            return false;
        }
        let members = group.members.clone();
        // Refuse to move a group whose remembered snap no longer fits;
        // otherwise the active-space refit could detach members immediately.
        let usable = self.usable_area();
        if members.iter().any(|w| {
            with_extra(w, |extra| extra.placement.side())
                .and_then(|side| snap_rect(usable, side, window_size_limits(w)))
                .is_none()
        }) {
            return false;
        }
        let visible: Vec<_> = self
            .stack
            .visible_bottom_to_top()
            .filter(|w| members.contains(w))
            .cloned()
            .collect();
        if !self
            .snap_groups
            .relocate_with_stack(&mut self.stack, anchor, source, destination)
        {
            return false;
        }
        self.clear_snap_assist();
        for window in &visible {
            self.hide_workspace_window(window);
        }
        for window in &members {
            self.clear_drag_snap_for(window);
        }
        // Moving INTO the active workspace requires mapping non-minimized
        // members, unlike the original active-to-inactive shortcut.
        if destination == self.stack.active_workspace() {
            let usable = self.usable_area();
            let arriving: Vec<_> = self
                .stack
                .visible_bottom_to_top()
                .filter(|w| members.contains(w))
                .cloned()
                .collect();
            for window in arriving {
                let location = with_extra(&window, |extra| extra.minimized_at.take())
                    .unwrap_or_else(|| place_new_window(usable, window.geometry().size, &[]));
                self.space.map_element(window, location, false);
            }
        }
        if source == self.stack.active_workspace() || destination == self.stack.active_workspace() {
            self.requested_window_focus = None;
            self.refit_windows();
            self.update_focus();
            self.refresh_workspace_pointer();
        }
        self.refresh_membership_subscribers();
        debug!(
            source,
            destination,
            count = members.len(),
            "snap group moved"
        );
        true
    }
}

#[cfg(test)]
mod snap_assist_tests;

#[cfg(test)]
#[path = "shell/placement_tests.rs"]
mod placement_tests;

#[cfg(test)]
mod directional_focus_tests;

#[cfg(test)]
mod keyboard_geometry_tests;

#[cfg(test)]
mod batch_layout_tests;

#[cfg(test)]
mod workspace_navigation_tests;

#[cfg(test)]
mod app_window_tests;

#[cfg(test)]
mod focus_isolation_tests;

#[cfg(test)]
mod transient_tests;

#[cfg(test)]
mod multi_output_tests {
    use crate::{backend::headless, test_support::TestServer};

    #[test]
    fn output_routing_respects_boundary_and_rejects_points_outside_all_outputs() {
        let mut server = TestServer::new();
        let extra = headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)])
            .expect("second output");
        server.state.add_extra_outputs(extra);
        assert_eq!(server.state.output_at((799.0, 10.0).into()), Some(&server.state.output));
        assert_eq!(server.state.output_at((800.0, 10.0).into()), Some(&server.state.extra_outputs[0].output));
        assert!(server.state.output_at((1440.0, 10.0).into()).is_none());
        assert!(server.state.output_at((800.0, 480.0).into()).is_none());
    }
}
