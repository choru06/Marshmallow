// SPDX-License-Identifier: GPL-3.0-or-later
//! Client touchpad gestures. The seat has exactly one physical gesture
//! transaction; only the device, kind and original pointer focus may finish it.
use smithay::{
    input::pointer::{GestureSwipeBeginEvent, GestureSwipeUpdateEvent, GestureSwipeEndEvent,
        GesturePinchBeginEvent, GesturePinchUpdateEvent, GesturePinchEndEvent,
        GestureHoldBeginEvent, GestureHoldEndEvent},
    reexports::wayland_server::protocol::wl_surface::WlSurface,
    utils::{Serial, SERIAL_COUNTER},
};
use crate::state::State;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Kind { Swipe, Pinch, Hold }

pub(crate) struct ClientGesture {
    pub device: String,
    pub surface: WlSurface,
    kind: Kind,
    enter: Serial,
}

fn valid_sample(x: f64, y: f64) -> bool {
    // Well inside wl_fixed's representable range, even on large desktops.
    [x, y].into_iter().all(|value| value.is_finite() && value.abs() <= 1_000_000.0)
}

impl State {
    pub(crate) fn begin_input_gesture(&mut self, kind: Kind, device: String, fingers: u32, time: u32) {
        self.validate_client_gesture(time);
        if !(1..=10).contains(&fingers) || (kind != Kind::Hold && fingers < 2) { return; }
        self.super_tap_armed = None;
        if self.viewport_swipe.as_ref().is_some_and(|swipe| !swipe.owns_device(&device))
            || self.desktop_swipe.as_ref().is_some_and(|swipe| !swipe.owns_device(&device))
            || self.client_gesture.as_ref().is_some_and(|gesture| gesture.device != device) {
            return;
        }
        self.cancel_client_gesture(time);
        self.abort_viewport_swipe();
        // Overview owns the pointer, but a downward swipe may still close it.
        if kind == Kind::Swipe && self.overview.is_some() && self.desktop_gesture_allowed()
            && self.begin_desktop_swipe(&device, fingers) { return; }
        if self.lock.is_locked() || self.overview.is_some() || self.snap_assist.is_some()
            || self.assist_pointer.active() || self.assist_touch.active()
            || self.touch_input.has_contacts() || !self.overview_buttons.is_empty()
            || !self.overview_touches.is_empty() { return; }
        let Some(pointer) = self.seat.get_pointer() else { return; };
        if pointer.is_grabbed() || self.pointer_locked() { return; }
        // The existing system policy alone decides whether it owns a swipe.
        // Once reserved, no part of it is delivered to the application.
        if kind == Kind::Swipe && !self.tablet_contact_active() {
            self.begin_viewport_swipe(device.clone(), fingers, time);
            let viewport = self.viewport_swipe.is_some();
            // A viewport swipe keeps horizontal motion; the desktop swipe
            // rides along for the vertical Overview gesture.
            let desktop = self.begin_desktop_swipe(&device, fingers);
            if viewport || desktop { return; }
        }
        let (Some(surface), Some(enter)) = (pointer.current_focus(), pointer.last_enter()) else { return; };
        self.client_gesture = Some(ClientGesture { device, surface, kind, enter });
        let serial = SERIAL_COUNTER.next_serial();
        match kind {
            Kind::Swipe => pointer.gesture_swipe_begin(self, &GestureSwipeBeginEvent { serial, time, fingers }),
            Kind::Pinch => pointer.gesture_pinch_begin(self, &GesturePinchBeginEvent { serial, time, fingers }),
            Kind::Hold => pointer.gesture_hold_begin(self, &GestureHoldBeginEvent { serial, time, fingers }),
        }
    }

    /// Compositor-owned desktop swipes never start over an unrelated modal
    /// interaction or while a pointer grab, constraint or other input owns focus.
    fn desktop_gesture_allowed(&self) -> bool {
        if self.lock.is_locked() || self.snap_assist.is_some() || self.assist_pointer.active()
            || self.assist_touch.active() || self.touch_input.has_contacts()
            || !self.overview_buttons.is_empty() || !self.overview_touches.is_empty()
            || self.tablet_contact_active() { return false; }
        self.seat.get_pointer().is_some_and(|pointer| !pointer.is_grabbed()) && !self.pointer_locked()
    }

