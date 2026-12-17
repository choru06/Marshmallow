// SPDX-License-Identifier: GPL-3.0-or-later
//! Interactive move and resize grabs with shared pointer/touch geometry.
//
// Adapted from Smithay's smallvil `grabs/move_grab.rs` and
// `grabs/resize_grab.rs` (MIT); geometry maths moved to `wm::geometry`. See
// PROVENANCE.md.

use std::cell::{Cell, RefCell};

use smithay::{
    desktop::Window,
    input::{
        pointer::{
            AxisFrame, ButtonEvent, ClickGrab, CursorIcon, Focus, GestureHoldBeginEvent, GestureHoldEndEvent,
            GesturePinchBeginEvent, GesturePinchEndEvent, GesturePinchUpdateEvent,
            GestureSwipeBeginEvent, GestureSwipeEndEvent, GestureSwipeUpdateEvent,
            GrabStartData as PointerGrabStartData, MotionEvent, PointerGrab, PointerInnerHandle,
            RelativeMotionEvent,
        },
        Seat,
    },
    reexports::{
        wayland_protocols::xdg::shell::server::xdg_toplevel,
        wayland_server::protocol::wl_surface::WlSurface,
    },
    utils::{Logical, Point, Rectangle, Serial, SERIAL_COUNTER},
    wayland::{
        compositor::{get_parent, with_states},
        seat::WaylandFocus,
        shell::xdg::XdgToplevelSurfaceData,
    },
};

use crate::{
    shell::window_size_limits,
    state::State,
    wm::{geometry::{anchored_origin, resize_rect, restore_drag_origin, Edges, SizeLimits}, magnet::magnetic_origin},
};

mod touch;
pub(crate) use touch::client_touch_grab_start;

/// Directional cursor shared by interactive grabs and future resize borders.
pub fn cursor_icon_for_edges(edges: crate::wm::geometry::Edges) -> CursorIcon {
    match (edges.top, edges.bottom, edges.left, edges.right) {
        (true, false, true, false) => CursorIcon::NwResize,
        (true, false, false, true) => CursorIcon::NeResize,
        (false, true, true, false) => CursorIcon::SwResize,
        (false, true, false, true) => CursorIcon::SeResize,
        (true, false, false, false) => CursorIcon::NResize,
        (false, true, false, false) => CursorIcon::SResize,
        (false, false, true, false) => CursorIcon::WResize,
        (false, false, false, true) => CursorIcon::EResize,
        _ => CursorIcon::Default,
    }
}

fn restore_pointer_focus(state: &mut State, handle: &mut PointerInnerHandle<'_, State>, owner: &Window, serial: Serial, time: u32) {
    let status = state.cursor_status.clone();
    let location = handle.current_location();
    let hit = state.hit_test(location);
    let same_owner = matches!(&hit, Some((crate::shell::Hit::Window(window), _, _)) if window == owner);
    let focus = hit.map(|(_, surface, origin)| (surface, origin));
    handle.motion(state, focus, &MotionEvent { location, serial, time });
    // Smithay resets the cursor on a synthetic leave/enter. Keep the client's
    // last request only when returning to its window. Empty desktop or another
    // client must not inherit the old client's hidden cursor or cursor surface.
    if !state.lock.is_locked() {
        state.cursor_status = if same_owner { status } else { smithay::input::pointer::CursorImageStatus::default_named() };
        state.update_pointer_cursor();
    }
}

/// Pointer grab methods that simply forward to the inner handle.
macro_rules! forward_pointer_grab_methods {
    () => {
        fn relative_motion(
            &mut self,
            state: &mut State,
            handle: &mut PointerInnerHandle<'_, State>,
            focus: Option<(WlSurface, Point<f64, Logical>)>,
            event: &RelativeMotionEvent,
        ) {
            handle.relative_motion(state, focus, event);
        }

        fn axis(&mut self, state: &mut State, handle: &mut PointerInnerHandle<'_, State>, details: AxisFrame) {
            handle.axis(state, details);
        }

        fn frame(&mut self, state: &mut State, handle: &mut PointerInnerHandle<'_, State>) {
            handle.frame(state);
        }

        fn gesture_swipe_begin(
            &mut self,
            state: &mut State,
            handle: &mut PointerInnerHandle<'_, State>,
            event: &GestureSwipeBeginEvent,
        ) {
            handle.gesture_swipe_begin(state, event);
        }

        fn gesture_swipe_update(
            &mut self,
            state: &mut State,
            handle: &mut PointerInnerHandle<'_, State>,
            event: &GestureSwipeUpdateEvent,
        ) {
            handle.gesture_swipe_update(state, event);
        }

        fn gesture_swipe_end(
            &mut self,
            state: &mut State,
            handle: &mut PointerInnerHandle<'_, State>,
            event: &GestureSwipeEndEvent,
        ) {
            handle.gesture_swipe_end(state, event);
        }

        fn gesture_pinch_begin(
            &mut self,
            state: &mut State,
            handle: &mut PointerInnerHandle<'_, State>,
            event: &GesturePinchBeginEvent,
        ) {
            handle.gesture_pinch_begin(state, event);
        }

        fn gesture_pinch_update(
            &mut self,
            state: &mut State,
            handle: &mut PointerInnerHandle<'_, State>,
            event: &GesturePinchUpdateEvent,
        ) {
            handle.gesture_pinch_update(state, event);
        }

        fn gesture_pinch_end(
            &mut self,
            state: &mut State,
            handle: &mut PointerInnerHandle<'_, State>,
            event: &GesturePinchEndEvent,
        ) {
            handle.gesture_pinch_end(state, event);
        }

        fn gesture_hold_begin(
            &mut self,
            state: &mut State,
            handle: &mut PointerInnerHandle<'_, State>,
            event: &GestureHoldBeginEvent,
        ) {
            handle.gesture_hold_begin(state, event);
        }

        fn gesture_hold_end(
            &mut self,
            state: &mut State,
            handle: &mut PointerInnerHandle<'_, State>,
            event: &GestureHoldEndEvent,
        ) {
            handle.gesture_hold_end(state, event);
        }
    };
}

/// Discard the rest of a cancelled button gesture.
/// Its start focus is deliberately empty: Smithay must not discard this grab
/// when the original wl_surface is destroyed before all buttons are released.
struct PointerDrainGrab {
    start: PointerGrabStartData<State>,
}

impl PointerDrainGrab {
    fn finish(&mut self, state: &mut State, handle: &mut PointerInnerHandle<'_, State>, serial: Serial, time: u32) {
        handle.unset_grab(self, state, serial, time, false);
        let location = handle.current_location();
        let focus = state.hit_test(location).map(|(_, surface, origin)| (surface, origin));
        handle.motion(state, focus, &MotionEvent { location, serial, time });
    }
}

impl PointerGrab<State> for PointerDrainGrab {
    fn motion(
        &mut self,
        state: &mut State,
        handle: &mut PointerInnerHandle<'_, State>,
        _focus: Option<(WlSurface, Point<f64, Logical>)>,
        event: &MotionEvent,
    ) {
        handle.motion(state, None, event);
        // The initial same-position motion also handles an explicit popup
        // grab that was still active after all its buttons had been released.
        if handle.current_pressed().is_empty() {
            self.finish(state, handle, event.serial, event.time);
        }
    }

    fn button(&mut self, state: &mut State, handle: &mut PointerInnerHandle<'_, State>, event: &ButtonEvent) {
        // PointerHandle updates its button set before entering the grab. Do not
        // forward any press or release from this cancelled gesture to clients.
        if handle.current_pressed().is_empty() {
            self.finish(state, handle, event.serial, event.time);
        }
    }

    fn start_data(&self) -> &PointerGrabStartData<State> { &self.start }

    fn unset(&mut self, _state: &mut State) {}

    // These methods target current focus, which remains None while draining.
    forward_pointer_grab_methods!();
}

