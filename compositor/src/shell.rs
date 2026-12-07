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
use tracing::debug;

use crate::{
    state::State,
    wm::{
        focus::{choose_focus, FocusInputs, FocusTarget, Interactivity, LayerCandidate, LayerLevel},
        geometry::{auto_tile_plan, directional_score, drag_snap_target, fit_size, keep_reachable, place_new_window, snap_rect, tile_plan, tile_swap_target, viewport_page_range, viewport_page_target_at, viewport_weighted_plan, viewport_width_change, viewport_strip_plan, viewport_strip_width_change, strip_scroll_origin, strip_scroll_bounds, strip_swipe_target, strip_resize_plan, strip_swap_plan, strip_insert_plan, strip_drop_target, strip_drag_preview, strip_reorder_offsets, strip_settle_offsets, StripDragPreview, move_strip_item, StripResizePlan, viewport_translation, viewport_boundary, viewport_boundary_plan, ViewportBoundary, ViewportBoundaryPlan, ViewportWidthChange, DEFAULT_VIEWPORT_WEIGHT, FocusDirection, MAX_VIEWPORT_COLUMNS, ViewportClip, PlacementMemory, SizeLimits, SnapSide, TileMode},
        stack::DesktopChange,
    },
};

/// Immutable drag candidates plus the last applied plan. Revalidate
/// membership, hints and focus on every motion before applying anything.
enum BoundaryResizePlan {
    Page { boundary: ViewportBoundary, plan: ViewportBoundaryPlan },
    Strip { source: usize, plan: StripResizePlan },
}

pub(crate) struct StripReorderDrag {
    workspace: u8,
    area: Rectangle<i32, Logical>,
    columns: u8,
    windows: Vec<Window>,
    limits: Vec<SizeLimits>,
    weights: Vec<u32>,
    sides: Vec<SnapSide>,
    source: usize,
    start: Point<f64, Logical>,
    pointer: Point<f64, Logical>,
    center_from_pointer: f64,
    activated: bool,
    scroll: crate::wm::gesture::StripEdgeScroll,
    motion: Vec<crate::wm::animation::ReorderMotion>,
    tick: std::time::Instant,
}

impl StripReorderDrag {
    /// The preview and actual release share exactly the same validated
    /// drop target and plan, including the rounded autoscroll origin.
    fn drop_plan(&self) -> Option<(usize, Vec<SnapSide>)> {
        if !self.activated { return None; }
        let x = self.pointer.x - f64::from(self.area.loc.x);
        let y = self.pointer.y - f64::from(self.area.loc.y);
        if !(0.0..f64::from(self.area.size.w)).contains(&x)
            || !(0.0..f64::from(self.area.size.h)).contains(&y) { return None; }
        let center = x + self.center_from_pointer - f64::from(self.scroll.offset());
        let target = strip_drop_target(&self.sides, self.area.size.w, self.source, center)?;
        let plan = strip_insert_plan(self.area, &self.limits, &self.weights, &self.sides,
            self.source, target, self.columns, self.scroll.origin())?;
        Some((target, plan))
    }

    fn preview_geometry(&self, target: usize) -> Option<StripDragPreview> {
        let center = self.pointer.x - f64::from(self.area.loc.x) + self.center_from_pointer;
        strip_drag_preview(self.area, &self.sides, self.source, target, self.scroll.offset(), center)
    }

    /// Capture the same visual positions as the scene, not the target
    /// positions of in-flight neighbor animations.
    fn visual_origins(&self) -> Option<Vec<i32>> {
        let preview = self.drop_plan().and_then(|(target, _)| self.preview_geometry(target));
        self.sides.iter().enumerate().map(|(index, &side)| {
            if let Some(geometry) = preview {
                if index == self.source { return Some(geometry.ghost_origin.x); }
            }
            let rect = snap_rect(self.area, side, self.limits[index])?;
            let extra = if preview.is_some() { self.motion[index].offset() } else { 0 };
            i32::try_from(i64::from(rect.loc.x) + i64::from(self.scroll.offset()) + i64::from(extra)).ok()
        }).collect()
    }
}

/// Only live, explicitly minimized clients may be rendered while leaving.
/// Destroyed/unmapped clients never retain an animation reference.
pub(crate) struct WindowFade {
    window: Window,
    workspace: u8,
    output: Rectangle<i32, Logical>,
    usable: Rectangle<i32, Logical>,
    leaving: Option<Rectangle<i32, Logical>>,
    surface_geometry: Rectangle<i32, Logical>,
    transition: crate::wm::animation::OpacityTransition,
    tick: std::time::Instant,
}

const MAX_WINDOW_FADES: usize = 32;
const PREPARED_CLOSE_TTL: std::time::Duration = std::time::Duration::from_millis(500);

/// A short-lived capture made before a client's buffers are released.
/// Active animations retain only this object ID, never the Window or wl_buffer.
pub(crate) struct PreparedClose {
    id: smithay::reexports::wayland_server::backend::ObjectId,
    frame: crate::snapshot::CloseFrame,
    workspace: u8,
    output: Rectangle<i32, Logical>,
    usable: Rectangle<i32, Logical>,
    scale: f64,
    captured: std::time::Instant,
}

pub(crate) struct ClosedAnimation {
    prepared: PreparedClose,
    progress: crate::wm::animation::OpacityTransition,
    tick: std::time::Instant,
}

pub(crate) struct StripSettle {
    workspace: u8,
    area: Rectangle<i32, Logical>,
    entries: Vec<(Window, SnapSide, SizeLimits, Option<crate::wm::animation::ViewportSlide>)>,
    tick: std::time::Instant,
}

pub(crate) struct ViewportBoundaryDrag {
    workspace: u8,
    area: Rectangle<i32, Logical>,
    focus: Window,
    windows: Vec<Window>,
    limits: Vec<SizeLimits>,
    sides: Vec<SnapSide>,
    plan: BoundaryResizePlan,
    start_x: i32,
    current_x: i32,
}

