// SPDX-License-Identifier: GPL-3.0-or-later
//! Interactive move and resize pointer grabs.
//
// Adapted from Smithay's smallvil `grabs/move_grab.rs` and
// `grabs/resize_grab.rs` (MIT); geometry maths moved to `wm::geometry`. See
// PROVENANCE.md.

use std::cell::RefCell;

use smithay::{
    desktop::Window,
    input::{
        pointer::{
            AxisFrame, ButtonEvent, Focus, GestureHoldBeginEvent, GestureHoldEndEvent,
            GesturePinchBeginEvent, GesturePinchEndEvent, GesturePinchUpdateEvent,
            GestureSwipeBeginEvent, GestureSwipeEndEvent, GestureSwipeUpdateEvent,
            GrabStartData as PointerGrabStartData, MotionEvent, PointerGrab, PointerInnerHandle,
            RelativeMotionEvent,
        },
        Seat,
    },
    reexports::{
        wayland_protocols::xdg::shell::server::xdg_toplevel,
        wayland_server::{protocol::wl_surface::WlSurface, Resource},
    },
    utils::{Logical, Point, Rectangle, Serial},
    wayland::{compositor::with_states, seat::WaylandFocus},
};

use crate::{
    shell::window_size_limits,
    state::State,
    wm::geometry::{anchored_origin, keep_reachable, resize_rect, Edges, SizeLimits},
};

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

/// Start data for a client-requested move/resize, if `serial` belongs to a
/// pointer button press on one of the requesting client's surfaces.
pub fn client_grab_start(
    seat: &Seat<State>,
    surface: &WlSurface,
    serial: Serial,
) -> Option<PointerGrabStartData<State>> {
    let pointer = seat.get_pointer()?;
    if !pointer.has_grab(serial) {
        return None;
    }
    let start = pointer.grab_start_data()?;
    let (focus, _) = start.focus.as_ref()?;
    focus.id().same_client_as(&surface.id()).then_some(start)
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
    // Retain the pre-drag floating size even before a restore configure is acked.
    original: Rectangle<i32, Logical>,
    canceled: bool,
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
        if self.canceled || !state.can_move_floating(&self.window)
            || !state.drag_snap.as_ref().is_some_and(|drag| drag.window == self.window)
        {
            self.canceled = true;
            state.clear_drag_snap();
            return;
        }
        if let Some(drag) = &mut state.drag_snap {
            drag.pointer = event.location;
        }
        let delta = event.location - self.start.location;
        let wanted = (self.initial_location.to_f64() + delta).to_i32_round();
        let location = keep_reachable(wanted, self.original.size, state.usable_area());
        state.space.map_element(self.window.clone(), location, true);
        state.needs_redraw = true;
    }

    fn button(&mut self, state: &mut State, handle: &mut PointerInnerHandle<'_, State>, event: &ButtonEvent) {
        handle.button(state, event);
        if handle.current_pressed().is_empty() {
            let target = if self.canceled {
                None
            } else {
                state.drag_snap_candidate(&self.window).map(|(side, _)| side)
            };
            let window = self.window.clone();
            let original = self.original;
            // Finish the grab first; no snap on cancellation or an intermediate
            // button release. The normal motion path remains floating.
            state.clear_drag_snap();
            handle.unset_grab(self, state, event.serial, event.time, true);
            if let Some(side) = target {
                state.snap_window_from_drag(&window, side, original);
            }
        }
    }

    fn start_data(&self) -> &PointerGrabStartData<State> {
        &self.start
    }

    fn unset(&mut self, state: &mut State) {
        state.clear_drag_snap();
    }

    forward_pointer_grab_methods!();
}

/// Dedicated compositor-owned boundary resize. No client receives the
/// consumed button or pointer motion during the grab.
struct ViewportBoundaryGrab {
    start: PointerGrabStartData<State>,
    drag: crate::shell::ViewportBoundaryDrag,
    canceled: bool,
}

