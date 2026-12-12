// SPDX-License-Identifier: GPL-3.0-or-later
//! Touch ownership for client-initiated move/resize. Geometry and configure
//! tracking are shared with pointer grabs; only the initiating contact drives it.

use smithay::input::touch::{
    DownEvent, GrabStartData, MotionEvent, OrientationEvent, ShapeEvent, TouchDownGrab, TouchGrab,
    TouchInnerHandle, UpEvent,
};

use super::{
    cancel_resize, get_parent, Edges, Logical, MoveGrab, Point, PointerGrabStartData, ResizeGrab,
    Seat, Serial, State, Window, WlSurface,
};

pub(crate) fn client_touch_grab_start(
    state: &State,
    seat: &Seat<State>,
    surface: &WlSurface,
    serial: Serial,
) -> Option<GrabStartData<State>> {
    let touch = seat.get_touch()?;
    let start = touch.with_grab(|grab_serial, grab| {
        (grab_serial == serial && grab.is::<TouchDownGrab<State>>())
            .then(|| grab.start_data().clone())
    })??;
    // Smithay retains the first Down serial while any finger remains down.
    // A reused slot is a new contact and cannot revive that serial.
    if !state.touch_input.is_single_contact(start.slot, serial) {
        return None;
    }
    let (focus, _) = start.focus.as_ref()?;
    let mut root = focus.clone();
    while let Some(parent) = get_parent(&root) {
        root = parent;
    }
    (root == *surface).then_some(start)
}

enum Operation {
    Move(MoveGrab),
    Resize(ResizeGrab),
}

struct TouchWindowGrab {
    start: GrabStartData<State>,
    last: Point<f64, Logical>,
    operation: Operation,
}

impl TouchWindowGrab {
    fn valid(&self, state: &State) -> bool {
        match &self.operation {
            Operation::Move(grab) => {
                !grab.canceled
                    && state.can_move_floating(&grab.window)
                    && state.focused_window().as_ref() == Some(&grab.window)
                    && state
                        .drag_snap
                        .as_ref()
                        .is_some_and(|drag| drag.window == grab.window)
            }
            Operation::Resize(grab) => grab.valid(state),
        }
    }

    fn cancel_operation(&mut self, state: &mut State) {
        match &mut self.operation {
            Operation::Move(grab) => {
                grab.canceled = true;
                state.clear_drag_snap();
            }
            Operation::Resize(grab) if !grab.completed => cancel_resize(&grab.window),
            Operation::Resize(_) => {}
        }
    }
}

impl TouchGrab<State> for TouchWindowGrab {
    fn down(
        &mut self,
        state: &mut State,
        handle: &mut TouchInnerHandle<'_, State>,
        _focus: Option<(WlSurface, Point<f64, Logical>)>,
        event: &DownEvent,
        seq: Serial,
    ) {
        // Track secondary contacts with no client focus. They cannot take over
        // the operation, and will be drained when its initiating finger lifts.
        handle.down(state, None, event, seq);
    }

    fn motion(
        &mut self,
        state: &mut State,
        handle: &mut TouchInnerHandle<'_, State>,
        _focus: Option<(WlSurface, Point<f64, Logical>)>,
        event: &MotionEvent,
        seq: Serial,
    ) {
        handle.motion(state, None, event, seq);
        if event.slot != self.start.slot {
            return;
        }
        if !self.valid(state) {
            self.cancel_operation(state);
            return;
        }
        self.last = event.location;
        match &mut self.operation {
            Operation::Move(grab) => grab.apply_motion(state, event.location),
            Operation::Resize(grab) => grab.apply_motion(state, event.location),
        }
    }

    fn up(
        &mut self,
        state: &mut State,
        handle: &mut TouchInnerHandle<'_, State>,
        event: &UpEvent,
        seq: Serial,
    ) {
        handle.up(state, event, seq);
        if event.slot != self.start.slot {
            return;
        }
        if !self.valid(state) {
            self.cancel_operation(state);
        }
        let drop = match &mut self.operation {
            Operation::Move(grab) => grab
                .finish(state, self.last)
                .map(|(side, output)| (grab.window.clone(), side, output, grab.original)),
            Operation::Resize(grab) => {
                grab.finish(state);
                None
            }
        };
        handle.unset_grab(self, state);
        if let Some((window, side, output, original)) = drop {
            // Snap Assist can query the touch handle. Apply the drop after the
            // dispatcher releases Smithay's grab lock, in the same input event.
            state.queue_touch_window_drop(window, side, original, output);
        }
    }