/// Compositor-side bookkeeping attached to each window's user data.
#[derive(Debug, Default)]
struct WindowExtra {
    /// Original floating geometry, preserved across snap/maximize/fullscreen.
    placement: PlacementMemory,
    /// Last committed size hints considered by automatic layout.
    auto_layout_limits: Option<SizeLimits>,
    /// Per-window relative width preference, retained across workspace moves.
    viewport_weight: Option<u32>,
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

fn is_viewport_tile(window: &Window) -> bool {
    matches!(with_extra(window, |extra| extra.placement.side()), Some(SnapSide::Viewport(_)))
}

/// Do not trust a client's potentially oversized or stale buffer to decide
/// whether a parked tile is visible. Its assigned page is authoritative.
pub(crate) fn is_offscreen_tile(window: &Window) -> bool {
    matches!(with_extra(window, |extra| extra.placement.side()),
        Some(SnapSide::Viewport(cell)) if cell.offscreen())
}

pub(crate) fn viewport_clip(window: &Window, usable: Rectangle<i32, Logical>, offset: i32) -> ViewportClip {
    ViewportClip::for_side_at_offset(usable, with_extra(window, |extra| extra.placement.side()), offset)
}

/// Only viewport tiles move; floating windows and layers never do.
pub(crate) fn viewport_render_offset(window: &Window, offset: i32) -> i32 {
    if is_viewport_tile(window) { offset } else { 0 }
}

fn title_and_app_id(window: &Window) -> (String, String) {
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

    fn close_context_valid(&self, prepared: &PreparedClose) -> bool {
        !self.lock.is_locked() && !self.stack.auto_layout_enabled()
            && self.top_fullscreen_window().is_none()
            && self.stack.active_workspace() == prepared.workspace
            && self.output_geometry() == prepared.output
            && self.usable_area() == prepared.usable
            && self.output.current_scale().fractional_scale() == prepared.scale
    }

    /// Capture only explicit compositor closes or a root's null-buffer commit,
    /// while the old renderer state is still available. Failure is harmless.
    pub(crate) fn prepare_close_snapshot(&mut self, window: &Window) {
        let Some(surface) = window.wl_surface() else { return; };
        let id = surface.id();
        if self.prepared_close.as_ref().is_some_and(|p| p.id == id) {
            self.prepared_close = None;
        }
        if self.config.window_animation_ms == 0 || self.lock.is_locked()
            || self.stack.auto_layout_enabled() || self.top_fullscreen_window().is_some()
            || !self.stack.is_visible(window) || is_viewport_tile(window)
            || has_state(window, xdg_toplevel::State::Fullscreen)
            || !surface.is_alive()
            || self.closed_animations.len() >= crate::snapshot::MAX_CLOSE_SNAPSHOTS
        { return; }
        let Some(location) = self.space.element_location(window) else { return; };
        let rect = Rectangle::new(location, window.geometry().size);
        let output = self.output_geometry();
        // Never capture invisible or off-output content to shrink it back
        // into view. Partially offscreen windows take the immediate path.
        if !crate::snapshot::snapshot_size_allowed(rect.size)
            || rect.loc.x < output.loc.x || rect.loc.y < output.loc.y
            || i64::from(rect.loc.x) + i64::from(rect.size.w) > i64::from(output.loc.x) + i64::from(output.size.w)
            || i64::from(rect.loc.y) + i64::from(rect.size.h) > i64::from(output.loc.y) + i64::from(output.size.h)
        { return; }
        let workspace = self.stack.active_workspace();
        let usable = self.usable_area();
        let scale = self.output.current_scale().fractional_scale();
        let alpha = self.window_fades.iter().find(|fade| &fade.window == window && self.window_fade_valid(fade))
            .map_or(1.0, |fade| fade.transition.alpha());
        // At most one prepared capture; release it before allocating a new one.
        self.prepared_close = None;
        let texture = match &mut self.backend {
            crate::backend::Backend::Winit(backend) => crate::snapshot::CloseTexture::capture_gles(backend.renderer(), window, rect.size),
            crate::backend::Backend::Headless(backend) => crate::snapshot::CloseTexture::capture_pixman(backend.renderer(), window, rect.size),
        };
        let Ok(texture) = texture else { return; };
        self.prepared_close = Some(PreparedClose {
            id, frame: crate::snapshot::CloseFrame { texture, rect, alpha },
            workspace, output, usable, scale, captured: std::time::Instant::now(),
        });
    }

    pub(crate) fn discard_prepared_close(&mut self, surface: &WlSurface) {
        if self.prepared_close.as_ref().is_some_and(|p| p.id == surface.id()) {
            self.prepared_close = None;
        }
    }

    fn start_closed_animation(&mut self, window: &Window, alpha: Option<f32>) {
        let Some(id) = window.wl_surface().map(|surface| surface.id()) else { return; };
        if !self.prepared_close.as_ref().is_some_and(|p| p.id == id) { return; }
        let Some(mut prepared) = self.prepared_close.take() else { return; };
        if !self.close_context_valid(&prepared) || prepared.captured.elapsed() > PREPARED_CLOSE_TTL
            || !self.stack.is_visible(window) || self.space.element_location(window) != Some(prepared.frame.rect.loc)
            || self.closed_animations.len() >= crate::snapshot::MAX_CLOSE_SNAPSHOTS
        { return; }
        let Some(progress) = crate::wm::animation::OpacityTransition::new(0.0, 1.0, self.config.window_animation_ms) else { return; };
        if let Some(alpha) = alpha { prepared.frame.alpha = alpha; }
        self.closed_animations.push(ClosedAnimation { prepared, progress, tick: std::time::Instant::now() });
        self.needs_redraw = true;
    }

    fn discard_close_for_window(&mut self, window: &Window) {
        let Some(surface) = window.wl_surface() else { return; };
        self.discard_prepared_close(&surface);
        let before = self.closed_animations.len();
        self.closed_animations.retain(|animation| animation.prepared.id != surface.id());
        if before != self.closed_animations.len() { self.needs_redraw = true; }
    }

    pub(crate) fn advance_closed_animations(&mut self) {
        if self.prepared_close.as_ref().is_some_and(|p| p.captured.elapsed() > PREPARED_CLOSE_TTL || !self.close_context_valid(p)) {
            self.prepared_close = None;
        }
        if self.closed_animations.is_empty() { return; }
        let now = std::time::Instant::now();
        let mut animations = std::mem::take(&mut self.closed_animations);
        animations.retain_mut(|animation| {
            if !self.close_context_valid(&animation.prepared) { return false; }
            animation.progress.advance(now.saturating_duration_since(animation.tick));
            animation.tick = now;
            !animation.progress.finished()
        });
        self.closed_animations = animations;
        self.needs_redraw = true;
    }

    pub(crate) fn close_animation_frames(&self) -> Vec<crate::snapshot::CloseFrame> {
        self.closed_animations.iter().filter_map(|animation| {
            if !self.close_context_valid(&animation.prepared) { return None; }
            let progress = animation.progress.alpha();
            let mut frame = animation.prepared.frame.clone();
            frame.rect = crate::snapshot::close_rect(frame.rect, progress)?;
            frame.alpha *= 1.0 - progress;
            Some(frame)
        }).collect()
    }

    fn window_fade_valid(&self, fade: &WindowFade) -> bool {
        if self.lock.is_locked() || self.stack.active_workspace() != fade.workspace
            || self.output_geometry() != fade.output || self.usable_area() != fade.usable
            || self.stack.workspace_of(&fade.window) != Some(fade.workspace)
            || !fade.window.wl_surface().is_some_and(|surface| surface.is_alive())
            || has_state(&fade.window, xdg_toplevel::State::Fullscreen) {
            return false;
        }
        if fade.leaving.is_some() {
            self.stack.is_minimized(&fade.window) && !self.stack.auto_layout_enabled()
                && self.top_fullscreen_window().is_none()
                && fade.window.geometry() == fade.surface_geometry
        } else {
            self.stack.is_visible(&fade.window) && self.space.element_location(&fade.window).is_some()
        }
    }

    fn take_window_fade_alpha(&mut self, window: &Window) -> Option<f32> {
        let index = self.window_fades.iter().position(|fade| &fade.window == window)?;
        let fade = self.window_fades.remove(index);
        self.needs_redraw = true;
        self.window_fade_valid(&fade).then(|| fade.transition.alpha())
    }

    fn start_window_fade(&mut self, window: &Window, start: f32, leaving: Option<Rectangle<i32, Logical>>) {
        let target = if leaving.is_some() { 0.0 } else { 1.0 };
        let Some(transition) = crate::wm::animation::OpacityTransition::new(start, target, self.config.window_animation_ms) else { return; };
        let fade = WindowFade { window: window.clone(), workspace: self.stack.active_workspace(),
            output: self.output_geometry(), usable: self.usable_area(), leaving,
            surface_geometry: window.geometry(), transition, tick: std::time::Instant::now() };
        if !self.window_fade_valid(&fade) { return; }
        // Bounded references, independent of rapid client map/unmap churn.
        if self.window_fades.len() >= MAX_WINDOW_FADES { self.window_fades.remove(0); }
        self.window_fades.push(fade);
        self.needs_redraw = true;
    }

    pub(crate) fn clear_window_fades(&mut self) {
        self.prepared_close = None;
        if !self.closed_animations.is_empty() {
            self.closed_animations.clear();
            self.needs_redraw = true;
        }
        if !self.window_fades.is_empty() {
            self.window_fades.clear();
            self.needs_redraw = true;
        }
    }

    pub(crate) fn advance_window_fades(&mut self) {
        if self.window_fades.is_empty() { return; }
        let now = std::time::Instant::now();
        let mut fades = std::mem::take(&mut self.window_fades);
        fades.retain_mut(|fade| {
            if !self.window_fade_valid(fade) { return false; }
            fade.transition.advance(now.saturating_duration_since(fade.tick));
            fade.tick = now;
            !fade.transition.finished()
        });
        self.window_fades = fades;
        // Also redraw the final fully opaque frame or removed outgoing fade.
        self.needs_redraw = true;
    }

    pub(crate) fn window_fade_scene(&self) -> crate::render::WindowFadeScene {
        let mut scene = crate::render::WindowFadeScene::default();
        for fade in &self.window_fades {
            if !self.window_fade_valid(fade) { continue; }
            let alpha = fade.transition.alpha();
            if let Some(rect) = fade.leaving {
                scene.leaving.push(crate::render::LeavingWindow {
                    window: fade.window.clone(), rect, alpha,
                });
            } else {
                scene.entering.push((fade.window.clone(), alpha));
            }
        }
        scene
    }

    pub fn map_window(&mut self, window: Window) {
        self.discard_close_for_window(&window);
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
        let _ = self.take_window_fade_alpha(&window);
        self.start_window_fade(&window, 0.15, None);
        let (title, app_id) = title_and_app_id(&window);
        debug!(title, app_id, x = location.x, y = location.y, "window mapped");
        self.request_auto_layout();
        self.sync_space();
        self.update_focus();
    }

    /// The client removed its buffer; it may map again later.
    pub fn unmap_window(&mut self, window: &Window) {
        let alpha = self.take_window_fade_alpha(window);
        self.start_closed_animation(window, alpha);
        let was_visible = self.stack.is_visible(window);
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
        if was_visible { self.request_auto_layout(); }
        self.needs_redraw = true;
        self.update_focus();
    }

    pub fn remove_window(&mut self, window: &Window) {
        let alpha = self.take_window_fade_alpha(window);
        self.start_closed_animation(window, alpha);
        let was_visible = self.stack.is_visible(window);
        self.clear_drag_snap_for(window);
        self.space.unmap_elem(window);
        self.stack.remove(window);
        self.unmapped.retain(|other| other != window);
        self.retract_toplevel(window);
        if was_visible { self.request_auto_layout(); }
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
        self.clear_window_fades();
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
        self.clear_drag_snap_for(window);
        if was_visible {
            self.hide_workspace_window(window);
        } else if self.stack.is_visible(window) {
            let usable = self.usable_area();
            let location = with_extra(window, |extra| extra.minimized_at.take())
                .unwrap_or_else(|| place_new_window(usable, window.geometry().size, &[]));
            self.space.map_element(window.clone(), location, false);
        }
        if is_viewport_tile(window) { self.unsnap_window(window); }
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
            self.viewport_slide_requested = self.stack.strip_enabled();
            self.sync_space();
            self.update_focus();
            if self.stack.strip_enabled() { self.refresh_auto_layout(); }
        }
    }