impl PointerGrab<State> for ViewportBoundaryGrab {
    fn motion(&mut self, state: &mut State, handle: &mut PointerInnerHandle<'_, State>, _focus: Option<(WlSurface, Point<f64, Logical>)>, event: &MotionEvent) {
        handle.motion(state, None, event);
        if !self.canceled {
            self.canceled = !state.update_viewport_boundary_drag(&mut self.drag, event.location.x - self.start.location.x);
        }
    }

    fn button(&mut self, state: &mut State, handle: &mut PointerInnerHandle<'_, State>, event: &ButtonEvent) {
        handle.button(state, event);
        if handle.current_pressed().is_empty() {
            handle.unset_grab(self, state, event.serial, event.time, true);
        }
    }

    fn start_data(&self) -> &PointerGrabStartData<State> { &self.start }
    fn unset(&mut self, _state: &mut State) {}
    forward_pointer_grab_methods!();
}

/// Reorder preview is held in State so the frame loop can scroll while
/// the pointer is stationary at a screen edge.
struct StripReorderGrab {
    start: PointerGrabStartData<State>,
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
            handle.unset_grab(self, state, event.serial, event.time, true);
        }
    }

    fn start_data(&self) -> &PointerGrabStartData<State> { &self.start }
    fn unset(&mut self, state: &mut State) { state.cancel_strip_reorder(); }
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
    },
    WaitingForLastCommit {
        edges: Edges,
        initial: Rectangle<i32, Logical>,
    },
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
}

impl ResizeGrab {
    fn limits(&self) -> SizeLimits {
        window_size_limits(&self.window)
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
        let delta = event.location - self.start.location;
        self.last = resize_rect(self.initial, self.edges, delta, self.limits());
        if let Some(toplevel) = self.window.toplevel() {
            toplevel.with_pending_state(|pending| {
                pending.states.set(xdg_toplevel::State::Resizing);
                pending.size = Some(self.last.size);
            });
            toplevel.send_pending_configure();
        }
    }

    fn button(&mut self, state: &mut State, handle: &mut PointerInnerHandle<'_, State>, event: &ButtonEvent) {
        handle.button(state, event);
        if !handle.current_pressed().is_empty() {
            return;
        }
        handle.unset_grab(self, state, event.serial, event.time, true);
        if let Some(toplevel) = self.window.toplevel() {
            toplevel.with_pending_state(|pending| {
                pending.states.unset(xdg_toplevel::State::Resizing);
                pending.size = Some(self.last.size);
            });
            toplevel.send_pending_configure();
            let (edges, initial) = (self.edges, self.initial);
            with_resize_state(toplevel.wl_surface(), |resize| {
                *resize = ResizeState::WaitingForLastCommit { edges, initial };
            });
        }
    }

    fn start_data(&self) -> &PointerGrabStartData<State> {
        &self.start
    }

    fn unset(&mut self, _state: &mut State) {}

    forward_pointer_grab_methods!();
}


pub(crate) fn clear_resize_tracking(window: &Window) {
    if let Some(surface) = window.wl_surface() {
        with_resize_state(&surface, |resize| *resize = ResizeState::Idle);
    }
}

impl State {
    pub(crate) fn start_strip_reorder(&mut self, seat: &Seat<State>, window: &Window, start: PointerGrabStartData<State>, serial: Serial) -> bool {
        let Some(pointer) = seat.get_pointer() else { return false; };
        if !self.begin_strip_reorder(window, start.location) { return false; }
        pointer.set_grab(self, StripReorderGrab { start }, serial, Focus::Clear);
        true
    }

    pub(crate) fn start_viewport_boundary_resize(&mut self, seat: &Seat<State>, window: &Window, start: PointerGrabStartData<State>, serial: Serial) -> bool {
        let Some(pointer) = seat.get_pointer() else { return false; };
        let Some(drag) = self.viewport_boundary_drag(window, start.location) else { return false; };
        pointer.set_grab(self, ViewportBoundaryGrab { start, drag, canceled: false }, serial, Focus::Clear);
        true
    }