    pub(crate) fn validate_client_gesture(&mut self, time: u32) {
        let Some(gesture) = &self.client_gesture else { return; };
        let valid = !self.lock.is_locked() && self.overview.is_none() && self.snap_assist.is_none()
            && !self.assist_pointer.active() && !self.assist_touch.active() && !self.touch_input.has_contacts()
            && !self.pointer_locked()
            && self.seat.get_pointer().is_some_and(|pointer| !pointer.is_grabbed()
                && pointer.last_enter() == Some(gesture.enter)
                && pointer.current_focus().as_ref() == Some(&gesture.surface));
        if !valid { self.cancel_client_gesture(time); }
    }

    fn owns_client_gesture(&mut self, kind: Kind, device: &str, time: u32) -> bool {
        if !self.client_gesture.as_ref().is_some_and(|g| g.kind == kind && g.device == device) { return false; }
        self.validate_client_gesture(time);
        self.client_gesture.is_some()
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
        if !valid_sample(x, y) || !valid_sample(scale, rotation) || scale < 1.0 / 256.0 {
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
        if pointer.last_enter() != Some(gesture.enter)
            || pointer.current_focus().as_ref() != Some(&gesture.surface) { return; }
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
    use super::{valid_sample, Kind, WlSurface, SERIAL_COUNTER};
    use crate::test_support::{TestServer, TestClient};
    use smithay::backend::input::*;
    use std::path::PathBuf;
    use wayland_protocols::wp::pointer_gestures::zv1::client::{
        zwp_pointer_gesture_pinch_v1 as pinch, zwp_pointer_gesture_swipe_v1 as swipe,
        zwp_pointer_gesture_hold_v1 as hold,
    };

    #[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
    struct Pad(&'static str);
    impl Device for Pad {
        fn id(&self) -> String { self.0.into() }
        fn name(&self) -> String { "test pad".into() }
        fn has_capability(&self, capability: DeviceCapability) -> bool { capability == DeviceCapability::Pointer }
        fn usb_id(&self) -> Option<(u32, u32)> { None }
        fn syspath(&self) -> Option<PathBuf> { None }
    }

    #[derive(Clone, Copy, Debug)]
    struct Sample { device: Pad, time: u32, fingers: u32, x: f64, y: f64, scale: f64, rotation: f64, cancelled: bool }
    fn sample(device: Pad, time: u32) -> Sample {
        Sample { device, time, fingers: 2, x: 1.25, y: -2.5, scale: 1.5, rotation: 15.0, cancelled: false }
    }
    impl Event<Backend> for Sample {
        fn device(&self) -> Pad { self.device }
        fn time(&self) -> u64 { u64::from(self.time) * 1000 }
    }
    impl GestureBeginEvent<Backend> for Sample { fn fingers(&self) -> u32 { self.fingers } }
    impl GestureEndEvent<Backend> for Sample { fn cancelled(&self) -> bool { self.cancelled } }
    impl GestureSwipeBeginEvent<Backend> for Sample {}
    impl GestureSwipeEndEvent<Backend> for Sample {}
    impl GesturePinchBeginEvent<Backend> for Sample {}
    impl GesturePinchEndEvent<Backend> for Sample {}
    impl GestureHoldBeginEvent<Backend> for Sample {}
    impl GestureHoldEndEvent<Backend> for Sample {}
    impl GestureSwipeUpdateEvent<Backend> for Sample {
        fn delta_x(&self) -> f64 { self.x }
        fn delta_y(&self) -> f64 { self.y }
    }
    impl GesturePinchUpdateEvent<Backend> for Sample {
        fn delta_x(&self) -> f64 { self.x }
        fn delta_y(&self) -> f64 { self.y }
        fn scale(&self) -> f64 { self.scale }
        fn rotation(&self) -> f64 { self.rotation }
    }
    #[derive(Clone, Copy, Debug)]
    struct ScrollSample {
        device: Pad, time: u32, source: AxisSource,
        horizontal: Option<f64>, vertical: Option<f64>, v120: Option<f64>,
    }
    impl Event<Backend> for ScrollSample {
        fn device(&self) -> Pad { self.device }
        fn time(&self) -> u64 { u64::from(self.time) * 1000 }
    }
    impl PointerAxisEvent<Backend> for ScrollSample {
        fn source(&self) -> AxisSource { self.source }
        fn amount(&self, axis: Axis) -> Option<f64> {
            match axis { Axis::Horizontal => self.horizontal, Axis::Vertical => self.vertical }
        }
        fn amount_v120(&self, axis: Axis) -> Option<f64> {
            match axis { Axis::Horizontal => None, Axis::Vertical => self.v120 }
        }
        fn relative_direction(&self, _: Axis) -> AxisRelativeDirection { AxisRelativeDirection::Identical }
    }
    struct Backend;
    impl InputBackend for Backend {
        type Device = Pad;
        type KeyboardKeyEvent = UnusedEvent;
        type PointerAxisEvent = ScrollSample;
        type PointerButtonEvent = UnusedEvent;
        type PointerMotionEvent = UnusedEvent;
        type PointerMotionAbsoluteEvent = UnusedEvent;
        type GestureSwipeBeginEvent = Sample;
        type GestureSwipeUpdateEvent = Sample;
        type GestureSwipeEndEvent = Sample;
        type GesturePinchBeginEvent = Sample;
        type GesturePinchUpdateEvent = Sample;
        type GesturePinchEndEvent = Sample;
        type GestureHoldBeginEvent = Sample;
        type GestureHoldEndEvent = Sample;
        type TouchDownEvent = UnusedEvent;
        type TouchUpEvent = UnusedEvent;
        type TouchMotionEvent = UnusedEvent;
        type TouchCancelEvent = UnusedEvent;
        type TouchFrameEvent = UnusedEvent;
        type TabletToolAxisEvent = UnusedEvent;
        type TabletToolProximityEvent = UnusedEvent;
        type TabletToolTipEvent = UnusedEvent;
        type TabletToolButtonEvent = UnusedEvent;
        type SwitchToggleEvent = UnusedEvent;
        type SpecialEvent = UnusedEvent;
    }

    fn focus(server: &mut TestServer, surface: &WlSurface) {
        let pointer = server.state.seat.get_pointer().unwrap();
        pointer.motion(&mut server.state, Some((surface.clone(), (0.0, 0.0).into())),
            &smithay::input::pointer::MotionEvent { location: (20.0, 20.0).into(), serial: SERIAL_COUNTER.next_serial(), time: 1 });
        pointer.frame(&mut server.state);
    }

    fn subscribe(server: &mut TestServer, client: &mut TestClient) -> (
        pinch::ZwpPointerGesturePinchV1, swipe::ZwpPointerGestureSwipeV1, hold::ZwpPointerGestureHoldV1,
    ) {
        let manager = client.data.pointer_gestures.as_ref().expect("pointer gestures global");
        let pointer = client.data.pointer.as_ref().unwrap();
        let qh = client.queue.handle();
        let objects = (manager.get_pinch_gesture(pointer, &qh, ()),
            manager.get_swipe_gesture(pointer, &qh, ()), manager.get_hold_gesture(pointer, &qh, ()));
        server.roundtrip(client);
        objects
    }

    #[test]
    fn actual_protocol_receives_pinch_swipe_hold_and_device_scoped_cancel() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let _objects = subscribe(&mut server, &mut client);
        focus(&mut server, &window.server_surface);
        let a = Pad("a"); let b = Pad("b");
        let mut send = |event: InputEvent<Backend>| server.state.process_input_event(event);
        send(InputEvent::GesturePinchBegin { event: sample(a, 2) });
        send(InputEvent::GesturePinchUpdate { event: sample(b, 3) });
        send(InputEvent::GesturePinchUpdate { event: sample(a, 4) });
        send(InputEvent::GesturePinchEnd { event: sample(b, 5) });
        send(InputEvent::GesturePinchEnd { event: sample(a, 6) });
        send(InputEvent::GestureSwipeBegin { event: sample(a, 7) });
        send(InputEvent::GestureSwipeUpdate { event: sample(a, 8) });
        send(InputEvent::GestureSwipeEnd { event: sample(a, 9) });
        send(InputEvent::GestureHoldBegin { event: Sample { fingers: 1, ..sample(a, 10) } });
        send(InputEvent::DeviceRemoved { device: b });
        send(InputEvent::DeviceRemoved { device: a });
        send(InputEvent::GestureHoldEnd { event: sample(a, 11) });
        server.roundtrip(&mut client);
        assert!(matches!(client.data.pinch_events.as_slice(),
            [pinch::Event::Begin { fingers: 2, .. }, pinch::Event::Update { dx, dy, scale, rotation, .. },
                pinch::Event::End { cancelled: 0, .. }] if (*dx, *dy, *scale, *rotation) == (1.25, -2.5, 1.5, 15.0)));
        assert!(matches!(client.data.swipe_events.as_slice(),
            [swipe::Event::Begin { fingers: 2, .. }, swipe::Event::Update { dx, dy, .. },
                swipe::Event::End { cancelled: 0, .. }] if (*dx, *dy) == (1.25, -2.5)));
        assert!(matches!(client.data.hold_events.as_slice(),
            [hold::Event::Begin { fingers: 1, .. }, hold::Event::End { cancelled: 1, .. }]));
    }

    #[test]
    fn passive_axis_events_preserve_gesture_and_ownership_until_real_scroll() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let _objects = subscribe(&mut server, &mut client);
        focus(&mut server, &window.server_surface);
        let pad = Pad("gesture");
        server.state.process_input_event::<Backend>(InputEvent::GesturePinchBegin { event: sample(pad, 2) });
        let epoch = server.state.overview_input_epoch;
        let stop = ScrollSample { device: Pad("scroll"), time: 3, source: AxisSource::Finger,
            horizontal: None, vertical: Some(0.0), v120: None };
        for event in [stop, ScrollSample { vertical: None, ..stop },
            ScrollSample { vertical: Some(f64::NAN), ..stop }] {
            server.state.process_input_event::<Backend>(InputEvent::PointerAxis { event });
            assert_eq!(server.state.overview_input_epoch, epoch);
            assert!(server.state.client_gesture.is_some());
        }
        server.roundtrip(&mut client);
        assert!(client.data.pointer_events.iter().any(|event| matches!(event,
            wayland_client::protocol::wl_pointer::Event::AxisStop { .. })));
        server.state.process_input_event::<Backend>(InputEvent::GesturePinchUpdate { event: sample(pad, 4) });
        server.state.process_input_event::<Backend>(InputEvent::PointerAxis {
            event: ScrollSample { time: 5, source: AxisSource::Wheel, vertical: None, v120: Some(30.0), ..stop }
        });
        assert_eq!(server.state.overview_input_epoch, epoch.wrapping_add(1));
        assert!(server.state.client_gesture.is_none());
        server.roundtrip(&mut client);
        assert!(matches!(client.data.pinch_events.as_slice(),
            [pinch::Event::Begin { .. }, pinch::Event::Update { .. }, pinch::Event::End { cancelled: 1, .. }]));
    }

    #[test]
    fn overview_passive_axis_stop_retires_only_its_own_fractional_stream() {
        use crate::overview::ScrollTarget;
        let mut server = TestServer::new();
        let mut client = server.connect();
        let _window = server.window(&mut client, 300, 200);
        server.state.toggle_overview();
        assert!(server.state.overview.is_some());
        for axis in [Axis::Vertical, Axis::Horizontal] {
            let target = ScrollTarget::Workspace;
            let sample = ScrollSample { device: Pad("a"), time: 11, source: AxisSource::Finger,
                horizontal: if axis == Axis::Horizontal { Some(0.0) } else { None },
                vertical: if axis == Axis::Vertical { Some(0.0) } else { None }, v120: None };
            for (event, expected) in [
                (ScrollSample { device: Pad("b"), ..sample }, 1),
                (ScrollSample { source: AxisSource::Continuous, ..sample }, 1),
                (ScrollSample { horizontal: sample.vertical, vertical: sample.horizontal, ..sample }, 1),
                (ScrollSample { horizontal: None, vertical: None, ..sample }, 1),
                (sample, 0),
            ] {
                server.state.overview_scroll.reset();
                server.state.overview_scroll.select_stream("a", AxisSource::Finger, axis);
                assert_eq!(server.state.overview_scroll.advance(target, false, 0.75, 10), 0);
                let epoch = server.state.overview_input_epoch;
                server.state.process_input_event::<Backend>(InputEvent::PointerAxis { event });
                assert_eq!(server.state.overview_input_epoch, epoch);
                assert!(server.state.overview.is_some());
                server.state.overview_scroll.select_stream("a", AxisSource::Finger, axis);
                assert_eq!(server.state.overview_scroll.advance(target, false, 0.25, 12), expected);
            }
        }
        server.roundtrip(&mut client);
        assert!(!client.data.pointer_events.iter().any(|event| matches!(event,
            wayland_client::protocol::wl_pointer::Event::AxisStop { .. })));
    }

    #[test]
    fn focus_change_cancels_old_client_and_never_leaks_to_next_client() {
        let mut server = TestServer::new();
        let mut a = server.connect();
        let wa = server.window(&mut a, 300, 200);
        let _objects_a = subscribe(&mut server, &mut a);
        let mut b = server.connect();
        let wb = server.window(&mut b, 300, 200);
        let _objects_b = subscribe(&mut server, &mut b);
        focus(&mut server, &wa.server_surface);
        server.state.begin_input_gesture(Kind::Pinch, "pad".into(), 2, 2);
        focus(&mut server, &wb.server_surface);
        server.state.update_client_pinch("pad", 1.0, 0.0, 1.5, 0.0, 3);
        server.state.end_client_gesture(Kind::Pinch, "pad", false, 4);
        server.roundtrip(&mut a);
        server.roundtrip(&mut b);
        assert!(matches!(a.data.pinch_events.as_slice(),
            [pinch::Event::Begin { .. }, pinch::Event::End { cancelled: 1, .. }]));
        assert!(b.data.pinch_events.is_empty());
        assert!(server.state.client_gesture.is_none());
    }

    #[test]
    fn returning_to_the_same_surface_does_not_revive_an_old_gesture() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let _objects = subscribe(&mut server, &mut client);
        focus(&mut server, &window.server_surface);
        server.state.begin_input_gesture(Kind::Hold, "a".into(), 1, 2);
        server.pointer_motion((0.0, 0.0).into());
        focus(&mut server, &window.server_surface);
        server.state.begin_input_gesture(Kind::Hold, "b".into(), 1, 3);
        server.state.end_client_gesture(Kind::Hold, "a", false, 4);
        server.state.end_client_gesture(Kind::Hold, "b", false, 5);
        server.roundtrip(&mut client);
        assert!(matches!(client.data.hold_events.as_slice(),
            [hold::Event::Begin { .. }, hold::Event::End { cancelled: 1, .. },
                hold::Event::Begin { .. }, hold::Event::End { cancelled: 0, .. }]));
    }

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
        let surface = window.server_surface.clone();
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