/// Start data for a client-requested move/resize, if `serial` belongs to a
/// still-active implicit pointer grab on this toplevel's surface tree.
pub fn client_grab_start(
    seat: &Seat<State>,
    surface: &WlSurface,
    serial: Serial,
) -> Option<PointerGrabStartData<State>> {
    let pointer = seat.get_pointer()?;
    let start = pointer.with_grab(|grab_serial, grab| {
        (grab_serial == serial && grab.is::<ClickGrab<State>>())
            .then(|| grab.start_data().clone())
    })??;
    let (focus, _) = start.focus.as_ref()?;
    let mut root = focus.clone();
    while let Some(parent) = get_parent(&root) {
        root = parent;
    }
    (root == *surface).then_some(start)
}

pub struct ResizeStart {
    pub window: Window,
    pub edges: Edges,
    pub start: PointerGrabStartData<State>,
}

/// One active move session. Preview and drop use this exact same candidate.
pub struct DragSnap {
    pub window: Window,
    pub start: Point<f64, Logical>,
    pub pointer: Point<f64, Logical>,
}

pub struct MoveGrab {
    start: PointerGrabStartData<State>,
    window: Window,
    initial_location: Point<i32, Logical>,
    last_drag_location: Point<i32, Logical>,
    // Retain the pre-drag floating size even before a restore configure is acked.
    original: Rectangle<i32, Logical>,
    canceled: bool,
    has_motion: bool,
}

impl MoveGrab {
    fn drag_snap(&self) -> DragSnap {
        DragSnap {
            window: self.window.clone(),
            start: self.start.location,
            pointer: self.start.location,
        }
    }

    fn apply_motion(&mut self, state: &mut State, location: Point<f64, Logical>) {
        if self.canceled || !state.can_move_floating(&self.window)
            || !state.drag_snap.as_ref().is_some_and(|drag| drag.window == self.window)
        {
            self.canceled = true;
            state.clear_drag_snap();
            state.set_compositor_cursor_override(None);
            return;
        }
        if let Some(drag) = &mut state.drag_snap {
            drag.pointer = location;
        }
        self.has_motion |= location != self.start.location;
        if location != self.start.location { state.last_titlebar_click = None; }
        self.place_at_pointer(state, location);
    }

    fn place_at_pointer(&mut self, state: &mut State, location: Point<f64, Logical>) {
        self.last_drag_location = self.move_origin(state, location);
        state.space.map_element(self.window.clone(), self.last_drag_location, true);
        state.sync_space();
    }

    /// Commit a real move on release and return the snap to apply, if any.
    fn finish(&mut self, state: &mut State, location: Point<f64, Logical>)
        -> Option<(crate::wm::geometry::SnapSide, smithay::output::Output)>
    {
        let active = !self.canceled && state.can_move_floating(&self.window)
            && state.drag_snap.as_ref().is_some_and(|drag| drag.window == self.window);
        let target = if active {
            state.drag_snap_candidate(&self.window).map(|(side, _)| (side, state.drag_snap_output()))
        } else {
            None
        };
        // A modifier-only change may leave a custom zone without pointer motion.
        if target.is_none() && active && self.has_motion && state.config.window_magnet_distance != 0 {
            self.place_at_pointer(state, location);
        }
        // Only a released move to a genuinely new position supersedes the
        // automatic trip back to a reconnected display. A cancelled grab, a
        // click, or a refit that superseded our placement must not do this.
        if active && self.has_motion && self.last_drag_location != self.initial_location
            && state.space.element_location(&self.window) == Some(self.last_drag_location)
        {
            State::forget_evacuated_window_home(&self.window);
        }
        state.clear_drag_snap();
        target
    }

    fn move_origin(&self, state: &State, pointer: Point<f64, Logical>) -> Point<i32, Logical> {
        let delta = pointer - self.start.location;
        let wanted = (self.initial_location.to_f64() + delta).to_i32_round();
        // Keep the window reachable on the output under the pointer, so it
        // can be dragged from one output to another.
        let area = state.usable_area_at(pointer);
        let raw = crate::shell::keep_window_reachable(&self.window, wanted, self.original.size, area);
        let distance = state.config.window_magnet_distance;
        // An explicit custom-zone gesture (including gaps between zones) or
        // active edge-drop preview owns placement; never compete with it.
        let custom_zone = state.config.drag_snap && state.config.drag_snap_zones
            && !state.config.snap_zones.is_empty()
            && state.seat.get_keyboard().is_some_and(|keyboard| {
                let mods = keyboard.modifier_state();
                mods.shift && !mods.ctrl && !mods.alt && !mods.logo
            });
        if !self.has_motion || distance == 0 || custom_zone || state.drag_snap_candidate(&self.window).is_some() {
            raw
        } else {
            let peers: Vec<_> = state.stack.visible_bottom_to_top().rev()
                .filter(|window| *window != &self.window)
                .filter(|window| !window.toplevel().is_some_and(|toplevel|
                    toplevel.with_pending_state(|pending| pending.states.contains(xdg_toplevel::State::Fullscreen))))
                .filter_map(|window| state.space.element_geometry(window))
                .take(64).collect();
            let magnetic = magnetic_origin(raw, self.original.size, area, &peers, distance);
            if crate::ssd::window_has_ssd(&self.window, false) {
                crate::shell::keep_window_reachable(&self.window, magnetic, self.original.size, area)
            } else { magnetic }
        }
    }
}

impl PointerGrab<State> for MoveGrab {
    fn motion(
        &mut self,
        state: &mut State,
        handle: &mut PointerInnerHandle<'_, State>,
        _focus: Option<(WlSurface, Point<f64, Logical>)>,
        event: &MotionEvent,
    ) {
        // No client has pointer focus while the grab is active.
        handle.motion(state, None, event);
        self.apply_motion(state, event.location);
    }

    fn button(&mut self, state: &mut State, handle: &mut PointerInnerHandle<'_, State>, event: &ButtonEvent) {
        handle.button(state, event);
        if handle.current_pressed().is_empty() {
            let target = self.finish(state, handle.current_location());
            let window = self.window.clone();
            let original = self.original;
            // Finish the grab first; no snap on cancellation or an intermediate
            // button release. The normal motion path remains floating.
            state.clear_drag_snap();
            handle.unset_grab(self, state, event.serial, event.time, false);
            if let Some((side, output)) = target {
                state.snap_window_from_drag(&window, side, original, &output);
            }
            restore_pointer_focus(state, handle, &self.window, event.serial, event.time);
        }
    }

    fn start_data(&self) -> &PointerGrabStartData<State> {
        &self.start
    }

    fn unset(&mut self, state: &mut State) {
        state.clear_drag_snap();
        state.set_compositor_cursor_override(None);
    }

    forward_pointer_grab_methods!();
}

/// Dedicated compositor-owned boundary resize. No client receives the
/// consumed button or pointer motion during the grab.
struct ViewportBoundaryGrab {
    start: PointerGrabStartData<State>,
    window: Window,
    drag: crate::shell::ViewportBoundaryDrag,
    // Refresh validates through a shared grab reference while the pointer's
    // mutex is held. Cell lets cancellation stay terminal without reentering it.
    canceled: Cell<bool>,
}

impl PointerGrab<State> for ViewportBoundaryGrab {
    fn motion(&mut self, state: &mut State, handle: &mut PointerInnerHandle<'_, State>, _focus: Option<(WlSurface, Point<f64, Logical>)>, event: &MotionEvent) {
        handle.motion(state, None, event);
        if !self.canceled.get() {
            self.canceled.set(!state.update_viewport_boundary_drag(&mut self.drag, event.location.x - self.start.location.x));
            if self.canceled.get() { state.set_compositor_cursor_override(None); }
        }
    }

    fn button(&mut self, state: &mut State, handle: &mut PointerInnerHandle<'_, State>, event: &ButtonEvent) {
        handle.button(state, event);
        if handle.current_pressed().is_empty() {
            handle.unset_grab(self, state, event.serial, event.time, false);
            restore_pointer_focus(state, handle, &self.window, event.serial, event.time);
        }
    }

    fn start_data(&self) -> &PointerGrabStartData<State> { &self.start }
    fn unset(&mut self, state: &mut State) { state.set_compositor_cursor_override(None); }
    forward_pointer_grab_methods!();
}

/// Reorder preview is held in State so the frame loop can scroll while
/// the pointer is stationary at a screen edge.
struct StripReorderGrab {
    start: PointerGrabStartData<State>,
    window: Window,
}

