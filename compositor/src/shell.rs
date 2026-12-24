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
    ssd::{window_has_ssd, visual_frame_rect, TITLEBAR_HEIGHT},
    state::State,
    wm::{
        focus::{choose_focus, directional_focus, FocusDirection, FocusInputs, FocusTarget, Interactivity, LayerCandidate, LayerLevel},
        geometry::{drag_snap_target, drag_zone_target, fit_size, floating_anchor_origin, keep_reachable, place_new_window, smart_dialog_origin, smart_place_new_window, snap_rect, FloatingAnchor, PlacementMemory, SizeLimits, SnapSide, SMART_PLACEMENT_LIMIT},
        geometry::{auto_tile_plan, tile_plan, tile_swap_target, viewport_page_range, viewport_page_target_at, viewport_weighted_plan, viewport_exact_plan, viewport_density, viewport_swap_plan, viewport_width_change, viewport_strip_plan, viewport_strip_width_change, strip_scroll_origin, strip_scroll_bounds, strip_swipe_target, strip_resize_plan, strip_swap_plan, strip_insert_plan, strip_drop_target, strip_drag_preview, strip_reorder_offsets, strip_settle_offsets, StripDragPreview, move_strip_item, StripResizePlan, viewport_translation, viewport_boundary, viewport_boundary_plan, ViewportBoundary, ViewportBoundaryPlan, ViewportWidth, ViewportWidthChange, DEFAULT_VIEWPORT_WEIGHT, MAX_VIEWPORT_COLUMNS, ViewportClip, TileMode},
        keyboard_geometry::{nudge, preset_geometry},
        batch_layout::{assign_zones, BatchLayout, MAX_BATCH_WINDOWS},
        stack::{raise_suffix_start, DesktopChange, Screen, WorkspaceTarget},
    },
};

pub(crate) mod snap_assist;
mod multi_output;
mod output_evacuation;
pub(crate) use output_evacuation::last_output_rect;
mod snap_groups;
mod transient;
mod workspace_screens;

/// Immutable drag candidates plus the last applied plan. Revalidate
/// membership, hints and focus on every motion before applying anything.
enum BoundaryResizePlan {
    Page { boundary: ViewportBoundary, plan: ViewportBoundaryPlan },
    Strip { source: usize, plan: StripResizePlan },
}

pub(crate) struct StripReorderDrag {
    workspace: u8,
    /// The output whose scrolling layout is reordered.
    output: smithay::output::Output,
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


/// Visual-only workspace glide. Outgoing windows are unmapped from the
/// space, so they are kept as live-surface ghosts at their last location.
pub(crate) struct WorkspaceTransition {
    slide: crate::wm::animation::WorkspaceSlide,
    to: u8,
    output: Rectangle<i32, Logical>,
    slide_px: i32,
    ghosts: Vec<(Window, Rectangle<i32, Logical>)>,
    tick: std::time::Instant,
}

/// Fading scrim over the parent of a focused modal dialog.
pub(crate) struct ModalDim {
    pub(crate) id: smithay::backend::renderer::element::Id,
    pub(crate) commit: smithay::backend::renderer::utils::CommitCounter,
    level: f32,
    rect: Option<Rectangle<i32, Logical>>,
    parent: Option<Window>,
    tick: std::time::Instant,
}

impl ModalDim {
    pub(crate) fn new() -> Self {
        Self { id: smithay::backend::renderer::element::Id::new(), commit: Default::default(),
            level: 0.0, rect: None, parent: None, tick: std::time::Instant::now() }
    }
}

/// Pure resolution of the scrim area: the focused modal's visible parent,
/// never while locked, never when disabled or when the focus has no parent.
pub(crate) fn modal_dim_target_geometry(
    enabled: bool, locked: bool, parent_geometry: Option<Rectangle<i32, Logical>>,
) -> Option<Rectangle<i32, Logical>> {
    if !enabled || locked { return None; }
    parent_geometry.filter(|rect| rect.size.w > 0 && rect.size.h > 0)
}

const MODAL_DIM_COLOR: [f32; 3] = [0.08, 0.05, 0.09];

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
    /// The output whose scrolling layout settles.
    output: smithay::output::Output,
    area: Rectangle<i32, Logical>,
    entries: Vec<(Window, SnapSide, SizeLimits, Option<crate::wm::animation::ViewportSlide>)>,
    clock: crate::wm::animation::AnimationClock,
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
    /// Last committed decoration mode reconciled with placement geometry.
    ssd_mode: bool,
    /// Original floating geometry, preserved across snap/maximize/fullscreen.
    placement: PlacementMemory,
    /// The current snap was created by an explicit workspace arrangement.
    batch_arranged: bool,
    /// Last committed size hints considered by automatic layout.
    auto_layout_limits: Option<SizeLimits>,
    /// Per-window relative width preference, retained across workspace moves.
    viewport_weight: Option<u32>,
    /// Where the window was when minimized or hidden on another workspace.
    minimized_at: Option<Point<i32, Logical>>,
    /// Entry in ext-foreign-toplevel-list while the window is mapped.
    foreign: Option<ForeignToplevelHandle>,
    /// One initial configure/map transaction. Some(default) also records
    /// that there was no matching rule when the client was configured.
    initial_rule: Option<crate::window_rules::RuleEffect>,
    /// Per-window opacity set by `[[window_rule]]`.
    rule_opacity: Option<f32>,
    /// Per-window `[[window_rule]] blur`, refreshed on metadata/config changes.
    rule_blur: Option<bool>,
    /// Whether `[[window_rule]]` explicitly pinned this window floating.
    rule_floating: bool,
    /// Output chosen for a window before it is first shown, so its first
    /// configure (bounds, maximized or fullscreen size) and its placement
    /// use the same output. Cleared once the window is on screen.
    placement_output: Option<smithay::output::Output>,
    /// Output a snap, arrangement or scrolling tile belongs to.
    /// `None` follows the primary role.
    snap_output: Option<smithay::output::Output>,
    /// Where the window was before its output left the layout, so it can
    /// go back when that output returns.
    output_home: Option<output_evacuation::OutputHome>,
    /// Sticky always-on-top; mirrors the stack's z-order flag.
    pinned: bool,
    /// `rule_floating` as it was before the window was pinned.
    floating_before_pin: bool,
    /// Parked in (or summoned from) the scratchpad.
    scratchpad: bool,
}

pub(crate) fn is_window_pinned(window: &Window) -> bool {
    with_extra(window, |extra| extra.pinned)
}

pub(crate) fn is_window_scratchpad(window: &Window) -> bool {
    with_extra(window, |extra| extra.scratchpad)
}

pub(crate) fn capture_initial_window_rule(
    window: &Window, rules: &[crate::window_rules::WindowRule],
) -> crate::window_rules::RuleEffect {
    let (title, app_id) = title_and_app_id(window);
    let effect = crate::window_rules::evaluate_rules(
        rules,
        (!app_id.is_empty()).then_some(app_id.as_str()),
        (!title.is_empty()).then_some(title.as_str()),
    );
    with_extra(window, |extra| extra.initial_rule = Some(effect.clone()));
    effect
}

/// `Some(true)` asks for compositor-managed blur, `Some(false)` suppresses all
/// backdrop blur for the window, `None` leaves it to the client protocol.
pub(crate) fn window_rule_blur(window: &Window) -> Option<bool> {
    with_extra(window, |extra| extra.rule_blur)
}

pub(crate) fn window_rule_opacity(window: &Window) -> f32 {
    with_extra(window, |extra| extra.rule_opacity).unwrap_or(1.0)
}

pub(crate) fn window_is_maximized(window: &Window) -> bool {
    has_state(window, xdg_toplevel::State::Maximized)
}