    /// Search only mapped windows on the active workspace. A fullscreen
    /// window, an active grab or a focused layer owns the interaction.
    pub fn directional_focus_target(&self, direction: FocusDirection) -> Option<Window> {
        if !self.can_toggle_desktop()
            || self.seat.keyboard_shortcuts_inhibited()
            || self.top_fullscreen_window().is_some()
        {
            return None;
        }
        if self.stack.strip_enabled() {
            return match direction {
                FocusDirection::Left => self.ordered_tile_focus_target(false),
                FocusDirection::Right => self.ordered_tile_focus_target(true),
                _ => None,
            };
        }
        let focused = self.focused_window()?;
        let origin = self.space.element_geometry(&focused)?;
        self.stack
            .visible_bottom_to_top()
            .rev()
            .filter(|window| *window != &focused)
            .filter_map(|window| {
                let rect = self.space.element_geometry(window)?;
                Some((window, directional_score(origin, rect, direction)?))
            })
            .min_by_key(|(_, score)| *score)
            .map(|(window, _)| window.clone())
    }

    /// Ordered focus may also navigate a temporarily incompatible grid.
    pub fn ordered_tile_focus_target(&self, next: bool) -> Option<Window> {
        if !self.stack.auto_layout_enabled() || !self.can_arrange_workspace() {
            return None;
        }
        let target = self.stack.layout_neighbor(&self.focused_window()?, next)?;
        self.space.element_location(&target)?;
        Some(target)
    }

    /// Select the same column on the neighboring *actual* page. Never
    /// navigate from stale placements or intercept keys at the boundaries.
    fn viewport_focus_plan(&self) -> Option<(Vec<Window>, Vec<SnapSide>, usize)> {
        if !self.stack.viewport_enabled() || self.auto_layout_dirty || !self.can_arrange_workspace() {
            return None;
        }
        let focused = self.focused_window()?;
        let windows = self.stack.layout_candidates()?;
        let source = windows.iter().position(|window| window == &focused)?;
        let sides: Vec<_> = windows.iter().map(|window| {
            self.space.element_location(window)?;
            with_extra(window, |extra| extra.placement.side())
        }).collect::<Option<Vec<_>>>()?;
        if sides.iter().any(|side| !matches!(side, SnapSide::Viewport(_))) { return None; }
        Some((windows, sides, source))
    }

    pub fn page_focus_target(&self, next: bool) -> Option<Window> {
        self.page_focus_target_at(if next { 1 } else { -1 })
    }

    fn page_focus_target_at(&self, delta: i8) -> Option<Window> {
        let (windows, sides, source) = self.viewport_focus_plan()?;
        if self.stack.strip_enabled() { return None; }
        let target = viewport_page_target_at(&sides, source, delta)?;
        Some(windows[target].clone())
    }

    pub fn focus_page(&mut self, next: bool) {
        self.focus_page_at(if next { 1 } else { -1 });
    }

    fn focus_page_at(&mut self, delta: i8) {
        if let Some(target) = self.page_focus_target_at(delta) {
            self.viewport_slide_requested = true;
            self.activate_window(&target);
            // Complete page relocation before re-hit-testing the pointer.
            self.refresh_auto_layout();
            self.refresh_workspace_pointer();
        }
    }

    fn viewport_width_target(&self, change: ViewportWidthChange) -> Option<(Window, u32, Vec<Window>, Vec<SnapSide>)> {
        if !self.can_toggle_auto_layout() || self.viewport_slide.is_some() || self.strip_settle.is_some() || self.viewport_swipe.is_some() {
            return None;
        }
        let (windows, sides, source) = self.viewport_focus_plan()?;
        let limits: Vec<_> = windows.iter().map(window_size_limits).collect();
        let weights: Vec<_> = windows.iter().map(|window| with_extra(window, |extra| extra.viewport_weight.unwrap_or(DEFAULT_VIEWPORT_WEIGHT))).collect();
        let (weight, plan) = if self.stack.strip_enabled() {
            viewport_strip_width_change(self.usable_area(), &limits, &weights, &sides, source, self.stack.viewport_columns(), change)?
        } else {
            viewport_width_change(self.usable_area(), &limits, &weights, &sides, source, change)?
        };
        Some((windows[source].clone(), weight, windows, plan))
    }

    pub(crate) fn viewport_boundary_drag(&self, hit: &Window, point: Point<f64, Logical>) -> Option<ViewportBoundaryDrag> {
        if !self.config.viewport_boundary_resize || !self.can_toggle_auto_layout()
            || self.viewport_slide.is_some() || self.strip_settle.is_some() || self.viewport_swipe.is_some() { return None; }
        let (windows, sides, source) = self.viewport_focus_plan()?;
        let index = windows.iter().position(|window| window == hit)?;
        let area = self.usable_area();
        let limits: Vec<_> = windows.iter().map(window_size_limits).collect();
        let weights: Vec<_> = windows.iter().map(|window| with_extra(window, |extra| extra.viewport_weight.unwrap_or(DEFAULT_VIEWPORT_WEIGHT))).collect();
        let (start_x, plan) = if self.stack.strip_enabled() {
            if index != source { return None; }
            let (edge, plan) = strip_resize_plan(area, &limits, &weights, &sides, source, self.stack.viewport_columns(), point)?;
            (edge, BoundaryResizePlan::Strip { source, plan })
        } else {
            let boundary = viewport_boundary(area, &sides, index, point)?;
            let plan = viewport_boundary_plan(area, &limits, &weights, &sides, boundary)?;
            (boundary.x, BoundaryResizePlan::Page { boundary, plan })
        };
        Some(ViewportBoundaryDrag { workspace: self.stack.active_workspace(), area, focus: windows[source].clone(),
            windows, limits, sides, plan, start_x, current_x: start_x })
    }