    pub fn start_move(
        &mut self,
        seat: &Seat<State>,
        window: Window,
        start: PointerGrabStartData<State>,
        serial: Serial,
    ) {
        let Some(pointer) = seat.get_pointer() else {
            return;
        };
        // A delayed client move request must not remap a hidden window,
        // including one that was maximized before show-desktop.
        if self.lock.is_locked() || !self.stack.contains(&window)
            || crate::shell::is_offscreen_tile(&window)
            || self.stack.is_minimized(&window)
            || self.space.element_location(&window).is_none()
            || window.toplevel().is_some_and(|toplevel| toplevel.with_pending_state(|s| s.states.contains(xdg_toplevel::State::Fullscreen)))
        {
            return;
        }
        let Some(original) = self.floating_drag_geometry(&window) else {
            return;
        };
        let was_snapped = self.is_snapped(&window);
        self.disable_auto_layout();
        clear_resize_tracking(&window);
        if was_snapped {
            self.unsnap_window(&window);
            let width = original.size.w;
            let usable = self.usable_area();
            let location = Point::from((start.location.x as i32 - width / 2, usable.loc.y));
            self.space.map_element(window.clone(), location, true);
        } else if window
            .toplevel()
            .is_some_and(|toplevel| toplevel.with_pending_state(|s| s.states.contains(xdg_toplevel::State::Maximized)))
        {
            // Dragging a maximized window restores it under the pointer.
            self.set_maximized(&window, false);
            let width = original.size.w;
            let usable = self.usable_area();
            let location = Point::from((start.location.x as i32 - width / 2, usable.loc.y));
            self.space.map_element(window.clone(), location, true);
        }
        let Some(initial_location) = self.space.element_location(&window) else {
            return;
        };
        self.activate_window(&window);
        let drag = DragSnap {
            window: window.clone(),
            start: start.location,
            pointer: start.location,
        };
        let grab = MoveGrab {
            start,
            window,
            initial_location,
            original,
            canceled: false,
        };
        pointer.set_grab(self, grab, serial, Focus::Clear);
        self.drag_snap = Some(drag);
    }

    pub fn start_resize(&mut self, seat: &Seat<State>, request: ResizeStart, serial: Serial) {
        let ResizeStart { window, edges, start } = request;
        let Some(pointer) = seat.get_pointer() else {
            return;
        };
        let Some(toplevel) = window.toplevel() else {
            return;
        };
        let fixed = toplevel.with_pending_state(|state| {
            state.states.contains(xdg_toplevel::State::Maximized)
                || state.states.contains(xdg_toplevel::State::Fullscreen)
        });
        if fixed || self.is_snapped(&window) || edges.is_empty() {
            return;
        }
        let Some(location) = self.space.element_location(&window) else {
            return;
        };
        self.disable_auto_layout();
        let initial = Rectangle::new(location, window.geometry().size);
        toplevel.with_pending_state(|state| state.states.set(xdg_toplevel::State::Resizing));
        toplevel.send_pending_configure();
        with_resize_state(toplevel.wl_surface(), |resize| {
            *resize = ResizeState::Resizing { edges, initial };
        });
        self.activate_window(&window);
        let grab = ResizeGrab {
            start,
            window,
            edges,
            initial,
            last: initial,
        };
        pointer.set_grab(self, grab, serial, Focus::Clear);
    }

    /// Keeps the opposite edge fixed when a top/left resize is committed.
    pub fn handle_resize_commit(&mut self, surface: &WlSurface) {
        let Some(window) = self
            .stack
            .visible_bottom_to_top()
            .find(|window| window.wl_surface().as_deref() == Some(surface))
            .cloned()
        else {
            return;
        };
        let pending = with_resize_state(surface, |resize| match *resize {
            ResizeState::Resizing { edges, initial } => Some((edges, initial)),
            ResizeState::WaitingForLastCommit { edges, initial } => {
                *resize = ResizeState::Idle;
                Some((edges, initial))
            }
            ResizeState::Idle => None,
        });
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
        }
    }
}