impl PointerGrab<State> for StripReorderGrab {
    fn motion(&mut self, state: &mut State, handle: &mut PointerInnerHandle<'_, State>, _focus: Option<(WlSurface, Point<f64, Logical>)>, event: &MotionEvent) {
        handle.motion(state, None, event);
        state.motion_strip_reorder(event.location);
    }

    fn button(&mut self, state: &mut State, handle: &mut PointerInnerHandle<'_, State>, event: &ButtonEvent) {
        handle.button(state, event);
        if handle.current_pressed().is_empty() {
            state.finish_strip_reorder();
            handle.unset_grab(self, state, event.serial, event.time, false);
            restore_pointer_focus(state, handle, &self.window, event.serial, event.time);
        }
    }

    fn start_data(&self) -> &PointerGrabStartData<State> { &self.start }
    fn unset(&mut self, state: &mut State) {
        state.cancel_strip_reorder();
        state.set_compositor_cursor_override(None);
    }
    forward_pointer_grab_methods!();
}

/// Per-surface resize progress, so the final commit can fix the origin when
/// resizing from the top or left edge.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
enum ResizeState {
    #[default]
    Idle,
    Resizing {
        edges: Edges,
        initial: Rectangle<i32, Logical>,
        started: Serial,
    },
    WaitingForLastCommit {
        edges: Edges,
        initial: Rectangle<i32, Logical>,
        started: Serial,
        finished: Serial,
    },
}

impl ResizeState {
    fn is_active(self, serial: Serial) -> bool {
        matches!(self, Self::Resizing { started, .. } if started == serial)
    }

    /// The committed serial, not the most recent ack, identifies the geometry
    /// applied to this buffer. Old commits keep the final anchor alive.
    fn committed(&mut self, serial: Option<Serial>) -> Option<(Edges, Rectangle<i32, Logical>)> {
        let serial = serial?;
        match *self {
            Self::Resizing { edges, initial, started } if serial >= started => Some((edges, initial)),
            Self::WaitingForLastCommit { edges, initial, started, finished } if serial >= started => {
                if serial >= finished {
                    *self = Self::Idle;
                }
                Some((edges, initial))
            }
            _ => None,
        }
    }
}

fn with_resize_state<T>(surface: &WlSurface, f: impl FnOnce(&mut ResizeState) -> T) -> T {
    with_states(surface, |states| {
        states.data_map.insert_if_missing(RefCell::<ResizeState>::default);
        match states.data_map.get::<RefCell<ResizeState>>() {
            Some(state) => f(&mut state.borrow_mut()),
            None => f(&mut ResizeState::default()),
        }
    })
}

pub struct ResizeGrab {
    start: PointerGrabStartData<State>,
    window: Window,
    edges: Edges,
    initial: Rectangle<i32, Logical>,
    last: Rectangle<i32, Logical>,
    started: Serial,
    completed: bool,
}

impl ResizeGrab {
    fn limits(&self) -> SizeLimits {
        window_size_limits(&self.window)
    }

    fn valid(&self, state: &State) -> bool {
        state.can_move_floating(&self.window)
            && state.focused_window().as_ref() == Some(&self.window)
            && self.window.wl_surface().is_some_and(|surface| {
                with_resize_state(&surface, |resize| resize.is_active(self.started))
            })
    }

    fn apply_motion(&mut self, state: &mut State, location: Point<f64, Logical>) {
        if !self.valid(state) {
            cancel_resize(&self.window);
            state.set_compositor_cursor_override(None);
            return;
        }
        let delta = location - self.start.location;
        self.last = resize_rect(self.initial, self.edges, delta, self.limits());
        if let Some(toplevel) = self.window.toplevel() {
            toplevel.with_pending_state(|pending| {
                pending.states.set(xdg_toplevel::State::Resizing);
                pending.size = Some(self.last.size);
            });
            toplevel.send_pending_configure();
        }
    }

    fn finish(&mut self, state: &State) {
        if !self.valid(state) {
            cancel_resize(&self.window);
            return;
        }
        if let Some(toplevel) = self.window.toplevel() {
            toplevel.with_pending_state(|pending| {
                pending.states.unset(xdg_toplevel::State::Resizing);
                pending.size = Some(self.last.size);
            });
            // A definite final configure supplies a boundary even with no motion.
            let finished = toplevel.send_configure();
            let (edges, initial, started) = (self.edges, self.initial, self.started);
            with_resize_state(toplevel.wl_surface(), |resize| {
                *resize = ResizeState::WaitingForLastCommit { edges, initial, started, finished };
            });
            self.completed = true;
        }
    }
}

impl PointerGrab<State> for ResizeGrab {
    fn motion(
        &mut self,
        state: &mut State,
        handle: &mut PointerInnerHandle<'_, State>,
        _focus: Option<(WlSurface, Point<f64, Logical>)>,
        event: &MotionEvent,
    ) {
        handle.motion(state, None, event);
        self.apply_motion(state, event.location);
    }

    fn button(&mut self, state: &mut State, handle: &mut PointerInnerHandle<'_, State>, event: &ButtonEvent) {
        handle.button(state, event);
        if !self.valid(state) {
            cancel_resize(&self.window);
        }
        if !handle.current_pressed().is_empty() {
            return;
        }
        self.finish(state);
        handle.unset_grab(self, state, event.serial, event.time, false);
        // A window may have hidden without pointer motion. Resolve the current
        // scene instead of restoring Smithay's pre-grab pending focus.
        restore_pointer_focus(state, handle, &self.window, event.serial, event.time);
    }

    fn start_data(&self) -> &PointerGrabStartData<State> {
        &self.start
    }

    fn unset(&mut self, state: &mut State) {
        state.set_compositor_cursor_override(None);
        if !self.completed {
            cancel_resize(&self.window);
        }
    }

    forward_pointer_grab_methods!();
}


pub(crate) fn clear_resize_tracking(window: &Window) {
    cancel_resize(window);
}

fn cancel_resize(window: &Window) {
    let tracked = window.wl_surface().is_some_and(|surface| {
        with_resize_state(&surface, |resize| {
            let tracked = *resize != ResizeState::Idle;
            *resize = ResizeState::Idle;
            tracked
        })
    });
    if !tracked {
        return;
    }
    if let Some(toplevel) = window.toplevel().filter(|toplevel| toplevel.alive()) {
        toplevel.with_pending_state(|pending| {
            pending.states.unset(xdg_toplevel::State::Resizing);
        });
        if toplevel.is_initial_configure_sent() {
            toplevel.send_pending_configure();
        }
    }
}

impl State {
    /// Call before changing the output's geometry. A window can straddle
    /// outputs, so the grab origin, pointer and window can move independently.
    pub(crate) fn cancel_window_grabs_for_output(&mut self, output: &smithay::output::Output) {
        let Some(rect) = self.space.output_geometry(output) else { return };
        let Some(pointer) = self.seat.get_pointer() else { return };
        let bounds = rect.to_f64();
        let pointer_moves = bounds.contains(pointer.current_location());

        // A titlebar press only becomes a move on the first motion. Do not
        // let a warp supply that motion, or release an armed frame button.
        if self.ssd_pending_move.as_ref().is_some_and(|(window, start)|
            pointer_moves || bounds.contains(*start) || self.window_output(window) == *output)
            || self.ssd_pressed_button.as_ref().is_some_and(|(window, _)|
                pointer_moves || self.window_output(window) == *output)
        {
            self.cancel_ssd_interaction();
        }

        // Leave client clicks, popup grabs and other input streams alone.
        // Resolve the owner and replace the grab outside Smithay's pointer lock.
        let Some((window, start, resize_size)) = pointer.with_grab(|_, grab| {
            let (window, size) = if let Some(resize) = grab.downcast_ref::<ResizeGrab>() {
                (&resize.window, Some(resize.last.size))
            } else if let Some(moving) = grab.downcast_ref::<MoveGrab>() {
                (&moving.window, None)
            } else if let Some(boundary) = grab.downcast_ref::<ViewportBoundaryGrab>() {
                (&boundary.window, None)
            } else if let Some(reorder) = grab.downcast_ref::<StripReorderGrab>() {
                (&reorder.window, None)
            } else {
                return None;
            };
            Some((window.clone(), grab.start_data().clone(), size))
        }).flatten() else { return };
        if !pointer_moves && !bounds.contains(start.location) && self.window_output(&window) != *output {
            return;
        }

        // Evacuation uses the committed geometry. Withdraw only this grab's
        // outstanding size, leaving a newer placement request intact. The
        // grab's unset hook sends the configure without Resizing.
        if let (Some(size), Some(toplevel)) = (resize_size, window.toplevel()) {
            let committed = window.geometry().size;
            toplevel.with_pending_state(|pending| {
                if pending.states.contains(xdg_toplevel::State::Resizing) && pending.size == Some(size) {
                    pending.size = Some(committed);
                }
            });
        }
        let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
        self.drain_pointer_grab(start, SERIAL_COUNTER.next_serial(), time);
        // No client owns the cursor while the drain holds the buttons.
        self.cursor_status = smithay::input::pointer::CursorImageStatus::default_named();
        self.update_pointer_cursor();
    }

