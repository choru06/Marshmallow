// SPDX-License-Identifier: GPL-3.0-or-later
//! Window-management glue: applies the pure rules in `crate::wm` to Smithay's
//! `Space`, xdg toplevel state, keyboard focus and the foreign-toplevel list.

use std::cell::RefCell;

use smithay::{
    desktop::{layer_map_for_output, Window, WindowSurfaceType},
    reexports::{
        wayland_protocols::xdg::shell::server::xdg_toplevel,
        wayland_server::{protocol::wl_surface::WlSurface, Resource},
    },
    utils::{Logical, Point, Rectangle, SERIAL_COUNTER},
    wayland::{
        compositor::with_states,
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
    state::State,
    group_session::{self, Snapshot, Member},
    wm::{
        focus::{choose_focus, FocusInputs, FocusTarget, Interactivity, LayerCandidate, LayerLevel},
        geometry::{drag_snap_target, drag_zone_target, fit_size, keep_reachable, place_new_window, snap_rect, PlacementMemory, SizeLimits, SnapSide},
        stack::DesktopChange,
        snap_assist::{self, Candidate, Card, Suggestion},
    },
};

/// Compositor-side bookkeeping attached to each window's user data.
#[derive(Debug, Default)]
struct WindowExtra {
    /// Original floating geometry, preserved across snap/maximize/fullscreen.
    placement: PlacementMemory,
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

/// The anchor stays focused until the user explicitly accepts a suggestion.
#[derive(Clone)]
pub struct SnapAssist {
    anchor: Window,
    anchor_side: SnapSide,
    selected: Suggestion<Window>,
    cards: Vec<Card<Window>>,
}

impl State {
    pub fn output_geometry(&self) -> Rectangle<i32, Logical> {
        self.space.output_geometry(&self.output).unwrap_or_default()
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
        let map = layer_map_for_output(&self.output);
        let layer = map.layer_for_surface(surface, WindowSurfaceType::TOPLEVEL)?;
        let mut geometry = map.layer_geometry(layer)?;
        geometry.loc += self.output_geometry().loc;
        Some(geometry)
    }

    pub fn top_fullscreen_window(&self) -> Option<Window> {
        self.stack
            .top_visible()
            .filter(|window| has_state(window, xdg_toplevel::State::Fullscreen))
            .cloned()
    }

    /// Makes the Space's z-order match the stack.
    fn sync_space(&mut self) {
        let visible: Vec<Window> = self.stack.visible_bottom_to_top().cloned().collect();
        for window in &visible {
            self.space.raise_element(window, false);
        }
        self.needs_redraw = true;
    }

    pub fn map_window(&mut self, window: Window) {
        self.unmapped.retain(|other| other != &window);
        let output = self.output_geometry();
        let usable = self.usable_area();
        let location = if has_state(&window, xdg_toplevel::State::Fullscreen) {
            output.loc
        } else if has_state(&window, xdg_toplevel::State::Maximized) {
            usable.loc
        } else {
            let occupied: Vec<_> = self
                .stack
                .visible_bottom_to_top()
                .filter_map(|other| self.space.element_location(other))
                .collect();
            place_new_window(usable, window.geometry().size, &occupied)
        };
        self.space.map_element(window.clone(), location, false);
        self.stack.push(window.clone());
        self.publish_toplevel(&window);
        let (title, app_id) = title_and_app_id(&window);
        debug!(title, app_id, x = location.x, y = location.y, "window mapped");
        self.sync_space();
        self.update_focus();
    }

    /// The client removed its buffer; it may map again later.
    pub fn unmap_window(&mut self, window: &Window) {
        self.snap_groups.detach(window);
        self.clear_snap_assist_for(window);
        self.clear_drag_snap_for(window);
        if self.is_snapped(window) {
            with_extra(window, |extra| { extra.placement = PlacementMemory::default(); });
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
        self.needs_redraw = true;
        self.update_focus();
    }

    pub fn remove_window(&mut self, window: &Window) {
        self.snap_groups.detach(window);
        self.clear_snap_assist_for(window);
        self.clear_drag_snap_for(window);
        self.space.unmap_elem(window);
        self.stack.remove(window);
        self.unmapped.retain(|other| other != window);
        self.retract_toplevel(window);
        self.needs_redraw = true;
        self.update_focus();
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
        self.auto_restore=None;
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
        true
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
    /// Geometry in logical output coordinates, including inactive windows.
    pub(crate) fn overview_geometry(&self,window:&Window)->Option<Rectangle<i32,Logical>> {
        if let Some(side)=with_extra(window,|extra|extra.placement.side()) {
            return snap_rect(self.usable_area(),side,window_size_limits(window));
        }
        self.space.element_geometry(window).or_else(|| {
            let loc=with_extra(window,|extra|extra.minimized_at)?;
            Some(Rectangle::new(loc,window.geometry().size))
        })
    }

    /// Raise only the visible members of a group after explicit overview
    /// selection; individually minimized members stay minimized.
    pub(crate) fn overview_activate_group(&mut self,anchor:&Window,workspace:u8)->bool {
        if !self.group_control_safe() { return false; }
        let Some(group)=self.snap_groups.group_of(anchor) else { return false; };
        if group.workspace!=workspace || group.members.iter().any(|w|self.stack.workspace_of(w)!=Some(workspace))
            || group.members.iter().all(|w|self.stack.is_minimized(w)) { return false; }
        let members=group.members.clone();
        if workspace!=self.stack.active_workspace()&&!self.switch_workspace(workspace) { return false; }
        let ordered:Vec<_>=self.stack.visible_bottom_to_top().filter(|w|members.contains(w)).cloned().collect();
        for window in &ordered { self.stack.raise(window); }
        self.requested_layer=None;
        self.sync_space();
        self.update_focus();
        self.refresh_workspace_pointer();
        true
    }

    pub fn cycle_windows(&mut self, reverse: bool) {
        if self.lock.is_locked() || self.focused_window().is_none() {
            return;
        }
        if self.stack.cycle_visible(reverse) {
            self.sync_space();
            self.update_focus();
        }
    }

    /// Re-evaluates the focus policy and applies the result if it changed.
    pub fn update_focus(&mut self) {
        let layers: Vec<LayerCandidate<WlSurface>> = layer_map_for_output(&self.output)
            .layers()
            .map(|layer| LayerCandidate {
                id: layer.wl_surface().clone(),
                level: layer_level(layer.layer()),
                interactivity: interactivity(layer.cached_state().keyboard_interactivity),
            })
            .collect();
        let top_window = self
            .stack
            .top_visible()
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
        debug!(?target, "keyboard focus");
        self.clear_snap_assist();
        self.focus = target.clone();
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
        if let Some(keyboard) = self.seat.get_keyboard() {
            keyboard.set_focus(self, surface, SERIAL_COUNTER.next_serial());
        }
    }

    /// Layer surfaces changed: exclusive zones and focus may have changed too.
    pub fn layers_changed(&mut self) {
        let usable = self.usable_area();
        if usable != self.usable_area {
            self.usable_area = usable;
            self.refit_windows();
        }
        self.needs_redraw = true;
        self.update_focus();
    }

    /// The output changed size.
    pub fn output_layout_changed(&mut self) {
        layer_map_for_output(&self.output).arrange();
        if let Some(surface) = &self.lock_surface {
            self.configure_lock_surface(surface);
        }
        self.usable_area = self.usable_area();
        self.refit_windows();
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
                        let clamped = keep_reachable(location, window.geometry().size, usable);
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
        self.clear_snap_assist();
        self.apply_snap(window, side, None);
        if self.config.auto_snap_assist
            && with_extra(window, |extra| extra.placement.side()) == Some(side)
            && self.focused_window().as_ref() == Some(window) {
            self.next_snap_assist();
        }
    }

    pub fn snap_window_from_drag(&mut self, window: &Window, side: SnapSide, original: Rectangle<i32, Logical>) {
        self.clear_snap_assist();
        if self.can_move_floating(window) && self.focused_window().as_ref() == Some(window) {
            self.apply_snap(window, side, Some(original));
            if self.config.auto_snap_assist
            && with_extra(window, |extra| extra.placement.side()) == Some(side)
            && self.focused_window().as_ref() == Some(window) {
                self.next_snap_assist();
            }
        }
    }

    pub fn clear_snap_assist(&mut self) {
        self.assist_pointer.cancel();
        self.assist_touch.cancel();
        if self.snap_assist.take().is_some() {
            self.needs_redraw = true;
        }
    }

    fn clear_snap_assist_for(&mut self, window: &Window) {
        if self.snap_assist.as_ref().is_some_and(|session| &session.anchor == window || &session.selected.window == window
            || session.cards.iter().any(|card| &card.choice.window == window)) {
            self.clear_snap_assist();
        }
    }

    fn assist_anchor(&self) -> Option<(Window, SnapSide)> {
        if !self.can_toggle_desktop() || self.seat.keyboard_shortcuts_inhibited()
            || self.drag_snap.is_some() || self.top_fullscreen_window().is_some()
            || !self.client_touch_slots.is_empty()
            || self.seat.get_touch().is_some_and(|touch| touch.is_grabbed()) {
            return None;
        }
        let anchor = self.focused_window()?;
        if !self.stack.is_visible(&anchor) {
            return None;
        }
        let side = with_extra(&anchor, |extra| extra.placement.side())?;
        Some((anchor, side))
    }

    pub fn can_offer_snap_assist(&self) -> bool {
        self.assist_anchor().is_some()
    }

    fn assist_occupied(&self) -> Vec<Rectangle<i32, Logical>> {
        let usable = self.usable_area();
        self.stack.visible_bottom_to_top().filter_map(|window| {
            let side = with_extra(window, |extra| extra.placement.side())?;
            snap_rect(usable, side, SizeLimits::default())
                .or_else(|| self.space.element_geometry(window))
        }).collect()
    }

    fn assist_targets(&self, side: SnapSide) -> Vec<(SnapSide, Rectangle<i32, Logical>)> {
        let sides = snap_assist::family(side, self.config.snap_zones.values().copied());
        snap_assist::vacant(self.usable_area(), sides, &self.assist_occupied())
    }

    fn assist_candidate(&self, window: &Window) -> Option<Candidate<Window>> {
        if !self.can_move_floating(window) || window.toplevel().is_none() {
            return None;
        }
        let source = self.space.element_geometry(window)?;
        if !snap_assist::overlaps(source, self.usable_area()) {
            return None;
        }
        Some(Candidate { window: window.clone(), source, limits: window_size_limits(window) })
    }

    pub fn next_snap_assist(&mut self) {
        let Some((anchor, side)) = self.assist_anchor() else {
            self.clear_snap_assist();
            return;
        };
        let targets = self.assist_targets(side);
        let candidates: Vec<_> = self.stack.visible_bottom_to_top().rev()
            .filter(|window| *window != &anchor)
            .filter_map(|window| self.assist_candidate(window))
            .take(snap_assist::MAX_CANDIDATES).collect();
        let choices = snap_assist::suggestions(self.usable_area(), &targets, &candidates);
        if choices.is_empty() {
            self.clear_snap_assist();
            return;
        }
        let previous = self.snap_assist.as_ref().filter(|session| session.anchor == anchor && session.anchor_side == side);
        let index = previous.and_then(|session| choices.iter().position(|choice| choice == &session.selected))
            .map_or(0, |index| (index + 1) % choices.len());
        self.assist_pointer.cancel();
        self.assist_touch.cancel();
        let selected = choices[index].clone();
        let cards = snap_assist::cards(&choices, &selected);
        self.snap_assist = Some(SnapAssist { anchor, anchor_side: side, selected, cards });
        self.needs_redraw = true;
    }

    fn valid_snap_assist(&self) -> Option<&SnapAssist> {
        let session = self.snap_assist.as_ref()?;
        let (anchor, side) = self.assist_anchor()?;
        if anchor != session.anchor || side != session.anchor_side {
            return None;
        }
        if !self.valid_assist_choice(side, &session.selected)
            || session.cards.iter().any(|card| !self.valid_assist_choice(side, &card.choice)) {
            return None;
        }
        Some(session)
    }

    fn valid_assist_choice(&self, side: SnapSide, selected: &Suggestion<Window>) -> bool {
        let Some(candidate) = self.assist_candidate(&selected.window) else { return false; };
        // Recheck only the selected pair, not the full ranking, on each
        // render/dispatch. The selection remains immutable until accepted.
        if candidate.source != selected.source
            || snap_rect(self.usable_area(), selected.side, candidate.limits) != Some(selected.target)
            || !snap_assist::family(side, self.config.snap_zones.values().copied()).contains(&selected.side)
            || self.assist_occupied().iter().any(|rect| snap_assist::overlaps(selected.target, *rect)) {
            return false;
        }
        true
    }

    pub fn validate_snap_assist(&mut self) {
        if self.snap_assist.is_some() && self.valid_snap_assist().is_none() {
            self.clear_snap_assist();
        }
    }

    /// Source and destination highlights remain available to keyboard users.
    pub fn snap_assist_preview(&self) -> Option<(Rectangle<i32, Logical>, Rectangle<i32, Logical>)> {
        let selected = &self.valid_snap_assist()?.selected;
        Some((selected.source, selected.target))
    }

    pub fn snap_assist_cards(&self) -> &[Card<Window>] {
        self.valid_snap_assist().map_or(&[], |session| session.cards.as_slice())
    }

    /// Shell layers are above the chooser, so their input remains theirs.
    pub fn assist_card_at(&self, point: Point<f64, Logical>) -> Option<Card<Window>> {
        let card = self.snap_assist_cards().iter().find(|card| snap_assist::contains(card.rect,point))?;
        if self.hit_test(point).is_some_and(|(hit, _, _)| matches!(hit, Hit::Layer(_) | Hit::Lock)) {
            return None;
        }
        Some(card.clone())
    }

    pub fn accept_assist_card(&mut self, card: Card<Window>) {
        let selected = self.snap_assist_cards().iter().find(|current| **current==card)
            .map(|current| current.choice.clone());
        self.accept_assist_choice(selected);
    }

    pub fn accept_snap_assist(&mut self) {
        let selected = self.valid_snap_assist().map(|session| session.selected.clone());
        self.accept_assist_choice(selected);
    }

    fn accept_assist_choice(&mut self, selected: Option<Suggestion<Window>>) {
        let anchor = self.valid_snap_assist().map(|session| session.anchor.clone());
        self.clear_snap_assist();
        let Some(selected) = selected else { return; };
        // The original floating geometry is recorded by the shared snap path.
        self.apply_snap(&selected.window, selected.side, None);
        if with_extra(&selected.window, |extra| extra.placement.side()) == Some(selected.side) {
            if let Some(anchor) = anchor {
                if self.stack.is_visible(&anchor) && self.is_snapped(&anchor) {
                    self.snap_groups.link(self.stack.active_workspace(), &anchor, &selected.window);
                }
            }
            self.activate_window(&selected.window);
            self.refresh_workspace_pointer();
        }
    }

    fn apply_snap(&mut self, window: &Window, side: SnapSide, original: Option<Rectangle<i32, Logical>>) {
        if self.lock.is_locked() || !self.stack.is_visible(window)
            || has_state(window, xdg_toplevel::State::Fullscreen)
        {
            return;
        }
        let previous = with_extra(window, |extra| extra.placement.side());
        if previous == Some(side) {
            self.unsnap_window(window);
            self.sync_space();
            return;
        }
        let Some(rect) = snap_rect(self.usable_area(), side, window_size_limits(window)) else {
            return;
        };
        let Some(toplevel) = window.toplevel() else { return; };
        self.snap_groups.detach(window);
        let current = original.or_else(|| self.window_geometry_for_restore(window));
        with_extra(window, |extra| extra.placement.enter(current, Some(side)));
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
        let restore = with_extra(window, |extra| extra.placement.restore());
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
        self.snap_groups.detach(window);
        if maximized {
            self.clear_drag_snap_for(window);
            let usable = self.usable_area();
            let current = self.window_geometry_for_restore(window);
            with_extra(window, |extra| extra.placement.enter(current, None));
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
        self.snap_groups.detach(window);
        if fullscreen {
            self.clear_drag_snap_for(window);
            let output = self.output_geometry();
            let current = self.window_geometry_for_restore(window);
            let was_maximized = has_state(window, xdg_toplevel::State::Maximized);
            with_extra(window, |extra| extra.placement.enter(current, None));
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
    }

    pub(crate) fn group_control_safe(&self) -> bool {
        self.can_toggle_desktop() && !self.seat.keyboard_shortcuts_inhibited()
            && self.drag_snap.is_none() && !self.assist_pointer.active()
            && !self.assist_touch.active() && self.client_touch_slots.is_empty()
            && !self.seat.get_touch().is_some_and(|touch| touch.is_grabbed())
    }

    fn group_actions_safe(&self) -> bool {
        self.group_control_safe() && !matches!(self.focus.as_ref(), Some(FocusTarget::Layer(_)))
    }

    pub fn can_snap_group_action(&self, action: &crate::config::Action) -> bool {
        use crate::config::Action::*;
        if !self.group_actions_safe() { return false; }
        let focus=self.focused_window();
        match action {
            SnapGroupNext => self.snap_groups.next_visible(self.stack.active_workspace(),
                focus.as_ref(), |w| self.stack.is_visible(w)).is_some(),
            SnapGroupMinimize | SnapGroupDissolve => focus.as_ref()
                .is_some_and(|w| self.snap_groups.group_of(w).is_some()),
            SnapGroupRestore => self.snap_groups.has_hidden(self.stack.active_workspace()),
            SnapGroupSaveSession => self.group_session_path.is_some() && self.config.snap_group_session
                && focus.as_ref().is_some_and(|w| self.snap_groups.group_of(w).is_some()),
            SnapGroupRestoreSession => self.group_session_path.is_some() && self.config.snap_group_session,
            SnapGroupSaveProfile(name) => self.session_path(Some(name)).is_some()
                && focus.as_ref().is_some_and(|w| self.snap_groups.group_of(w).is_some()),
            SnapGroupRestoreProfile(name) => self.session_path(Some(name)).is_some(),
            SnapGroupLaunchProfile(name) => self.session_path(Some(name)).is_some()
                && self.config.snap_group_launch.contains_key(name),
            SnapGroupCreate => focus.as_ref().is_some_and(|w| self.snap_groups.can_create(
                self.stack.active_workspace(),&self.manual_group_members(w))),
            SnapGroupMoveToWorkspace(destination) => focus.as_ref().is_some_and(|w| self.group_move_members(w,*destination).is_some()),
            _ => false,
        }
    }

    fn session_snapshot(&self) -> Option<Snapshot> {
        let anchor=self.focused_window()?;
        self.session_snapshot_for(&anchor)
    }

    fn session_snapshot_for(&self,anchor:&Window)->Option<Snapshot> {
        let group=self.snap_groups.group_of(anchor)?;
        let workspace=self.stack.active_workspace();
        if group.workspace!=workspace || group.members.iter().any(|w| !self.stack.is_visible(w)) {
            return None;
        }
        let mut members=Vec::new();
        let mut placements=Vec::new();
        // Save bottom-to-top order, not group creation order.
        for window in self.stack.visible_bottom_to_top().filter(|w| group.members.contains(w)) {
            let (_,app_id)=title_and_app_id(window);
            if self.stack.all_with_workspace().filter(|(w,_)| title_and_app_id(w).1==app_id).count()!=1
                || self.unmapped.iter().any(|w| title_and_app_id(w).1==app_id) {
                return None;
            }
            let side=with_extra(window,|extra| extra.placement.side())?;
            placements.push((side,window_size_limits(window)));
            members.push(Member { app_id, side });
        }
        if !group_session::fits(self.usable_area(),&placements,&[]) { return None; }
        Snapshot::new(workspace,members).ok()
    }

    pub(crate) fn session_path(&self,name:Option<&str>)->Option<std::path::PathBuf> {
        if !self.config.snap_group_session { return None; }
        let legacy=self.group_session_path.as_deref()?;
        match name {
            None=>Some(legacy.to_owned()),
            Some(name) if self.config.snap_group_profiles.contains(name)=>group_session::profile_path(legacy,name),
            _=>None,
        }
    }

    pub fn save_snap_group_session(&mut self,name:Option<&str>) {
        if !self.group_actions_safe() || !self.config.snap_group_session { return; }
        let Some(path)=self.session_path(name) else { return; };
        let Some(snapshot)=self.session_snapshot() else {
            warn!("snap group session not saved: requires visible members, unique app ids and compatible nonoverlapping geometry");
            return;
        };
        match group_session::save(&path,&snapshot) {
            Ok(())=>info!(profile=name.unwrap_or("legacy"),count=snapshot.members.len(),"snap group session saved"),
            Err(err)=>warn!(%err,"snap group session save failed"),
        }
    }

    /// Explicit IPC uses the top visible window under the shell layer. The
    /// preview token binds workspace, every member identity and saved geometry.
    pub(crate) fn group_control_target(&self)->Option<(String,Snapshot)> {
        if !self.group_control_safe() || self.top_fullscreen_window().is_some() { return None; }
        let anchor=self.stack.top_visible()?;
        let snapshot=self.session_snapshot_for(anchor)?;
        let group=self.snap_groups.group_of(anchor)?;
        use std::hash::{Hash,Hasher};
        let mut hash=std::collections::hash_map::DefaultHasher::new();
        snapshot.encode().hash(&mut hash);
        State::foreign_identifier(anchor)?.hash(&mut hash);
        for window in &group.members { State::foreign_identifier(window)?.hash(&mut hash); }
        Some((format!("{:016x}",hash.finish()),snapshot))
    }

    pub(crate) fn control_save_group(&mut self,path:&std::path::Path,target:&str)->Result<usize,&'static str> {
        let (token,snapshot)=self.group_control_target().ok_or("no-group")?;
        if token!=target { return Err("stale-target"); }
        group_session::save(path,&snapshot).map_err(|_|"save-failed")?;
        Ok(snapshot.members.len())
    }

    pub fn restore_snap_group_session(&mut self,name:Option<&str>) {
        if !self.group_actions_safe() || !self.config.snap_group_session { return; }
        let Some(path)=self.session_path(name) else { return; };
        let snapshot=match group_session::load(&path) {
            Ok(snapshot)=>snapshot,
            Err(err)=>{ warn!(%err,"snap group session read failed"); return; }
        };
        match self.control_restore_group(snapshot,false) {
            Ok(count)=>info!(profile=name.unwrap_or("legacy"),count,"snap group session restored"),
            Err(reason)=>warn!(reason,"snap group session restore rejected"),
        }
    }

    /// Inspect all mapped and known unmapped windows; missing is retryable,
    /// but ambiguity or an ineligible mapped window ends the transaction.
    pub(crate) fn auto_restore_readiness(&self,snapshot:&Snapshot)->Result<(usize,Vec<String>),&'static str> {
        if !self.group_control_safe() { return Err("busy"); }
        if snapshot.workspace!=self.stack.active_workspace() || self.top_fullscreen_window().is_some() {
            return Err("workspace-or-fullscreen");
        }
        let mapped:Vec<_>=self.stack.all_with_workspace().map(|(w,_)|(title_and_app_id(w).1,w)).collect();
        let unmapped:Vec<_>=self.unmapped.iter().map(|w|title_and_app_id(w).1).collect();
        let mut ids=Vec::new();
        let mut placements=Vec::new();
        for member in &snapshot.members {
            let mut matches=mapped.iter().filter(|(id,_)|id==&member.app_id);
            let first=matches.next();
            let pending=unmapped.iter().filter(|id|*id==&member.app_id).count();
            if matches.next().is_some() || pending+(if first.is_some() { 1 } else { 0 })>1 {
                return Err("ambiguous-window");
            }
            let limits=if let Some((_,window))=first {
                if !self.can_move_floating(window)||window.toplevel().is_none()||self.snap_groups.group_of(window).is_some() {
                    return Err("window-ineligible");
                }
                ids.push(State::foreign_identifier(window).ok_or("window-ineligible")?);
                window_size_limits(window)
            } else { SizeLimits::default() };
            placements.push((member.side,limits));
        }
        if !group_session::fits(self.usable_area(),&placements,&self.assist_occupied()) {
            return Err("geometry-conflict");
        }
        Ok((ids.len(),ids))
    }

    pub(crate) fn control_restore_group(&mut self,snapshot:Snapshot,preserve_layer:bool)->Result<usize,&'static str> {
        if !self.group_control_safe() { return Err("busy"); }
        if snapshot.workspace!=self.stack.active_workspace() || self.top_fullscreen_window().is_some() {
            return Err("workspace-or-fullscreen");
        }
        let windows:Vec<_>=self.stack.all_with_workspace().map(|(w,_)| (title_and_app_id(w).1,w.clone())).collect();
        if self.profile_has_unmapped_member(&snapshot) {
            return Err("pending-window");
        }
        let Some(matches)=snapshot.resolve(&windows) else {
            return Err("missing-or-ambiguous");
        };
        let mut placements=Vec::new();
        for (window,side) in &matches {
            if !self.can_move_floating(window) || window.toplevel().is_none() || self.snap_groups.group_of(window).is_some() {
                return Err("window-ineligible");
            }
            placements.push((*side,window_size_limits(window)));
        }
        if !group_session::fits(self.usable_area(),&placements,&self.assist_occupied()) {
            return Err("geometry-conflict");
        }
        let members:Vec<_>=matches.iter().map(|(w,_)| w.clone()).collect();
        if !self.snap_groups.can_create(snapshot.workspace,&members) { return Err("group-capacity"); }
        // All model/geometry checks precede the first mutation. No event
        // dispatch between members; app configure acknowledgements are async.
        self.clear_snap_assist();
        for (window,side) in &matches {
            self.apply_snap(window,*side,None);
            self.stack.raise(window);
        }
        let created=self.snap_groups.create(snapshot.workspace,&members);
        debug_assert!(created);
        if !preserve_layer { self.requested_layer=None; }
        self.sync_space();
        self.update_focus();
        self.refresh_workspace_pointer();
        Ok(members.len())
    }

    fn profile_has_unmapped_member(&self,snapshot:&Snapshot)->bool {
        self.unmapped.iter().any(|w| {
            let (_,id)=title_and_app_id(w);
            snapshot.members.iter().any(|m| m.app_id==id)
        })
    }

    /// Launch and restore are deliberately separate explicit actions:
    /// applications can take time to map, or open several windows.
    pub fn launch_snap_group_profile(&mut self,name:&str) {
        if !self.group_actions_safe() { return; }
        let Some(path)=self.session_path(Some(name)) else { return; };
        let snapshot=match group_session::load(&path) {
            Ok(snapshot)=>snapshot,
            Err(err)=>{ warn!(%err,"group profile launch: cannot read snapshot"); return; }
        };
        match self.control_launch_group(name,snapshot) {
            Ok(count)=>info!(profile=name,count,"group profile launch requested"),
            Err(reason)=>warn!(reason,"group profile launch rejected"),
        }
    }

    pub(crate) fn control_launch_group(&mut self,name:&str,snapshot:Snapshot)->Result<usize,&'static str> {
        if !self.group_control_safe() { return Err("busy"); }
        let allowed=self.config.snap_group_launch.get(name).ok_or("no-allowlist")?;
        if snapshot.workspace!=self.stack.active_workspace() || self.top_fullscreen_window().is_some() {
            return Err("workspace-or-fullscreen");
        }
        let windows:Vec<_>=self.stack.all_with_workspace().map(|(w,_)| (title_and_app_id(w).1,w.clone())).collect();
        // Unmapped windows with a matching ID may already be starting. Do
        // not launch a duplicate, or proceed before those clients map.
        if self.profile_has_unmapped_member(&snapshot) {
            return Err("pending-window");
        }
        let ids:Vec<_>=windows.iter().map(|(id,_)| id.clone()).collect();
        let plan=match group_session::launch_plan(&snapshot,&ids,allowed) {
            Ok(plan)=>plan,
            Err(_)=>return Err("allowlist-or-ambiguous"),
        };
        let mut placements=Vec::new();
        for member in &snapshot.members {
            let limits=if let Some((_,window))=windows.iter().find(|(id,_)| id==&member.app_id) {
                if !self.can_move_floating(window) || window.toplevel().is_none() || self.snap_groups.group_of(window).is_some() {
                    return Err("window-ineligible");
                }
                window_size_limits(window)
            } else { SizeLimits::default() };
            placements.push((member.side,limits));
        }
        if !group_session::fits(self.usable_area(),&placements,&self.assist_occupied()) {
            return Err("geometry-conflict");
        }
        let now=std::time::Instant::now();
        if !self.group_launch_throttle.ready(&plan,now) {
            return Err("launch-cooldown");
        }
        self.group_launch_throttle.record(&plan,now);
        for (_,argv) in &plan {
            crate::spawn::spawn(argv,&self.socket_name);
        }
        Ok(plan.len())
    }

    fn manual_group_members(&self, anchor: &Window) -> Vec<Window> {
        if self.top_fullscreen_window().is_some() || self.snap_groups.group_of(anchor).is_some() {
            return Vec::new();
        }
        let usable=self.usable_area();
        let candidates:Vec<_>=self.stack.visible_bottom_to_top().rev().filter_map(|window| {
            if self.snap_groups.group_of(window).is_some()
                || has_state(window,xdg_toplevel::State::Fullscreen)
                || has_state(window,xdg_toplevel::State::Maximized) { return None; }
            let side=with_extra(window,|extra| extra.placement.side())?;
            let rect=snap_rect(usable,side,window_size_limits(window))?;
            Some((window.clone(),rect))
        }).collect();
        crate::wm::snap_groups::connected_members(anchor,&candidates)
    }

    pub fn create_snap_group(&mut self) {
        if !self.group_actions_safe() { return; }
        let Some(anchor)=self.focused_window() else { return; };
        let members=self.manual_group_members(&anchor);
        if self.snap_groups.create(self.stack.active_workspace(),&members) {
            debug!(count=members.len(),"manual snap group created");
        }
    }

    fn group_move_members(&self, anchor: &Window, destination: u8) -> Option<Vec<Window>> {
        let source=self.stack.active_workspace();
        if source==destination || !(1..=crate::wm::stack::WORKSPACE_COUNT).contains(&destination) { return None; }
        let group=self.snap_groups.group_of(anchor)?;
        if group.workspace!=source || !self.stack.is_visible(anchor)
            || group.members.iter().any(|w| self.stack.workspace_of(w)!=Some(source)) { return None; }
        Some(group.members.clone())
    }

    pub fn move_snap_group_to_workspace(&mut self, destination: u8) {
        if !self.group_actions_safe() { return; }
        let Some(anchor)=self.focused_window() else { return; };
        if self.group_move_members(&anchor,destination).is_none() { return; }
        self.overview_move_group(&anchor,self.stack.active_workspace(),destination);
    }

    /// Move an entire group from any workspace, without switching the active
    /// workspace or changing individual minimization/hidden ownership.
    pub(crate) fn overview_move_group(&mut self,anchor:&Window,source:u8,destination:u8)->bool {
        if !self.group_control_safe() { return false; }
        let Some(group)=self.snap_groups.group_of(anchor) else { return false; };
        if group.workspace!=source { return false; }
        let members=group.members.clone();
        // Refuse to move a group whose remembered snap no longer fits;
        // otherwise the active-space refit could detach members immediately.
        let usable=self.usable_area();
        if members.iter().any(|w| with_extra(w,|extra|extra.placement.side())
            .and_then(|side|snap_rect(usable,side,window_size_limits(w))).is_none()) { return false; }
        let visible:Vec<_>=self.stack.visible_bottom_to_top().filter(|w|members.contains(w)).cloned().collect();
        if !self.snap_groups.move_with_stack(&mut self.stack,anchor,source,destination) { return false; }
        self.clear_snap_assist();
        for window in &visible { self.hide_workspace_window(window); }
        for window in &members { self.clear_drag_snap_for(window); }
        // Moving INTO the active workspace requires mapping non-minimized
        // members, unlike the original active-to-inactive shortcut.
        if destination==self.stack.active_workspace() {
            let usable=self.usable_area();
            let arriving:Vec<_>=self.stack.visible_bottom_to_top().filter(|w|members.contains(w)).cloned().collect();
            for window in arriving {
                let location=with_extra(&window,|extra|extra.minimized_at.take())
                    .unwrap_or_else(||place_new_window(usable,window.geometry().size,&[]));
                self.space.map_element(window,location,false);
            }
        }
        if source==self.stack.active_workspace()||destination==self.stack.active_workspace() {
            self.refit_windows();
            self.update_focus();
            self.refresh_workspace_pointer();
        }
        self.refresh_membership_subscribers();
        debug!(source,destination,count=members.len(),"snap group moved");
        true
    }

    /// Raise the visible members together without restoring separately hidden
    /// members. Preserve their relative stack order; focus updates once.
    pub fn next_snap_group(&mut self) {
        if !self.group_actions_safe() { return; }
        let focused=self.focused_window();
        let Some(members)=self.snap_groups.next_visible(self.stack.active_workspace(),
            focused.as_ref(), |w| self.stack.is_visible(w)) else { return; };
        let ordered: Vec<_>=self.stack.visible_bottom_to_top()
            .filter(|w| members.contains(w)).cloned().collect();
        for window in &ordered { self.stack.raise(window); }
        self.requested_layer=None;
        self.sync_space();
        self.update_focus();
        self.refresh_workspace_pointer();
    }

    pub fn minimize_snap_group(&mut self) {
        if !self.group_actions_safe() { return; }
        let Some(anchor)=self.focused_window() else { return; };
        let Some(group)=self.snap_groups.group_of(&anchor) else { return; };
        let batch: Vec<_>=self.stack.visible_bottom_to_top()
            .filter(|w| group.members.contains(w)).cloned().collect();
        let mut hidden=Vec::new();
        for window in batch {
            if self.stack.minimize(&window) {
                self.hide_workspace_window(&window);
                hidden.push(window);
            }
        }
        self.snap_groups.record_hidden(&anchor,&hidden);
        self.sync_space();
        self.update_focus();
        self.refresh_workspace_pointer();
    }

    pub fn restore_snap_group(&mut self) {
        if !self.group_actions_safe() { return; }
        let workspace=self.stack.active_workspace();
        let batch=self.snap_groups.take_latest_hidden(workspace);
        if batch.is_empty() { return; }
        let usable=self.usable_area();
        // Batch order is the order in which the windows were hidden.
        for window in batch {
            if self.stack.workspace_of(&window)!=Some(workspace) || !self.stack.restore(&window) {
                continue;
            }
            let location=with_extra(&window,|extra| extra.minimized_at.take())
                .unwrap_or_else(|| place_new_window(usable,window.geometry().size,&[]));
            self.space.map_element(window,location,false);
        }
        self.requested_layer=None;
        self.refit_windows();
        self.update_focus();
        self.refresh_workspace_pointer();
    }

    pub fn dissolve_snap_group(&mut self) {
        if !self.group_actions_safe() { return; }
        if let Some(window)=self.focused_window() {
            self.snap_groups.dissolve(&window);
        }
    }

    /// Show the desktop or restore the exact batch hidden by this action.
    pub fn toggle_desktop(&mut self) {
        if !self.can_toggle_desktop() {
            return;
        }
        match self.stack.toggle_desktop() {
            DesktopChange::Hidden(windows) => {
                for window in windows {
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

    pub fn minimize(&mut self, window: &Window) {
        self.snap_groups.forget_hidden(window);
        self.clear_drag_snap_for(window);
        if !self.stack.minimize(window) {
            return;
        }
        self.hide_workspace_window(window);
        self.needs_redraw = true;
        self.update_focus();
    }

    pub fn restore(&mut self, window: &Window) {
        self.snap_groups.forget_hidden(window);
        if !self.stack.restore(window) {
            return;
        }
        if !self.stack.is_visible(window) {
            return;
        }
        let usable = self.usable_area();
        let location = with_extra(window, |extra| extra.minimized_at.take())
            .unwrap_or_else(|| place_new_window(usable, window.geometry().size, &[]));
        self.space.map_element(window.clone(), location, false);
        self.requested_layer = None;
        self.refit_windows();
        self.update_focus();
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
        if self.lock.is_locked() {
            let surface = self.lock_wl_surface()?;
            return Some((Hit::Lock, surface.clone(), self.output_geometry().loc.to_f64()));
        }
        let output_loc = self.output_geometry().loc;
        let map = layer_map_for_output(&self.output);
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
        let fullscreen = self.top_fullscreen_window();
        if let Some(hit) = fullscreen.as_ref().and_then(window_hit) {
            return Some(hit);
        }
        if let Some(hit) = layer_hit(Layer::Top) {
            return Some(hit);
        }
        if let Some(hit) = self
            .stack
            .visible_bottom_to_top()
            .rev()
            .filter(|window| Some(*window) != fullscreen.as_ref())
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
                let wants_focus = layer_map_for_output(&self.output)
                    .layer_for_surface(surface, WindowSurfaceType::TOPLEVEL)
                    .is_some_and(|layer| {
                        layer.cached_state().keyboard_interactivity != KeyboardInteractivity::None
                    });
                if wants_focus && surface.is_alive() {
                    self.requested_layer = Some(surface.clone());
                    self.update_focus();
                }
            }
            Hit::Lock => {}
        }
    }
}