    pub(crate) fn update_viewport_boundary_drag(&mut self, drag: &mut ViewportBoundaryDrag, delta: f64) -> bool {
        // A pointer grab is intentionally active, so do not call the ordinary
        // keyboard arrangement guard (which rejects all grabs).
        if self.lock.is_locked() || self.seat.keyboard_shortcuts_inhibited()
            || self.seat.get_keyboard().is_some_and(|keyboard| keyboard.is_grabbed())
            || self.seat.get_touch().is_some_and(|touch| touch.grab_start_data().is_some())
            || self.auto_layout_dirty || !self.stack.viewport_enabled()
            || self.stack.strip_enabled() != matches!(&drag.plan, BoundaryResizePlan::Strip { .. })
            || self.stack.active_workspace() != drag.workspace || self.usable_area() != drag.area
            || self.focused_window().as_ref() != Some(&drag.focus)
            || self.top_fullscreen_window().is_some()
            || self.stack.layout_candidates().as_deref() != Some(drag.windows.as_slice())
            || drag.windows.iter().enumerate().any(|(index, window)| {
                self.space.element_location(window).is_none() || window.toplevel().is_none()
                    || has_state(window, xdg_toplevel::State::Maximized)
                    || has_state(window, xdg_toplevel::State::Fullscreen)
                    || window_size_limits(window) != drag.limits[index]
                    || with_extra(window, |extra| extra.placement.side()) != Some(drag.sides[index])
            })
        { return false; }
        let wanted = f64::from(drag.start_x) + delta;
        let (x, sides) = match &drag.plan {
            BoundaryResizePlan::Page { boundary, plan } => {
                let Some(choice) = plan.choice(wanted, drag.current_x) else { return true; };
                if choice.x == drag.current_x { return true; }
                for (index, weight) in [(boundary.left, choice.weights[0]), (boundary.right, choice.weights[1])] {
                    with_extra(&drag.windows[index], |extra| extra.viewport_weight = Some(weight));
                }
                (choice.x, choice.sides)
            }
            BoundaryResizePlan::Strip { source, plan } => {
                let Some((x, weight, sides)) = plan.choice(wanted, drag.current_x) else { return true; };
                if x == drag.current_x { return true; }
                with_extra(&drag.windows[*source], |extra| extra.viewport_weight = Some(weight));
                (x, sides)
            }
        };
        for (window, &side) in drag.windows.iter().zip(&sides) {
            self.apply_snap(window, side, None, false);
        }
        drag.sides = sides;
        drag.current_x = x;
        self.sync_space();
        self.needs_redraw = true;
        true
    }

    pub fn can_adjust_viewport_width(&self, change: ViewportWidthChange) -> bool {
        self.viewport_width_target(change).is_some()
    }

    pub fn adjust_viewport_width(&mut self, change: ViewportWidthChange) {
        let Some((focused, weight, windows, plan)) = self.viewport_width_target(change) else { return; };
        with_extra(&focused, |extra| extra.viewport_weight = Some(weight));
        let mut changed = false;
        for (window, side) in windows.into_iter().zip(plan) {
            changed |= self.apply_snap(&window, side, None, false);
        }
        if changed {
            self.sync_space();
            self.refresh_workspace_pointer();
        }
    }

    pub fn can_cycle_viewport_columns(&self) -> bool {
        self.stack.viewport_enabled() && self.can_toggle_auto_layout()
    }

    pub fn cycle_viewport_columns(&mut self) {
        if !self.can_cycle_viewport_columns() { return; }
        let next = self.stack.viewport_columns() % MAX_VIEWPORT_COLUMNS + 1;
        if self.stack.set_viewport_columns(next) {
            self.request_auto_layout();
        }
    }

    pub fn focus_tile(&mut self, next: bool) {
        if let Some(target) = self.ordered_tile_focus_target(next) {
            self.viewport_slide_requested = self.stack.viewport_enabled();
            self.activate_window(&target);
            if self.stack.viewport_enabled() { self.refresh_auto_layout(); }
            self.refresh_workspace_pointer();
        }
    }

    /// Preflight the current stable plan and both target size hints before
    /// changing either slot. Ignore clients whose configure is still pending
    /// by using their compositor-owned placement, not committed buffer size.
    pub fn tile_swap_targets(&self, direction: FocusDirection) -> Option<(Window, SnapSide, Window, SnapSide)> {
        if !self.stack.auto_layout_enabled() || self.stack.viewport_enabled() || self.auto_layout_dirty || !self.can_arrange_workspace() {
            return None;
        }
        let focused = self.focused_window()?;
        let windows = self.stack.layout_candidates()?;
        let source = windows.iter().position(|window| window == &focused)?;
        if windows.iter().any(|window| window.toplevel().is_none()
            || self.space.element_location(window).is_none()
            || has_state(window, xdg_toplevel::State::Fullscreen)
            || has_state(window, xdg_toplevel::State::Maximized))
        {
            return None;
        }
        let limits: Vec<_> = windows.iter().map(window_size_limits).collect();
        let sides: Vec<_> = windows.iter()
            .map(|window| with_extra(window, |extra| extra.placement.side()))
            .collect::<Option<Vec<_>>>()?;
        let target = tile_swap_target(self.usable_area(), &limits, &sides, source, direction)?;
        Some((focused, sides[target], windows[target].clone(), sides[source]))
    }

    pub(crate) fn begin_strip_reorder(&mut self, hit: &Window, point: Point<f64, Logical>) -> bool {
        if !self.config.strip_pointer_reorder || !self.stack.strip_enabled()
            || !self.can_toggle_auto_layout() || self.viewport_slide.is_some() || self.strip_settle.is_some()
            || self.viewport_swipe.is_some() || self.strip_reorder_drag.is_some() { return false; }
        let Some((windows, sides, source)) = self.viewport_focus_plan() else { return false; };
        // Only the focused tile may be dragged. A normal click still
        // focuses another tile before a later explicit reorder.
        if &windows[source] != hit || windows.len() < 2 { return false; }
        let area = self.usable_area();
        let limits: Vec<_> = windows.iter().map(window_size_limits).collect();
        let weights: Vec<_> = windows.iter().map(|window| with_extra(window, |extra| extra.viewport_weight.unwrap_or(DEFAULT_VIEWPORT_WEIGHT))).collect();
        let columns = self.stack.viewport_columns();
        let Some((before, after)) = strip_scroll_bounds(&sides, area.size.w) else { return false; };
        if viewport_strip_plan(area, &limits, &weights, source, columns, before).as_deref() != Some(sides.as_slice()) { return false; }
        let Some(tile) = snap_rect(area, sides[source], limits[source]) else { return false; };
        if !ViewportClip::for_side_at_offset(area, Some(sides[source]), 0).allows_point(point) { return false; }
        let Some(scroll) = crate::wm::gesture::StripEdgeScroll::new(before, after) else { return false; };
        let center_from_pointer = f64::from(tile.loc.x) + f64::from(tile.size.w) / 2.0 - point.x;
        let motion = vec![crate::wm::animation::ReorderMotion::default(); windows.len()];
        self.strip_reorder_drag = Some(StripReorderDrag {
            workspace: self.stack.active_workspace(), area, columns, windows, limits, weights, sides, source,
            start: point, pointer: point, center_from_pointer, activated: false, scroll, motion, tick: std::time::Instant::now(),
        });
        true
    }

    fn strip_reorder_valid(&self, drag: &StripReorderDrag) -> bool {
        !self.lock.is_locked() && !self.seat.keyboard_shortcuts_inhibited()
            && !self.seat.get_keyboard().is_some_and(|keyboard| keyboard.is_grabbed())
            && !self.seat.get_touch().is_some_and(|touch| touch.grab_start_data().is_some())
            && !self.auto_layout_dirty && self.stack.strip_enabled()
            && self.stack.active_workspace() == drag.workspace && self.usable_area() == drag.area
            && self.stack.viewport_columns() == drag.columns
            && self.focused_window().as_ref() == Some(&drag.windows[drag.source])
            && self.top_fullscreen_window().is_none()
            && self.stack.layout_candidates().as_deref() == Some(drag.windows.as_slice())
            && drag.windows.iter().enumerate().all(|(index, window)| {
                self.space.element_location(window).is_some() && window.toplevel().is_some()
                    && !has_state(window, xdg_toplevel::State::Maximized)
                    && !has_state(window, xdg_toplevel::State::Fullscreen)
                    && window_size_limits(window) == drag.limits[index]
                    && with_extra(window, |extra| extra.placement.side()) == Some(drag.sides[index])
            })
    }

    pub(crate) fn motion_strip_reorder(&mut self, point: Point<f64, Logical>) {
        if let Some(drag) = &mut self.strip_reorder_drag {
            if !point.x.is_finite() || !point.y.is_finite() { return; }
            let changed = drag.pointer != point;
            drag.pointer = point;
            if !drag.activated && (point.x - drag.start.x).abs() >= 8.0 {
                drag.activated = true;
                drag.tick = std::time::Instant::now();
            }
            if changed && drag.activated { self.needs_redraw = true; }
        }
    }