    pub(crate) fn drain_pointer_grab(&mut self, start: PointerGrabStartData<State>, serial: Serial, time: u32) {
        let Some(pointer) = self.seat.get_pointer() else {
            return;
        };
        let location = pointer.current_location();
        let start = PointerGrabStartData { focus: None, location, ..start };
        pointer.set_grab(self, PointerDrainGrab { start }, serial, Focus::Clear);
        // Only PointerInnerHandle exposes the actual held-button set. Check it
        // immediately through a focusless motion, retaining the grab only when
        // a gesture is still held; no synthetic button events are necessary.
        pointer.motion(self, None, &MotionEvent { location, serial, time });
        pointer.frame(self);
    }

    pub(crate) fn start_strip_reorder(&mut self, seat: &Seat<State>, window: &Window, start: PointerGrabStartData<State>, serial: Serial) -> bool {
        if seat != &self.seat || self.lock.is_locked() || self.touch_window_grab_active() { return false; }
        let Some(pointer) = seat.get_pointer() else { return false; };
        if pointer.is_grabbed() { return false; }
        let start = PointerGrabStartData { focus: None, ..start };
        if !self.begin_strip_reorder(window, start.location) { return false; }
        let cursor = self.cursor_status.clone();
        pointer.set_grab(self, StripReorderGrab { start, window: window.clone() }, serial, Focus::Clear);
        self.cursor_status = cursor;
        self.set_compositor_cursor_override(Some(CursorIcon::Grabbing));
        true
    }

    pub(crate) fn start_viewport_boundary_resize(&mut self, seat: &Seat<State>, window: &Window, start: PointerGrabStartData<State>, serial: Serial) -> bool {
        if seat != &self.seat || self.lock.is_locked() || self.touch_window_grab_active() { return false; }
        let Some(pointer) = seat.get_pointer() else { return false; };
        if pointer.is_grabbed() { return false; }
        let start = PointerGrabStartData { focus: None, ..start };
        let Some(drag) = self.viewport_boundary_drag(window, start.location) else { return false; };
        let cursor = self.cursor_status.clone();
        pointer.set_grab(self, ViewportBoundaryGrab { start, window: window.clone(), drag, canceled: Cell::new(false) }, serial, Focus::Clear);
        self.cursor_status = cursor;
        self.set_compositor_cursor_override(Some(CursorIcon::ColResize));
        true
    }

    pub fn start_move(
        &mut self,
        seat: &Seat<State>,
        window: Window,
        start: PointerGrabStartData<State>,
        serial: Serial,
    ) {
        if seat != &self.seat || self.touch_window_grab_active() {
            return;
        }
        let Some(pointer) = seat.get_pointer() else {
            return;
        };
        if pointer.with_grab(|_, grab| !grab.is::<ClickGrab<State>>()).unwrap_or(false) {
            return;
        }
        let Some(grab) = self.prepare_move_grab(window, start) else {
            return;
        };
        let drag = grab.drag_snap();
        let cursor = self.cursor_status.clone();
        pointer.set_grab(self, grab, serial, Focus::Clear);
        self.cursor_status = cursor;
        self.set_compositor_cursor_override(Some(CursorIcon::Grabbing));
        self.drag_snap = Some(drag);
    }

    fn prepare_move_grab(&mut self, window: Window, start: PointerGrabStartData<State>) -> Option<MoveGrab> {
        // A delayed client move request must not remap a hidden window,
        // including one that was maximized before show-desktop.
        if self.lock.is_locked() || !self.stack.contains(&window)
            || self.stack.is_minimized(&window)
            || self.space.element_location(&window).is_none()
            || window.toplevel().is_some_and(|toplevel| toplevel.with_pending_state(|s| s.states.contains(xdg_toplevel::State::Fullscreen)))
        {
            return None;
        }
        let original = self.floating_drag_geometry(&window)?;
        // Capture the rendered footprint before changing the fixed placement.
        // A delayed snap/maximize ack can still be displaying the old buffer.
        let rendered = self.space.element_geometry(&window)?;
        clear_resize_tracking(&window);
        let restored = if self.is_snapped(&window) {
            self.unsnap_window(&window);
            true
        } else if window
            .toplevel()
            .is_some_and(|toplevel| toplevel.with_pending_state(|s| s.states.contains(xdg_toplevel::State::Maximized)))
        {
            self.set_maximized(&window, false);
            true
        } else {
            false
        };
        if restored {
            let area = self.usable_area_at(start.location);
            let restored = restore_drag_origin(rendered, original.size, start.location, area);
            let location = if crate::ssd::window_has_ssd(&window, false) {
                crate::shell::keep_window_reachable(&window, restored, original.size, area)
            } else { restored };
            self.space.map_element(window.clone(), location, true);
        }
        let initial_location = self.space.element_location(&window)?;
        self.activate_window(&window);
        Some(MoveGrab {
            // Authorization used the client's focus above. The compositor grab
            // must survive that surface's death until its buttons are drained.
            start: PointerGrabStartData { focus: None, ..start },
            window,
            initial_location,
            last_drag_location: initial_location,
            original,
            canceled: false,
            has_motion: false,
        })
    }

    pub fn start_resize(&mut self, seat: &Seat<State>, request: ResizeStart, serial: Serial) {
        let ResizeStart { window, edges, start } = request;
        if seat != &self.seat || self.touch_window_grab_active() {
            return;
        }
        let Some(pointer) = seat.get_pointer() else {
            return;
        };
        if pointer.with_grab(|_, grab| !grab.is::<ClickGrab<State>>()).unwrap_or(false) {
            return;
        }
        let Some(grab) = self.prepare_resize_grab(window, edges, start) else {
            return;
        };
        let cursor = self.cursor_status.clone();
        pointer.set_grab(self, grab, serial, Focus::Clear);
        self.cursor_status = cursor;
        self.set_compositor_cursor_override(Some(cursor_icon_for_edges(edges)));
    }

    fn prepare_resize_grab(&mut self, window: Window, edges: Edges, start: PointerGrabStartData<State>) -> Option<ResizeGrab> {
        if !self.can_move_floating(&window) {
            return None;
        }
        let toplevel = window.toplevel()?;
        let fixed = toplevel.with_pending_state(|state| {
            state.states.contains(xdg_toplevel::State::Maximized)
                || state.states.contains(xdg_toplevel::State::Fullscreen)
        });
        if fixed || self.is_snapped(&window) || edges.is_empty() {
            return None;
        }
        let location = self.space.element_location(&window)?;
        self.activate_window(&window);
        if self.focused_window().as_ref() != Some(&window) {
            return None;
        }
        let initial = Rectangle::new(location, window.geometry().size);
        toplevel.with_pending_state(|state| state.states.set(xdg_toplevel::State::Resizing));
        let started = toplevel.send_configure();
        with_resize_state(toplevel.wl_surface(), |resize| {
            *resize = ResizeState::Resizing { edges, initial, started };
        });
        Some(ResizeGrab {
            start: PointerGrabStartData { focus: None, ..start },
            window,
            edges,
            initial,
            last: initial,
            started,
            completed: false,
        })
    }