pub(crate) fn window_is_fullscreen(window: &Window) -> bool {
    has_state(window, xdg_toplevel::State::Fullscreen)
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

/// Track only committed decoration changes, including before the first buffer.
pub(crate) fn record_committed_ssd_mode(window: &Window) -> bool {
    let current = window_has_ssd(window, false);
    with_extra(window, |extra| {
        let changed = extra.ssd_mode != current;
        extra.ssd_mode = current;
        changed
    })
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

fn is_viewport_tile(window: &Window) -> bool {
    matches!(with_extra(window, |extra| extra.placement.side()), Some(SnapSide::Viewport(_)))
}

/// Do not trust a client's potentially oversized or stale buffer to decide
/// whether a parked tile is visible. Its assigned page is authoritative.
#[cfg(test)]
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

pub(crate) fn title_and_app_id(window: &Window) -> (String, String) {
    let Some(toplevel) = window.toplevel() else {
        return Default::default();
    };
    surface_title_and_app_id(toplevel.wl_surface())
}

pub(crate) fn surface_title_and_app_id(surface: &WlSurface) -> (String, String) {
    with_states(surface, |states| {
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

/// Layout planners place the entire frame; client hints exclude SSD chrome.
pub(crate) fn window_frame_limits(window: &Window) -> SizeLimits {
    let mut limits = window_size_limits(window);
    if window_has_ssd(window, false) {
        limits.min.h = limits.min.h.max(1).saturating_add(TITLEBAR_HEIGHT);
        if limits.max.h > 0 {
            limits.max.h = limits.max.h.saturating_add(TITLEBAR_HEIGHT);
        }
    }
    limits
}

/// Convert a layout frame into client coordinates without changing CSD paths.
pub(crate) fn ssd_client_rect(
    window: &Window, mut frame: Rectangle<i32, Logical>, fullscreen: bool,
) -> Rectangle<i32, Logical> {
    if window_has_ssd(window, fullscreen) {
        frame.loc.y = frame.loc.y.saturating_add(TITLEBAR_HEIGHT);
        frame.size.h = frame.size.h.saturating_sub(TITLEBAR_HEIGHT).max(1);
    }
    frame
}

/// Client-coordinate work area for floating placement and restoration.
fn floating_client_area(window: &Window, area: Rectangle<i32, Logical>) -> Rectangle<i32, Logical> {
    ssd_client_rect(window, area, false)
}

/// Keep the titlebar reachable while retaining the existing CSD move policy.
pub(crate) fn keep_window_reachable(
    window: &Window, origin: Point<i32, Logical>, size: smithay::utils::Size<i32, Logical>,
    area: Rectangle<i32, Logical>,
) -> Point<i32, Logical> {
    keep_reachable(origin, size, floating_client_area(window, area))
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

/// Shared occlusion decision for client input and compositor-owned chrome.
enum RoutedHit {
    Surface(Hit, WlSurface, Point<f64, Logical>),
    Ssd(Window, crate::ssd::SsdHit),
}

impl State {
    /// Geometry of the output that holds the primary role, see
    /// [`State::layout_primary`].
    pub fn output_geometry(&self) -> Rectangle<i32, Logical> {
        self.space.output_geometry(&self.layout_primary()).unwrap_or_default()
    }

    pub fn output_at(&self, point: Point<f64, Logical>) -> Option<&smithay::output::Output> {
        self.outputs().find(|output| self.space.output_geometry(output).is_some_and(|rect| {
            point.x >= f64::from(rect.loc.x) && point.y >= f64::from(rect.loc.y)
                && point.x < f64::from(rect.loc.x) + f64::from(rect.size.w)
                && point.y < f64::from(rect.loc.y) + f64::from(rect.size.h)
        }))
    }

    pub fn usable_area_at(&self, point: Point<f64, Logical>) -> Rectangle<i32, Logical> {
        let primary = self.layout_primary();
        let output = self.output_at(point).unwrap_or(&primary);
        let mut zone = layer_map_for_output(output).non_exclusive_zone();
        zone.loc += self.space.output_geometry(output).unwrap_or_default().loc;
        zone
    }

    /// Primary output area left after layer-shell exclusive zones.
    /// Per-window placement uses `window_usable_area` instead.
    pub fn usable_area(&self) -> Rectangle<i32, Logical> {
        self.output_usable_area(&self.layout_primary())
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
        // Always-on-top pins never mask a fullscreen window beneath them.
        let top = self.stack.visible_bottom_to_top().rev()
            .find(|window| !self.stack.is_pinned(window))
            .or_else(|| self.stack.top_visible())?;
        std::iter::once(top).chain(self.stack.ancestors(top)
            .take_while(|ancestor| self.stack.is_visible(ancestor)))
            .find(|window| has_state(window, xdg_toplevel::State::Fullscreen)).cloned()
    }

    /// Makes the Space's z-order match the stack without replaying raises
    /// for windows whose relative order can stay unchanged.
    pub(crate) fn sync_space(&mut self) {
        // Geometry changes still need a frame even if stacking is unchanged.
        self.needs_redraw = true;
        self.forget_displaced_osk_lifts();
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

    fn close_context_valid(&self, prepared: &PreparedClose) -> bool {
        !self.lock.is_locked() && !self.stack.auto_layout_enabled()
            && self.overview.is_none() && self.overview_exit.is_none()
            && self.top_fullscreen_window().is_none()
            && self.stack.active_workspace() == prepared.workspace
            && self.output_geometry() == prepared.output
            && self.usable_area() == prepared.usable
            && self.layout_primary().current_scale().fractional_scale() == prepared.scale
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
            || self.overview.is_some() || self.overview_exit.is_some()
            || self.stack.auto_layout_enabled() || self.top_fullscreen_window().is_some()
            || !self.stack.is_visible(window) || is_viewport_tile(window)
            || has_state(window, xdg_toplevel::State::Fullscreen)
            || !surface.is_alive()
            || self.closed_animations.len() >= crate::snapshot::MAX_CLOSE_SNAPSHOTS
        { return; }
        let Some(location) = self.space.element_location(window) else { return; };
        let client_size = window.geometry().size;
        let rect = Rectangle::new(location, client_size);
        let rect = visual_frame_rect(rect, window_has_ssd(window, window_is_fullscreen(window)));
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
        let scale = self.layout_primary().current_scale().fractional_scale();
        let alpha = self.window_fades.iter().find(|fade| &fade.window == window && self.window_fade_valid(fade))
            .map_or(1.0, |fade| fade.transition.alpha());
        // At most one prepared capture; release it before allocating a new one.
        self.prepared_close = None;
        let decoration = window_has_ssd(window, window_is_fullscreen(window)).then_some(crate::snapshot::CloseDecoration {
            titlebars: &self.ssd_titlebars,
            appearance: &self.config.appearance,
            active: self.focused_window().as_ref() == Some(window),
            hovered: self.ssd_hover.as_ref().filter(|(hovered, _)| hovered == window).map(|(_, button)| *button),
        });
        let texture = match &mut self.backend {
            crate::backend::Backend::Winit(backend) => crate::snapshot::CloseTexture::capture_gles(backend.renderer(), window, client_size, decoration),
            crate::backend::Backend::Headless(backend) => backend.capture_close_texture(window, client_size, decoration),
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
            || !self.stack.is_visible(window) || self.space.element_location(window).map(|location| {
                visual_frame_rect(Rectangle::new(location, window.geometry().size),
                    window_has_ssd(window, window_is_fullscreen(window))).loc
            }) != Some(prepared.frame.rect.loc)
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
            let mut frame = animation.prepared.frame.clone();
            frame.rect = crate::snapshot::close_rect(frame.rect, animation.progress.progress())?;
            frame.alpha *= 1.0 - animation.progress.alpha();
            Some(frame)
        }).collect()
    }

    fn window_fade_valid(&self, fade: &WindowFade) -> bool {
        if self.lock.is_locked() || self.overview.is_some() || self.overview_exit.is_some()
            || self.stack.active_workspace() != fade.workspace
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
                    window: fade.window.clone(), rect, alpha, dx: 0,
                });
            } else {
                scene.entering.push((fade.window.clone(), alpha));
            }
        }
        if let Some(transition) = self.workspace_transition.as_ref().filter(|t| self.workspace_transition_valid(t)) {
            let slide = &transition.slide;
            scene.workspace = Some(crate::render::WorkspaceScene {
                incoming_dx: slide.incoming_offset(transition.slide_px),
                incoming_alpha: slide.incoming_alpha(),
            });
            let (dx, alpha) = (slide.outgoing_offset(transition.slide_px), slide.outgoing_alpha());
            for (window, rect) in &transition.ghosts {
                if window.wl_surface().is_some_and(|surface| surface.is_alive()) {
                    scene.leaving.push(crate::render::LeavingWindow { window: window.clone(), rect: *rect, alpha, dx });
                }
            }
        }
        if let (Some(rect), Some(parent)) = (self.modal_dim.rect, self.modal_dim.parent.as_ref()) {
            let alpha = self.modal_dim.level * self.config.appearance.modal_dim_strength;
            if alpha > 0.0 && !self.lock.is_locked() && self.overview.is_none() && self.overview_exit.is_none() {
                scene.modal_dim = Some(crate::render::ModalDimScene {
                    parent: parent.clone(), rect, id: self.modal_dim.id.clone(), commit: self.modal_dim.commit,
                    color: [MODAL_DIM_COLOR[0], MODAL_DIM_COLOR[1], MODAL_DIM_COLOR[2], alpha],
                });
            }
        }
        scene
    }

    fn workspace_transition_valid(&self, transition: &WorkspaceTransition) -> bool {
        !self.lock.is_locked() && self.overview.is_none() && self.overview_exit.is_none()
            && self.stack.active_workspace() == transition.to
            && self.output_geometry() == transition.output
            && self.top_fullscreen_window().is_none()
    }

    /// Start (or retarget) the glide. `ghosts` were captured before the old
    /// workspace's windows were unmapped. A running slide hands its pose over.
    fn begin_workspace_transition(&mut self, from: u8, to: u8, ghosts: Vec<(Window, Rectangle<i32, Logical>)>) {
        let previous = self.workspace_transition.take();
        let output = self.output_geometry();
        let slide_px = crate::wm::animation::workspace_slide_px(output.size.w);
        let carried = previous.as_ref().map(|transition| &transition.slide);
        let Some(slide) = crate::wm::animation::WorkspaceSlide::new(from, to, self.config.workspace_animation_ms, carried, slide_px) else {
            if previous.is_some() { self.needs_redraw = true; }
            return;
        };
        let transition = WorkspaceTransition { slide, to, output, slide_px, ghosts, tick: std::time::Instant::now() };
        if !self.workspace_transition_valid(&transition) { return; }
        self.workspace_transition = Some(transition);
        self.needs_redraw = true;
    }

    /// Replace any visible OSD with `kind`. The lock screen never shows one.
    /// A new OSD appears on the output under the pointer; one that replaces
    /// a visible OSD stays on that OSD's output instead of jumping.
    pub(crate) fn show_osd(&mut self, kind: crate::osd::OsdKind) {
        if self.lock.is_locked() { return; }
        let now = std::time::Instant::now();
        let visible = self.osd.as_ref()
            .is_some_and(|osd| osd.opacity(now, self.config.window_animation_ms > 0).is_some());
        if !visible || self.osd_output.is_none() {
            self.osd_output = Some(self.focused_output());
        }
        self.osd = Some(crate::osd::Osd::new(kind, now));
        self.needs_redraw = true;
    }

    pub(crate) fn workspace_osd_kind_on(&self, screen: Screen) -> crate::osd::OsdKind {
        let active = self.stack.active_on(screen);
        let count = self.stack.all_with_workspace().map(|(_, workspace)| workspace).max().unwrap_or(1).max(active);
        crate::osd::OsdKind::Workspace { active, count }
    }


    /// Drop an expired OSD and keep frames flowing while one is visible.
    pub(crate) fn advance_osd(&mut self) {
        let Some(osd) = self.osd.as_ref() else { return; };
        if self.lock.is_locked()
            || osd.opacity(std::time::Instant::now(), self.config.window_animation_ms > 0).is_none() {
            self.osd = None;
            self.osd_output = None;
        }
        // The final frame removes the capsule; live frames animate the fade.
        self.needs_redraw = true;
    }

    pub(crate) fn has_active_animations(&self) -> bool {
        self.workspace_transition.is_some() || self.osd.is_some() || !self.window_fades.is_empty()
            || !self.closed_animations.is_empty()
    }

    pub(crate) fn advance_workspace_transition(&mut self) {
        let Some(mut transition) = self.workspace_transition.take() else { return; };
        if !self.workspace_transition_valid(&transition) {
            self.needs_redraw = true;
            return;
        }
        let now = std::time::Instant::now();
        transition.slide.advance(now.saturating_duration_since(transition.tick));
        transition.tick = now;
        // Always redraw, including the final settled frame without ghosts.
        self.needs_redraw = true;
        if !transition.slide.finished() { self.workspace_transition = Some(transition); }
    }

    /// The focused modal's visible parent, resolved against current state.
    fn modal_dim_parent(&self) -> Option<(Window, Rectangle<i32, Logical>)> {
        let focused = self.focused_window()?;
        if !self.stack.is_visible(&focused) { return None; }
        let parent_surface = focused.toplevel()?.parent()?;
        let parent = self.window_for_surface(&parent_surface)?;
        if !self.stack.is_visible(&parent) || parent == focused { return None; }
        let rect = Rectangle::new(self.space.element_location(&parent)?, parent.geometry().size);
        let rect = visual_frame_rect(rect, window_has_ssd(&parent, window_is_fullscreen(&parent)));
        let rect = modal_dim_target_geometry(
            self.config.appearance.dim_behind_modal, self.lock.is_locked(), Some(rect))?;
        Some((parent, rect))
    }

    pub(crate) fn advance_modal_dim(&mut self) {
        let now = std::time::Instant::now();
        let delta = now.saturating_duration_since(self.modal_dim.tick);
        self.modal_dim.tick = now;
        if self.modal_dim.level <= 0.0 && self.modal_dim.rect.is_none()
            && !self.config.appearance.dim_behind_modal { return; }
        let target = if self.lock.is_locked() { None } else { self.modal_dim_parent() };
        let before = (self.modal_dim.level, self.modal_dim.rect);
        let goal = match target {
            Some((parent, rect)) => {
                self.modal_dim.parent = Some(parent);
                self.modal_dim.rect = Some(rect);
                1.0
            }
            None => 0.0,
        };
        let ms = self.config.window_animation_ms;
        let level = self.modal_dim.level;
        self.modal_dim.level = if ms == 0 || self.lock.is_locked() { goal } else {
            let step = (delta.as_secs_f32() / (f32::from(ms) / 1000.0)).clamp(0.0, 1.0);
            if goal > level { (level + step).min(goal) } else { (level - step).max(goal) }
        };
        if self.modal_dim.level <= 0.0 {
            self.modal_dim.parent = None;
            self.modal_dim.rect = None;
        }
        if before != (self.modal_dim.level, self.modal_dim.rect) {
            self.modal_dim.commit.increment();
            self.needs_redraw = true;
        }
    }

    pub fn map_window(&mut self, window: Window) {
        self.discard_close_for_window(&window);
        self.unmapped.retain(|other| other != &window);
        let (title, app_id) = title_and_app_id(&window);
        let parent_surface = window.toplevel().and_then(|toplevel| toplevel.parent());
        let parent = parent_surface.as_ref().and_then(|surface| self.window_for_surface(surface))
            .filter(|parent| self.stack.contains(parent));
        let parent_workspace = parent_surface.as_ref()
            .map(|_| parent.as_ref().and_then(|parent| self.stack.workspace_of(parent)));
        // The output chosen when the client first configured; its first
        // maximized or fullscreen size was computed for the same output.
        let placement_output = self.placement_output_for(&window);
        self.forget_new_window_output(&window);
        let screen = self.screen_of_output(&placement_output);
        let active = self.stack.active_on(screen);
        // The client acknowledged a configure generated from this exact
        // rule decision. Do not combine its size/mode with another config or
        // title that arrived while the first buffer was still in flight.
        let rule_effect = with_extra(&window, |extra| extra.initial_rule.take())
            .unwrap_or_else(|| crate::window_rules::evaluate_rules(
                &self.config.window_rules,
                (!app_id.is_empty()).then_some(app_id.as_str()),
                (!title.is_empty()).then_some(title.as_str()),
            ));
        with_extra(&window, |extra| {
            extra.ssd_mode = window_has_ssd(&window, false);
            extra.rule_opacity = rule_effect.opacity;
            extra.rule_blur = rule_effect.blur;
            extra.rule_floating = rule_effect.is_floating();
            extra.pinned = rule_effect.is_pinned();
            extra.floating_before_pin = false;
            extra.scratchpad = false;
        });
        let workspace = rule_effect
            .workspace
            .unwrap_or_else(|| self.config.initial_workspace(&app_id, parent_workspace, active));
        let output = self.output_rect(&placement_output);
        let usable = floating_client_area(&window, self.output_usable_area(&placement_output));
        let location = if has_state(&window, xdg_toplevel::State::Fullscreen) {
            output.loc
        } else if has_state(&window, xdg_toplevel::State::Maximized) {
            usable.loc
        } else if rule_effect.center == Some(true) {
            crate::window_rules::compute_centered_origin(usable, window.geometry().size)
        } else if let Some(origin) = self.parent_dialog_origin(&window, parent.as_ref(), workspace, usable) {
            origin
        } else if self.config.smart_placement {
            // Windows on other outputs do not cover this area; keep them
            // from using up the placement limit.
            let occupied: Vec<_> = self.stack.non_minimized_on(screen, workspace)
                .rev()
                .filter_map(|other| self.window_geometry_for_restore(other))
                .filter(|rect| rect.intersection(usable).is_some())
                .take(SMART_PLACEMENT_LIMIT)
                .collect();
            smart_place_new_window(usable, window.geometry().size, &occupied)
        } else {
            let occupied: Vec<_> = self
                .stack
                .non_minimized_on(screen, workspace)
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
        self.stack.push_on(window.clone(), screen);
        self.stack.set_parent(&window, parent.as_ref());
        if rule_effect.is_pinned() {
            self.stack.set_pinned(&window, true);
        }
        if workspace != active {
            // Set membership before publishing the foreign handle. Never map
            // a background window into Space even for a single frame.
            self.stack.move_to_workspace(&window, workspace);
            with_extra(&window, |extra| extra.minimized_at = Some(location));
        } else {
            self.stack.raise(&window);
            // A newly mapped pin (or its dialog) still enters with focus.
            self.requested_window_focus = self.in_pin_layer(&window).then(|| window.clone());
            self.space.map_element(window.clone(), location, false);
        }
        self.publish_toplevel(&window);
        let _ = self.take_window_fade_alpha(&window);
        self.start_window_fade(&window, 0.15, None);
        self.request_auto_layout();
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
        self.switcher_forget(window);
        let alpha = self.take_window_fade_alpha(window);
        self.start_closed_animation(window, alpha);
        let was_visible = self.stack.is_visible(window);
        self.restore_pin_parent_focus(window);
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
        if was_visible { self.request_auto_layout(); }
        self.needs_redraw = true;
        self.sync_space();
        self.update_focus_after_window_lifecycle();
    }

    pub fn remove_window(&mut self, window: &Window) {
        self.switcher_forget(window);
        let alpha = self.take_window_fade_alpha(window);
        self.start_closed_animation(window, alpha);
        let was_visible = self.stack.is_visible(window);
        self.restore_pin_parent_focus(window);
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
        if was_visible { self.request_auto_layout(); }
        self.needs_redraw = true;
        self.sync_space();
        self.update_focus_after_window_lifecycle();
    }

    /// Ordinary map/unmap/destruction changes the logical top window,
    /// not the modal's ownership of input. A lock or keyboard layer still
    /// overrides it in update_focus. External activation/workspace changes
    /// use the original focus path and are not silently accepted.
    fn update_focus_after_window_lifecycle(&mut self) {
        // Parent changes also use this path without necessarily changing focus
        // or size hints; revalidate transient eligibility on the next dispatch.
        self.request_auto_layout();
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

    /// Re-evaluate `[[window_rule]] blur` for every window (config reload).
    pub(crate) fn refresh_rule_blur(&mut self) {
        let windows: Vec<Window> = self.stack.all().cloned().collect();
        for window in windows {
            self.refresh_window_rule_blur(&window);
        }
        self.needs_redraw = true;
    }

    fn refresh_window_rule_blur(&mut self, window: &Window) {
        let (title, app_id) = title_and_app_id(window);
        let blur = crate::window_rules::evaluate_rules(
            &self.config.window_rules,
            (!app_id.is_empty()).then_some(app_id.as_str()),
            (!title.is_empty()).then_some(title.as_str()),
        )
        .blur;
        if with_extra(window, |extra| std::mem::replace(&mut extra.rule_blur, blur)) != blur {
            self.needs_redraw = true;
        }
    }

    pub fn refresh_toplevel_info(&mut self, window: &Window) {
        if self.stack.contains(window) {
            self.refresh_window_rule_blur(window);
        }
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
    /// A parent blocked by a modal dialog activates that dialog instead.
    pub fn activate_window(&mut self, window: &Window) {
        if self.lock.is_locked() {
            return;
        }
        self.reconcile_window_screens();
        let window = &self.modal_target(window);
        let Some(workspace) = self.stack.workspace_of(window) else { return; };
        let screen = self.window_screen(window);
        let switched = workspace != self.stack.active_on(screen);
        if switched {
            // Only existing activation-policy-approved requests reach here.
            if !self.switch_workspace_on(screen, workspace) {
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
        // Snap-group and app-family batches call this directly, then finish
        // focus once. Schedule their eventual reflow without replaying it here.
        self.request_auto_layout();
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

    /// Switch the layout screen (the primary output). Overview, group
    /// overview and IPC address that screen.
    pub fn switch_workspace(&mut self, workspace: u8) -> bool {
        self.reconcile_window_screens();
        self.switch_workspace_on(self.stack.layout_screen(), workspace)
    }

    /// Switch the screen the user is working on. Keyboard shortcuts, desktop
    /// swipes and workspace pagers use this.
    pub fn switch_focused_workspace(&mut self, workspace: u8) -> bool {
        self.reconcile_window_screens();
        let screen = self.focused_screen();
        self.switch_workspace_on(screen, workspace)
    }

    /// Show `workspace` on one screen. Other screens keep what they show.
    pub fn switch_workspace_on(&mut self, screen: Screen, workspace: u8) -> bool {
        if !self.can_toggle_desktop() || self.seat.keyboard_shortcuts_inhibited() {
            return false;
        }
        self.reconcile_window_screens();
        let old: Vec<_> = self.stack.visible_on(screen).cloned().collect();
        let from = self.stack.active_on(screen);
        if !self.stack.switch_workspace_on(screen, workspace) {
            return false;
        }
        // Pinned windows are sticky: they travel with the user.
        self.stack.carry_pinned_on(screen, from);
        self.finish_workspace_switch(screen, from, workspace, old, None);
        let kind = self.workspace_osd_kind_on(screen);
        self.show_osd(kind);
        true
    }

    /// Commit one visible-set change after the stack transaction is complete.
    /// Move-and-follow passes the pre-move snapshot so no intermediate source
    /// focus or membership notification is emitted.
    fn finish_workspace_switch(
        &mut self, screen: Screen, from: u8, workspace: u8, old: Vec<Window>, followed: Option<Window>,
    ) {
        self.auto_restore = None;
        // A pin carried by a normal switch is not a focus request. A window
        // the user explicitly moved and followed keeps the keyboard, even if pinned.
        self.requested_window_focus = followed;
        self.clear_window_fades();
        self.clear_drag_snap();
        self.cancel_switcher();
        // The glide covers the primary output; other screens switch at once.
        let layout_screen = screen == self.stack.layout_screen();
        let animate = layout_screen && self.config.workspace_animation_ms > 0 && !self.lock.is_locked()
            && self.overview.is_none() && self.overview_exit.is_none();
        let ghosts: Vec<(Window, Rectangle<i32, Logical>)> = if animate {
            old.iter().filter(|window| !has_state(window, xdg_toplevel::State::Fullscreen)
                && !is_window_pinned(window))
                .filter_map(|window| {
                    let location = self.space.element_location(window)?;
                    Some((window.clone(), Rectangle::new(location, window.geometry().size)))
                }).collect()
        } else { Vec::new() };
        for window in old {
            self.hide_workspace_window(&window);
        }
        let usable = self.screen_usable_area(screen);
        let new: Vec<_> = self.stack.visible_on(screen).cloned().collect();
        for window in new {
            let location = with_extra(&window, |extra| extra.minimized_at.take())
                .unwrap_or_else(|| place_new_window(usable, window.geometry().size, &[]));
            self.space.map_element(window, location, false);
        }
        self.requested_layer = None;
        self.refit_windows();
        self.update_focus();
        self.refresh_workspace_pointer();
        if animate { self.begin_workspace_transition(from, workspace, ghosts); }
        else if layout_screen { self.workspace_transition = None; }
        debug!(screen, workspace, "workspace switched");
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
        self.stack.resolve_workspace_on(self.navigation_screen(follow), target)
    }

    /// The screen a workspace shortcut acts on: the focused window's when it
    /// travels along, else the screen the user is working on.
    fn navigation_screen(&self, follow: bool) -> Screen {
        match self.focused_window().filter(|_| follow) {
            Some(window) => self.window_screen(&window),
            None => self.focused_screen(),
        }
    }

    pub(crate) fn navigate_workspace(&mut self, target: WorkspaceTarget, follow: bool) {
        self.reconcile_window_screens();
        let Some(workspace) = self.workspace_navigation_target(target, follow) else { return; };
        let screen = self.navigation_screen(follow);
        if !follow {
            self.switch_workspace_on(screen, workspace);
            return;
        }
        let Some(window) = self.focused_window() else { return; };
        let old: Vec<_> = self.stack.visible_on(screen).cloned().collect();
        if !self.stack.move_visible_to_workspace(&window, workspace) {
            return;
        }
        self.snap_groups.detach(&window);
        // Its modal group travels along. The switch below remaps members
        // from this screen; one shown on another screen is hidden here.
        for member in self.modal_group(&window) {
            if member == window {
                continue;
            }
            let was_visible = self.stack.is_visible(&member);
            let moved = if was_visible {
                self.stack.move_visible_to_workspace(&member, workspace)
            } else {
                self.stack.move_to_workspace(&member, workspace)
            };
            if !moved {
                continue;
            }
            self.snap_groups.detach(&member);
            if was_visible && !old.contains(&member) {
                self.hide_workspace_window(&member);
            }
        }
        // The resolver and move policy both guarantee a different valid
        // workspace. No external event can interleave these stack mutations.
        let from = self.stack.active_on(screen);
        self.stack.switch_workspace_on(screen, workspace);
        self.stack.carry_pinned_on(screen, from);
        self.finish_workspace_switch(screen, from, workspace, old, Some(window));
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
        self.reconcile_window_screens();
        // The requested window decides whether the move happens at all. Its
        // modal group follows in group order, so the stacking rule keeps
        // each dialog above its parent on the destination.
        if !self.relocate_to_workspace(window, workspace) {
            return false;
        }
        for member in self.modal_group(window) {
            if member != *window {
                self.relocate_to_workspace(&member, workspace);
            }
        }
        self.refit_windows();
        self.update_focus();
        self.refresh_workspace_pointer();
        self.refresh_membership_subscribers();
        debug!(workspace, "window moved to workspace");
        true
    }

    /// Move one window's workspace membership and its Space mapping. A
    /// visible window never moves to the workspace its screen shows.
    fn relocate_to_workspace(&mut self, window: &Window, workspace: u8) -> bool {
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
            let usable = self.screen_usable_area(self.window_screen(window));
            let location = with_extra(window, |extra| extra.minimized_at.take())
                .unwrap_or_else(|| place_new_window(usable, window.geometry().size, &[]));
            self.space.map_element(window.clone(), location, false);
        }
        if is_viewport_tile(window) { self.unsnap_window(window); }
        true
    }

    pub(crate) fn foreign_identifier(window: &Window) -> Option<String> {
        with_extra(window, |extra| extra.foreign.as_ref().map(|handle| handle.identifier()))
    }

    /// Frosted drop zone for the active drag-snap candidate, if any: the
    /// rectangle the drop applies, configured gaps included.
    pub(crate) fn drop_preview_scene(&self) -> Option<(Window, Rectangle<i32, Logical>)> {
        if self.lock.is_locked() { return None; }
        self.drag_snap_drop_rect()
    }

    /// The frame rectangle a drag drop places the dragged window at: the
    /// candidate's side on the drop output, tiled by the same function and
    /// on the same output as `snap_window_from_drag`, so configured gaps are
    /// included. With zero gaps this is the candidate's own rectangle.
    fn drag_snap_drop_rect(&self) -> Option<(Window, Rectangle<i32, Logical>)> {
        let drag = self.drag_snap.as_ref()?;
        let (side, _) = self.drag_snap_candidate(&drag.window)?;
        let output = self.drag_snap_output();
        let target = self.snap_placement_output(&drag.window, Some(&output), side).unwrap_or_else(|| self.layout_primary());
        let rect = self.tiling_rect_on(&target, &drag.window, side)?;
        Some((drag.window.clone(), rect))
    }

    /// MRU-ordered windows of the active workspace: visible ones top first,
    /// then minimized ones most recently minimized first. Dialogs are skipped.
    fn switcher_windows(&self) -> impl Iterator<Item = (&Window, bool)> {
        let eligible = |window: &&Window| window.toplevel().is_some_and(|toplevel| toplevel.parent().is_none());
        self.stack.visible_bottom_to_top().rev().filter(eligible).map(|window| (window, false))
            .chain(self.stack.minimized_recent_first().filter(eligible).map(|window| (window, true)))
    }

    pub(crate) fn switcher_entries(&self) -> Vec<crate::switcher::SwitcherEntry> {
        let workspace = self.stack.active_workspace();
        let mut entries: Vec<_> = self.switcher_windows().map(|(window, minimized)| {
            let (title, app_id) = title_and_app_id(window);
            crate::switcher::SwitcherEntry { window: window.clone(), title, app_id, minimized, workspace }
        }).collect();
        // Alt+Tab skips the first card. Put the focused family there, not
        // an unrelated pin that happens to be painted above it.
        if let Some(focused) = self.focused_window() {
            if let Some(index) = entries.iter().position(|entry| !entry.minimized
                && self.stack.same_transient_family(&focused, &entry.window))
            {
                entries[..=index].rotate_right(1);
            }
        }
        entries
    }

    /// Only the live switcher can recover focus from an empty desktop.
    /// A layer or lock owning the keyboard is never an unfocused desktop.
    pub(crate) fn can_cycle_windows(&self, modifier_held: bool) -> bool {
        if self.lock.is_locked() || self.seat.keyboard_shortcuts_inhibited() {
            return false;
        }
        if self.focus.is_some() {
            return self.focused_window().is_some();
        }
        modifier_held && self.overview.is_none() && self.overview_exit.is_none()
            && self.can_toggle_desktop() && self.switcher_windows().next().is_some()
    }

    /// `CycleWindows` entry point. With Alt/Super held it drives the live
    /// switcher HUD; otherwise (IPC, scripts) it cycles immediately.
    pub fn cycle_windows_action(&mut self, reverse: bool) {
        let held = self.seat.get_keyboard().is_some_and(|keyboard| {
            let mods = keyboard.modifier_state();
            mods.alt || mods.logo
        });
        if !self.can_cycle_windows(held) {
            return;
        }
        if !held || self.overview.is_some() || self.overview_exit.is_some() {
            return self.cycle_windows(reverse);
        }
        if let Some(switcher) = self.switcher.as_mut() {
            switcher.step(reverse);
            self.needs_redraw = true;
            return;
        }
        self.switcher = crate::switcher::WindowSwitcher::open_from_entries(
            self.switcher_entries(), self.focus.is_some(), reverse,
        );
        // The HUD opens on the output under the pointer and stays there.
        self.switcher_output = self.switcher.is_some().then(|| self.focused_output());
        self.needs_redraw = true;
    }

    pub fn cancel_switcher(&mut self) {
        if self.switcher.take().is_some() {
            self.needs_redraw = true;
        }
    }

    /// Focus, raise and unminimize the selected window, then close the HUD.
    pub fn commit_switcher(&mut self) {
        let Some(switcher) = self.switcher.take() else { return; };
        self.needs_redraw = true;
        // A workspace change cancels the HUD, so this guard is purely defensive.
        if let Some(entry) = switcher.selected_entry().filter(|entry| entry.workspace == self.stack.active_workspace()) {
            self.activate_window(&entry.window.clone());
        }
    }

    pub(crate) fn switcher_key(&mut self, key: crate::switcher::SwitcherKey) {
        use crate::switcher::SwitcherKey;
        match key {
            SwitcherKey::Cancel => self.cancel_switcher(),
            SwitcherKey::Confirm => self.commit_switcher(),
            SwitcherKey::Step(reverse) => {
                if let Some(switcher) = self.switcher.as_mut() {
                    switcher.step(reverse);
                    self.needs_redraw = true;
                }
            }
        }
    }

    fn switcher_forget(&mut self, window: &Window) {
        if let Some(switcher) = self.switcher.as_mut() {
            if !switcher.remove_window(window) {
                self.switcher = None;
            }
            self.needs_redraw = true;
        }
    }

    fn cycle_window_focus(&mut self, focused: &Window, reverse: bool, scope: Option<&[Window]>) -> bool {
        let eligible = |window: &Window| scope.map_or(true, |windows| windows.contains(window));
        // A dialog inherits its parent's stacking layer, but its own app
        // ID can put it in the cycle without the pinned parent.
        if self.stack.visible_bottom_to_top().any(is_window_pinned)
            && scope.map_or(true, |windows| windows.iter().any(|window| self.in_pin_layer(window)))
        {
            let Some(target) = self.stack.pinned_cycle_target(focused, reverse, eligible).cloned() else {
                return false;
            };
            self.stack.raise(&target);
            self.requested_window_focus = Some(target);
            return true;
        }
        let changed = if scope.is_some() {
            self.stack.cycle_visible_matching(reverse, eligible)
        } else {
            self.stack.cycle_visible(reverse)
        };
        if changed { self.requested_window_focus = None; }
        changed
    }

    /// Switch immediately among visible windows. Never take focus away from
    /// a lock or layer surface, and do not implicitly restore minimized apps.
    pub fn cycle_windows(&mut self, reverse: bool) {
        if self.lock.is_locked() { return; }
        let Some(focused) = self.focused_window() else { return; };
        if self.cycle_window_focus(&focused, reverse, None) {
            self.viewport_slide_requested = self.stack.strip_enabled();
            self.sync_space();
            self.update_focus();
            if self.stack.strip_enabled() { self.refresh_auto_layout(); }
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
        if self.stack.strip_enabled() {
            return match direction {
                FocusDirection::Left => self.ordered_tile_focus_target(false),
                FocusDirection::Right => self.ordered_tile_focus_target(true),
                _ => None,
            };
        }
        let source = self.focused_window()?;
        let geometry = self.space.element_geometry(&source)?;
        let candidates = self.stack.visible_bottom_to_top().rev()
            .filter(|window| *window != &source)
            .filter_map(|window| self.space.element_geometry(window).map(|rect| (window.clone(), rect)));
        directional_focus(geometry, self.output_geometry(), candidates, direction)
    }

    /// Ordered focus may also navigate a temporarily incompatible grid.
    /// Both scrolling and grid layouts stop at the ends of their own output.
    pub fn ordered_tile_focus_target(&self, next: bool) -> Option<Window> {
        if !self.stack.auto_layout_enabled() || !self.can_arrange_workspace() {
            return None;
        }
        let focused = self.focused_window()?;
        if self.extra_outputs.is_empty() {
            let target = self.stack.layout_neighbor(&focused, next)?;
            self.space.element_location(&target)?;
            return Some(target);
        }
        let windows = if self.stack.viewport_enabled() {
            self.layout_candidates_on(&self.window_output(&focused))?
        } else {
            self.auto_tiles_on_output_of(&focused)?.1
        };
        let index = windows.iter().position(|window| window == &focused)?;
        let target = if next { index.checked_add(1)? } else { index.checked_sub(1)? };
        let target = windows.get(target)?.clone();
        self.space.element_location(&target)?;
        Some(target)
    }

    /// The output whose auto-tiling `window` joins, and the layout
    /// candidates of that output in layout order.
    fn auto_tiles_on_output_of(&self, window: &Window) -> Option<(smithay::output::Output, Vec<Window>)> {
        let output = self.auto_tile_output_of(window);
        let windows: Vec<_> = self.stack.layout_candidates()?.into_iter()
            .filter(|candidate| self.auto_tile_output_of(candidate) == output)
            .collect();
        Some((output, windows))
    }

    /// Select the same column on the neighboring *actual* page. Never
    /// navigate from stale placements or intercept keys at the boundaries.
    /// The plan covers the scrolling layout of the focused window's output,
    /// laid out in `viewport_area`.
    fn viewport_focus_plan(&self) -> Option<(Vec<Window>, Vec<SnapSide>, usize)> {
        if !self.stack.viewport_enabled() || self.auto_layout_dirty || !self.can_arrange_workspace() {
            return None;
        }
        let focused = self.focused_window()?;
        let windows = self.layout_candidates_on(&self.window_output(&focused))?;
        let source = windows.iter().position(|window| window == &focused)?;
        if windows.iter().any(|window| window.toplevel().map_or(true, |toplevel| toplevel.parent().is_some())
            || has_state(window, xdg_toplevel::State::Fullscreen)
            || has_state(window, xdg_toplevel::State::Maximized)) { return None; }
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

    fn viewport_width_change_target(&self, change: ViewportWidthChange) -> Option<(Window, u32, Vec<Window>, Vec<SnapSide>)> {
        if !self.can_toggle_auto_layout() || self.viewport_slide.is_some() || self.strip_settle.is_some() || self.viewport_swipe.is_some() {
            return None;
        }
        let (windows, sides, source) = self.viewport_focus_plan()?;
        let limits: Vec<_> = windows.iter().map(window_frame_limits).collect();
        let weights: Vec<_> = windows.iter().map(|window| with_extra(window, |extra| extra.viewport_weight.unwrap_or(DEFAULT_VIEWPORT_WEIGHT))).collect();
        let (weight, plan) = if self.stack.strip_enabled() {
            viewport_strip_width_change(self.viewport_area(), &limits, &weights, &sides, source, self.stack.viewport_columns(), change)?
        } else {
            viewport_width_change(self.viewport_area(), &limits, &weights, &sides, source, change)?
        };
        Some((windows[source].clone(), weight, windows, plan))
    }

    /// Validate a named preset against the stable plan before storing it. The
    /// fixed-point preference belongs to the client, independent of its slot.
    fn viewport_width_preset_plan(&self, width: ViewportWidth) -> Option<(Window, Vec<Window>, Vec<SnapSide>)> {
        if !self.can_toggle_auto_layout() || self.viewport_slide.is_some()
            || self.strip_settle.is_some() || self.viewport_swipe.is_some() { return None; }
        let (windows, sides, source) = self.viewport_focus_plan()?;
        let area = self.viewport_area();
        let columns = self.stack.viewport_columns();
        let limits: Vec<_> = windows.iter().map(window_frame_limits).collect();
        let mut weights: Vec<_> = windows.iter().map(|window| with_extra(window, |extra| extra.viewport_weight.unwrap_or(DEFAULT_VIEWPORT_WEIGHT))).collect();
        if weights[source] == width.weight() { return None; }
        let plan = if self.stack.strip_enabled() {
            let scroll = strip_scroll_origin(sides.first().copied());
            if viewport_strip_plan(area, &limits, &weights, source, columns, scroll)?.as_slice() != sides { return None; }
            weights[source] = width.weight();
            let plan = viewport_strip_plan(area, &limits, &weights, source, columns, scroll)?;
            // A preset must fit without silently clamping to a client's hints.
            let desired = (i64::from(area.size.w) * i64::from(width.weight())
                / (i64::from(DEFAULT_VIEWPORT_WEIGHT) * i64::from(columns)))
                .clamp(1, i64::from(area.size.w)) as i32;
            if snap_rect(area, plan[source], limits[source])?.size.w != desired { return None; }
            plan
        } else {
            if viewport_weighted_plan(area, &limits, &weights, source, columns)?.as_slice() != sides { return None; }
            let density = viewport_density(&sides)?;
            weights[source] = width.weight();
            let plan = viewport_exact_plan(area, &limits, &weights, source, density)?;
            if viewport_weighted_plan(area, &limits, &weights, source, columns)? != plan { return None; }
            plan
        };
        if sides.iter().zip(&plan).all(|(&old, &new)| {
            snap_rect(area, old, SizeLimits::default()) == snap_rect(area, new, SizeLimits::default())
        }) { return None; }
        Some((windows[source].clone(), windows, plan))
    }

    pub fn viewport_width_target(&self, width: ViewportWidth) -> Option<Window> {
        self.viewport_width_preset_plan(width).map(|(window, _, _)| window)
    }

    pub fn set_viewport_width(&mut self, width: ViewportWidth) {
        let Some((focused, windows, plan)) = self.viewport_width_preset_plan(width) else { return; };
        with_extra(&focused, |extra| extra.viewport_weight = Some(width.weight()));
        let mut changed = false;
        for (window, side) in windows.into_iter().zip(plan) {
            changed |= self.apply_snap_placement(&window, side, None, false);
        }
        if changed {
            self.sync_space();
            self.refresh_workspace_pointer();
        }
    }

    pub(crate) fn viewport_boundary_drag(&self, hit: &Window, point: Point<f64, Logical>) -> Option<ViewportBoundaryDrag> {
        if !self.config.viewport_boundary_resize || !self.can_toggle_auto_layout()
            || self.viewport_slide.is_some() || self.strip_settle.is_some() || self.viewport_swipe.is_some() { return None; }
        let (windows, sides, source) = self.viewport_focus_plan()?;
        let index = windows.iter().position(|window| window == hit)?;
        let area = self.viewport_area();
        let limits: Vec<_> = windows.iter().map(window_frame_limits).collect();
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

    pub(crate) fn viewport_boundary_drag_valid(&self, drag: &ViewportBoundaryDrag) -> bool {
        // The compositor owns this pointer grab; do not use the ordinary
        // arrangement guard, which rejects all active grabs.
        !(self.lock.is_locked() || self.seat.keyboard_shortcuts_inhibited()
            || self.overview.is_some() || self.overview_exit.is_some()
            || self.snap_assist.is_some() || self.assist_pointer.active()
            || self.seat.get_keyboard().is_some_and(|keyboard| keyboard.is_grabbed())
            || self.seat.get_touch().is_some_and(|touch| touch.grab_start_data().is_some())
            || self.auto_layout_dirty || !self.stack.viewport_enabled()
            || self.stack.strip_enabled() != matches!(&drag.plan, BoundaryResizePlan::Strip { .. })
            || self.stack.active_workspace() != drag.workspace || self.viewport_area() != drag.area
            || self.focused_window().as_ref() != Some(&drag.focus)
            || self.top_fullscreen_window().is_some()
            || self.layout_candidates_on(&self.viewport_output()).as_deref() != Some(drag.windows.as_slice())
            || drag.windows.iter().enumerate().any(|(index, window)| {
                self.space.element_location(window).is_none() || window.toplevel().is_none()
                    || has_state(window, xdg_toplevel::State::Maximized)
                    || has_state(window, xdg_toplevel::State::Fullscreen)
                    || window_frame_limits(window) != drag.limits[index]
                    || with_extra(window, |extra| extra.placement.side()) != Some(drag.sides[index])
            }))
    }

    pub(crate) fn update_viewport_boundary_drag(&mut self, drag: &mut ViewportBoundaryDrag, delta: f64) -> bool {
        if !self.viewport_boundary_drag_valid(drag) { return false; }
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
            self.apply_snap_placement(window, side, None, false);
        }
        drag.sides = sides;
        drag.current_x = x;
        self.sync_space();
        self.needs_redraw = true;
        true
    }

    pub fn can_adjust_viewport_width(&self, change: ViewportWidthChange) -> bool {
        self.viewport_width_change_target(change).is_some()
    }

    pub fn adjust_viewport_width(&mut self, change: ViewportWidthChange) {
        let Some((focused, weight, windows, plan)) = self.viewport_width_change_target(change) else { return; };
        with_extra(&focused, |extra| extra.viewport_weight = Some(weight));
        let mut changed = false;
        for (window, side) in windows.into_iter().zip(plan) {
            changed |= self.apply_snap_placement(&window, side, None, false);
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
        // Each output tiles on its own, so a swap stays on the focused tile's output.
        let (output, windows) = self.auto_tiles_on_output_of(&focused)?;
        let source = windows.iter().position(|window| window == &focused)?;
        if windows.iter().any(|window| window.toplevel().is_none()
            || self.space.element_location(window).is_none()
            || has_state(window, xdg_toplevel::State::Fullscreen)
            || has_state(window, xdg_toplevel::State::Maximized))
        {
            return None;
        }
        let limits: Vec<_> = windows.iter().map(window_frame_limits).collect();
        let sides: Vec<_> = windows.iter()
            .map(|window| with_extra(window, |extra| extra.placement.side()))
            .collect::<Option<Vec<_>>>()?;
        let target = tile_swap_target(self.output_usable_area(&output), &limits, &sides, source, direction)?;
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
        let output = self.viewport_output();
        let area = self.output_usable_area(&output);
        let limits: Vec<_> = windows.iter().map(window_frame_limits).collect();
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
            workspace: self.stack.active_workspace(), output: output.clone(), area, columns, windows, limits, weights, sides, source,
            start: point, pointer: point, center_from_pointer, activated: false, scroll, motion, tick: std::time::Instant::now(),
        });
        self.viewport_motion_output = Some(output);
        true
    }

    pub(crate) fn strip_reorder_valid(&self, drag: &StripReorderDrag) -> bool {
        !self.lock.is_locked() && !self.seat.keyboard_shortcuts_inhibited()
            && self.overview.is_none() && self.overview_exit.is_none()
            && self.snap_assist.is_none() && !self.assist_pointer.active()
            && !self.seat.get_keyboard().is_some_and(|keyboard| keyboard.is_grabbed())
            && !self.seat.get_touch().is_some_and(|touch| touch.grab_start_data().is_some())
            && !self.auto_layout_dirty && self.stack.strip_enabled()
            && self.stack.active_workspace() == drag.workspace && self.viewport_area() == drag.area
            && self.stack.viewport_columns() == drag.columns
            && self.focused_window().as_ref() == Some(&drag.windows[drag.source])
            && self.top_fullscreen_window().is_none()
            && self.layout_candidates_on(&self.viewport_output()).as_deref() == Some(drag.windows.as_slice())
            && drag.windows.iter().enumerate().all(|(index, window)| {
                self.space.element_location(window).is_some() && window.toplevel().is_some()
                    && !has_state(window, xdg_toplevel::State::Maximized)
                    && !has_state(window, xdg_toplevel::State::Fullscreen)
                    && window_frame_limits(window) == drag.limits[index]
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
            self.set_compositor_cursor_override(None);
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
        self.set_compositor_cursor_override(None);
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
            if !self.move_layout_item_within(&drag.windows, drag.source, target) {
                if let Some(origins) = origins {
                    self.start_strip_settle(drag.windows, drag.sides, origins);
                }
                return;
            }
            move_strip_item(&mut drag.windows, drag.source, target);
            if let Some(origins) = &mut origins { move_strip_item(origins, drag.source, target); }
        }
        for (window, &side) in drag.windows.iter().zip(&plan) {
            self.apply_snap_placement(window, side, None, false);
        }
        self.sync_space();
        if let Some(origins) = origins {
            self.start_strip_settle(drag.windows, plan, origins);
        }
    }

    /// Move `windows[source]` into the slot of `windows[target]`, where
    /// `windows` is one output's scrolling layout in layout order. Windows
    /// of other outputs keep their order among themselves.
    fn move_layout_item_within(&mut self, windows: &[Window], source: usize, target: usize) -> bool {
        let (Some(item), Some(anchor)) = (windows.get(source), windows.get(target)) else { return false; };
        let Some(index) = self.stack.layout_candidates()
            .and_then(|all| all.iter().position(|window| window == anchor)) else { return false; };
        self.stack.move_layout_item(item, index)
    }

    fn start_strip_settle(&mut self, windows: Vec<Window>, sides: Vec<SnapSide>, origins: Vec<i32>) {
        self.strip_settle = None;
        let output = self.viewport_output();
        let area = self.output_usable_area(&output);
        let Some(offsets) = strip_settle_offsets(area, &sides, &origins) else { return; };
        if windows.len() != sides.len() { return; }
        let entries: Vec<_> = windows.into_iter().zip(sides).zip(offsets).map(|((window, side), offset)| {
            let limits = window_frame_limits(&window);
            let slide = crate::wm::animation::ViewportSlide::new(offset, self.config.viewport_animation_ms);
            (window, side, limits, slide)
        }).collect();
        if entries.iter().all(|(_, _, _, slide)| slide.is_none()) { return; }
        let settle = StripSettle { workspace: self.stack.active_workspace(), output, area, entries,
            clock: crate::wm::animation::AnimationClock::new(std::time::Instant::now()) };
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
            && !self.seat.keyboard_shortcuts_inhibited()
            && self.overview.is_none() && self.overview_exit.is_none()
            && self.snap_assist.is_none() && !self.assist_pointer.active()
            && self.stack.active_workspace() == settle.workspace && self.output_usable_area(&settle.output) == settle.area
            && !matches!(&self.focus, Some(FocusTarget::Layer(_) | FocusTarget::Lock(_)))
            && self.top_fullscreen_window().is_none()
            && self.layout_candidates_on(&settle.output).is_some_and(|windows| {
                windows.len() == settle.entries.len() && windows.iter().zip(&settle.entries).all(|(window, (expected, side, limits, _))| {
                    window == expected && window.toplevel().is_some()
                        && !has_state(window, xdg_toplevel::State::Maximized)
                        && !has_state(window, xdg_toplevel::State::Fullscreen)
                        && window_frame_limits(window) == *limits
                        && with_extra(window, |extra| extra.placement.side()) == Some(*side)
                        && snap_rect(settle.area, *side, *limits).is_some_and(|rect| self.space.element_location(window) == Some(ssd_client_rect(window, rect, false).loc))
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
        self.advance_strip_settle_at(std::time::Instant::now());
    }

    fn advance_strip_settle_at(&mut self, now: std::time::Instant) {
        let Some(mut settle) = self.strip_settle.take() else { return; };
        if !self.strip_settle_valid(&settle) {
            self.needs_redraw = true;
            self.refresh_workspace_pointer();
            return;
        }
        // An implicit client grab needs stable surface-local coordinates.
        let paused = self.viewport_motion_grabbed();
        let delta = settle.clock.sample(now, paused);
        if paused {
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

    fn viewport_swap_targets_plan(&self, direction: FocusDirection) -> Option<(Vec<Window>, Vec<SnapSide>, usize, usize)> {
        if !self.stack.viewport_enabled() || !self.can_toggle_auto_layout()
            || self.viewport_slide.is_some() || self.strip_settle.is_some() || self.viewport_swipe.is_some() { return None; }
        let (windows, sides, source) = self.viewport_focus_plan()?;
        if windows.iter().any(|window| window.toplevel().is_none()
            || has_state(window, xdg_toplevel::State::Fullscreen)
            || has_state(window, xdg_toplevel::State::Maximized)) { return None; }
        let limits: Vec<_> = windows.iter().map(window_frame_limits).collect();
        let weights: Vec<_> = windows.iter().map(|window| with_extra(window, |extra| extra.viewport_weight.unwrap_or(DEFAULT_VIEWPORT_WEIGHT))).collect();
        let (target, plan) = if self.stack.strip_enabled() {
            strip_swap_plan(self.viewport_area(), &limits, &weights, &sides, source, self.stack.viewport_columns(), direction)?
        } else {
            viewport_swap_plan(self.viewport_area(), &limits, &weights, &sides, source, direction, self.stack.viewport_columns())?
        };
        Some((windows, plan, source, target))
    }

    pub fn can_swap_tile(&self, direction: FocusDirection) -> bool {
        if self.stack.viewport_enabled() { self.viewport_swap_targets_plan(direction).is_some() }
        else { self.tile_swap_targets(direction).is_some() }
    }

    pub fn swap_tile(&mut self, direction: FocusDirection) {
        if self.stack.viewport_enabled() {
            let Some((mut windows, plan, source, target)) = self.viewport_swap_targets_plan(direction) else { return; };
            if !self.stack.swap_layout_order(&windows[source], &windows[target]) { return; }
            windows.swap(source, target);
            for (window, side) in windows.into_iter().zip(plan) {
                self.apply_snap_placement(&window, side, None, false);
            }
            self.sync_space();
            self.refresh_workspace_pointer();
            return;
        }
        let Some((first, first_side, second, second_side)) = self.tile_swap_targets(direction) else { return; };
        let output = self.auto_tile_output_of(&first);
        if !self.stack.swap_layout_order(&first, &second) {
            return;
        }
        // No event dispatch occurs between preflight and these two applies.
        // The floating restore memories remain attached to their own clients.
        self.apply_snap_placement_on(&first, first_side, None, false, Some(&output));
        self.apply_snap_placement_on(&second, second_side, None, false, Some(&output));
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
                if self.cycle_window_focus(&anchor, reverse, Some(&targets)) {
                    self.sync_space();
                    self.update_focus();
                }
            }
            AppWindowAction::SwitchOther => self.activate_window(&targets[0]),
            AppWindowAction::MinimizePeers => {
                // The anchor's own modal group stays; a peer leaves with its group.
                let keep = self.modal_group(&anchor);
                for window in targets.iter().filter(|window| !keep.contains(window)) {
                    self.minimize_modal_group(window);
                }
                self.needs_redraw = true;
                self.update_focus();
            }
            AppWindowAction::RestoreRecent => self.restore(&targets[0]),
            AppWindowAction::RestoreAll => {
                // Restore least recent first, and keep the original active
                // window on top. No intermediate keyboard focus changes.
                for window in targets.iter().rev() {
                    self.restore_modal_group(window);
                }
                self.stack.raise(&anchor);
                self.requested_window_focus = Some(anchor);
                self.refit_windows();
                self.update_focus();
            }
        }
        self.refresh_workspace_pointer();
    }

    /// A pin also lifts its visible transient descendants above ordinary windows.
    fn in_pin_layer(&self, window: &Window) -> bool {
        is_window_pinned(window) || self.stack.ancestors(window)
            .take_while(|parent| self.stack.is_visible(parent))
            .any(is_window_pinned)
    }

    /// Keep focus in the pin's family when its active dialog goes away.
    /// Closing a background dialog must not override a later activation.
    fn restore_pin_parent_focus(&mut self, window: &Window) {
        if self.requested_window_focus.as_ref() == Some(window) {
            self.requested_window_focus = self.stack.ancestors(window).next()
                .filter(|parent| self.stack.is_visible(parent) && self.in_pin_layer(parent))
                .cloned();
        }
    }

    /// Re-evaluates the focus policy and applies the result if it changed.
    pub fn update_focus(&mut self) {
        self.refresh_popup_grab();
        let mut layers: Vec<LayerCandidate<WlSurface>> = Vec::new();
        for output in self.outputs().filter(|output| self.is_mapped_output(output)) {
            layers.extend(layer_map_for_output(output).layers().map(|layer| LayerCandidate {
                id: layer.wl_surface().clone(),
                level: layer_level(layer.layer()),
                interactivity: interactivity(layer.cached_state().keyboard_interactivity),
            }));
        }
        // Always-on-top controls stacking, not keyboard ownership. A pin
        // takes focus when explicitly selected or when only pins remain.
        let top = self.stack.visible_bottom_to_top().rev()
            .find(|window| self.requested_window_focus.as_ref() == Some(*window)
                || !self.in_pin_layer(window))
            .or_else(|| self.stack.top_visible());
        let preferred = self.requested_window_focus.as_ref()
            .filter(|window| self.stack.is_visible(window)
                && top.is_some_and(|top| self.stack.same_transient_family(window, top)))
            .cloned();
        if preferred.is_none() {
            self.requested_window_focus = None;
        }
        // A blocked parent never holds keyboard focus while its modal
        // dialog is shown. A hidden dialog is left to explicit activation.
        let top_window = preferred.as_ref().or(top).map(|window| {
            let target = self.modal_target(window);
            if self.stack.is_visible(&target) { target } else { window.clone() }
        });
        let top_window = top_window.as_ref()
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
        let shell_focus = matches!(&target, Some(FocusTarget::Layer(_) | FocusTarget::Lock(_)));
        if shell_focus {
            self.cancel_switcher();
        }
        let keep_overview = self.overview_editing && self.overview.is_some()
            && !self.lock.is_locked() && !shell_focus;
        self.clear_snap_assist();
        self.focus = target.clone();
        if !keep_overview { self.close_overview(); }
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
        if !keep_overview {
            if let Some(keyboard) = self.seat.get_keyboard() {
                keyboard.set_focus(self, surface, SERIAL_COUNTER.next_serial());
            }
        }
        self.refresh_osk_avoidance(true);
    }

    /// Layer surfaces changed: exclusive zones and focus may have changed too.
    pub fn layers_changed(&mut self) {
        let usable = self.usable_area();
        let extra = self.extra_usable_areas();
        self.refresh_osk_avoidance(false);
        if usable != self.usable_area || extra != self.extra_usable_areas {
            self.clear_snap_assist();
            self.usable_area = usable;
            self.extra_usable_areas = extra;
            self.refresh_toplevel_bounds();
            self.refit_windows();
            self.rescue_offscreen_windows();
        }
        self.needs_redraw = true;
        self.update_focus();
    }

    /// Translate window positions in the old coordinate system. In particular,
    /// swapping two displays must not classify windows against a half-applied layout.
    /// The pointer is moved only after the destination has been mapped.
    pub(crate) fn prepare_output_moves<'a>(
        &mut self,
        positions: impl Iterator<Item = (&'a smithay::output::Output, (i32, i32))>,
    ) -> Option<Point<f64, Logical>> {
        let shifts: Vec<_> = positions.filter_map(|(output, position)| {
            let previous = self.space.output_geometry(output)?.loc;
            let next = Point::from(position);
            (previous != next).then(|| (output, next - previous))
        }).collect();
        if shifts.is_empty() { return None; }
        for (output, _) in &shifts {
            self.cancel_window_grabs_for_output(output);
        }

        let delta = |output: &smithay::output::Output| {
            shifts.iter().find(|(candidate, _)| *candidate == output).map(|(_, by)| *by)
        };
        let pointer = self.seat.get_pointer().filter(|pointer| !pointer.is_grabbed()).and_then(|pointer| {
            let point = pointer.current_location();
            Some(point + delta(self.output_at(point)?)?.to_f64())
        });
        let windows: Vec<_> = self.stack.all().filter_map(|window| {
            let rect = self.window_geometry_for_restore(window)?;
            let by = delta(&self.output_for_rect(rect)?)?;
            Some((window.clone(), by))
        }).collect();
        for (window, by) in windows {
            crate::grabs::clear_resize_tracking(&window);
            self.clear_drag_snap_for(&window);
            if let Some(location) = self.space.element_location(&window) {
                self.space.map_element(window.clone(), location + by, false);
            }
            with_extra(&window, |extra| {
                if let Some(location) = &mut extra.minimized_at {
                    *location += by;
                }
                extra.placement.shift_original(by);
            });
        }
        pointer
    }

    pub fn output_layout_changed(&mut self) {
        self.finish_output_layout(None);
    }

    pub(crate) fn finish_output_layout(&mut self, pointer: Option<Point<f64, Logical>>) {
        self.revalidate_direct_input();
        crate::handlers::screencopy::prune_outputs(self);
        self.clear_snap_assist();
        self.close_overview();
        for output in self.outputs() {
            layer_map_for_output(output).arrange();
        }
        self.refresh_pending_layers();
        if let Some(surface) = &self.lock_surface {
            Self::configure_lock_output(surface, &self.output);
        }
        for extra in &self.extra_outputs {
            if let Some(surface) = &extra.lock_surface {
                Self::configure_lock_output(surface, &extra.output);
            }
        }
        if self.lock.is_locked() { self.update_focus(); }
        self.usable_area = self.usable_area();
        self.extra_usable_areas = self.extra_usable_areas();
        self.rehome_overlays();
        self.refresh_toplevel_bounds();
        self.refit_windows();
        self.rescue_offscreen_windows();
        crate::output_config::update_surface_scales(self);
        if let Some(location) = pointer {
            let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
            self.hot_corner.disarm();
            self.on_pointer_motion(location, time);
        } else {
            self.refresh_workspace_pointer();
        }
        self.needs_redraw = true;
    }

    /// Snap geometry of `window` on the output its snap belongs to.
    fn tiling_rect(&self, window: &Window, side: SnapSide) -> Option<Rectangle<i32, Logical>> {
        self.tiling_rect_on(&self.snap_output_of(window), window, side)
    }

    /// Snap geometry of `window` for `side` on `output`. The scrolling
    /// layout always uses the primary output.
    fn tiling_rect_on(&self, output: &smithay::output::Output, window: &Window, side: SnapSide)
        -> Option<Rectangle<i32, Logical>>
    {
        crate::wm::geometry::snap_rect_with_gaps(self.snap_area_on(output, side), side, window_frame_limits(window),
            self.config.appearance.inner_gap, self.config.appearance.outer_gap)
    }

    pub(crate) fn refit_tiling_gaps(&mut self) { self.refit_windows(); }

    /// Re-applies maximized/fullscreen geometry and keeps floating windows reachable.
    fn refit_windows(&mut self) {
        self.cancel_viewport_slide();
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
                if let Some(rect) = self.tiling_rect(&window, side) {
                    let rect = ssd_client_rect(&window, rect, false);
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
                Some(self.window_output_geometry(&window))
            } else if has_state(&window, xdg_toplevel::State::Maximized) {
                Some(self.window_usable_area(&window))
            } else {
                None
            };
            match target {
                Some(rect) => {
                    let rect = ssd_client_rect(&window, rect, window_is_fullscreen(&window));
                    toplevel.with_pending_state(|state| state.size = Some(rect.size));
                    toplevel.send_pending_configure();
                    self.space.map_element(window.clone(), rect.loc, false);
                }
                None => {
                    if let Some(location) = self.space.element_location(&window) {
                        let size = window.geometry().size;
                        let center = (location + Point::from((size.w / 2, size.h / 2))).to_f64();
                        let area = if self.extra_outputs.is_empty() { self.usable_area() } else { self.usable_area_at(center) };
                        let clamped = keep_window_reachable(&window, location, size, area);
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

    /// A transient child opens centred on its parent with smart placement.
    /// An xdg-dialog-v1 modal dialog always does, clamped into `usable`
    /// (the parent's output, see `new_window_output`).
    fn parent_dialog_origin(
        &self, window: &Window, parent: Option<&Window>, workspace: u8, usable: Rectangle<i32, Logical>,
    ) -> Option<Point<i32, Logical>> {
        if !self.config.smart_placement && !transient::window_is_modal(window) {
            return None;
        }
        let parent = parent.filter(|parent| self.stack.workspace_of(parent) == Some(workspace)
            && !self.stack.is_minimized(parent))?;
        let geometry = self.window_geometry_for_restore(parent)?;
        smart_dialog_origin(usable, window.geometry().size, geometry)
    }

    fn window_geometry_for_restore(&self, window: &Window) -> Option<Rectangle<i32, Logical>> {
        self.space.element_geometry(window).or_else(|| {
            with_extra(window, |extra| extra.minimized_at)
                .map(|location| Rectangle::new(location, window.geometry().size))
        })
    }

    /// Apply decoration changes only after their configure was acknowledged
    /// and committed. Pending negotiation must never shift a CSD client.
    pub(crate) fn reconcile_committed_decoration(&mut self, window: &Window) {
        let ssd = window_has_ssd(window, false);
        if !record_committed_ssd_mode(window) { return; }
        with_extra(window, |extra| {
            // Restore memory uses client coordinates too. Preserve the frame's
            // origin if its decoration changes while maximized or fullscreen.
            let side = extra.placement.side();
            if let Some(mut original) = extra.placement.restore() {
                original.loc.y = original.loc.y.saturating_add(if ssd { TITLEBAR_HEIGHT } else { -TITLEBAR_HEIGHT });
                extra.placement.enter(Some(original), side);
            } else {
                extra.placement.enter(None, side);
            }
        });
        crate::grabs::clear_resize_tracking(window);
        self.clear_drag_snap_for(window);
        self.clear_snap_assist_for(window);
        let fullscreen = window_is_fullscreen(window);
        let target = if fullscreen {
            Some(self.window_output_geometry(window))
        } else if window_is_maximized(window) {
            Some(ssd_client_rect(window, self.window_usable_area(window), false))
        } else if let Some(side) = with_extra(window, |extra| extra.placement.side()) {
            self.tiling_rect(window, side)
                .map(|rect| ssd_client_rect(window, rect, false))
        } else {
            self.window_geometry_for_restore(window).map(|mut rect| {
                let center = (rect.loc + Point::from((rect.size.w / 2, rect.size.h / 2))).to_f64();
                let area = self.usable_area_at(center);
                rect.loc.y = rect.loc.y.saturating_add(if ssd { TITLEBAR_HEIGHT } else { -TITLEBAR_HEIGHT });
                rect.loc = keep_window_reachable(window, rect.loc, rect.size, area);
                rect
            })
        };
        if let Some(rect) = target {
            self.move_or_remember(window, rect.loc);
            if fullscreen || window_is_maximized(window) || self.is_snapped(window) {
                if let Some(toplevel) = window.toplevel() {
                    toplevel.with_pending_state(|state| state.size = Some(rect.size));
                    toplevel.send_pending_configure();
                }
            }
        } else if self.is_snapped(window) {
            self.unsnap_window(window);
        }
        if let Some(toplevel) = window.toplevel() {
            let bounds = floating_client_area(window, self.window_usable_area(window)).size;
            toplevel.with_pending_state(|state| state.bounds = Some(bounds));
            toplevel.send_pending_configure();
        }
        self.request_auto_layout();
        self.needs_redraw = true;
    }

    /// Size hints are double-buffered xdg state. Reconcile a mapped window
    /// only after its commit; compatible commits never send a configure.
    /// Hidden windows update their restore memory without being mapped.
    pub(crate) fn reconcile_committed_snap_limits(&mut self, window: &Window) {
        let Some(side) = with_extra(window, |extra| extra.placement.side()) else {
            return;
        };
        if self.tiling_rect(window, side).is_some() {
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
        let origin = floating_anchor_origin(floating_client_area(&window, self.window_usable_area(&window)), window.geometry().size, anchor)?;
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
        Self::forget_evacuated_window_home(&window);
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
        let area = floating_client_area(&window, self.window_usable_area(&window));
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
            // A nudge picks a new position. A size preset may merely adjust
            // the origin to keep the new bounds reachable.
            if !resize {
                Self::forget_evacuated_window_home(&window);
            }
            self.space.map_element(window, target.loc, false);
        }
        self.sync_space();
        self.refresh_workspace_pointer();
    }

    /// Batch actions work on `output`, so only a fullscreen window shown on
    /// that output blocks them; one on another output does not.
    fn batch_input_available_on(&self, output: &smithay::output::Output) -> bool {
        self.can_toggle_desktop() && !self.seat.keyboard_shortcuts_inhibited()
            && self.overview.is_none() && self.overview_exit.is_none()
            && self.fullscreen_window_on(output).is_none()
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
        self.batch_layout_plan_on(layout).map(|(_, plan)| plan)
    }

    /// A batch layout arranges the windows of the output the user is working
    /// on, within that output's usable area. Windows on other outputs are
    /// neither candidates nor moved. The focused window leads when it is on
    /// that output; otherwise the topmost window there does.
    fn batch_layout_plan_on(&self, layout: BatchLayout) -> Option<(smithay::output::Output, Vec<(Window, SnapSide)>)> {
        let output = self.focused_output();
        if !self.batch_input_available_on(&output) {
            return None;
        }
        let focused = self.focused_window()?;
        let mut windows = self.arrangement_candidates(&output, MAX_BATCH_WINDOWS + 1);
        let area = self.output_usable_area(&output);
        match windows.iter().position(|window| window == &focused) {
            Some(index) => {
                let focused = windows.remove(index);
                windows.insert(0, focused);
            }
            // A focused window on this output that is not a candidate is
            // beyond the bound, so the action is rejected as before.
            None if self.auto_tile_output_of(&focused) == output => return None,
            None => {}
        }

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
        let limits: Vec<_> = windows.iter().map(window_frame_limits).collect();
        let sides = assign_zones(layout, area, &limits)?;
        Some((output, windows.into_iter().zip(sides).collect()))
    }

    pub(crate) fn arrange_windows(&mut self, layout: BatchLayout) {
        let Some((output, plan)) = self.batch_layout_plan_on(layout) else { return; };
        self.clear_snap_assist();
        self.clear_drag_snap();
        self.disable_auto_layout();
        for (window, side) in plan {
            // Explicit batch layouts are idempotent and detach group ownership
            // even when a window already occupies its requested zone.
            self.snap_groups.detach(&window);
            self.apply_snap_placement_on(&window, side, None, false, Some(&output));
            with_extra(&window, |extra| extra.batch_arranged = true);
        }
        self.sync_space();
        self.refresh_workspace_pointer();
    }

    /// Visible windows a batch layout arranged on `output`, bottom to top.
    /// With one output these are all the arranged windows of the workspace.
    fn arranged_windows_on(&self, output: &smithay::output::Output) -> Vec<Window> {
        self.stack.visible_bottom_to_top()
            .filter(|window| Self::batch_owns(window) && self.auto_tile_output_of(window) == *output)
            .cloned().collect()
    }

    pub(crate) fn can_restore_arranged_windows(&self) -> bool {
        let output = self.focused_output();
        self.batch_input_available_on(&output) && !self.arranged_windows_on(&output).is_empty()
    }

    /// Restores the windows arranged on the output the user is working on.
    /// Arrangements on other outputs stay in place.
    pub(crate) fn restore_arranged_windows(&mut self) {
        if !self.can_restore_arranged_windows() {
            return;
        }
        let windows = self.arranged_windows_on(&self.focused_output());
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
            self.set_compositor_cursor_override(None);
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
        let output = self.drag_snap_output();
        let usable = self.output_usable_area(&output);
        let limits = window_frame_limits(window);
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
        drag_snap_target(self.output_rect(&output), usable, drag.start, drag.pointer, limits)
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

    /// The reorder preview, for the output whose scrolling layout is being
    /// reordered only.
    pub(crate) fn strip_reorder_preview_on(&self, output: &smithay::output::Output) -> Option<crate::render::StripRenderPreview> {
        if self.strip_reorder_drag.as_ref().is_some_and(|drag| drag.output != *output) { return None; }
        self.strip_reorder_preview()
    }

    pub fn snap_preview_rect(&self) -> Option<Rectangle<i32, Logical>> {
        self.drag_snap_drop_rect().map(|(_, rect)| rect)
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
        let limits = window_frame_limits(window);
        let changed = with_extra(window, |extra| {
            extra.auto_layout_limits.replace(limits) != Some(limits)
        });
        if changed {
            self.request_auto_layout();
        }
    }

    pub fn can_toggle_auto_layout(&self) -> bool {
        self.workspace_controls_available() && self.top_fullscreen_window().is_none()
    }

    /// Everything auto layout toggles and workspace arrangements require,
    /// apart from the fullscreen check: auto layout is a workspace-wide mode,
    /// while an arrangement only cares about the output it lays out.
    fn workspace_controls_available(&self) -> bool {
        self.can_toggle_desktop()
            && self.overview.is_none() && self.overview_exit.is_none()
            && self.snap_assist.is_none() && !self.assist_pointer.active()
            && !self.touch_input.has_contacts()
            && !self.seat.get_touch().is_some_and(|touch| touch.is_grabbed())
            && !self.seat.keyboard_shortcuts_inhibited()
            && !matches!(&self.focus, Some(FocusTarget::Layer(_) | FocusTarget::Lock(_)))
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
        self.reconcile_window_screens();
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
        self.reconcile_window_screens();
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
        self.reconcile_window_screens();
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
        let output = self.viewport_output();
        let width = self.output_usable_area(&output).size.w;
        self.viewport_swipe = if self.stack.strip_enabled() {
            let Some((previous, next)) = strip_scroll_bounds(&sides, width) else { return; };
            crate::wm::gesture::ViewportSwipe::new_strip(device, width, previous, next, time)
        } else {
            let Some((previous, next)) = viewport_page_range(&sides) else { return; };
            crate::wm::gesture::ViewportSwipe::new(device, width, previous, next, time)
        };
        if self.viewport_swipe.is_some() { self.viewport_motion_output = Some(output); }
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
        // A swipe settles the layout it started on; focus on another output
        // since then cancels it.
        let valid = self.can_swipe_viewport() && swipe.is_strip() == self.stack.strip_enabled()
            && self.viewport_motion_output.as_ref().map_or(true, |output| *output == self.viewport_output());
        // The same offset becomes the initial settling animation. If the
        // page changes, focus_page_at adds the full old-to-new translation.
        self.viewport_slide = crate::wm::animation::ViewportSlide::new(offset, self.config.viewport_animation_ms);
        self.viewport_slide_clock = crate::wm::animation::AnimationClock::new(std::time::Instant::now());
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
        let area = self.viewport_area();
        let Some((target, scroll)) = strip_swipe_target(&sides, area.size.w, source, displacement) else { return; };
        let limits: Vec<_> = windows.iter().map(window_frame_limits).collect();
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
            changed |= self.apply_snap_placement(&window, side, None, false);
        }
        self.auto_layout_dirty = false;
        self.viewport_slide_requested = false;
        self.viewport_slide = crate::wm::animation::ViewportSlide::new(initial, self.config.viewport_animation_ms);
        self.viewport_slide_clock = crate::wm::animation::AnimationClock::new(std::time::Instant::now());
        if changed { self.sync_space(); }
    }

    /// Reserve a three/four-finger touchpad swipe for the desktop. In a
    /// viewport layout three fingers stay with `ViewportSwipe` for horizontal
    /// motion; only vertical Overview applies to them.
    pub fn begin_desktop_swipe(&mut self, device: &str, fingers: u32) -> bool {
        self.desktop_swipe = None;
        if !self.config.touchpad_gestures || self.lock.is_locked() { return false; }
        let layout_swipe = fingers == 3 && (self.stack.viewport_enabled() || self.stack.strip_enabled());
        self.desktop_swipe = crate::wm::gesture::DesktopSwipe::new(
            device.to_owned(), fingers, layout_swipe, self.overview.is_some());
        self.desktop_swipe.is_some()
    }

    pub fn desktop_swipe_owns(&self, device: &str) -> bool {
        self.desktop_swipe.as_ref().is_some_and(|swipe| swipe.owns_device(device))
    }

    pub fn update_desktop_swipe(&mut self, dx: f64, dy: f64) {
        if let Some(swipe) = self.desktop_swipe.as_mut() { swipe.update(dx, dy); }
    }

    pub fn end_desktop_swipe(&mut self, cancelled: bool) {
        use crate::wm::gesture::{step_workspace, DesktopAction};
        let Some(swipe) = self.desktop_swipe.take() else { return; };
        if self.lock.is_locked() { return; }
        match swipe.action(cancelled) {
            Some(DesktopAction::OpenOverview) if self.overview.is_none() => self.toggle_overview(),
            Some(DesktopAction::CloseOverview) if self.overview.is_some() => self.toggle_overview(),
            Some(action @ (DesktopAction::NextWorkspace | DesktopAction::PreviousWorkspace))
                if self.overview.is_none() => {
                let forward = action == DesktopAction::NextWorkspace;
                let screen = self.focused_screen();
                if let Some(target) = step_workspace(self.stack.active_on(screen), forward) {
                    self.switch_workspace_on(screen, target);
                }
            }
            _ => {}
        }
    }

    pub fn abort_viewport_swipe(&mut self) {
        if self.viewport_swipe.is_some() { self.end_viewport_swipe(true, 0); }
        self.desktop_swipe = None;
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

    fn viewport_motion_grabbed(&self) -> bool {
        self.seat.get_pointer().is_some_and(|pointer| pointer.is_grabbed())
            || self.seat.get_touch().is_some_and(|touch| touch.grab_start_data().is_some())
    }

    /// Sample once per dispatch and share that offset between render and hit
    /// testing. Freeze while a pointer or touch grab owns local coordinates.
    pub fn advance_viewport_slide(&mut self) {
        self.advance_viewport_slide_at(std::time::Instant::now());
    }

    fn advance_viewport_slide_at(&mut self, now: std::time::Instant) {
        if self.viewport_swipe.as_ref().is_some_and(|swipe| !self.can_swipe_viewport() || swipe.is_strip() != self.stack.strip_enabled()) {
            self.cancel_viewport_slide();
            self.refresh_workspace_pointer();
            return;
        }
        if self.viewport_slide.is_none() { return; }
        if self.lock.is_locked() || !self.stack.viewport_enabled()
            || self.seat.keyboard_shortcuts_inhibited()
            || self.overview.is_some() || self.overview_exit.is_some()
            || self.snap_assist.is_some() || self.assist_pointer.active()
            || matches!(&self.focus, Some(FocusTarget::Layer(_) | FocusTarget::Lock(_)))
            || self.top_fullscreen_window().is_some()
        {
            self.cancel_viewport_slide();
            self.refresh_workspace_pointer();
            return;
        }
        let paused = self.viewport_motion_grabbed();
        let delta = self.viewport_slide_clock.sample(now, paused);
        if paused { return; }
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
        let windows: Vec<_> = windows
            .into_iter()
            .filter(|window| !with_extra(window, |extra| extra.rule_floating))
            .collect();
        if windows.is_empty() {
            return;
        }
        if !self.stack.viewport_enabled() {
            self.refresh_auto_tiles(windows, animate, interrupted_swipe || interrupted_settle);
            return;
        }
        if windows.iter().any(|window| self.holds_auto_layout(window)) {
            // A fixed window's eventual state change schedules a new attempt.
            // Viewport parking must never strand other windows in that case.
            self.disable_auto_layout();
            self.refresh_workspace_pointer();
            return;
        }
        let limits = self.auto_layout_limits(&windows);
        self.refresh_viewport_layouts(windows, limits, animate, interrupted_swipe || interrupted_settle);
    }

    /// A window the automatic layout must not move: a dialog, a window that
    /// is not on screen yet, or a maximized or fullscreen window.
    fn holds_auto_layout(&self, window: &Window) -> bool {
        window.toplevel().map_or(true, |toplevel| toplevel.parent().is_some())
            || self.space.element_geometry(window).is_none()
            || has_state(window, xdg_toplevel::State::Fullscreen)
            || has_state(window, xdg_toplevel::State::Maximized)
    }

    /// Size hints the automatic layout plans with. Remember them so a later
    /// hint change requests a new plan.
    fn auto_layout_limits(&self, windows: &[Window]) -> Vec<SizeLimits> {
        let mut limits: Vec<_> = windows.iter().map(|window| {
            let limits = window_frame_limits(window);
            with_extra(window, |extra| extra.auto_layout_limits = Some(limits));
            limits
        }).collect();
        if self.config.appearance.inner_gap > 0 || self.config.appearance.outer_gap > 0 {
            for limits in &mut limits {
                limits.min.w = limits.min.w.max(64);
                limits.min.h = limits.min.h.max(64);
            }
        }
        limits
    }

    /// Auto-tiling divides each output on its own: windows tile within the
    /// usable area of the output they belong to. A held window, or a plan
    /// that does not fit, leaves only its own output as it is.
    fn refresh_auto_tiles(&mut self, windows: Vec<Window>, animate: bool, interrupted: bool) {
        let mut groups: Vec<(smithay::output::Output, Vec<Window>)> = Vec::new();
        for window in windows {
            let output = self.auto_tile_output_of(&window);
            match groups.iter().position(|(candidate, _)| *candidate == output) {
                Some(index) => groups[index].1.push(window),
                None => groups.push((output, vec![window])),
            }
        }
        let mut placements: Vec<(Window, SnapSide, smithay::output::Output)> = Vec::new();
        for (output, windows) in groups {
            // A fixed window's eventual state change schedules a new attempt.
            if windows.iter().any(|window| self.holds_auto_layout(window)) {
                continue;
            }
            let limits = self.auto_layout_limits(&windows);
            let Some(sides) = auto_tile_plan(self.output_usable_area(&output), &limits) else {
                continue;
            };
            placements.extend(windows.into_iter().zip(sides).map(|(window, side)| (window, side, output.clone())));
        }
        if placements.is_empty() {
            return;
        }
        let previous_offset = self.viewport_offset();
        let unchanged = placements.iter()
            .all(|(window, side, _)| with_extra(window, |extra| extra.placement.side()) == Some(*side));
        if !unchanged || !animate {
            self.cancel_viewport_slide();
        }
        let mut changed = false;
        for (window, side, output) in placements {
            changed |= self.apply_snap_placement_on(&window, side, None, false, Some(&output));
            // Remember the screen itself, not the primary role, so the tile
            // stays on its screen when the primary role moves elsewhere.
            if with_extra(&window, |extra| extra.placement.side()) == Some(side) {
                with_extra(&window, |extra| extra.snap_output = Some(output));
            }
        }
        if changed { self.sync_space(); }
        if changed || interrupted || previous_offset != self.viewport_offset() {
            self.refresh_workspace_pointer();
        }
    }

    /// Lay out each output's scrolling layout over the candidates on that
    /// output, in that output's usable area. Only the layout of the focused
    /// window's output slides; the others keep their scroll position.
    fn refresh_viewport_layouts(&mut self, windows: Vec<Window>, limits: Vec<SizeLimits>, animate: bool, interrupted: bool) {
        let mut groups: Vec<(smithay::output::Output, Vec<Window>, Vec<SizeLimits>)> = Vec::new();
        let tile_move = self.viewport_tile_move.take();
        for (window, limit) in windows.into_iter().zip(limits) {
            let output = match &tile_move {
                Some((moved, output)) if *moved == window && self.is_mapped_output(output) => output.clone(),
                _ => self.window_output(&window),
            };
            match groups.iter_mut().find(|(candidate, _, _)| *candidate == output) {
                Some((_, members, member_limits)) => {
                    members.push(window);
                    member_limits.push(limit);
                }
                None => groups.push((output, vec![window], vec![limit])),
            }
        }
        let focused = self.focused_window();
        // The layout the focused window is in, else its output's.
        let moving = focused.as_ref()
            .and_then(|focused| groups.iter().find(|(_, members, _)| members.contains(focused)))
            .map(|(output, _, _)| output.clone())
            .unwrap_or_else(|| self.viewport_output());
        let mut plans = Vec::with_capacity(groups.len());
        for (output, windows, limits) in groups {
            let area = self.output_usable_area(&output);
            let focus = focused.as_ref().and_then(|focused| windows.iter().position(|window| window == focused))
                .or_else(|| (output != moving).then(|| {
                    // Keep another output's layout where it is: the tile last
                    // used there is the topmost one and is already shown.
                    self.stack.visible_bottom_to_top().rev()
                        .find_map(|top| windows.iter().position(|window| window == top))
                }).flatten())
                .unwrap_or(0);
            let weights: Vec<_> = windows.iter().map(|window| with_extra(window, |extra| extra.viewport_weight.unwrap_or(DEFAULT_VIEWPORT_WEIGHT))).collect();
            let plan = if self.stack.strip_enabled() {
                let first = windows.first().and_then(|window| with_extra(window, |extra| extra.placement.side()));
                viewport_strip_plan(area, &limits, &weights, focus, self.stack.viewport_columns(), strip_scroll_origin(first))
            } else {
                viewport_weighted_plan(area, &limits, &weights, focus, self.stack.viewport_columns())
            };
            let Some(sides) = plan else {
                self.disable_auto_layout();
                self.refresh_workspace_pointer();
                return;
            };
            plans.push((output, area, windows, sides));
        }
        let previous_offset = self.viewport_offset();
        let mut moving_planned = false;
        for (output, area, windows, sides) in &plans {
            let previous: Option<Vec<_>> = windows.iter().map(|window| with_extra(window, |extra| extra.placement.side())).collect();
            if *output == moving {
                moving_planned = true;
                let translation = if animate {
                    previous.as_deref().and_then(|old| viewport_translation(old, sides, area.size.w))
                } else { None };
                if let Some(delta) = translation {
                    let initial = previous_offset.checked_add(delta).unwrap_or(0);
                    self.viewport_slide = crate::wm::animation::ViewportSlide::new(initial, self.config.viewport_animation_ms);
                    self.viewport_slide_clock = crate::wm::animation::AnimationClock::new(std::time::Instant::now());
                    self.viewport_motion_output = Some(output.clone());
                } else if previous.as_deref() != Some(sides.as_slice()) || !animate {
                    self.cancel_viewport_slide();
                }
            } else if previous.as_deref() != Some(sides.as_slice())
                && self.viewport_motion_output.clone().unwrap_or_else(|| self.layout_primary()) == *output
            {
                // A slide over a layout that changed under it is stale.
                self.cancel_viewport_slide();
            }
        }
        if !moving_planned && !animate { self.cancel_viewport_slide(); }
        let mut changed = false;
        for (output, _, windows, sides) in plans {
            for (window, side) in windows.into_iter().zip(sides) {
                changed |= self.apply_snap_placement_on(&window, side, None, false, Some(&output));
            }
        }
        if changed { self.sync_space(); }
        if changed || interrupted || previous_offset != self.viewport_offset() {
            self.refresh_workspace_pointer();
        }
    }

    /// Workspace arrangements are keyboard-only and never steal a lock,
    /// layer, fullscreen or active grab. Hidden windows are not candidates.
    fn can_arrange_workspace(&self) -> bool {
        self.can_toggle_auto_layout()
            && self.focused_window().is_some()
            && self.top_fullscreen_window().is_none()
    }

    /// A workspace arrangement on `output` has the requirements of
    /// `can_arrange_workspace`, except that only a fullscreen window shown on
    /// that output blocks it. With one output the two are the same.
    fn can_arrange_output(&self, output: &smithay::output::Output) -> bool {
        self.workspace_controls_available()
            && self.focused_window().is_some()
            && self.fullscreen_window_on(output).is_none()
    }

    pub fn workspace_tile_targets(&self, mode: TileMode) -> Option<Vec<(Window, SnapSide)>> {
        self.workspace_tile_targets_on(mode).map(|(_, targets)| targets)
    }

    /// Tiling the workspace lays out the topmost windows of the output the
    /// user is working on, within that output's usable area. Windows on
    /// other outputs are neither candidates nor moved.
    fn workspace_tile_targets_on(&self, mode: TileMode) -> Option<(smithay::output::Output, Vec<(Window, SnapSide)>)> {
        let output = self.focused_output();
        if !self.can_arrange_output(&output) {
            return None;
        }
        let windows = self.arrangement_candidates(&output, 5);
        if windows.iter().any(|window| window.toplevel().map_or(true, |toplevel| toplevel.parent().is_some())
            || self.space.element_geometry(window).is_none()
            || has_state(window, xdg_toplevel::State::Fullscreen))
        {
            return None;
        }
        let limits: Vec<_> = windows.iter().map(window_frame_limits).collect();
        let sides = tile_plan(self.output_usable_area(&output), &limits, mode)?;
        Some((output, windows.into_iter().zip(sides).collect()))
    }

    pub fn tile_workspace(&mut self, mode: TileMode) {
        let Some((output, targets)) = self.workspace_tile_targets_on(mode) else { return; };
        self.disable_auto_layout();
        let mut changed = false;
        for (window, side) in targets {
            // Repeating the layout must not unsnap windows already in place.
            changed |= self.apply_snap_placement_on(&window, side, None, false, Some(&output));
        }
        if changed {
            self.sync_space();
            self.refresh_workspace_pointer();
        }
    }

    /// Visible snapped windows that tile on `output`, bottom to top. With one
    /// output these are all the snapped windows of the workspace.
    fn snapped_windows_on(&self, output: &smithay::output::Output) -> Vec<Window> {
        self.stack.visible_bottom_to_top()
            .filter(|window| self.is_snapped(window) && self.auto_tile_output_of(window) == *output)
            .cloned().collect()
    }

    pub fn can_restore_snapped(&self) -> bool {
        let output = self.focused_output();
        self.can_arrange_output(&output) && !self.snapped_windows_on(&output).is_empty()
    }

    /// Restores the snapped windows of the output the user is working on.
    /// Tiles on other outputs stay in place; auto layout is still turned off
    /// for the whole workspace.
    pub fn restore_snapped_workspace(&mut self) {
        if !self.can_restore_snapped() {
            return;
        }
        let output = self.focused_output();
        self.disable_auto_layout();
        let windows = self.snapped_windows_on(&output);
        for window in windows {
            self.unsnap_window(&window);
        }
        self.sync_space();
        self.refresh_workspace_pointer();
    }

    /// Keyboard snap on the output the window is on.
    pub fn snap_window(&mut self, window: &Window, side: SnapSide) {
        let output = self.window_output(window);
        self.snap_window_with_assist(window, side, None, &output);
    }

    /// Drop snap on `output`, the output under the pointer at the drop.
    pub fn snap_window_from_drag(&mut self, window: &Window, side: SnapSide, original: Rectangle<i32, Logical>,
        output: &smithay::output::Output)
    {
        if self.can_move_floating(window) && self.focused_window().as_ref() == Some(window) {
            self.snap_window_with_assist(window, side, Some(original), output);
        }
    }

    fn snap_window_with_assist(&mut self, window: &Window, side: SnapSide, original: Option<Rectangle<i32, Logical>>,
        output: &smithay::output::Output)
    {
        self.clear_snap_assist();
        self.apply_snap_on(window, side, original, Some(output));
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

    /// Individual snap on the primary output, for tests.
    #[cfg(test)]
    fn apply_snap(&mut self, window: &Window, side: SnapSide, original: Option<Rectangle<i32, Logical>>) -> bool {
        self.apply_snap_on(window, side, original, None)
    }

    /// Individual snaps and Snap Assist. A toggled-off snap reports false,
    /// so callers cannot link a now-floating window.
    fn apply_snap_on(&mut self, window: &Window, side: SnapSide, original: Option<Rectangle<i32, Logical>>,
        output: Option<&smithay::output::Output>) -> bool
    {
        let changed = self.apply_snap_placement_on(window, side, original, true, output);
        if changed {
            self.disable_auto_layout();
            self.sync_space();
        }
        changed && with_extra(window, |extra| extra.placement.side()) == Some(side)
    }

    /// Batch callers synchronize once after all placements. The result denotes
    /// a geometry change, including a toggle off, rather than snap ownership.
    fn apply_snap_placement(&mut self, window: &Window, side: SnapSide, original: Option<Rectangle<i32, Logical>>, toggle_same: bool) -> bool {
        self.apply_snap_placement_on(window, side, original, toggle_same, None)
    }

    /// The preview and the actual snap must agree on the destination.
    /// A scrolling tile without an explicit destination stays in its strip.
    fn snap_placement_output(&self, window: &Window, output: Option<&smithay::output::Output>, side: SnapSide)
        -> Option<smithay::output::Output>
    {
        if matches!(side, SnapSide::Viewport(_)) {
            let target = output.cloned().unwrap_or_else(|| self.window_output(window));
            let current = with_extra(window, |extra| extra.snap_output.clone());
            // Keep the explicit destination of an evacuated tile so it can go home.
            if current.as_ref() == Some(&target) { current } else { (target != self.layout_primary()).then_some(target) }
        } else {
            output.filter(|output| **output != self.layout_primary()).cloned()
        }
    }

    /// Explicit snaps, auto-tiles and arrangements use the chosen output.
    fn apply_snap_placement_on(&mut self, window: &Window, side: SnapSide, original: Option<Rectangle<i32, Logical>>,
        toggle_same: bool, output: Option<&smithay::output::Output>) -> bool
    {
        if self.lock.is_locked() || !self.stack.is_visible(window)
            || has_state(window, xdg_toplevel::State::Fullscreen)
        {
            return false;
        }
        let snap_output = self.snap_placement_output(window, output, side);
        let target_output = snap_output.clone().unwrap_or_else(|| self.layout_primary());
        let previous = with_extra(window, |extra| extra.placement.side());
        let same_output = previous.is_none() || self.snap_output_of(window) == target_output;
        let previous = previous.filter(|_| same_output);
        let target = self.tiling_rect_on(&target_output, window, side)
            .map(|rect| ssd_client_rect(window, rect, false));
        let same_geometry = target.is_some_and(|rect| {
            self.space.element_location(window) == Some(rect.loc)
                && window.toplevel().is_some_and(|toplevel| toplevel.with_pending_state(|state| state.size == Some(rect.size)))
        });
        if previous == Some(side) && (toggle_same || same_geometry
            || (self.config.appearance.inner_gap == 0 && self.config.appearance.outer_gap == 0)) {
            if toggle_same {
                self.unsnap_window(window);
            } else {
                self.snap_groups.detach(window);
                with_extra(window, |extra| extra.batch_arranged = false);
            }
            return toggle_same;
        }
        let Some(rect) = target else {
            return false;
        };
        let Some(toplevel) = window.toplevel() else {
            return false;
        };
        self.snap_groups.detach(window);
        if let (Some(SnapSide::Viewport(old)), SnapSide::Viewport(new)) = (previous, side) {
            if old.same_slot(new) && toplevel.with_pending_state(|state| {
                state.size == Some(rect.size)
                    && !state.states.contains(xdg_toplevel::State::Maximized)
                    && !state.states.contains(xdg_toplevel::State::Resizing)
            }) {
                // Only page position changed. Keep the pending configure,
                // restore memory and resize tracking unchanged.
                with_extra(window, |extra| {
                    extra.placement.enter(None, Some(side));
                    extra.snap_output = snap_output.clone();
                    extra.batch_arranged = false;
                });
                self.move_or_remember(window, rect.loc);
                return true;
            }
        }
        let current = original.or_else(|| self.window_geometry_for_restore(window));
        with_extra(window, |extra| {
            extra.placement.enter(current, Some(side));
            extra.snap_output = snap_output;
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
        true
    }

    fn reachable_restore_rect(&self, window: &Window, rect: Rectangle<i32, Logical>) -> Rectangle<i32, Logical> {
        let output = self.output_for_rect(rect).unwrap_or_else(|| self.layout_primary());
        let usable = floating_client_area(window, self.output_usable_area(&output));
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

    pub(crate) fn is_window_floating(&self, window: &Window) -> bool {
        with_extra(window, |extra| extra.rule_floating)
            || (!self.is_snapped(window)
                && !has_state(window, xdg_toplevel::State::Maximized)
                && !has_state(window, xdg_toplevel::State::Fullscreen))
    }

    /// Toggles the focused window between floating and workspace tiling/auto-layout
    /// without disabling workspace-wide auto-layout for peer windows.
    pub fn toggle_floating_focused(&mut self) {
        if self.lock.is_locked() || self.overview.is_some() {
            return;
        }
        let Some(window) = self.focused_window() else {
            return;
        };
        if has_state(&window, xdg_toplevel::State::Fullscreen) {
            return;
        }
        let currently_pinned_floating = with_extra(&window, |extra| extra.rule_floating);
        let tiled_or_snapped = self.is_snapped(&window)
            || has_state(&window, xdg_toplevel::State::Maximized)
            || self.stack.auto_layout_enabled()
            || self.stack.viewport_enabled()
            || self.stack.strip_enabled();
        if !currently_pinned_floating && tiled_or_snapped {
            with_extra(&window, |extra| {
                extra.rule_floating = true;
            });
            if self.is_snapped(&window) {
                self.unsnap_window(&window);
            } else if has_state(&window, xdg_toplevel::State::Maximized) {
                self.set_maximized(&window, false);
            }
            self.auto_layout_dirty = true;
            self.sync_space();
            self.needs_redraw = true;
            self.show_osd(crate::osd::OsdKind::Floating(true));
        } else if currently_pinned_floating {
            with_extra(&window, |extra| {
                extra.rule_floating = false;
            });
            self.auto_layout_dirty = true;
            self.needs_redraw = true;
            self.show_osd(crate::osd::OsdKind::Floating(false));
        }
    }

    /// Floats the window cleanly: leaves any snap or maximized state.
    fn float_out_of_layout(&mut self, window: &Window) {
        if self.is_snapped(window) {
            self.unsnap_window(window);
        } else if has_state(window, xdg_toplevel::State::Maximized) {
            self.set_maximized(window, false);
        }
    }

    /// Toggles sticky always-on-top for the focused window. A pinned window
    /// floats above unpinned windows and follows workspace switches.
    pub fn toggle_pin_focused(&mut self) {
        if self.lock.is_locked() || self.overview.is_some() {
            return;
        }
        let Some(window) = self.focused_window() else {
            return;
        };
        if has_state(&window, xdg_toplevel::State::Fullscreen) || !self.stack.is_visible(&window) {
            return;
        }
        if is_window_pinned(&window) {
            with_extra(&window, |extra| {
                extra.pinned = false;
                extra.rule_floating = extra.floating_before_pin;
                extra.floating_before_pin = false;
            });
            self.stack.set_pinned(&window, false);
        } else {
            with_extra(&window, |extra| {
                extra.floating_before_pin = extra.rule_floating;
                extra.rule_floating = true;
                extra.pinned = true;
                extra.scratchpad = false;
            });
            self.float_out_of_layout(&window);
            self.stack.set_pinned(&window, true);
            self.requested_window_focus = Some(window.clone());
        }
        self.auto_layout_dirty = true;
        self.sync_space();
        self.needs_redraw = true;
        let pinned = is_window_pinned(&window);
        self.show_osd(crate::osd::OsdKind::Pinned(pinned));
    }

    /// Parks the focused window in the scratchpad: floating, unpinned, hidden.
    pub fn move_focused_to_scratchpad(&mut self) {
        if self.lock.is_locked() || self.overview.is_some() {
            return;
        }
        let Some(window) = self.focused_window() else {
            return;
        };
        if has_state(&window, xdg_toplevel::State::Fullscreen) || !self.stack.is_visible(&window) {
            return;
        }
        self.snap_groups.detach(&window);
        with_extra(&window, |extra| {
            extra.scratchpad = true;
            extra.rule_floating = true;
            extra.pinned = false;
            extra.floating_before_pin = false;
        });
        self.stack.set_pinned(&window, false);
        self.float_out_of_layout(&window);
        self.minimize(&window);
        self.auto_layout_dirty = true;
        self.needs_redraw = true;
    }

    /// Hides the focused scratchpad window, or summons the most recently
    /// hidden one — from any workspace — centered on the active workspace.
    pub fn toggle_scratchpad(&mut self) {
        if self.lock.is_locked() || self.overview.is_some() {
            return;
        }
        if let Some(window) = self.focused_window() {
            if is_window_scratchpad(&window) && self.stack.is_visible(&window) {
                self.minimize(&window);
                return;
            }
        }
        // Closed windows leave the stack, so only live ones are candidates.
        let hidden = self
            .stack
            .minimized_recent_first_any_workspace()
            .find(|window| is_window_scratchpad(window))
            .cloned();
        let Some(window) = hidden else {
            // Nothing parked: bring an already visible scratchpad window forward.
            let visible = self
                .stack
                .visible_bottom_to_top()
                .rev()
                .find(|window| is_window_scratchpad(window))
                .cloned();
            if let Some(window) = visible {
                self.activate_window(&window);
            }
            return;
        };
        // The scratchpad opens on the screen the user is working on.
        let screen = self.focused_screen();
        self.stack.assign_screen(&window, screen, false);
        let active = self.stack.active_on(screen);
        if self.stack.workspace_of(&window) != Some(active) {
            self.stack.move_to_workspace(&window, active);
        }
        let usable = self.screen_usable_area(screen);
        let origin = crate::window_rules::compute_centered_origin(usable, window.geometry().size);
        with_extra(&window, |extra| extra.minimized_at = Some(origin));
        self.restore(&window);
        self.needs_redraw = true;
    }

    pub fn set_maximized(&mut self, window: &Window, maximized: bool) {
        let Some(toplevel) = window.toplevel() else {
            return;
        };
        if maximized == has_state(window, xdg_toplevel::State::Maximized) {
            toplevel.send_pending_configure();
            return;
        }
        if window_has_ssd(window, false) && window_is_fullscreen(window) {
            // Fullscreen owns the frame until it exits. Remember the requested
            // maximize flag without consuming the saved floating placement.
            toplevel.with_pending_state(|state| {
                if maximized { state.states.set(xdg_toplevel::State::Maximized); }
                else { state.states.unset(xdg_toplevel::State::Maximized); }
            });
            toplevel.send_pending_configure();
            return;
        }
        crate::grabs::clear_resize_tracking(window);
        if maximized {
            self.snap_groups.detach(window);
            if self.stack.is_visible(window) && self.stack.viewport_enabled() { self.disable_auto_layout(); }
            else if is_viewport_tile(window) { self.unsnap_window(window); }
            self.clear_drag_snap_for(window);
            let usable = ssd_client_rect(window, self.window_usable_area(window), window_is_fullscreen(window));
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
                .or_else(|| window_has_ssd(window, false).then(|| self.window_geometry_for_restore(window)).flatten())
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
        self.set_fullscreen_on(window, fullscreen, None);
    }

    /// Fullscreen on `output` when given (xdg-shell and foreign-toplevel may
    /// name one), else on the output the window is on.
    pub fn set_fullscreen_on(&mut self, window: &Window, fullscreen: bool, output: Option<&smithay::output::Output>) {
        let Some(toplevel) = window.toplevel() else {
            return;
        };
        let requested = output.filter(|output| self.space.output_geometry(output).is_some()).cloned();
        if fullscreen == has_state(window, xdg_toplevel::State::Fullscreen) {
            // An already fullscreen window may ask for another output.
            if let Some(output) = requested.filter(|output| fullscreen && *output != self.window_output(window)) {
                let rect = self.output_rect(&output);
                toplevel.with_pending_state(|state| state.size = Some(rect.size));
                self.move_or_remember(window, rect.loc);
                toplevel.send_pending_configure();
                self.sync_space();
                self.update_focus();
                return;
            }
            toplevel.send_pending_configure();
            return;
        }
        crate::grabs::clear_resize_tracking(window);
        if fullscreen {
            self.snap_groups.detach(window);
            if self.stack.is_visible(window) && self.stack.viewport_enabled() { self.disable_auto_layout(); }
            else if is_viewport_tile(window) { self.unsnap_window(window); }
            self.clear_drag_snap_for(window);
            let output = self.output_rect(&requested.unwrap_or_else(|| self.window_output(window)));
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
        } else if window_has_ssd(window, false) && window_is_maximized(window) {
            let rect = ssd_client_rect(window, self.window_usable_area(window), false);
            toplevel.with_pending_state(|state| {
                state.states.unset(xdg_toplevel::State::Fullscreen);
                state.size = Some(rect.size);
            });
            self.move_or_remember(window, rect.loc);
        } else {
            let restore = with_extra(window, |extra| extra.placement.restore())
                .or_else(|| window_has_ssd(window, false).then(|| self.window_geometry_for_restore(window)).flatten())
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

    /// Do not interrupt a move, resize, popup or physical pen grab.
    /// Pen hover is not a grab; only a held tip/side button pins topology.
    pub fn can_toggle_desktop(&self) -> bool {
        !self.lock.is_locked()
            && !self.tablet_contact_active()
            && !self.seat.get_pointer().is_some_and(|pointer| pointer.is_grabbed())
            && !self.seat.get_keyboard().is_some_and(|keyboard| keyboard.is_grabbed())
            && !self.touch_window_grab_active()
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
        self.request_auto_layout();
        // Update focus once after the whole batch, preserving layer precedence.
        self.update_focus();
    }

    /// Focus isolation is a reversible local window batch, not a modal input
    /// grab. Refuse it while a layer, lock, overview or client grab owns input.
    pub(crate) fn can_toggle_focus_isolation(&self) -> bool {
        self.can_toggle_desktop() && !self.seat.keyboard_shortcuts_inhibited()
            && self.overview.is_none()
            && !matches!(self.focus.as_ref(), Some(FocusTarget::Layer(_) | FocusTarget::Lock(_)))
            && {
                // With several outputs only the focused window's output counts.
                let scope = self.focus_isolation_scope();
                self.stack.can_toggle_isolation_in(self.focused_window().as_ref(),
                    |window| multi_output::IsolationScope::admits(scope.as_ref(), window))
            }
    }

    pub(crate) fn toggle_focus_isolation(&mut self) {
        if !self.can_toggle_focus_isolation() {
            return;
        }
        let keep = self.focused_window();
        self.clear_window_fades();
        self.cancel_viewport_slide();
        self.clear_snap_assist();
        self.clear_drag_snap();
        // Windows on other outputs are neither hidden nor restored, so each
        // output keeps its own batch.
        let scope = self.focus_isolation_scope();
        let change = self.stack.toggle_isolation_in(keep.as_ref(),
            |window| multi_output::IsolationScope::admits(scope.as_ref(), window));
        match change {
            DesktopChange::Hidden(windows) => {
                for window in windows {
                    self.hide_workspace_window(&window);
                }
                self.needs_redraw = true;
            }
            DesktopChange::Restored(windows) => {
                // A window that lost its position opens on the scope's output.
                let usable = scope.as_ref()
                    .map_or_else(|| self.usable_area(), |scope| self.output_usable_area(&scope.output));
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
        self.request_auto_layout();
        self.update_focus();
        self.refresh_workspace_pointer();
    }

    fn minimize_individual_window(&mut self, window: &Window) -> bool {
        self.snap_groups.forget_hidden(window);
        self.discard_close_for_window(window);
        let was_visible = self.stack.is_visible(window);
        self.clear_drag_snap_for(window);
        let alpha = if was_visible { self.take_window_fade_alpha(window).unwrap_or(1.0) } else { 1.0 };
        if !self.stack.minimize(window) {
            return false;
        }
        self.restore_pin_parent_focus(window);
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
        if was_visible { self.request_auto_layout(); }
        true
    }

    /// Minimize `window` with its modal group. The topmost member goes
    /// first, so the blocked parent is the most recently minimized one.
    fn minimize_modal_group(&mut self, window: &Window) -> bool {
        let mut changed = false;
        for member in self.modal_group(window).iter().rev() {
            changed |= self.minimize_individual_window(member);
        }
        changed
    }

    pub fn minimize(&mut self, window: &Window) {
        if self.minimize_modal_group(window) {
            self.needs_redraw = true;
            self.update_focus();
        }
    }

    /// Restore stack state, mapping it immediately only on the active workspace.
    /// Batch callers finish layout and focus after all windows have been mapped.
    fn restore_stacked_window(&mut self, window: &Window) -> bool {
        if !self.stack.is_minimized(window) { return false; }
        let alpha = self.take_window_fade_alpha(window).unwrap_or(0.15);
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
        self.start_window_fade(window, alpha, None);
        true
    }

    /// Restore `window` with its modal group, the blocked parent first so
    /// its dialogs stay above it. When a member was mapped, return the window
    /// that should take focus: the group's topmost modal dialog.
    fn restore_modal_group(&mut self, window: &Window) -> Option<Window> {
        let group = self.modal_group(window);
        let mut restored = false;
        for member in &group {
            restored |= self.restore_stacked_window(member);
        }
        let root = group.first()?;
        if restored { Some(self.modal_target(root)) } else { None }
    }

    pub fn restore(&mut self, window: &Window) {
        if let Some(focus) = self.restore_modal_group(window) {
            self.requested_window_focus = Some(focus);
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
        match self.routed_hit_test(point)? {
            RoutedHit::Surface(hit, surface, origin) => Some((hit, surface, origin)),
            RoutedHit::Ssd(_, _) => None,
        }
    }

    pub(crate) fn ssd_hit_test(&self, point: Point<f64, Logical>) -> Option<(Window, crate::ssd::SsdHit)> {
        if self.overview.is_some() || self.overview_exit.is_some() || self.lock.is_locked() {
            return None;
        }
        match self.routed_hit_test(point)? {
            RoutedHit::Ssd(window, hit) => Some((window, hit)),
            RoutedHit::Surface(_, _, _) => None,
        }
    }

    fn routed_hit_test(&self, point: Point<f64, Logical>) -> Option<RoutedHit> {
        let output = self.output_at(point)?;
        let output_loc = self.space.output_geometry(output)?.loc;
        if self.lock.is_locked() {
            let (_, surface) = self.visible_lock_surfaces().find(|(candidate, _)| *candidate == output)?;
            return Some(RoutedHit::Surface(Hit::Lock, surface.clone(), output_loc.to_f64()));
        }
        // Resolve animation validation before taking the output layer-map lock.
        let usable = self.usable_area();
        let primary_offset = self.viewport_offset_on(&self.layout_primary());
        let strips = self.secondary_strips();
        let settle_offsets = self.strip_settle_render_offsets();
        let map = layer_map_for_output(output);
        let layer_hit = |layer: Layer| {
            let surface = map.layer_under(layer, point - output_loc.to_f64())?;
            let geometry = map.layer_geometry(surface)?;
            let layer_loc = geometry.loc + output_loc;
            surface
                .surface_under(point - layer_loc.to_f64(), WindowSurfaceType::ALL)
                .map(|(hit, offset)| {
                    RoutedHit::Surface(
                        Hit::Layer(surface.wl_surface().clone()),
                        hit,
                        (offset + layer_loc).to_f64(),
                    )
                })
        };
        let window_hit = |window: &Window| {
            let extra = settle_offsets.iter().find(|(candidate, _)| candidate == window).map_or(0, |(_, offset)| *offset);
            // A tile of another output's scrolling layout is clipped to and
            // moved with that layout.
            let (area, base) = strips.iter().find(|(candidate, _, _)| candidate == window)
                .map_or((usable, primary_offset), |(_, area, offset)| (*area, *offset));
            let offset = base.checked_add(extra)?;
            if !viewport_clip(window, area, offset).allows_point(point) { return None; }
            let mut location = self.space.element_location(window)?;
            location.x = location.x.checked_add(viewport_render_offset(window, offset))?;
            let render_location = location - window.geometry().loc;
            let client_hit = |types| {
                window.surface_under(point - render_location.to_f64(), types)
                    .map(|(hit, offset)| RoutedHit::Surface(Hit::Window(window.clone()), hit, (offset + render_location).to_f64()))
            };
            if window_has_ssd(window, window_is_fullscreen(window)) {
                // Popups paint above their owning titlebar. The titlebar in
                // turn owns its pixels even if the root buffer has shadows.
                if let Some(hit) = client_hit(WindowSurfaceType::POPUP | WindowSurfaceType::SUBSURFACE) { return Some(hit); }
                let rect = Rectangle::new(location, window.geometry().size);
                let resize = !window_is_maximized(window) && !self.is_snapped(window);
                if let Some(hit) = crate::ssd::hit_test(rect, point, resize) {
                    return Some(RoutedHit::Ssd(window.clone(), hit));
                }
            }
            window
                .surface_under(point - render_location.to_f64(), WindowSurfaceType::ALL)
                .map(|(hit, offset)| RoutedHit::Surface(Hit::Window(window.clone()), hit, (offset + render_location).to_f64()))
        };

        if let Some(hit) = layer_hit(Layer::Overlay) {
            return Some(hit);
        }
        let fullscreen = self.fullscreen_window_on(output);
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
            return self.tiling_rect(window, side)
                .map(|rect| ssd_client_rect(window, rect, false));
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
            placements.push((side, window_frame_limits(window)));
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
                window_frame_limits(window)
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
            placements.push((*side, window_frame_limits(window)));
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
        self.disable_auto_layout();
        for (window, side) in &matches {
            self.apply_snap_placement(window, *side, None, false);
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
                    window_frame_limits(window)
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
            crate::spawn::spawn_with_env(
                argv,
                &self.socket_name,
                self.xwayland_display(),
                Some(&self.config.cursor),
            );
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
        if members.iter().any(|w| {
            with_extra(w, |extra| extra.placement.side())
                .and_then(|side| self.tiling_rect(w, side))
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
mod pin_scratchpad_tests;

#[cfg(test)]
mod app_window_tests;

#[cfg(test)]
mod focus_isolation_tests;

#[cfg(test)]
mod transient_tests;

#[cfg(test)]
mod modal_dialog_tests;

#[cfg(test)]
mod multi_output_tests;

#[cfg(test)]
mod output_evacuation_tests;

#[cfg(test)]
mod workspace_screens_tests;

#[cfg(test)]
mod viewport_integration_tests {
    use super::*;
    use crate::test_support::TestServer;

    #[test]
    fn tiling_gaps_inset_auto_layout_and_zero_is_a_noop() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let first = server.window(&mut client, 160, 120);
        let second = server.window(&mut client, 160, 120);
        server.state.toggle_auto_layout();
        server.state.refresh_auto_layout();
        let original = server.state.space.element_location(&first.window).unwrap();
        assert_eq!(original, (0, 0).into());
        server.state.config.appearance.inner_gap = 12;
        server.state.config.appearance.outer_gap = 20;
        server.state.auto_layout_dirty = true;
        server.state.refresh_auto_layout();
        let a = server.state.space.element_location(&first.window).unwrap();
        let b = server.state.space.element_location(&second.window).unwrap();
        assert_eq!(a, (20, 20).into());
        assert_eq!(b, (406, 20).into());
        server.state.config.appearance.inner_gap = 0;
        server.state.config.appearance.outer_gap = 0;
        server.state.refit_tiling_gaps();
        server.state.auto_layout_dirty = true;
        server.state.refresh_auto_layout();
        assert_eq!(server.state.space.element_location(&first.window).unwrap(), original);
        assert_eq!(server.state.space.element_location(&second.window).unwrap(), (400, 0).into());
    }

    fn assigned_width(state: &State, window: &Window) -> i32 {
        let side = with_extra(window, |extra| extra.placement.side()).expect("assigned tile");
        snap_rect(state.usable_area(), side, window_size_limits(window)).expect("valid tile").size.w
    }

    #[test]
    fn viewport_slide_resumes_without_a_release_frame_jump() {
        use std::time::{Duration, Instant};
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 160, 120);
        let _other = server.window(&mut client, 160, 120);
        server.state.toggle_viewport();
        server.state.refresh_auto_layout();
        let t = Instant::now();
        server.state.viewport_slide = crate::wm::animation::ViewportSlide::new(120, 200);
        server.state.viewport_slide_clock = crate::wm::animation::AnimationClock::new(t);
        server.state.advance_viewport_slide_at(t + Duration::from_millis(20));
        let frozen = server.state.viewport_offset();
        assert!(frozen > 0 && frozen < 120);
        server.pointer_press(&window.server_surface, 0x110);
        assert!(server.state.viewport_motion_grabbed());
        server.state.advance_viewport_slide_at(t + Duration::from_millis(21));
        server.pointer_release(0x110);
        assert!(!server.state.viewport_motion_grabbed());
        server.state.advance_viewport_slide_at(t + Duration::from_millis(271));
        assert_eq!(server.state.viewport_offset(), frozen);
        assert!(server.state.viewport_slide.is_some());
        server.state.advance_viewport_slide_at(t + Duration::from_millis(291));
        assert!(server.state.viewport_offset() < frozen);
    }

    #[test]
    fn strip_settle_resumes_from_the_same_offsets_after_a_grab() {
        use std::time::{Duration, Instant};
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 160, 120);
        let _other = server.window(&mut client, 160, 120);
        server.state.toggle_strip();
        server.state.refresh_auto_layout();
        let (windows, sides, _) = server.state.viewport_focus_plan().unwrap();
        let origins = windows.iter().map(|window| server.state.space.element_location(window).unwrap().x + 120).collect();
        server.state.start_strip_settle(windows, sides, origins);
        let t = Instant::now();
        server.state.strip_settle.as_mut().unwrap().clock = crate::wm::animation::AnimationClock::new(t);
        server.state.advance_strip_settle_at(t + Duration::from_millis(20));
        let frozen = server.state.strip_settle_render_offsets();
        assert!(!frozen.is_empty());
        server.pointer_press(&window.server_surface, 0x110);
        assert!(server.state.viewport_motion_grabbed());
        server.state.advance_strip_settle_at(t + Duration::from_millis(21));
        server.pointer_release(0x110);
        server.state.advance_strip_settle_at(t + Duration::from_millis(271));
        assert_eq!(server.state.strip_settle_render_offsets(), frozen);
        server.state.advance_strip_settle_at(t + Duration::from_millis(291));
        assert_ne!(server.state.strip_settle_render_offsets(), frozen);
    }

    #[test]
    fn strip_presets_keep_other_widths_and_restore_original_floating_geometry() {
        let mut server = TestServer::new();
        server.state.config.viewport_animation_ms = 0;
        server.state.config.window_animation_ms = 0;
        let mut client = server.connect();
        let first = server.window(&mut client, 160, 120);
        let second = server.window(&mut client, 180, 140);
        let original = server.state.space.element_location(&second.window).expect("floating position");
        server.state.toggle_strip();
        server.state.refresh_auto_layout();
        let other_width = assigned_width(&server.state, &first.window);
        assert!(server.state.viewport_width_target(ViewportWidth::Narrow).is_some());
        server.state.set_viewport_width(ViewportWidth::Narrow);
        assert_eq!(assigned_width(&server.state, &second.window), 200);
        assert_eq!(assigned_width(&server.state, &first.window), other_width);
        assert!(server.state.viewport_width_target(ViewportWidth::Narrow).is_none());
        server.state.set_viewport_width(ViewportWidth::Wide);
        assert_eq!(assigned_width(&server.state, &second.window), 800);
        assert_eq!(assigned_width(&server.state, &first.window), other_width);
        server.state.set_viewport_width(ViewportWidth::Normal);
        assert_eq!(assigned_width(&server.state, &second.window), 400);
        server.state.disable_auto_layout();
        assert_eq!(server.state.space.element_location(&second.window), Some(original));
        assert!(!server.state.is_snapped(&second.window));
    }

    #[test]
    fn cross_page_swap_keeps_weights_with_clients_and_focus_on_moved_window() {
        let mut server = TestServer::new();
        server.state.config.viewport_animation_ms = 0;
        server.state.config.window_animation_ms = 0;
        let mut client = server.connect();
        let first = server.window(&mut client, 160, 120);
        let second = server.window(&mut client, 160, 120);
        let third = server.window(&mut client, 160, 120);
        server.state.toggle_viewport();
        server.state.refresh_auto_layout();
        server.state.activate_window(&second.window);
        server.state.refresh_auto_layout();
        server.state.set_viewport_width(ViewportWidth::Wide);
        let weight = with_extra(&second.window, |extra| extra.viewport_weight);
        assert!(server.state.can_swap_tile(FocusDirection::Right));
        server.state.swap_tile(FocusDirection::Right);
        assert_eq!(server.state.stack.layout_candidates(), Some(vec![first.window.clone(), third.window.clone(), second.window.clone()]));
        assert_eq!(server.state.focused_window(), Some(second.window.clone()));
        assert!(!is_offscreen_tile(&second.window));
        assert!(is_offscreen_tile(&first.window));
        assert_eq!(with_extra(&second.window, |extra| extra.viewport_weight), weight);
        let before = server.state.space.element_location(&second.window);
        server.state.request_auto_layout();
        server.state.refresh_auto_layout();
        assert_eq!(server.state.space.element_location(&second.window), before);
    }

    #[test]
    fn continuous_width_preference_survives_minimize_workspace_move_and_mode_changes() {
        let mut server = TestServer::new();
        server.state.config.viewport_animation_ms = 0;
        server.state.config.window_animation_ms = 0;
        let mut client = server.connect();
        let _first = server.window(&mut client, 160, 120);
        let second = server.window(&mut client, 160, 120);
        server.state.toggle_strip();
        server.state.refresh_auto_layout();
        // Precision drags produce non-preset weights. Reflow and lifecycle
        // operations must never round these back to the nearest preset.
        let weight = DEFAULT_VIEWPORT_WEIGHT + 17;
        with_extra(&second.window, |extra| extra.viewport_weight = Some(weight));
        server.state.request_auto_layout();
        server.state.refresh_auto_layout();
        server.state.minimize(&second.window);
        server.state.refresh_auto_layout();
        server.state.restore(&second.window);
        server.state.refresh_auto_layout();
        assert_eq!(with_extra(&second.window, |extra| extra.viewport_weight), Some(weight));
        assert!(server.state.move_window_to_workspace(&second.window, 2));
        assert!(server.state.move_window_to_workspace(&second.window, 1));
        server.state.refresh_auto_layout();
        assert_eq!(with_extra(&second.window, |extra| extra.viewport_weight), Some(weight));
        server.state.disable_auto_layout();
        server.state.toggle_viewport();
        server.state.refresh_auto_layout();
        assert_eq!(with_extra(&second.window, |extra| extra.viewport_weight), Some(weight));
    }

    #[test]
    fn overview_owns_input_before_viewport_commands_and_swipes() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 160, 120);
        server.state.toggle_strip();
        server.state.refresh_auto_layout();
        server.state.toggle_overview();
        assert!(server.state.overview.is_some());
        assert!(!server.state.can_toggle_auto_layout());
        assert!(!server.state.can_swipe_viewport());
        assert!(server.state.viewport_width_target(ViewportWidth::Narrow).is_none());
        assert!(!server.state.can_swap_tile(FocusDirection::Left));
        assert!(!server.state.begin_strip_reorder(&window.window, (400.0, 200.0).into()));
    }

    #[test]
    fn individual_snap_toggle_returns_false_and_batch_keeps_original_geometry() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let first = server.window(&mut client, 160, 120);
        let second = server.window(&mut client, 180, 140);
        let first_origin = server.state.space.element_location(&first.window);
        let second_origin = server.state.space.element_location(&second.window);
        assert!(server.state.apply_snap(&second.window, SnapSide::Left, None));
        assert!(!server.state.apply_snap(&second.window, SnapSide::Left, None));
        assert!(!server.state.is_snapped(&second.window));
        server.state.arrange_windows(BatchLayout::Columns);
        server.state.arrange_windows(BatchLayout::Columns);
        server.state.restore_arranged_windows();
        assert_eq!(server.state.space.element_location(&first.window), first_origin);
        assert_eq!(server.state.space.element_location(&second.window), second_origin);
    }
}

#[cfg(test)]
mod modal_dim_tests {
    use super::*;

    #[test]
    fn modal_dim_target_resolution() {
        let parent = Rectangle::new((10, 20).into(), (400, 300).into());
        assert_eq!(modal_dim_target_geometry(true, false, Some(parent)), Some(parent));
        // A normal top-level has no parent window.
        assert_eq!(modal_dim_target_geometry(true, false, None), None);
        assert_eq!(modal_dim_target_geometry(false, false, Some(parent)), None);
        assert_eq!(modal_dim_target_geometry(true, true, Some(parent)), None);
        assert_eq!(modal_dim_target_geometry(true, false, Some(Rectangle::new((0, 0).into(), (0, 5).into()))), None);
    }

    #[test]
    fn workspace_switch_starts_interruptible_glide_and_zero_is_instant() {
        use crate::test_support::TestServer;
        let mut server = TestServer::new();
        server.state.config.window_animation_ms = 0;
        let mut client = server.connect();
        let first = server.window(&mut client, 160, 120);

        server.state.config.workspace_animation_ms = 0;
        assert!(server.state.switch_workspace(2));
        assert!(server.state.workspace_transition.is_none());
        assert!(server.state.switch_workspace(1));
        assert!(server.state.workspace_transition.is_none());

        server.state.config.workspace_animation_ms = 220;
        assert!(server.state.switch_workspace(2));
        assert!(server.state.has_active_animations());
        let scene = server.state.window_fade_scene();
        assert_eq!(scene.workspace.as_ref().map(|w| (w.incoming_dx > 0, w.incoming_alpha)), Some((true, 0.0)));
        assert!(scene.leaving.iter().any(|ghost| ghost.window == first.window && ghost.dx == 0));

        // Interrupt mid-flight: ghosts are replaced, never accumulated.
        assert!(server.state.switch_workspace(1));
        let scene = server.state.window_fade_scene();
        assert!(scene.workspace.as_ref().is_some_and(|w| w.incoming_dx < 0));
        assert!(scene.leaving.len() <= 1);

        // Time expires the transition and its ghosts.
        std::thread::sleep(std::time::Duration::from_millis(30));
        server.state.workspace_transition.as_mut().unwrap().slide.advance(std::time::Duration::from_secs(1));
        server.state.advance_workspace_transition();
        assert!(server.state.workspace_transition.is_none());
        assert!(server.state.window_fade_scene().workspace.is_none());
        server.state.osd = None; // the workspace OSD is its own animation
        assert!(!server.state.has_active_animations());
    }
}