    pub(crate) fn advance_strip_reorder(&mut self) {
        let Some(mut drag) = self.strip_reorder_drag.take() else { return; };
        if !self.strip_reorder_valid(&drag) {
            self.needs_redraw = true;
            return;
        }
        if !self.seat.get_pointer().is_some_and(|pointer| pointer.is_grabbed()) {
            // A grab may vanish without a normal button release. Treat it
            // as a cancellation only while the original layout is valid.
            self.needs_redraw = true;
            if let Some(origins) = drag.visual_origins() {
                self.start_strip_settle(drag.windows, drag.sides, origins);
            }
            return;
        }
        let now = std::time::Instant::now();
        let elapsed = now.saturating_duration_since(drag.tick);
        drag.tick = now;
        if drag.activated && drag.pointer.y >= f64::from(drag.area.loc.y)
            && drag.pointer.y < f64::from(drag.area.loc.y) + f64::from(drag.area.size.h) {
            let x = drag.pointer.x - f64::from(drag.area.loc.x);
            let width = drag.area.size.w;
            if drag.scroll.advance(x, width, elapsed) || drag.scroll.moving(x, width) {
                self.needs_redraw = true;
            }
        }
        // Sample the old animation before retargeting; rapid direction
        // changes must begin at the last interpolated position.
        let offsets = drag.drop_plan().and_then(|(target, _)| {
            strip_reorder_offsets(drag.area, &drag.sides, drag.source, target)
        });
        for (index, motion) in drag.motion.iter_mut().enumerate() {
            let before = motion.offset();
            let running = motion.advance(elapsed);
            let target = offsets.as_ref().map_or(0, |values| values[index]);
            motion.retarget(target, self.config.viewport_animation_ms);
            if running || before != motion.offset() || motion.offset() != target {
                self.needs_redraw = true;
            }
        }
        self.strip_reorder_drag = Some(drag);
    }

    pub(crate) fn cancel_strip_reorder(&mut self) {
        let Some(drag) = self.strip_reorder_drag.take() else { return; };
        self.needs_redraw = true;
        if self.strip_reorder_valid(&drag) {
            if let Some(origins) = drag.visual_origins() {
                self.start_strip_settle(drag.windows, drag.sides, origins);
            }
        }
    }

    pub(crate) fn finish_strip_reorder(&mut self) {
        let Some(mut drag) = self.strip_reorder_drag.take() else { return; };
        self.needs_redraw = true;
        if !self.strip_reorder_valid(&drag) { return; }
        let mut origins = drag.visual_origins();
        let Some((target, plan)) = drag.drop_plan() else {
            if let Some(origins) = origins {
                self.start_strip_settle(drag.windows, drag.sides, origins);
            }
            return;
        };
        if target != drag.source {
            if !self.stack.move_layout_item(&drag.windows[drag.source], target) {
                if let Some(origins) = origins {
                    self.start_strip_settle(drag.windows, drag.sides, origins);
                }
                return;
            }
            move_strip_item(&mut drag.windows, drag.source, target);
            if let Some(origins) = &mut origins { move_strip_item(origins, drag.source, target); }
        }
        for (window, &side) in drag.windows.iter().zip(&plan) {
            self.apply_snap(window, side, None, false);
        }
        self.sync_space();
        if let Some(origins) = origins {
            self.start_strip_settle(drag.windows, plan, origins);
        }
    }

    fn start_strip_settle(&mut self, windows: Vec<Window>, sides: Vec<SnapSide>, origins: Vec<i32>) {
        self.strip_settle = None;
        let area = self.usable_area();
        let Some(offsets) = strip_settle_offsets(area, &sides, &origins) else { return; };
        if windows.len() != sides.len() { return; }
        let entries: Vec<_> = windows.into_iter().zip(sides).zip(offsets).map(|((window, side), offset)| {
            let limits = window_size_limits(&window);
            let slide = crate::wm::animation::ViewportSlide::new(offset, self.config.viewport_animation_ms);
            (window, side, limits, slide)
        }).collect();
        if entries.iter().all(|(_, _, _, slide)| slide.is_none()) { return; }
        let settle = StripSettle { workspace: self.stack.active_workspace(), area, entries, tick: std::time::Instant::now() };
        if self.strip_settle_valid(&settle) {
            self.strip_settle = Some(settle);
            self.needs_redraw = true;
        }
    }

    fn strip_settle_valid(&self, settle: &StripSettle) -> bool {
        // Focus alone may mark auto layout dirty while a client pointer
        // grab is active. Preserve the displayed coordinates until the
        // reflow can actually run; membership/geometry/hint changes still
        // invalidate this snapshot immediately.
        !self.lock.is_locked() && self.stack.strip_enabled()
            && self.stack.active_workspace() == settle.workspace && self.usable_area() == settle.area
            && !matches!(&self.focus, Some(FocusTarget::Layer(_) | FocusTarget::Lock(_)))
            && self.top_fullscreen_window().is_none()
            && self.stack.layout_candidates().is_some_and(|windows| {
                windows.len() == settle.entries.len() && windows.iter().zip(&settle.entries).all(|(window, (expected, side, limits, _))| {
                    window == expected && window.toplevel().is_some()
                        && !has_state(window, xdg_toplevel::State::Maximized)
                        && !has_state(window, xdg_toplevel::State::Fullscreen)
                        && window_size_limits(window) == *limits
                        && with_extra(window, |extra| extra.placement.side()) == Some(*side)
                        && snap_rect(settle.area, *side, *limits).is_some_and(|rect| self.space.element_location(window) == Some(rect.loc))
                })
            })
    }

    /// Sample the same immutable offsets for rendering and input. Validate
    /// before acquiring any output layer-map lock in hit_test.
    pub(crate) fn strip_settle_render_offsets(&self) -> Vec<(Window, i32)> {
        let Some(settle) = self.strip_settle.as_ref().filter(|settle| self.strip_settle_valid(settle)) else { return Vec::new(); };
        settle.entries.iter().filter_map(|(window, _, _, slide)| {
            let offset = slide.as_ref()?.offset();
            (offset != 0).then(|| (window.clone(), offset))
        }).collect()
    }

    pub(crate) fn advance_strip_settle(&mut self) {
        let Some(mut settle) = self.strip_settle.take() else { return; };
        if !self.strip_settle_valid(&settle) {
            self.needs_redraw = true;
            self.refresh_workspace_pointer();
            return;
        }
        let now = std::time::Instant::now();
        let delta = now.saturating_duration_since(settle.tick);
        settle.tick = now;
        // An implicit client grab needs stable surface-local coordinates.
        if self.seat.get_pointer().is_some_and(|pointer| pointer.is_grabbed())
            || self.seat.get_touch().is_some_and(|touch| touch.grab_start_data().is_some()) {
            self.strip_settle = Some(settle);
            return;
        }
        for (_, _, _, slide) in &mut settle.entries {
            if let Some(active) = slide {
                active.advance(delta);
                if active.finished() { *slide = None; }
            }
        }
        if settle.entries.iter().any(|(_, _, _, slide)| slide.is_some()) {
            self.strip_settle = Some(settle);
        }
        self.needs_redraw = true;
        self.refresh_workspace_pointer();
    }

    fn strip_swap_targets(&self, direction: FocusDirection) -> Option<(Vec<Window>, Vec<SnapSide>, usize, usize)> {
        if !self.stack.strip_enabled() || !self.can_toggle_auto_layout()
            || self.viewport_slide.is_some() || self.strip_settle.is_some() || self.viewport_swipe.is_some() { return None; }
        let (windows, sides, source) = self.viewport_focus_plan()?;
        if windows.iter().any(|window| window.toplevel().is_none()
            || has_state(window, xdg_toplevel::State::Fullscreen)
            || has_state(window, xdg_toplevel::State::Maximized)) { return None; }
        let limits: Vec<_> = windows.iter().map(window_size_limits).collect();
        let weights: Vec<_> = windows.iter().map(|window| with_extra(window, |extra| extra.viewport_weight.unwrap_or(DEFAULT_VIEWPORT_WEIGHT))).collect();
        let (target, plan) = strip_swap_plan(self.usable_area(), &limits, &weights, &sides, source, self.stack.viewport_columns(), direction)?;
        Some((windows, plan, source, target))
    }

