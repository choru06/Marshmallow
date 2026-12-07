// SPDX-License-Identifier: GPL-3.0-or-later
//! Interactive move and resize pointer grabs.
//
// Adapted from Smithay's smallvil `grabs/move_grab.rs` and
// `grabs/resize_grab.rs` (MIT); geometry maths moved to `wm::geometry`. See
// PROVENANCE.md.

use std::cell::RefCell;

use smithay::{
    backend::input::TouchSlot,
    desktop::Window,
    input::{
        pointer::{
            AxisFrame, ButtonEvent, Focus, GestureHoldBeginEvent, GestureHoldEndEvent,
            GesturePinchBeginEvent, GesturePinchEndEvent, GesturePinchUpdateEvent,
            GestureSwipeBeginEvent, GestureSwipeEndEvent, GestureSwipeUpdateEvent,
            GrabStartData as PointerGrabStartData, MotionEvent, PointerGrab, PointerInnerHandle,
            RelativeMotionEvent,
        },
        touch::{GrabStartData as TouchGrabStartData, MotionEvent as TouchMotionEvent, TouchDownGrab},
        Seat,
    },
    reexports::{
        wayland_protocols::xdg::shell::server::xdg_toplevel,
        wayland_server::{protocol::wl_surface::WlSurface, Resource},
    },
    utils::{Logical, Point, Rectangle, Serial},
    wayland::{compositor::{get_parent, with_states}, seat::WaylandFocus},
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
    /// Shared floating restore and placement for mouse and touch moves.
    fn prepare_window_move(
        &mut self,
        window: &Window,
        contact: Point<f64, Logical>,
    ) -> Option<(Point<i32, Logical>, Rectangle<i32, Logical>)> {
        // A delayed client move request must not remap a hidden window,
        // including one that was maximized before show-desktop.
        if self.lock.is_locked() || !self.stack.contains(window)
            || self.stack.is_minimized(window)
            || self.space.element_location(window).is_none()
            || window.toplevel().is_some_and(|toplevel| toplevel.with_pending_state(|s| s.states.contains(xdg_toplevel::State::Fullscreen)))
        {
            return None;
        }
        let Some(original) = self.floating_drag_geometry(window) else {
            return None;
        };
        clear_resize_tracking(window);
        if self.is_snapped(window) {
            self.unsnap_window(window);
            let width = original.size.w;
            let usable = self.usable_area();
            let location = Point::from((contact.x as i32 - width / 2, usable.loc.y));
            self.space.map_element(window.clone(), location, true);
        } else if window
            .toplevel()
            .is_some_and(|toplevel| toplevel.with_pending_state(|s| s.states.contains(xdg_toplevel::State::Maximized)))
        {
            // Dragging a maximized window restores it under the pointer.
            self.set_maximized(window, false);
            let width = original.size.w;
            let usable = self.usable_area();
            let location = Point::from((contact.x as i32 - width / 2, usable.loc.y));
            self.space.map_element(window.clone(), location, true);
        }
        let Some(initial_location) = self.space.element_location(window) else {
            return None;
        };
        self.activate_window(window);
        Some((initial_location, original))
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
        if self.touch_window.is_some() {
            return;
        }
        let Some((initial_location, original)) = self.prepare_window_move(&window, start.location) else {
            return;
        };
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
        if self.touch_window.is_some() {
            return;
        }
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

/// A client-authorized touch window operation; only its initiating contact
/// can move the window. Other contacts are drained by the input router.
pub struct TouchWindowGrab {
    window: Window,
    slot: TouchSlot,
    start: Point<f64, Logical>,
    kind: TouchWindowKind,
}

enum TouchWindowKind {
    Move {
        initial_location: Point<i32, Logical>,
        original: Rectangle<i32, Logical>,
    },
    Resize {
        edges: Edges,
        initial: Rectangle<i32, Logical>,
        last: Rectangle<i32, Logical>,
    },
}

impl State {
    fn client_touch_start(
        &self,
        seat: &Seat<State>,
        surface: &WlSurface,
        serial: Serial,
    ) -> Option<TouchGrabStartData<State>> {
        if self.lock.is_locked() || seat != &self.seat || self.touch_window.is_some()
            || seat.get_pointer().is_some_and(|pointer| pointer.is_grabbed())
            || seat.get_keyboard().is_some_and(|keyboard| keyboard.is_grabbed())
        {
            return None;
        }
        let touch = seat.get_touch()?;
        // Never replace a DnD or other explicit grab, or reuse a stale serial.
        if !touch.with_grab(|grab_serial, grab| {
            grab_serial == serial && grab.is::<TouchDownGrab<State>>()
        }).unwrap_or(false) {
            return None;
        }
        let start = touch.grab_start_data()?;
        let (focus, _) = start.focus.as_ref()?;
        if !focus.id().same_client_as(&surface.id())
            || !self.touch_contacts.single(start.slot, serial)
        {
            return None;
        }
        // The original contact must belong to this toplevel's surface tree,
        // not merely to another window of the same Wayland client.
        let mut root = focus.clone();
        while let Some(parent) = get_parent(&root) {
            root = parent;
        }
        (root == *surface).then_some(start)
    }

    pub fn start_touch_window(
        &mut self,
        seat: &Seat<State>,
        window: Window,
        serial: Serial,
        edges: Option<Edges>,
    ) {
        let Some(toplevel) = window.toplevel() else { return; };
        let Some(start) = self.client_touch_start(seat, toplevel.wl_surface(), serial) else {
            return;
        };
        // Only the currently focused visible window may take over the stream.
        if self.focused_window().as_ref() != Some(&window) {
            return;
        }
        let kind = if let Some(edges) = edges {
            if edges.is_empty() || !self.can_move_floating(&window) {
                return;
            }
            let Some(location) = self.space.element_location(&window) else { return; };
            let initial = Rectangle::new(location, window.geometry().size);
            toplevel.with_pending_state(|pending| {
                pending.states.set(xdg_toplevel::State::Resizing);
            });
            toplevel.send_pending_configure();
            with_resize_state(toplevel.wl_surface(), |resize| {
                *resize = ResizeState::Resizing { edges, initial };
            });
            TouchWindowKind::Resize { edges, initial, last: initial }
        } else {
            let Some((initial_location, original)) = self.prepare_window_move(&window, start.location) else {
                return;
            };
            if !self.can_move_floating(&window) || self.focused_window().as_ref() != Some(&window) {
                return;
            }
            self.drag_snap = Some(DragSnap {
                window: window.clone(),
                start: start.location,
                pointer: start.location,
            });
            TouchWindowKind::Move { initial_location, original }
        };
        // Cancel the client's implicit touch stream exactly once. From now on
        // physical slots are consumed by the compositor until all are lifted.
        self.cancel_client_touch_stream();
        self.touch_contacts.suppress();
        self.touch_window = Some(TouchWindowGrab {
            window,
            slot: start.slot,
            start: start.location,
            kind,
        });
        self.needs_redraw = true;
    }

    pub fn touch_window_motion(&mut self, slot: TouchSlot, location: Point<f64, Logical>) {
        let Some(mut grab) = self.touch_window.take() else { return; };
        if !self.can_move_floating(&grab.window) || self.focused_window().as_ref() != Some(&grab.window) {
            self.touch_window = Some(grab);
            self.finish_touch_window(false);
            return;
        }
        if grab.slot == slot && location.x.is_finite() && location.y.is_finite() {
            let delta = location - grab.start;
            match &mut grab.kind {
                TouchWindowKind::Move { initial_location, original } => {
                    if let Some(drag) = &mut self.drag_snap {
                        drag.pointer = location;
                        let wanted = (initial_location.to_f64() + delta).to_i32_round();
                        let position = keep_reachable(wanted, original.size, self.usable_area());
                        self.space.map_element(grab.window.clone(), position, true);
                        self.needs_redraw = true;
                    } else {
                        // A lifecycle change invalidated the drag and its preview.
                        return;
                    }
                }
                TouchWindowKind::Resize { edges, initial, last } => {
                    let next = resize_rect(*initial, *edges, delta, window_size_limits(&grab.window));
                    if next != *last {
                        *last = next;
                        if let Some(toplevel) = grab.window.toplevel() {
                            toplevel.with_pending_state(|pending| {
                                pending.states.set(xdg_toplevel::State::Resizing);
                                pending.size = Some(last.size);
                            });
                            toplevel.send_pending_configure();
                        }
                    }
                }
            }
        }
        self.touch_window = Some(grab);
    }

    pub fn touch_window_up(&mut self, slot: TouchSlot) {
        if self.touch_window.as_ref().is_some_and(|grab| grab.slot == slot) {
            self.finish_touch_window(true);
        }
    }

    fn finish_touch_window(&mut self, dropped: bool) {
        let Some(grab) = self.touch_window.take() else { return; };
        match grab.kind {
            TouchWindowKind::Move { original, .. } => {
                let target = dropped.then(|| self.drag_snap_candidate(&grab.window)).flatten();
                self.clear_drag_snap();
                if let Some((side, _)) = target {
                    self.snap_window_from_drag(&grab.window, side, original);
                }
            }
            TouchWindowKind::Resize { edges, initial, last } => {
                if let Some(toplevel) = grab.window.toplevel() {
                    if toplevel.wl_surface().is_alive() {
                        let floating = self.can_move_floating(&grab.window);
                        toplevel.with_pending_state(|pending| {
                            pending.states.unset(xdg_toplevel::State::Resizing);
                            if floating {
                                pending.size = Some(last.size);
                            }
                        });
                        toplevel.send_pending_configure();
                        with_resize_state(toplevel.wl_surface(), |resize| {
                            *resize = if floating {
                                ResizeState::WaitingForLastCommit { edges, initial }
                            } else {
                                ResizeState::Idle
                            };
                        });
                    }
                }
            }
        }
        self.needs_redraw = true;
    }

    pub fn cancel_touch_window_for(&mut self, window: &Window) {
        if self.touch_window.as_ref().is_some_and(|grab| &grab.window == window) {
            self.finish_touch_window(false);
            // The caller is changing this window's placement or lifetime.
            clear_resize_tracking(window);
        }
    }

    pub fn cancel_touch_window_if_unfocused(&mut self) {
        if self.touch_window.as_ref().is_some_and(|grab| {
            self.focused_window().as_ref() != Some(&grab.window)
        }) {
            self.finish_touch_window(false);
        }
    }

    fn cancel_client_touch_stream(&mut self) {
        let Some(touch) = self.seat.get_touch() else { return; };
        if self.touch_contacts.blocked() {
            return;
        }
        // Smithay 0.7 TouchInternal::cancel skips slots whose last event was
        // already framed. Queue one stationary motion at each real last
        // position before cancelling an implicit grab, so the cancel reaches
        // the client even after a frame. Do not synthesize a release or frame:
        // the cancel invalidates this pending batch.
        if touch.with_grab(|_, grab| grab.is::<TouchDownGrab<State>>()).unwrap_or(false) {
            let samples: Vec<_> = self.touch_contacts.samples().collect();
            for (slot, (location, time)) in samples {
                touch.motion(self, None, &TouchMotionEvent { slot, location, time });
            }
        }
        touch.cancel(self);
    }

    /// At lock/unlock, drain held contacts; on device/host cancellation, the
    /// physical sequence ended and its slots can be reused immediately.
    pub fn cancel_touch_contacts(&mut self, reset: bool) {
        self.finish_touch_window(false);
        self.cancel_client_touch_stream();
        if reset {
            self.touch_contacts.reset();
        } else {
            self.touch_contacts.suppress();
        }
    }
}