    /// Cancel invalid resize sessions even if the pointer stops moving. Keep
    /// the grab until all buttons are up so an unmatched release cannot leak.
    pub(crate) fn refresh_interactive_grabs(&mut self) {
        self.refresh_touch_window_grab();
        let canceled = self.seat.get_pointer().and_then(|pointer| {
            pointer.with_grab(|_, grab| {
                grab.downcast_ref::<ResizeGrab>()
                    .filter(|resize| !resize.valid(self))
                    .map(|resize| resize.window.clone())
            }).flatten()
        });
        if let Some(window) = canceled {
            cancel_resize(&window);
            self.set_compositor_cursor_override(None);
        }
        let canceled_move = self.seat.get_pointer().and_then(|pointer| {
            pointer.with_grab(|_, grab| {
                grab.downcast_ref::<MoveGrab>().is_some_and(|grab| {
                    grab.canceled || !self.can_move_floating(&grab.window)
                        || self.focused_window().as_ref() != Some(&grab.window)
                        || !self.drag_snap.as_ref().is_some_and(|drag| drag.window == grab.window)
                })
            })
        }).unwrap_or(false);
        if canceled_move {
            self.clear_drag_snap();
            self.set_compositor_cursor_override(None);
        }
        let canceled_layout = self.seat.get_pointer().and_then(|pointer| {
            pointer.with_grab(|_, grab| {
                if let Some(boundary) = grab.downcast_ref::<ViewportBoundaryGrab>() {
                    if !self.viewport_boundary_drag_valid(&boundary.drag) { boundary.canceled.set(true); }
                    boundary.canceled.get()
                } else if grab.is::<StripReorderGrab>() {
                    !self.strip_reorder_drag.as_ref().is_some_and(|drag| self.strip_reorder_valid(drag))
                } else {
                    false
                }
            })
        }).unwrap_or(false);
        if canceled_layout { self.set_compositor_cursor_override(None); }
    }

    /// Keeps the opposite edge fixed when a top/left resize is committed.
    pub fn handle_resize_commit(&mut self, surface: &WlSurface) {
        let Some(window) = self.window_for_surface(surface) else {
            return;
        };
        if !self.can_move_floating(&window) {
            cancel_resize(&window);
            return;
        }
        let active = with_resize_state(surface, |resize| matches!(*resize, ResizeState::Resizing { .. }));
        if active && self.focused_window().as_ref() != Some(&window) {
            cancel_resize(&window);
            return;
        }
        let committed = with_states(surface, |states| {
            states.data_map.get::<XdgToplevelSurfaceData>()
                .and_then(|data| data.lock().ok().and_then(|data| data.current_serial))
        });
        let pending = with_resize_state(surface, |resize| resize.committed(committed));
        let Some((edges, initial)) = pending else {
            return;
        };
        if !(edges.left || edges.top) {
            return;
        }
        let Some(current) = self.space.element_location(&window) else {
            return;
        };
        let location = anchored_origin(initial, edges, current, window.geometry().size);
        if location != current {
            self.space.map_element(window, location, false);
            self.sync_space();
        }
    }
}

#[cfg(test)]
#[path = "grabs/layer_pointer_tests.rs"]
mod layer_pointer_tests;

#[cfg(test)]
mod tests {
    #![allow(clippy::expect_used, clippy::unwrap_used)]

    use super::*;
    use crate::test_support::{TestClient, TestServer, TestWindow};
    use smithay::input::pointer::ClickGrab;
    use wayland_protocols::xdg::shell::client::xdg_toplevel::ResizeEdge;

    const LEFT: u32 = 0x110;