    pub fn can_swap_tile(&self, direction: FocusDirection) -> bool {
        if self.stack.strip_enabled() { self.strip_swap_targets(direction).is_some() }
        else { self.tile_swap_targets(direction).is_some() }
    }

    pub fn swap_tile(&mut self, direction: FocusDirection) {
        if self.stack.strip_enabled() {
            let Some((mut windows, plan, source, target)) = self.strip_swap_targets(direction) else { return; };
            if !self.stack.swap_layout_order(&windows[source], &windows[target]) { return; }
            windows.swap(source, target);
            for (window, side) in windows.into_iter().zip(plan) {
                self.apply_snap(&window, side, None, false);
            }
            self.sync_space();
            self.refresh_workspace_pointer();
            return;
        }
        let Some((first, first_side, second, second_side)) = self.tile_swap_targets(direction) else { return; };
        if !self.stack.swap_layout_order(&first, &second) {
            return;
        }
        // No event dispatch occurs between preflight and these two applies.
        // The floating restore memories remain attached to their own clients.
        self.apply_snap(&first, first_side, None, false);
        self.apply_snap(&second, second_side, None, false);
        self.sync_space();
        self.refresh_workspace_pointer();
    }

    pub fn focus_direction(&mut self, direction: FocusDirection) {
        if let Some(window) = self.directional_focus_target(direction) {
            self.viewport_slide_requested = self.stack.strip_enabled();
            self.activate_window(&window);
            if self.stack.strip_enabled() { self.refresh_auto_layout(); }
            self.refresh_workspace_pointer();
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
        self.focus = target.clone();
        if self.stack.viewport_enabled() && matches!(&target, Some(FocusTarget::Window(_))) {
            self.request_auto_layout();
        }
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
        self.cancel_viewport_slide();
        let usable = self.usable_area;
        let output = self.output_geometry();
        let windows: Vec<Window> = self.stack.visible_bottom_to_top().cloned().collect();
        for window in windows {
            let Some(toplevel) = window.toplevel() else {
                continue;
            };
            let snap = with_extra(&window, |extra| extra.placement.side());
            if let Some(side) = snap {
                if matches!(side, SnapSide::Viewport(_)) && !self.stack.viewport_enabled() {
                    self.unsnap_window(&window);
                    continue;
                }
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
        self.request_auto_layout();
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
        drag_snap_target(
            self.output_geometry(), self.usable_area(), drag.start, drag.pointer,
            window_size_limits(window),
        )
    }

    pub(crate) fn strip_reorder_preview(&self) -> Option<crate::render::StripRenderPreview> {
        let drag = self.strip_reorder_drag.as_ref()?;
        if !self.strip_reorder_valid(drag) { return None; }
        let (target, _) = drag.drop_plan()?;
        let geometry = drag.preview_geometry(target)?;
        let offsets = drag.windows.iter().zip(&drag.motion)
            .filter_map(|(window, motion)| (motion.offset() != 0).then(|| (window.clone(), motion.offset())))
            .collect();
        Some(crate::render::StripRenderPreview { geometry, dragged: drag.windows[drag.source].clone(), offsets })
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

    /// Mark membership/output changes, never focus-only changes. A disabled
    /// workspace costs only a boolean check and performs no planning.
    fn request_auto_layout(&mut self) {
        self.auto_layout_dirty = self.stack.auto_layout_enabled();
    }

    /// Called only for a mapped toplevel's own commit. Avoid the size-hint
    /// lookup in floating workspaces and never react to subsurface damage.
    pub(crate) fn auto_layout_hints_changed(&mut self, window: &Window) {
        if !self.stack.auto_layout_enabled() || !self.stack.is_visible(window) {
            return;
        }
        let limits = window_size_limits(window);
        let changed = with_extra(window, |extra| {
            extra.auto_layout_limits.replace(limits) != Some(limits)
        });
        if changed {
            self.request_auto_layout();
        }
    }

    pub fn can_toggle_auto_layout(&self) -> bool {
        self.can_toggle_desktop()
            && !self.seat.get_touch().is_some_and(|touch| touch.grab_start_data().is_some())
            && !self.seat.keyboard_shortcuts_inhibited()
            && !matches!(&self.focus, Some(FocusTarget::Layer(_) | FocusTarget::Lock(_)))
            && self.top_fullscreen_window().is_none()
    }

    /// Turning the mode off preserves current placements. Explicit manual
    /// layout or drag operations disable it to avoid fighting the user.
    pub fn disable_auto_layout(&mut self) {
        self.cancel_viewport_slide();
        let was_viewport = self.stack.viewport_enabled();
        self.stack.set_auto_layout(false);
        self.auto_layout_dirty = false;
        if !was_viewport { return; }
        let workspace = self.stack.active_workspace();
        let parked: Vec<_> = self.stack.all_with_workspace()
            .filter(|(window, id)| *id == workspace && is_viewport_tile(window))
            .map(|(window, _)| window.clone()).collect();
        if !parked.is_empty() {
            // Restore even minimized tiles, so no offscreen page can leak
            // into floating mode or become unreachable after a later restore.
            for window in parked { self.unsnap_window(&window); }
            self.sync_space();
        }
    }

    pub fn toggle_viewport(&mut self) {
        if !self.can_toggle_auto_layout() { return; }
        if self.stack.viewport_enabled() && !self.stack.strip_enabled() {
            self.disable_auto_layout();
            self.refresh_workspace_pointer();
        } else {
            self.cancel_viewport_slide();
            self.stack.enable_viewport();
            self.request_auto_layout();
        }
    }

    pub fn toggle_strip(&mut self) {
        if !self.can_toggle_auto_layout() { return; }
        if self.stack.strip_enabled() {
            self.disable_auto_layout();
            self.refresh_workspace_pointer();
        } else {
            self.cancel_viewport_slide();
            self.stack.enable_strip();
            self.request_auto_layout();
        }
    }

    pub fn toggle_auto_layout(&mut self) {
        if !self.can_toggle_auto_layout() {
            return;
        }
        if self.stack.auto_layout_enabled() {
            let was_viewport = self.stack.viewport_enabled();
            self.disable_auto_layout();
            if was_viewport { self.refresh_workspace_pointer(); }
        } else {
            self.stack.set_auto_layout(true);
            self.request_auto_layout();
        }
    }

    fn can_swipe_viewport(&self) -> bool {
        self.config.viewport_swipe && self.stack.viewport_enabled()
            && !self.auto_layout_dirty && self.can_toggle_auto_layout()
            && self.focused_window().is_some()
    }

    pub fn begin_viewport_swipe(&mut self, device: String, fingers: u32, time: u32) {
        if self.viewport_swipe.as_ref().is_some_and(|swipe| !swipe.owns_device(&device)) { return; }
        self.abort_viewport_swipe();
        // Reserve only an eligible three-finger sequence. A slide already
        // in progress must finish rather than jumping to another origin.
        if fingers != 3 || !self.can_swipe_viewport() || self.viewport_slide.is_some() || self.strip_settle.is_some() {
            return;
        }
        let Some((_, sides, _)) = self.viewport_focus_plan() else { return; };
        let width = self.usable_area().size.w;
        self.viewport_swipe = if self.stack.strip_enabled() {
            let Some((previous, next)) = strip_scroll_bounds(&sides, width) else { return; };
            crate::wm::gesture::ViewportSwipe::new_strip(device, width, previous, next, time)
        } else {
            let Some((previous, next)) = viewport_page_range(&sides) else { return; };
            crate::wm::gesture::ViewportSwipe::new(device, width, previous, next, time)
        };
    }

    pub fn update_viewport_swipe(&mut self, dx: f64, dy: f64, time: u32) {
        if self.viewport_swipe.is_none() { return; }
        if !self.can_swipe_viewport() {
            self.cancel_viewport_slide();
            self.refresh_workspace_pointer();
            return;
        }
        let old = self.viewport_offset();
        if let Some(swipe) = self.viewport_swipe.as_mut() { swipe.update(dx, dy, time); }
        if old != self.viewport_offset() {
            self.needs_redraw = true;
            self.refresh_workspace_pointer();
        }
    }

    pub fn end_viewport_swipe(&mut self, cancelled: bool, time: u32) {
        let offset = self.viewport_offset();
        let Some(swipe) = self.viewport_swipe.take() else { return; };
        let valid = self.can_swipe_viewport() && swipe.is_strip() == self.stack.strip_enabled();
        // The same offset becomes the initial settling animation. If the
        // page changes, focus_page_at adds the full old-to-new translation.
        self.viewport_slide = crate::wm::animation::ViewportSlide::new(offset, self.config.viewport_animation_ms);
        self.viewport_slide_tick = std::time::Instant::now();
        if valid {
            if swipe.is_strip() {
                if let Some(displacement) = swipe.strip_release(cancelled, time) {
                    self.settle_strip_swipe(displacement);
                }
            } else if let Some(delta) = swipe.target(cancelled, time) {
                self.focus_page_at(delta);
            }
        } else {
            self.cancel_viewport_slide();
        }
        self.needs_redraw = true;
        self.refresh_workspace_pointer();
    }

    /// Commit the selected strip origin and focus in the same dispatch.
    /// The old visual displacement plus the logical relocation gives the
    /// first animation frame, including when focus does not change.
    fn settle_strip_swipe(&mut self, displacement: i32) {
        let Some((windows, sides, source)) = self.viewport_focus_plan() else { return; };
        let area = self.usable_area();
        let Some((target, scroll)) = strip_swipe_target(&sides, area.size.w, source, displacement) else { return; };
        let limits: Vec<_> = windows.iter().map(window_size_limits).collect();
        let weights: Vec<_> = windows.iter().map(|window| with_extra(window, |extra| extra.viewport_weight.unwrap_or(DEFAULT_VIEWPORT_WEIGHT))).collect();
        // Revalidate the current topology and size hints before committing.
        if viewport_strip_plan(area, &limits, &weights, source, self.stack.viewport_columns(),
            strip_scroll_origin(sides.first().copied())).as_deref() != Some(sides.as_slice()) { return; }
        let Some(plan) = viewport_strip_plan(area, &limits, &weights, target, self.stack.viewport_columns(), scroll) else { return; };
        let shift = if plan == sides { 0 } else {
            let Some(shift) = viewport_translation(&sides, &plan, area.size.w) else { return; };
            shift
        };
        let initial = self.viewport_offset().checked_add(shift).unwrap_or(0);
        self.activate_window(&windows[target]);
        // All geometry was validated above; no event dispatch happens
        // between activation and applying these placements.
        let mut changed = false;
        for (window, side) in windows.into_iter().zip(plan) {
            changed |= self.apply_snap(&window, side, None, false);
        }
        self.auto_layout_dirty = false;
        self.viewport_slide_requested = false;
        self.viewport_slide = crate::wm::animation::ViewportSlide::new(initial, self.config.viewport_animation_ms);
        self.viewport_slide_tick = std::time::Instant::now();
        if changed { self.sync_space(); }
    }

    pub fn abort_viewport_swipe(&mut self) {
        if self.viewport_swipe.is_some() { self.end_viewport_swipe(true, 0); }
    }

    pub fn viewport_offset(&self) -> i32 {
        if let Some(drag) = &self.strip_reorder_drag { return drag.scroll.offset(); }
        if let Some(swipe) = &self.viewport_swipe {
            return if self.config.viewport_animation_ms == 0 { 0 } else { swipe.offset() };
        }
        self.viewport_slide.as_ref().map_or(0, |slide| slide.offset())
    }

    fn cancel_viewport_slide(&mut self) {
        self.viewport_slide_requested = false;
        // Geometry, workspace and lock invalidations discard transient motion
        // immediately; only a valid user cancellation can animate back.
        let reorder = self.strip_reorder_drag.take().is_some();
        let settle = self.strip_settle.take().is_some();
        let swipe = self.viewport_swipe.take().is_some();
        let slide = self.viewport_slide.take().is_some();
        if reorder || settle || swipe || slide { self.needs_redraw = true; }
    }

    /// Sample once per dispatch and share that offset between render and hit
    /// testing. Freeze while a pointer or touch grab owns local coordinates.
    pub fn advance_viewport_slide(&mut self) {
        let now = std::time::Instant::now();
        let delta = now.saturating_duration_since(self.viewport_slide_tick);
        self.viewport_slide_tick = now;
        if self.viewport_swipe.as_ref().is_some_and(|swipe| !self.can_swipe_viewport() || swipe.is_strip() != self.stack.strip_enabled()) {
            self.cancel_viewport_slide();
            self.refresh_workspace_pointer();
            return;
        }
        if self.viewport_slide.is_none() { return; }
        if self.lock.is_locked() || !self.stack.viewport_enabled()
            || matches!(&self.focus, Some(FocusTarget::Layer(_) | FocusTarget::Lock(_)))
            || self.top_fullscreen_window().is_some()
        {
            self.cancel_viewport_slide();
            self.refresh_workspace_pointer();
            return;
        }
        if self.seat.get_pointer().is_some_and(|pointer| pointer.is_grabbed())
            || self.seat.get_touch().is_some_and(|touch| touch.grab_start_data().is_some())
        { return; }
        let old = self.viewport_offset();
        if let Some(slide) = self.viewport_slide.as_mut() {
            slide.advance(delta);
            if slide.finished() { self.viewport_slide = None; }
        }
        if old != self.viewport_offset() {
            self.needs_redraw = true;
            self.refresh_workspace_pointer();
        }
        // Keep the render loop running until the wall-clock transition ends.
        if self.viewport_slide.is_some() { self.needs_redraw = true; }
    }

    pub fn refresh_auto_layout(&mut self) {
        if !self.auto_layout_dirty {
            return;
        }
        if !self.stack.auto_layout_enabled() {
            self.auto_layout_dirty = false;
            self.cancel_viewport_slide();
            return;
        }
        // Preserve pending work through lock, grabs and layer focus. No
        // configure or pointer change can occur while those own interaction.
        if !self.can_toggle_auto_layout() {
            return;
        }
        self.auto_layout_dirty = false;
        let interrupted_settle = self.strip_settle.take().is_some();
        if interrupted_settle { self.needs_redraw = true; }
        let interrupted_swipe = self.viewport_swipe.take().is_some();
        if interrupted_swipe { self.needs_redraw = true; }
        let animate = std::mem::take(&mut self.viewport_slide_requested);
        let Some(windows) = self.stack.layout_candidates() else {
            if self.stack.viewport_enabled() { self.disable_auto_layout(); self.refresh_workspace_pointer(); }
            return;
        };
        if windows.iter().any(|window| window.toplevel().is_none()
            || self.space.element_geometry(window).is_none()
            || has_state(window, xdg_toplevel::State::Fullscreen)
            || has_state(window, xdg_toplevel::State::Maximized))
        {
            // A fixed window's eventual state change schedules a new attempt.
            // Viewport parking must never strand other windows in that case.
            if self.stack.viewport_enabled() { self.disable_auto_layout(); self.refresh_workspace_pointer(); }
            return;
        }
        let limits: Vec<_> = windows.iter().map(|window| {
            let limits = window_size_limits(window);
            with_extra(window, |extra| extra.auto_layout_limits = Some(limits));
            limits
        }).collect();
        let plan = if self.stack.viewport_enabled() {
            let focus = self.focused_window().and_then(|focused| windows.iter().position(|window| window == &focused)).unwrap_or(0);
            let weights: Vec<_> = windows.iter().map(|window| with_extra(window, |extra| extra.viewport_weight.unwrap_or(DEFAULT_VIEWPORT_WEIGHT))).collect();
            if self.stack.strip_enabled() {
                let first = windows.first().and_then(|window| with_extra(window, |extra| extra.placement.side()));
                viewport_strip_plan(self.usable_area(), &limits, &weights, focus, self.stack.viewport_columns(), strip_scroll_origin(first))
            } else {
                viewport_weighted_plan(self.usable_area(), &limits, &weights, focus, self.stack.viewport_columns())
            }
        } else {
            auto_tile_plan(self.usable_area(), &limits)
        };
        let Some(sides) = plan else {
            if self.stack.viewport_enabled() { self.disable_auto_layout(); self.refresh_workspace_pointer(); }
            return;
        };
        let previous: Option<Vec<_>> = windows.iter().map(|window| with_extra(window, |extra| extra.placement.side())).collect();
        let previous_offset = self.viewport_offset();
        let translation = if animate {
            previous.as_deref().and_then(|old| viewport_translation(old, &sides, self.usable_area().size.w))
        } else { None };
        if let Some(delta) = translation {
            let initial = previous_offset.checked_add(delta).unwrap_or(0);
            self.viewport_slide = crate::wm::animation::ViewportSlide::new(initial, self.config.viewport_animation_ms);
            self.viewport_slide_tick = std::time::Instant::now();
        } else if previous.as_deref() != Some(sides.as_slice()) || !animate {
            self.cancel_viewport_slide();
        }
        let mut changed = false;
        for (window, side) in windows.into_iter().zip(sides) {
            changed |= self.apply_snap(&window, side, None, false);
        }
        if changed { self.sync_space(); }
        if changed || interrupted_swipe || interrupted_settle || previous_offset != self.viewport_offset() {
            self.refresh_workspace_pointer();
        }
    }

    /// Workspace arrangements are keyboard-only and never steal a lock,
    /// layer, fullscreen or active grab. Hidden windows are not candidates.
    fn can_arrange_workspace(&self) -> bool {
        self.can_toggle_desktop()
            && !self.seat.keyboard_shortcuts_inhibited()
            && self.focused_window().is_some()
            && self.top_fullscreen_window().is_none()
    }

    pub fn workspace_tile_targets(&self, mode: TileMode) -> Option<Vec<(Window, SnapSide)>> {
        if !self.can_arrange_workspace() {
            return None;
        }
        let windows: Vec<_> = self.stack.visible_bottom_to_top().rev().take(5).cloned().collect();
        if windows.iter().any(|window| window.toplevel().is_none()
            || self.space.element_geometry(window).is_none()
            || has_state(window, xdg_toplevel::State::Fullscreen))
        {
            return None;
        }
        let limits: Vec<_> = windows.iter().map(window_size_limits).collect();
        let sides = tile_plan(self.usable_area(), &limits, mode)?;
        Some(windows.into_iter().zip(sides).collect())
    }

    pub fn tile_workspace(&mut self, mode: TileMode) {
        let Some(targets) = self.workspace_tile_targets(mode) else { return; };
        self.disable_auto_layout();
        let mut changed = false;
        for (window, side) in targets {
            // Repeating the layout must not unsnap windows already in place.
            changed |= self.apply_snap(&window, side, None, false);
        }
        if changed {
            self.sync_space();
            self.refresh_workspace_pointer();
        }
    }

    pub fn can_restore_snapped(&self) -> bool {
        self.can_arrange_workspace()
            && self.stack.visible_bottom_to_top().any(|window| self.is_snapped(window))
    }

    pub fn restore_snapped_workspace(&mut self) {
        if !self.can_restore_snapped() {
            return;
        }
        self.disable_auto_layout();
        let windows: Vec<_> = self.stack.visible_bottom_to_top()
            .filter(|window| self.is_snapped(window)).cloned().collect();
        for window in windows {
            self.unsnap_window(&window);
        }
        self.sync_space();
        self.refresh_workspace_pointer();
    }

    pub fn snap_window(&mut self, window: &Window, side: SnapSide) {
        if self.apply_snap(window, side, None, true) {
            self.disable_auto_layout();
            self.sync_space();
        }
    }

    pub fn snap_window_from_drag(&mut self, window: &Window, side: SnapSide, original: Rectangle<i32, Logical>) {
        if self.can_move_floating(window) && self.focused_window().as_ref() == Some(window) {
            if self.apply_snap(window, side, Some(original), true) {
                self.sync_space();
            }
        }
    }

    /// Apply one validated placement; the caller synchronizes stacking once
    /// after the whole batch. Individual shortcuts still toggle the same side.
    fn apply_snap(&mut self, window: &Window, side: SnapSide, original: Option<Rectangle<i32, Logical>>, toggle_same: bool) -> bool {
        if self.lock.is_locked() || !self.stack.is_visible(window)
            || has_state(window, xdg_toplevel::State::Fullscreen)
        {
            return false;
        }
        let previous = with_extra(window, |extra| extra.placement.side());
        if previous == Some(side) {
            if toggle_same {
                self.unsnap_window(window);
            }
            return toggle_same;
        }
        let Some(rect) = snap_rect(self.usable_area(), side, window_size_limits(window)) else {
            return false;
        };
        let Some(toplevel) = window.toplevel() else { return false; };
        if let (Some(SnapSide::Viewport(old)), SnapSide::Viewport(new)) = (previous, side) {
            if old.same_slot(new) && toplevel.with_pending_state(|state| {
                state.size == Some(rect.size)
                    && !state.states.contains(xdg_toplevel::State::Maximized)
                    && !state.states.contains(xdg_toplevel::State::Resizing)
            }) {
                // Only page position changed. Keep the pending configure,
                // restore memory and resize tracking unchanged.
                with_extra(window, |extra| extra.placement.enter(None, Some(side)));
                self.move_or_remember(window, rect.loc);
                return true;
            }
        }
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
            self.disable_auto_layout();
            self.unsnap_window(window);
            self.sync_space();
        } else if has_state(window, xdg_toplevel::State::Maximized)
            && !has_state(window, xdg_toplevel::State::Fullscreen)
        {
            self.disable_auto_layout();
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
        if maximized {
            if self.stack.is_visible(window) && self.stack.viewport_enabled() { self.disable_auto_layout(); }
            else if is_viewport_tile(window) { self.unsnap_window(window); }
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
        if self.stack.is_visible(window) { self.request_auto_layout(); }
    }

    pub fn set_fullscreen(&mut self, window: &Window, fullscreen: bool) {
        let Some(toplevel) = window.toplevel() else {
            return;
        };
        if fullscreen == has_state(window, xdg_toplevel::State::Fullscreen) {
            toplevel.send_pending_configure();
            return;
        }
        if fullscreen {
            if self.stack.is_visible(window) && self.stack.viewport_enabled() { self.disable_auto_layout(); }
            else if is_viewport_tile(window) { self.unsnap_window(window); }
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
        if self.stack.is_visible(window) { self.request_auto_layout(); }
    }

    /// Do not interrupt a move, resize, or popup grab.
    pub fn can_toggle_desktop(&self) -> bool {
        !self.lock.is_locked()
            && !self.seat.get_pointer().is_some_and(|pointer| pointer.is_grabbed())
            && !self.seat.get_keyboard().is_some_and(|keyboard| keyboard.is_grabbed())
    }

    /// Show the desktop or restore the exact batch hidden by this action.
    pub fn toggle_desktop(&mut self) {
        if !self.can_toggle_desktop() {
            return;
        }
        self.clear_window_fades();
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
        self.request_auto_layout();
        // Update focus once after the whole batch, preserving layer precedence.
        self.update_focus();
    }

    pub fn minimize(&mut self, window: &Window) {
        self.discard_close_for_window(window);
        let was_visible = self.stack.is_visible(window);
        self.clear_drag_snap_for(window);
        let alpha = if was_visible { self.take_window_fade_alpha(window).unwrap_or(1.0) } else { 1.0 };
        if !self.stack.minimize(window) {
            return;
        }
        // Tiled reflow may move other clients into the outgoing cell.
        // Keep that path immediate, rather than display stale tile content.
        let leaving = if was_visible && !self.stack.auto_layout_enabled() {
            self.space.element_location(window).map(|location| Rectangle::new(location, window.geometry().size))
        } else { None };
        self.hide_workspace_window(window);
        if let Some(rect) = leaving {
            if rect.size.w > 0 && rect.size.h > 0 {
                self.start_window_fade(window, alpha, Some(rect));
            }
        }
        self.needs_redraw = true;
        if was_visible { self.request_auto_layout(); }
        self.update_focus();
    }

    pub fn restore(&mut self, window: &Window) {
        if !self.stack.is_minimized(window) { return; }
        let alpha = self.take_window_fade_alpha(window).unwrap_or(0.15);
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
        self.start_window_fade(window, alpha, None);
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
        // Resolve the usable area before acquiring the layer-map guard.
        let usable = self.usable_area();
        let settle_offsets = self.strip_settle_render_offsets();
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
            let extra = settle_offsets.iter().find(|(candidate, _)| candidate == window).map_or(0, |(_, offset)| *offset);
            let offset = self.viewport_offset().checked_add(extra)?;
            if !viewport_clip(window, usable, offset).allows_point(point) { return None; }
            let mut location = self.space.element_location(window)?;
            location.x = location.x.checked_add(viewport_render_offset(window, offset))?;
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