    /// One complete touchpad swipe: begin, six equal updates, end.
    fn touchpad_swipe(server: &mut TestServer, pad: Pad, fingers: u32, dx: f64, dy: f64, cancelled: bool) {
        let mut send = |event: InputEvent<Backend>| server.state.process_input_event(event);
        send(InputEvent::GestureSwipeBegin { event: Sample { fingers, ..sample(pad, 100) } });
        for step in 1..=6 {
            send(InputEvent::GestureSwipeUpdate { event: Sample {
                fingers, x: dx / 6.0, y: dy / 6.0, ..sample(pad, 100 + step * 8) } });
        }
        send(InputEvent::GestureSwipeEnd { event: Sample { fingers, cancelled, ..sample(pad, 160) } });
    }

    #[test]
    fn three_and_four_finger_swipes_switch_workspaces_and_show_the_osd_without_reaching_clients() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let _objects = subscribe(&mut server, &mut client);
        focus(&mut server, &window.server_surface);
        let pad = Pad("pad");
        assert_eq!(server.state.stack.active_workspace(), 1);
        touchpad_swipe(&mut server, pad, 3, -120.0, 6.0, false);
        assert_eq!(server.state.stack.active_workspace(), 2, "swipe left goes to the next workspace");
        assert!(matches!(server.state.osd.as_ref().map(|osd| &osd.kind),
            Some(crate::osd::OsdKind::Workspace { active: 2, .. })));
        touchpad_swipe(&mut server, pad, 4, 120.0, -6.0, false);
        assert_eq!(server.state.stack.active_workspace(), 1, "swipe right goes back");
        assert!(matches!(server.state.osd.as_ref().map(|osd| &osd.kind),
            Some(crate::osd::OsdKind::Workspace { active: 1, .. })));
        // Workspace 1 is the lower edge: another rightward swipe stays put.
        touchpad_swipe(&mut server, pad, 3, 120.0, 0.0, false);
        assert_eq!(server.state.stack.active_workspace(), 1);
        server.roundtrip(&mut client);
        assert!(client.data.swipe_events.is_empty(), "desktop-owned swipes never reach clients");
    }

    #[test]
    fn short_cancelled_and_disabled_swipes_do_nothing_and_disabled_swipes_forward() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let _objects = subscribe(&mut server, &mut client);
        focus(&mut server, &window.server_surface);
        let pad = Pad("pad");
        touchpad_swipe(&mut server, pad, 3, -30.0, 0.0, false);
        touchpad_swipe(&mut server, pad, 3, -150.0, 0.0, true);
        assert_eq!(server.state.stack.active_workspace(), 1);
        assert!(server.state.osd.is_none());
        server.state.config.touchpad_gestures = false;
        touchpad_swipe(&mut server, pad, 3, -150.0, 0.0, false);
        assert_eq!(server.state.stack.active_workspace(), 1, "disabled gestures never switch");
        server.roundtrip(&mut client);
        assert!(matches!(client.data.swipe_events.first(), Some(swipe::Event::Begin { fingers: 3, .. })),
            "disabled gestures are forwarded to the focused client: {:?}", client.data.swipe_events);
        assert!(matches!(client.data.swipe_events.last(), Some(swipe::Event::End { cancelled: 0, .. })));
    }

    #[test]
    fn two_finger_swipes_still_reach_clients_with_desktop_gestures_enabled() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let _objects = subscribe(&mut server, &mut client);
        focus(&mut server, &window.server_surface);
        touchpad_swipe(&mut server, Pad("pad"), 2, -150.0, 0.0, false);
        assert_eq!(server.state.stack.active_workspace(), 1);
        server.roundtrip(&mut client);
        assert!(matches!(client.data.swipe_events.first(), Some(swipe::Event::Begin { fingers: 2, .. })));
    }

    #[test]
    fn three_finger_swipe_up_opens_overview_and_down_closes_it() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        focus(&mut server, &window.server_surface);
        let pad = Pad("pad");
        touchpad_swipe(&mut server, pad, 3, 4.0, 120.0, false);
        assert!(server.state.overview.is_none(), "downward swipe does not open Overview");
        touchpad_swipe(&mut server, pad, 3, 4.0, -120.0, false);
        assert!(server.state.overview.is_some(), "swipe up opens Overview");
        assert!(server.state.osd.is_none(), "opening Overview is not a workspace change");
        touchpad_swipe(&mut server, pad, 3, 0.0, -120.0, false);
        assert!(server.state.overview.is_some(), "swipe up while open changes nothing");
        touchpad_swipe(&mut server, pad, 3, 0.0, 120.0, true);
        assert!(server.state.overview.is_some(), "cancelled swipe changes nothing");
        touchpad_swipe(&mut server, pad, 3, 0.0, 120.0, false);
        assert!(server.state.overview.is_none(), "swipe down closes Overview");
    }

    #[test]
    fn viewport_layouts_keep_three_finger_horizontal_swipes_for_the_viewport() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let _second = server.window(&mut client, 300, 200);
        focus(&mut server, &window.server_surface);
        server.state.stack.enable_viewport();
        assert!(server.state.stack.viewport_enabled());
        let pad = Pad("pad");
        touchpad_swipe(&mut server, pad, 3, -240.0, 0.0, false);
        assert_eq!(server.state.stack.active_workspace(), 1, "three-finger horizontal belongs to the viewport");
        touchpad_swipe(&mut server, pad, 4, -240.0, 0.0, false);
        assert_eq!(server.state.stack.active_workspace(), 2, "four fingers still switch workspaces");
        server.state.switch_workspace(1);
        server.state.stack.enable_viewport();
        touchpad_swipe(&mut server, pad, 3, 2.0, -120.0, false);
        assert!(server.state.overview.is_some(), "three-finger vertical still opens Overview");
    }
}