    #[test]
    fn move_cursor_override_restores_client_cursor_on_release_and_cancel() {
        use smithay::input::pointer::{CursorIcon, CursorImageStatus};
        for cancel in [false, true] {
            let mut server = TestServer::new();
            server.state.config.window_animation_ms = 0;
            let mut client = server.connect();
            let window = server.window(&mut client, 300, 200);
            server.state.space.map_element(window.window.clone(), (0, 0), false);
            let serial = server.pointer_press(&window.server_surface, LEFT);
            server.state.cursor_status = CursorImageStatus::Named(CursorIcon::Text);
            window.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
            server.roundtrip(&mut client);
            assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::Grabbing));
            assert_eq!(server.state.cursor_status, CursorImageStatus::Named(CursorIcon::Text));
            // A late client request must not replace the grab image.
            let seat = server.state.seat.clone();
            smithay::input::SeatHandler::cursor_image(&mut server.state, &seat, CursorImageStatus::Named(CursorIcon::Crosshair));
            assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::Grabbing));
            if cancel {
                let pointer = server.state.seat.get_pointer().unwrap();
                pointer.unset_grab(&mut server.state, 900.into(), 1);
            } else {
                server.pointer_release(LEFT);
            }
            assert_eq!(server.state.compositor_cursor_override, None);
            assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::Crosshair));
        }
    }

    #[test]
    fn resize_cursor_override_tracks_all_eight_edges_and_clears() {
        use smithay::input::pointer::{CursorIcon, CursorImageStatus};
        let directions = [
            (ResizeEdge::Top, CursorIcon::NResize), (ResizeEdge::Bottom, CursorIcon::SResize),
            (ResizeEdge::Left, CursorIcon::WResize), (ResizeEdge::Right, CursorIcon::EResize),
            (ResizeEdge::TopLeft, CursorIcon::NwResize), (ResizeEdge::TopRight, CursorIcon::NeResize),
            (ResizeEdge::BottomLeft, CursorIcon::SwResize), (ResizeEdge::BottomRight, CursorIcon::SeResize),
        ];
        for (edge, expected) in directions {
            for cancel in [false, true] {
                let mut server = TestServer::new();
                server.state.config.window_animation_ms = 0;
                let mut client = server.connect();
                let window = server.window(&mut client, 300, 200);
                server.state.space.map_element(window.window.clone(), (0, 0), false);
                let serial = server.pointer_press(&window.server_surface, LEFT);
                server.state.cursor_status = CursorImageStatus::Named(CursorIcon::Text);
                window.toplevel.resize(client.data.seat.as_ref().unwrap(), serial.into(), edge);
                server.roundtrip(&mut client);
                assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::Named(expected), "{edge:?}");
                if cancel {
                    server.state.seat.get_pointer().unwrap().unset_grab(&mut server.state, 900.into(), 1);
                } else {
                    server.pointer_release(LEFT);
                }
                assert_eq!(server.state.compositor_cursor_override, None);
                assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::Text));
            }
        }
    }

    #[test]
    fn lock_cursor_ignores_desktop_override() {
        use smithay::input::pointer::{CursorIcon, CursorImageStatus};
        let mut server = TestServer::new();
        server.state.cursor_status = CursorImageStatus::Named(CursorIcon::Text);
        server.state.compositor_cursor_override = Some(CursorIcon::Grabbing);
        server.state.lock = crate::state::LockState::Locked;
        assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::Text));
        server.state.cursor_status = CursorImageStatus::Hidden;
        assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::Hidden);
    }

    #[test]
    fn host_focus_loss_clears_move_cursor_without_committing_drag() {
        use smithay::input::pointer::{CursorIcon, CursorImageStatus};
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let serial = server.pointer_press(&window.server_surface, LEFT);
        window.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
        server.roundtrip(&mut client);
        assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::Grabbing));
        server.state.recover_host_input(&[], &[LEFT], 3);
        assert_eq!(server.state.compositor_cursor_override, None);
        assert!(server.state.drag_snap.is_none());
    }

    #[test]
    fn invalidated_resize_clears_cursor_while_draining_held_button() {
        use smithay::input::pointer::{CursorIcon, CursorImageStatus};
        let mut server = TestServer::new();
        let mut client = server.connect();
        let first = server.window(&mut client, 300, 200);
        let second = server.window(&mut client, 300, 200);
        server.state.activate_window(&first.window);
        begin_left_resize(&mut server, &mut client, &first);
        assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::WResize));
        server.state.activate_window(&second.window);
        server.state.refresh_interactive_grabs();
        assert_eq!(server.state.compositor_cursor_override, None);
        assert!(server.state.seat.get_pointer().unwrap().is_grabbed());
        server.pointer_release(LEFT);
        assert_eq!(server.state.compositor_cursor_override, None);
    }

    #[test]
    fn canceled_move_does_not_restore_hidden_client_cursor_on_empty_desktop() {
        use smithay::input::pointer::CursorImageStatus;
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let serial = server.pointer_press(&window.server_surface, LEFT);
        window.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
        server.roundtrip(&mut client);
        server.state.cursor_status = CursorImageStatus::Hidden;
        server.state.minimize(&window.window);
        server.pointer_motion((799.0, 599.0).into());
        server.pointer_release(LEFT);
        assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::default_named());
    }

    #[test]
    fn viewport_boundary_cursor_is_col_resize_and_clears_on_release_or_cancel() {
        use smithay::input::pointer::CursorImageStatus;
        for ending in 0..3 {
            let mut server = TestServer::new();
            let mut client = server.connect();
            let _first = server.window(&mut client, 240, 160);
            let second = server.window(&mut client, 240, 160);
            server.state.config.viewport_animation_ms = 0;
            server.state.toggle_viewport();
            server.state.refresh_auto_layout();
            server.roundtrip(&mut client);
            let tile = server.state.space.element_geometry(&second.window).unwrap();
            let point = (f64::from(tile.loc.x + 1), f64::from(tile.loc.y + 50)).into();
            let seat = server.state.seat.clone();
            let start = PointerGrabStartData { focus: None, button: LEFT, location: point };
            assert!(server.state.start_viewport_boundary_resize(&seat, &second.window, start, 800.into()));
            assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::ColResize));
            if ending == 2 {
                server.state.auto_layout_dirty = true;
                server.state.refresh_interactive_grabs();
                assert_eq!(server.state.compositor_cursor_override, None);
                server.state.auto_layout_dirty = false;
                let before = server.state.space.element_location(&second.window);
                server.pointer_motion(point + Point::from((80.0, 0.0)));
                assert_eq!(server.state.space.element_location(&second.window), before,
                    "an invalidated boundary grab cannot resume without its cursor");
                server.pointer_release(LEFT);
            } else if ending == 1 {
                seat.get_pointer().unwrap().unset_grab(&mut server.state, 900.into(), 1);
            } else {
                server.pointer_release(LEFT);
            }
            assert_eq!(server.state.compositor_cursor_override, None);
        }
    }

    #[test]
    fn strip_reorder_cursor_is_grabbing_and_clears_on_release_or_cancel() {
        use smithay::input::pointer::CursorImageStatus;
        for cancel in [false, true] {
            let mut server = TestServer::new();
            let mut client = server.connect();
            let _first = server.window(&mut client, 240, 160);
            let second = server.window(&mut client, 240, 160);
            server.state.config.strip_pointer_reorder = true;
            server.state.config.viewport_animation_ms = 0;
            server.state.toggle_strip();
            server.state.refresh_auto_layout();
            server.roundtrip(&mut client);
            let tile = server.state.space.element_geometry(&second.window).unwrap();
            let point = (f64::from(tile.loc.x + 50), f64::from(tile.loc.y + 50)).into();
            let seat = server.state.seat.clone();
            let start = PointerGrabStartData { focus: None, button: LEFT, location: point };
            assert!(server.state.start_strip_reorder(&seat, &second.window, start, 800.into()));
            assert_eq!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::Grabbing));
            if cancel {
                seat.get_pointer().unwrap().unset_grab(&mut server.state, 900.into(), 1);
            } else {
                server.pointer_release(LEFT);
            }
            assert_eq!(server.state.compositor_cursor_override, None);
        }
    }

    fn begin_left_resize(server: &mut TestServer, client: &mut TestClient, window: &TestWindow) {
        let serial = server.pointer_press(&window.server_surface, LEFT);
        window.toplevel.resize(client.data.seat.as_ref().unwrap(), serial.into(), ResizeEdge::Left);
        server.roundtrip(client);
        assert!(server.state.seat.get_pointer().unwrap().with_grab(|_, grab| grab.is::<ResizeGrab>()).unwrap_or(false));
    }

    #[test]
    fn dragging_a_snapped_window_preserves_grip_before_and_after_size_ack() {
        for ack in [false, true] {
            let mut server = TestServer::new();
            let mut client = server.connect();
            let w = server.window(&mut client, 300, 200);
            server.state.snap_window(&w.window, crate::wm::geometry::SnapSide::Left);
            server.roundtrip(&mut client);
            if ack {
                let size = client.latest_toplevel_size(&w.toplevel).unwrap();
                let buffer = server.buffer(&client, size.0, size.1);
                w.xdg.ack_configure(client.latest_configure(&w.xdg));
                w.xdg.set_window_geometry(0, 0, size.0, size.1);
                w.surface.attach(Some(&buffer), 0, 0);
                w.surface.commit();
                server.roundtrip(&mut client);
            }
            let serial = server.pointer_press(&w.server_surface, LEFT);
            w.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
            server.roundtrip(&mut client);
            // The rendered width is 300 before the snap commit, 400 after.
            let expected_x = if ack { 25 } else { 0 };
            assert_eq!(server.state.space.element_location(&w.window), Some((expected_x,52).into()));
            assert!(!server.state.is_snapped(&w.window));
            assert_eq!(client.latest_toplevel_size(&w.toplevel), Some((300,200)));
            server.pointer_motion((140.0,130.0).into());
            server.pointer_release(LEFT);
            assert_eq!(server.state.space.element_location(&w.window), Some((expected_x+40,82).into()));
            let buffer = server.buffer(&client, 300, 200);
            w.xdg.ack_configure(client.latest_configure(&w.xdg));
            w.xdg.set_window_geometry(0,0,300,200);
            w.surface.attach(Some(&buffer),0,0);
            w.surface.commit();
            server.roundtrip(&mut client);
            assert_eq!(server.state.space.element_geometry(&w.window).unwrap().size, (300,200).into());
            assert_eq!(server.state.space.element_location(&w.window), Some((expected_x+40,82).into()));
        }
    }

    #[test]
    fn dragging_maximized_window_uses_pointer_grip_not_window_center() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let w = server.window(&mut client, 300, 200);
        server.state.set_maximized(&w.window, true);
        server.roundtrip(&mut client);
        let size = client.latest_toplevel_size(&w.toplevel).unwrap();
        let buffer = server.buffer(&client, size.0, size.1);
        w.xdg.ack_configure(client.latest_configure(&w.xdg));
        w.xdg.set_window_geometry(0,0,size.0,size.1);
        w.surface.attach(Some(&buffer),0,0);
        w.surface.commit();
        server.roundtrip(&mut client);
        let serial = server.pointer_press(&w.server_surface, LEFT);
        w.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
        server.roundtrip(&mut client);
        assert_eq!(server.state.space.element_location(&w.window), Some((62,52).into()));
        assert!(server.state.can_move_floating(&w.window));
        server.pointer_release(LEFT);
        assert_eq!(client.latest_toplevel_size(&w.toplevel), Some((300,200)));
    }

    #[test]
    fn magnetic_move_aligns_visible_peer_and_releases_to_raw_pointer() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        server.state.config.window_magnet_distance = 12;
        let peer = server.window(&mut client, 200, 160);
        let moving = server.window(&mut client, 200, 160);
        server.state.space.map_element(peer.window.clone(), (400, 200), false);
        server.state.space.map_element(moving.window.clone(), (100, 200), false);
        let serial = server.pointer_press(&moving.server_surface, LEFT);
        moving.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
        server.roundtrip(&mut client);
        server.pointer_motion((194.0, 100.0).into());
        assert_eq!(server.state.space.element_location(&moving.window), Some((200, 200).into()));
        server.pointer_motion((185.0, 100.0).into());
        assert_eq!(server.state.space.element_location(&moving.window), Some((185, 200).into()));
        server.pointer_motion((194.0, 100.0).into());
        server.pointer_release(LEFT);
        assert_eq!(server.state.space.element_location(&moving.window), Some((200, 200).into()));
        assert!(!server.state.is_snapped(&moving.window));
        assert_eq!(server.state.space.element_geometry(&moving.window).unwrap().size, (200,160).into());
    }

    #[test]
    fn magnetic_move_yields_to_stationary_shift_zone_gap_on_release() {
        use smithay::backend::input::KeyState;
        let mut server = TestServer::new();
        let mut client = server.connect();
        server.state.config.window_magnet_distance = 12;
        server.state.config.drag_snap_zones = true;
        server.state.config.snap_zones.insert("corner".into(),
            crate::wm::geometry::SnapZone::new([0, 0, 1000, 1000]).unwrap());
        let peer = server.window(&mut client, 200, 160);
        let moving = server.window(&mut client, 200, 160);
        server.state.space.map_element(peer.window.clone(), (400, 200), false);
        server.state.space.map_element(moving.window.clone(), (100, 200), false);
        let serial = server.pointer_press(&moving.server_surface, LEFT);
        moving.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
        server.roundtrip(&mut client);
        server.pointer_motion((194.0, 100.0).into());
        assert_eq!(server.state.space.element_location(&moving.window), Some((200, 200).into()));
        server.state.on_key((42 + 8u32).into(), KeyState::Pressed, 0);
        assert!(server.state.drag_snap_candidate(&moving.window).is_none());
        server.pointer_release(LEFT);
        server.state.on_key((42 + 8u32).into(), KeyState::Released, 0);
        assert_eq!(server.state.space.element_location(&moving.window), Some((194, 200).into()));
        assert!(!server.state.is_snapped(&moving.window));
    }

    #[test]
    fn magnetic_move_ignores_minimized_and_other_workspace_peers() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        server.state.config.window_magnet_distance = 12;
        server.state.switch_workspace(2);
        let remote = server.window(&mut client, 200, 160);
        server.state.space.map_element(remote.window.clone(), (400, 200), false);
        server.state.switch_workspace(1);
        let hidden = server.window(&mut client, 200, 160);
        server.state.space.map_element(hidden.window.clone(), (400, 200), false);
        server.state.minimize(&hidden.window);
        let moving = server.window(&mut client, 200, 160);
        server.state.space.map_element(moving.window.clone(), (100, 200), false);
        let serial = server.pointer_press(&moving.server_surface, LEFT);
        moving.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
        server.roundtrip(&mut client);
        server.pointer_motion((194.0, 100.0).into());
        server.pointer_release(LEFT);
        assert_eq!(server.state.space.element_location(&moving.window), Some((194, 200).into()));
        assert!(server.state.stack.is_minimized(&hidden.window));
        assert!(server.state.space.element_location(&remote.window).is_none());
    }

    #[test]
    fn pointer_move_rejects_another_window_from_the_same_client() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let first = server.window(&mut client, 300, 200);
        let second = server.window(&mut client, 300, 200);
        // Keep the requested window focused so this specifically checks the
        // surface tree, independently from the keyboard-focus policy.
        server.state.activate_window(&first.window);
        let serial = server.pointer_press(&second.server_surface, LEFT);
        first.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
        server.roundtrip(&mut client);
        assert!(server.state.seat.get_pointer().unwrap().with_grab(|_, grab| grab.is::<ClickGrab<State>>()).unwrap_or(false));
        assert_eq!(server.state.focused_window(), Some(first.window));
    }

    #[test]
    fn pointer_move_accepts_a_subsurface_of_the_requested_toplevel() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let qh = client.queue.handle();
        let child = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
        let _subsurface = client.data.subcompositor.as_ref().unwrap().get_subsurface(&child, &window.surface, &qh, ());
        server.roundtrip(&mut client);
        let child = server.surface(&client, &child);
        let serial = server.pointer_press(&child, LEFT);
        window.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
        server.roundtrip(&mut client);
        assert!(server.state.seat.get_pointer().unwrap().with_grab(|_, grab| grab.is::<MoveGrab>()).unwrap_or(false));
    }

    #[test]
    fn pointer_move_serial_cannot_be_reused_for_a_second_explicit_grab() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let serial = server.pointer_press(&window.server_surface, LEFT);
        window.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
        server.roundtrip(&mut client);
        window.toplevel.resize(client.data.seat.as_ref().unwrap(), serial.into(), ResizeEdge::Left);
        server.roundtrip(&mut client);
        assert!(server.state.seat.get_pointer().unwrap().with_grab(|_, grab| grab.is::<MoveGrab>()).unwrap_or(false));
    }

    #[test]
    fn released_pointer_serial_cannot_start_a_window_grab() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let serial = server.pointer_press(&window.server_surface, LEFT);
        server.pointer_release(LEFT);
        window.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
        server.roundtrip(&mut client);
        assert!(!server.state.seat.get_pointer().unwrap().is_grabbed());
        assert_eq!(client.data.pointer_buttons.len(), 2);
    }

    #[test]
    fn compositor_move_rejects_an_unrelated_seat() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let mut seat = server.state.seat_state.new_seat("unrelated");
        let pointer = seat.add_pointer();
        server.state.start_move(&seat, window.window, PointerGrabStartData {
            focus: None, button: LEFT, location: (100.0, 100.0).into(),
        }, 100.into());
        assert!(!pointer.is_grabbed());
    }

    #[test]
    fn pointer_edge_drop_with_automatic_assist_does_not_reenter_the_grab_lock() {
        // A regression used to deadlock inside PointerGrab::button. Bound the
        // failure without making the rest of the protocol suite wait forever.
        let (done, result) = std::sync::mpsc::channel();
        let worker = std::thread::spawn(move || {
            let mut server = TestServer::new();
            let mut client = server.connect();
            let _candidate = server.window(&mut client, 300, 200);
            let moving = server.window(&mut client, 300, 200);
            server.state.config.auto_snap_assist = true;
            server.state.config.drag_snap = true;
            let serial = server.pointer_press(&moving.server_surface, LEFT);
            moving.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
            server.roundtrip(&mut client);
            server.pointer_motion((0.0, 300.0).into());
            server.pointer_release(LEFT);
            assert!(server.state.is_snapped(&moving.window));
            assert!(!server.state.seat.get_pointer().unwrap().is_grabbed());
            server.pump();
            assert!(server.state.snap_assist_preview().is_some());
            done.send(()).unwrap();
        });
        assert_eq!(result.recv_timeout(std::time::Duration::from_secs(10)), Ok(()),
            "automatic Snap Assist must complete after the pointer grab lock is released");
        worker.join().unwrap();
    }

    #[test]
    fn queued_automatic_assist_does_not_open_for_a_different_snapped_focus() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let _candidate = server.window(&mut client, 300, 200);
        let peer = server.window(&mut client, 300, 200);
        server.state.snap_window(&peer.window, crate::wm::geometry::SnapSide::Right);
        let moving = server.window(&mut client, 300, 200);
        server.state.config.auto_snap_assist = true;
        server.state.snap_window(&moving.window, crate::wm::geometry::SnapSide::Left);
        server.state.activate_window(&peer.window);
        server.pump();
        assert!(server.state.snap_assist_preview().is_none());
    }

    #[test]
    fn queued_automatic_assist_does_not_advance_an_explicit_selection() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let first = server.window(&mut client, 240, 160);
        let second = server.window(&mut client, 260, 180);
        server.state.space.map_element(first.window, (430, 40), false);
        server.state.space.map_element(second.window, (440, 260), false);
        let anchor = server.window(&mut client, 300, 200);
        server.state.config.auto_snap_assist = true;
        server.state.snap_window(&anchor.window, crate::wm::geometry::SnapSide::Left);
        server.state.next_snap_assist();
        let selected = server.state.snap_assist_preview();
        assert!(selected.is_some());
        server.pump();
        assert_eq!(server.state.snap_assist_preview(), selected,
            "an automatic callback must not advance the user's active chooser");
    }

    #[test]
    fn left_resize_waits_for_the_final_configure_commit() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let original = server.state.space.element_geometry(&window.window).unwrap();
        begin_left_resize(&mut server, &mut client, &window);
        server.pointer_motion((150.0, 100.0).into());
        server.roundtrip(&mut client);
        server.pointer_release(LEFT);
        server.roundtrip(&mut client);
        let final_serial = client.latest_configure(&window.xdg);

        // An ordinary old-size commit after release must not consume the
        // pending final anchor. No final configure has been acknowledged yet.
        window.surface.attach(Some(&window.buffer), 0, 0);
        window.surface.commit();
        server.roundtrip(&mut client);
        let buffer = server.buffer(&client, 250, 200);
        window.xdg.ack_configure(final_serial);
        window.xdg.set_window_geometry(0, 0, 250, 200);
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.commit();
        server.roundtrip(&mut client);

        let final_geometry = server.state.space.element_geometry(&window.window).unwrap();
        assert_eq!(final_geometry.loc.x, original.loc.x + 50);
        assert_eq!(final_geometry.loc.x + final_geometry.size.w, original.loc.x + original.size.w);

        // Later autonomous size changes must not be anchored to the old drag.
        let later = server.buffer(&client, 240, 200);
        window.xdg.set_window_geometry(0, 0, 240, 200);
        window.surface.attach(Some(&later), 0, 0);
        window.surface.commit();
        server.roundtrip(&mut client);
        assert_eq!(server.state.space.element_location(&window.window).unwrap().x, original.loc.x + 50);
    }

    #[test]
    fn resize_is_canceled_when_the_window_is_minimized() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        begin_left_resize(&mut server, &mut client, &window);
        server.state.minimize(&window.window);
        server.state.refresh();
        assert!(!window.window.toplevel().unwrap().with_pending_state(|state| state.states.contains(xdg_toplevel::State::Resizing)));
        let after_cancel = window.window.toplevel().unwrap().with_pending_state(|state| state.size);
        server.pointer_motion((200.0, 100.0).into());
        server.pointer_release(LEFT);
        assert_eq!(window.window.toplevel().unwrap().with_pending_state(|state| state.size), after_cancel);
        assert!(server.state.space.element_location(&window.window).is_none());
    }

    #[test]
    fn resize_is_canceled_when_another_window_takes_focus() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let first = server.window(&mut client, 300, 200);
        begin_left_resize(&mut server, &mut client, &first);
        let second = server.window(&mut client, 250, 160);
        server.state.refresh();
        assert_eq!(server.state.focused_window(), Some(second.window));
        assert!(!first.window.toplevel().unwrap().with_pending_state(|state| state.states.contains(xdg_toplevel::State::Resizing)));
    }

    #[test]
    fn resize_cancellation_preserves_a_new_maximize_request() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        begin_left_resize(&mut server, &mut client, &window);
        server.state.set_maximized(&window.window, true);
        server.state.refresh();
        server.pointer_motion((200.0, 100.0).into());
        server.pointer_release(LEFT);
        let pending = window.window.toplevel().unwrap().with_pending_state(|state| state.clone());
        assert!(pending.states.contains(xdg_toplevel::State::Maximized));
        assert!(!pending.states.contains(xdg_toplevel::State::Resizing));
        assert_eq!(pending.size, Some(server.state.usable_area().size));
    }

    #[test]
    fn resize_release_after_minimize_does_not_restore_stale_pointer_focus() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        begin_left_resize(&mut server, &mut client, &window);
        server.state.minimize(&window.window);
        server.state.refresh();
        server.pointer_release(LEFT);
        assert!(server.state.seat.get_pointer().unwrap().current_focus().is_none());
    }

    #[test]
    fn move_release_after_minimize_does_not_restore_stale_pointer_focus() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let serial = server.pointer_press(&window.server_surface, LEFT);
        window.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
        server.roundtrip(&mut client);
        server.state.minimize(&window.window);
        server.state.refresh();
        server.pointer_release(LEFT);
        assert!(server.state.seat.get_pointer().unwrap().current_focus().is_none());
    }

    #[test]
    fn final_resize_ack_with_an_empty_commit_accepts_the_current_geometry() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let original = server.state.space.element_location(&window.window).unwrap();
        begin_left_resize(&mut server, &mut client, &window);
        server.pointer_motion((150.0, 100.0).into());
        server.pointer_release(LEFT);
        server.roundtrip(&mut client);
        window.xdg.ack_configure(client.latest_configure(&window.xdg));
        window.surface.commit();
        server.roundtrip(&mut client);

        // xdg state takes effect on wl_surface.commit, including commits that
        // reuse the current buffer. This later size change is not the drag's
        // response and must not inherit its old opposite-edge anchor.
        let later = server.buffer(&client, 250, 200);
        window.xdg.set_window_geometry(0, 0, 250, 200);
        window.surface.attach(Some(&later), 0, 0);
        window.surface.commit();
        server.roundtrip(&mut client);
        assert_eq!(server.state.space.element_location(&window.window), Some(original));
    }

    #[test]
    fn maximize_then_restore_cancels_a_waiting_resize_anchor_before_any_commit() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let original = server.state.space.element_location(&window.window).unwrap();
        begin_left_resize(&mut server, &mut client, &window);
        server.pointer_motion((150.0, 100.0).into());
        server.pointer_release(LEFT);
        server.state.set_maximized(&window.window, true);
        server.state.set_maximized(&window.window, false);
        server.roundtrip(&mut client);
        let buffer = server.buffer(&client, 250, 200);
        window.xdg.ack_configure(client.latest_configure(&window.xdg));
        window.xdg.set_window_geometry(0, 0, 250, 200);
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.commit();
        server.roundtrip(&mut client);
        assert_eq!(server.state.space.element_location(&window.window), Some(original));
    }

    #[test]
    fn a_new_move_cancels_the_previous_resize_anchor() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let original = server.state.space.element_location(&window.window).unwrap();
        begin_left_resize(&mut server, &mut client, &window);
        server.pointer_motion((150.0, 100.0).into());
        server.pointer_release(LEFT);
        server.roundtrip(&mut client);
        let serial = server.pointer_press(&window.server_surface, LEFT);
        window.toplevel._move(client.data.seat.as_ref().unwrap(), serial.into());
        server.roundtrip(&mut client);
        server.pointer_motion((180.0, 100.0).into());
        server.pointer_release(LEFT);
        let buffer = server.buffer(&client, 250, 200);
        window.xdg.ack_configure(client.latest_configure(&window.xdg));
        window.xdg.set_window_geometry(0, 0, 250, 200);
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.commit();
        server.roundtrip(&mut client);
        assert_eq!(server.state.space.element_location(&window.window), Some((original.x + 80, original.y).into()));
    }

    #[test]
    fn leaving_a_workspace_cancels_the_pending_final_resize() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let original = server.state.space.element_location(&window.window).unwrap();
        begin_left_resize(&mut server, &mut client, &window);
        server.pointer_motion((150.0, 100.0).into());
        server.pointer_release(LEFT);
        assert!(server.state.switch_workspace(2));
        assert!(server.state.switch_workspace(1));
        server.roundtrip(&mut client);
        let buffer = server.buffer(&client, 250, 200);
        window.xdg.ack_configure(client.latest_configure(&window.xdg));
        window.xdg.set_window_geometry(0, 0, 250, 200);
        window.surface.attach(Some(&buffer), 0, 0);
        window.surface.commit();
        server.roundtrip(&mut client);
        assert_eq!(server.state.space.element_location(&window.window), Some(original));
    }

    #[test]
    fn final_resize_anchor_survives_older_commits_across_serial_wrap() {
        let initial = Rectangle::new((30, 40).into(), (300, 200).into());
        let edges = Edges { left: true, ..Edges::default() };
        let mut progress = ResizeState::WaitingForLastCommit {
            edges, initial, started: (u32::MAX - 2).into(), finished: 2.into(),
        };
        assert_eq!(progress.committed(Some((u32::MAX - 3).into())), None);
        assert_eq!(progress.committed(Some(u32::MAX.into())), Some((edges, initial)));
        assert_eq!(progress.committed(None), None);
        assert_eq!(progress.committed(Some(2.into())), Some((edges, initial)));
        assert_eq!(progress.committed(Some(3.into())), None);
    }

    #[test]
    fn a_newer_configure_commit_also_finishes_the_resize_anchor() {
        let initial = Rectangle::new((30, 40).into(), (300, 200).into());
        let edges = Edges { top: true, ..Edges::default() };
        let mut progress = ResizeState::WaitingForLastCommit {
            edges, initial, started: 10.into(), finished: 20.into(),
        };
        assert_eq!(progress.committed(Some(21.into())), Some((edges, initial)));
        assert_eq!(progress.committed(Some(21.into())), None);
    }
}