    fn frame(&mut self, state: &mut State, handle: &mut TouchInnerHandle<'_, State>, seq: Serial) {
        handle.frame(state, seq);
    }

    fn cancel(&mut self, state: &mut State, handle: &mut TouchInnerHandle<'_, State>, seq: Serial) {
        handle.cancel(state, seq);
        handle.unset_grab(self, state);
    }

    fn shape(
        &mut self,
        _state: &mut State,
        _handle: &mut TouchInnerHandle<'_, State>,
        _event: &ShapeEvent,
        _seq: Serial,
    ) {
    }

    fn orientation(
        &mut self,
        _state: &mut State,
        _handle: &mut TouchInnerHandle<'_, State>,
        _event: &OrientationEvent,
        _seq: Serial,
    ) {
    }

    fn start_data(&self) -> &GrabStartData<State> {
        &self.start
    }

    fn unset(&mut self, state: &mut State) {
        self.cancel_operation(state);
        state.drain_touch_contacts();
    }
}

impl State {
    pub(crate) fn touch_window_grab_active(&self) -> bool {
        self.seat.get_touch().is_some_and(|touch| {
            touch
                .with_grab(|_, grab| grab.is::<TouchWindowGrab>())
                .unwrap_or(false)
        })
    }

    pub(super) fn refresh_touch_window_grab(&mut self) {
        let invalid = self.seat.get_touch().is_some_and(|touch| {
            touch
                .with_grab(|_, grab| {
                    grab.downcast_ref::<TouchWindowGrab>()
                        .is_some_and(|grab| !grab.valid(self))
                })
                .unwrap_or(false)
        });
        if invalid {
            self.cancel_touch_stream();
        }
    }

    fn can_start_touch_window_grab(&self, seat: &Seat<State>) -> bool {
        seat == &self.seat
            && !self.lock.is_locked()
            && self.overview.is_none()
            && !self
                .seat
                .get_pointer()
                .is_some_and(|pointer| pointer.is_grabbed())
            && !self
                .seat
                .get_keyboard()
                .is_some_and(|keyboard| keyboard.is_grabbed())
    }

    pub(crate) fn start_touch_move(
        &mut self,
        seat: &Seat<State>,
        window: Window,
        start: GrabStartData<State>,
        serial: Serial,
    ) {
        if !self.can_start_touch_window_grab(seat) || self.focused_window().as_ref() != Some(&window) {
            return;
        }
        let Some(touch) = seat.get_touch() else {
            return;
        };
        let pointer_start = PointerGrabStartData {
            focus: None,
            button: 0,
            location: start.location,
        };
        let Some(grab) = self.prepare_move_grab(window, pointer_start) else {
            return;
        };
        let drag = grab.drag_snap();
        self.take_over_touch_stream();
        touch.set_grab(
            self,
            TouchWindowGrab {
                last: start.location,
                // Retain ownership after role/wl_surface destruction until draining.
                start: GrabStartData {
                    focus: None,
                    ..start
                },
                operation: Operation::Move(grab),
            },
            serial,
        );
        self.drag_snap = Some(drag);
    }

    pub(crate) fn start_touch_resize(
        &mut self,
        seat: &Seat<State>,
        window: Window,
        edges: Edges,
        start: GrabStartData<State>,
        serial: Serial,
    ) {
        if !self.can_start_touch_window_grab(seat) || self.focused_window().as_ref() != Some(&window) {
            return;
        }
        let Some(touch) = seat.get_touch() else {
            return;
        };
        let pointer_start = PointerGrabStartData {
            focus: None,
            button: 0,
            location: start.location,
        };
        let Some(grab) = self.prepare_resize_grab(window, edges, pointer_start) else {
            return;
        };
        self.take_over_touch_stream();
        touch.set_grab(
            self,
            TouchWindowGrab {
                last: start.location,
                start: GrabStartData {
                    focus: None,
                    ..start
                },
                operation: Operation::Resize(grab),
            },
            serial,
        );
    }
}
