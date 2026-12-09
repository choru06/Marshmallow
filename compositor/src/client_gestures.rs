// SPDX-License-Identifier: GPL-3.0-or-later
//! Client touchpad gestures. The seat has exactly one physical gesture
//! transaction; only the device, kind and original pointer focus may finish it.
use smithay::{
    input::pointer::{GestureSwipeBeginEvent, GestureSwipeUpdateEvent, GestureSwipeEndEvent,
        GesturePinchBeginEvent, GesturePinchUpdateEvent, GesturePinchEndEvent,
        GestureHoldBeginEvent, GestureHoldEndEvent},
    reexports::wayland_server::protocol::wl_surface::WlSurface,
    utils::SERIAL_COUNTER,
};
use crate::state::State;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Kind { Swipe, Pinch, Hold }

pub(crate) struct ClientGesture {
    pub device: String,
    pub surface: WlSurface,
    kind: Kind,
}

fn valid_sample(x: f64, y: f64) -> bool {
    // Well inside wl_fixed's representable range, even on large desktops.
    [x, y].into_iter().all(|value| value.is_finite() && value.abs() <= 1_000_000.0)
}

impl State {
    pub(crate) fn begin_input_gesture(&mut self, kind: Kind, device: String, fingers: u32, time: u32) {
        if !(1..=10).contains(&fingers) || (kind != Kind::Hold && fingers < 2) { return; }
        if self.viewport_swipe.as_ref().is_some_and(|swipe| !swipe.owns_device(&device))
            || self.client_gesture.as_ref().is_some_and(|gesture| gesture.device != device) {
            return;
        }
        self.cancel_client_gesture(time);
        self.abort_viewport_swipe();
        if self.lock.is_locked() || self.overview.is_some() || self.snap_assist.is_some()
            || self.touch_input.has_contacts() || !self.overview_buttons.is_empty()
            || !self.overview_touches.is_empty() { return; }
        let Some(pointer) = self.seat.get_pointer() else { return; };
        if pointer.is_grabbed() { return; }
        // The existing system policy alone decides whether it owns a swipe.
        // Once reserved, no part of it is delivered to the application.
        if kind == Kind::Swipe {
            self.begin_viewport_swipe(device.clone(), fingers, time);
            if self.viewport_swipe.is_some() { return; }
        }
        let Some(surface) = pointer.current_focus() else { return; };
        self.client_gesture = Some(ClientGesture { device, surface, kind });
        let serial = SERIAL_COUNTER.next_serial();
        match kind {
            Kind::Swipe => pointer.gesture_swipe_begin(self, &GestureSwipeBeginEvent { serial, time, fingers }),
            Kind::Pinch => pointer.gesture_pinch_begin(self, &GesturePinchBeginEvent { serial, time, fingers }),
            Kind::Hold => pointer.gesture_hold_begin(self, &GestureHoldBeginEvent { serial, time, fingers }),
        }
    }

    fn owns_client_gesture(&mut self, kind: Kind, device: &str, time: u32) -> bool {
        let Some(gesture) = &self.client_gesture else { return false; };
        if gesture.kind != kind || gesture.device != device { return false; }
        let valid = !self.lock.is_locked() && self.overview.is_none() && self.snap_assist.is_none()
            && self.seat.get_pointer().is_some_and(|pointer| !pointer.is_grabbed()
                && pointer.current_focus().as_ref() == Some(&gesture.surface));
        if !valid { self.cancel_client_gesture(time); }
        valid
    }

    pub(crate) fn update_client_swipe(&mut self, device: &str, x: f64, y: f64, time: u32) {
        if !self.owns_client_gesture(Kind::Swipe, device, time) { return; }
        if !valid_sample(x, y) { self.cancel_client_gesture(time); return; }
        if let Some(pointer) = self.seat.get_pointer() {
            pointer.gesture_swipe_update(self, &GestureSwipeUpdateEvent { time, delta: (x, y).into() });
        }
    }

    pub(crate) fn update_client_pinch(&mut self, device: &str, x: f64, y: f64, scale: f64, rotation: f64, time: u32) {
        if !self.owns_client_gesture(Kind::Pinch, device, time) { return; }
        if !valid_sample(x, y) || !valid_sample(scale, rotation) || scale <= 0.0 {
            self.cancel_client_gesture(time); return;
        }
        if let Some(pointer) = self.seat.get_pointer() {
            pointer.gesture_pinch_update(self, &GesturePinchUpdateEvent { time, delta: (x, y).into(), scale, rotation });
        }
    }

    pub(crate) fn end_client_gesture(&mut self, kind: Kind, device: &str, cancelled: bool, time: u32) {
        if self.owns_client_gesture(kind, device, time) { self.finish_client_gesture(cancelled, time); }
    }

    pub(crate) fn cancel_client_gesture(&mut self, time: u32) { self.finish_client_gesture(true, time); }

    fn finish_client_gesture(&mut self, cancelled: bool, time: u32) {
        let Some(gesture) = self.client_gesture.take() else { return; };
        let Some(pointer) = self.seat.get_pointer() else { return; };
        // Smithay cancels active protocol gestures on pointer leave. Never
        // send a terminal event to a newly focused surface.
        if pointer.current_focus().as_ref() != Some(&gesture.surface) { return; }
        let serial = SERIAL_COUNTER.next_serial();
        match gesture.kind {
            Kind::Swipe => pointer.gesture_swipe_end(self, &GestureSwipeEndEvent { serial, time, cancelled }),
            Kind::Pinch => pointer.gesture_pinch_end(self, &GesturePinchEndEvent { serial, time, cancelled }),
            Kind::Hold => pointer.gesture_hold_end(self, &GestureHoldEndEvent { serial, time, cancelled }),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_support::TestServer;

    #[test]
    fn malformed_gesture_samples_are_rejected() {
        for value in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY, 1e30, -1e30] {
            assert!(!valid_sample(value, 0.0));
            assert!(!valid_sample(0.0, value));
        }
        assert!(valid_sample(-12.5, 0.0));
    }

    #[test]
    fn client_gestures_require_focus_and_reject_wrong_device_or_kind() {
        let mut server = TestServer::new();
        server.state.begin_input_gesture(Kind::Pinch, "a".into(), 2, 1);
        assert!(server.state.client_gesture.is_none());
        let mut client = server.connect();
        let window = server.window(&mut client, 800, 600);
        let surface = client.server_surface(&window.surface);
        let pointer = server.state.seat.get_pointer().unwrap();
        pointer.motion(&mut server.state, Some((surface.clone(), (0.0, 0.0).into())),
            &smithay::input::pointer::MotionEvent { location: (20.0, 20.0).into(), serial: SERIAL_COUNTER.next_serial(), time: 2 });
        server.state.begin_input_gesture(Kind::Pinch, "a".into(), 2, 3);
        assert_eq!(server.state.client_gesture.as_ref().map(|g| &g.surface), Some(&surface));
        server.state.begin_input_gesture(Kind::Hold, "b".into(), 1, 4);
        server.state.end_client_gesture(Kind::Hold, "a", false, 5);
        server.state.end_client_gesture(Kind::Pinch, "b", false, 6);
        assert!(server.state.client_gesture.is_some());
        server.state.update_client_pinch("a", 0.0, 0.0, f64::NAN, 0.0, 7);
        assert!(server.state.client_gesture.is_none());
        server.state.begin_input_gesture(Kind::Hold, "b".into(), 1, 8);
        assert!(server.state.client_gesture.is_some());
        server.state.recover_host_input(&[], &[], 9);
        assert!(server.state.client_gesture.is_none());
    }
}
