// SPDX-License-Identifier: GPL-3.0-or-later
//! Input facts through the production input dispatcher and the IPC surface.
//! The text-input half is exercised with real clients in
//! `handlers/text_input_v1_tests.rs`.

#![allow(clippy::expect_used, clippy::unwrap_used)]

use std::{
    io::{BufRead, BufReader, Write},
    os::unix::net::UnixStream,
    path::PathBuf,
    time::Duration,
};

use smithay::{
    backend::input::{
        AbsolutePositionEvent, Axis, AxisRelativeDirection, AxisSource, ButtonState, Device,
        DeviceCapability, Event, InputBackend, InputEvent, KeyState, KeyboardKeyEvent,
        PointerAxisEvent, PointerButtonEvent, PointerMotionAbsoluteEvent, PointerMotionEvent,
        ProximityState, Switch, SwitchState, SwitchToggleEvent, TabletToolAxisEvent,
        TabletToolButtonEvent, TabletToolCapabilities, TabletToolDescriptor, TabletToolEvent,
        TabletToolProximityEvent, TabletToolTipEvent, TabletToolTipState, TabletToolType,
        TouchCancelEvent, TouchDownEvent, TouchEvent, TouchFrameEvent, TouchMotionEvent, TouchSlot,
        TouchUpEvent, UnusedEvent,
    },
    input::keyboard::Keycode,
};

use super::model::{InputFacts, PointingKind};
use crate::{ipc::IpcRequest, test_support::TestServer};

const BTN_LEFT: u32 = 0x110;
/// The `a` key (evdev 30) as an XKB keycode.
const KEY_A: u32 = 30 + 8;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
struct TestDevice {
    id: &'static str,
    touch: bool,
}

const MOUSE: TestDevice = TestDevice { id: "mouse", touch: false };
const KEYBOARD: TestDevice = TestDevice { id: "keyboard", touch: false };
const PANEL: TestDevice = TestDevice { id: "panel", touch: true };
const PEN: TestDevice = TestDevice { id: "pen", touch: false };
const HINGE: TestDevice = TestDevice { id: "hinge", touch: false };

impl Device for TestDevice {
    fn id(&self) -> String { self.id.into() }
    fn name(&self) -> String { self.id.into() }
    fn has_capability(&self, capability: DeviceCapability) -> bool {
        self.touch && capability == DeviceCapability::Touch
    }
    fn usb_id(&self) -> Option<(u32, u32)> { None }
    fn syspath(&self) -> Option<PathBuf> { None }
}

/// One event shape for every device kind. `on` is pressed, in range, tip down
/// or switch on, whichever the event carries.
#[derive(Clone, Copy, Debug)]
struct Sample {
    device: TestDevice,
    time: u32,
    on: bool,
    /// Vertical finger scroll in pixels; zero is an axis stop.
    scroll: f64,
    /// A lid switch instead of the tablet-mode switch.
    lid: bool,
}

fn sample(device: TestDevice, time: u32, on: bool) -> Sample {
    Sample { device, time, on, scroll: 0.0, lid: false }
}

impl Event<Backend> for Sample {
    fn time(&self) -> u64 { u64::from(self.time) * 1000 }
    fn device(&self) -> TestDevice { self.device }
}
impl KeyboardKeyEvent<Backend> for Sample {
    fn key_code(&self) -> Keycode { Keycode::from(KEY_A) }
    fn state(&self) -> KeyState { if self.on { KeyState::Pressed } else { KeyState::Released } }
    fn count(&self) -> u32 { u32::from(self.on) }
}
impl PointerMotionEvent<Backend> for Sample {
    fn delta_x(&self) -> f64 { 3.0 }
    fn delta_y(&self) -> f64 { 2.0 }
    fn delta_x_unaccel(&self) -> f64 { 3.0 }
    fn delta_y_unaccel(&self) -> f64 { 2.0 }
}
impl PointerButtonEvent<Backend> for Sample {
    fn button_code(&self) -> u32 { BTN_LEFT }
    fn state(&self) -> ButtonState { if self.on { ButtonState::Pressed } else { ButtonState::Released } }
}
impl PointerAxisEvent<Backend> for Sample {
    fn amount(&self, axis: Axis) -> Option<f64> {
        match axis { Axis::Horizontal => None, Axis::Vertical => Some(self.scroll) }
    }
    fn amount_v120(&self, _: Axis) -> Option<f64> { None }
    fn source(&self) -> AxisSource { AxisSource::Finger }
    fn relative_direction(&self, _: Axis) -> AxisRelativeDirection { AxisRelativeDirection::Identical }
}
impl AbsolutePositionEvent<Backend> for Sample {
    fn x(&self) -> f64 { 400.0 }
    fn y(&self) -> f64 { 300.0 }
    fn x_transformed(&self, width: i32) -> f64 { f64::from(width) / 2.0 }
    fn y_transformed(&self, height: i32) -> f64 { f64::from(height) / 2.0 }
}
impl PointerMotionAbsoluteEvent<Backend> for Sample {}
impl TouchEvent<Backend> for Sample {
    fn slot(&self) -> TouchSlot { Some(0).into() }
}
impl TouchDownEvent<Backend> for Sample {}
impl TouchMotionEvent<Backend> for Sample {}
impl TouchUpEvent<Backend> for Sample {}
impl TouchCancelEvent<Backend> for Sample {}
impl TouchFrameEvent<Backend> for Sample {}
impl TabletToolEvent<Backend> for Sample {
    fn tool(&self) -> TabletToolDescriptor {
        TabletToolDescriptor { tool_type: TabletToolType::Pen, hardware_serial: 7,
            hardware_id_wacom: 0, capabilities: TabletToolCapabilities::PRESSURE }
    }
    fn delta_x(&self) -> f64 { 0.0 }
    fn delta_y(&self) -> f64 { 0.0 }
    fn pressure(&self) -> f64 { if self.on { 1.0 } else { 0.0 } }
    fn pressure_has_changed(&self) -> bool { true }
    fn distance(&self) -> f64 { 0.0 }
    fn distance_has_changed(&self) -> bool { false }
    fn tilt_x(&self) -> f64 { 0.0 }
    fn tilt_y(&self) -> f64 { 0.0 }
    fn tilt_x_has_changed(&self) -> bool { false }
    fn tilt_y_has_changed(&self) -> bool { false }
    fn slider_position(&self) -> f64 { 0.0 }
    fn slider_has_changed(&self) -> bool { false }
    fn rotation(&self) -> f64 { 0.0 }
    fn rotation_has_changed(&self) -> bool { false }
    fn wheel_delta(&self) -> f64 { 0.0 }
    fn wheel_delta_discrete(&self) -> i32 { 0 }
    fn wheel_has_changed(&self) -> bool { false }
}
impl TabletToolAxisEvent<Backend> for Sample {}
impl TabletToolProximityEvent<Backend> for Sample {
    fn state(&self) -> ProximityState { if self.on { ProximityState::In } else { ProximityState::Out } }
}
impl TabletToolTipEvent<Backend> for Sample {
    fn tip_state(&self) -> TabletToolTipState { if self.on { TabletToolTipState::Down } else { TabletToolTipState::Up } }
}
impl TabletToolButtonEvent<Backend> for Sample {
    fn button(&self) -> u32 { 0x14b }
    fn seat_button_count(&self) -> u32 { u32::from(self.on) }
    fn button_state(&self) -> ButtonState { if self.on { ButtonState::Pressed } else { ButtonState::Released } }
}
impl SwitchToggleEvent<Backend> for Sample {
    fn switch(&self) -> Option<Switch> { Some(if self.lid { Switch::Lid } else { Switch::TabletMode }) }
    fn state(&self) -> SwitchState { if self.on { SwitchState::On } else { SwitchState::Off } }
}

struct Backend;
impl InputBackend for Backend {
    type Device = TestDevice;
    type KeyboardKeyEvent = Sample;
    type PointerAxisEvent = Sample;
    type PointerButtonEvent = Sample;
    type PointerMotionEvent = Sample;
    type PointerMotionAbsoluteEvent = Sample;
    type GestureSwipeBeginEvent = UnusedEvent;
    type GestureSwipeUpdateEvent = UnusedEvent;
    type GestureSwipeEndEvent = UnusedEvent;
    type GesturePinchBeginEvent = UnusedEvent;
    type GesturePinchUpdateEvent = UnusedEvent;
    type GesturePinchEndEvent = UnusedEvent;
    type GestureHoldBeginEvent = UnusedEvent;
    type GestureHoldEndEvent = UnusedEvent;
    type TouchDownEvent = Sample;
    type TouchUpEvent = Sample;
    type TouchMotionEvent = Sample;
    type TouchCancelEvent = Sample;
    type TouchFrameEvent = Sample;
    type TabletToolAxisEvent = Sample;
    type TabletToolProximityEvent = Sample;
    type TabletToolTipEvent = Sample;
    type TabletToolButtonEvent = Sample;
    type SwitchToggleEvent = Sample;
    type SpecialEvent = UnusedEvent;
}

fn send(server: &mut TestServer, event: InputEvent<Backend>) {
    server.state.process_input_event(event);
}

fn facts(server: &TestServer) -> InputFacts {
    server.state.input_facts()
}

/// A complete tap, so no contact stays held between steps.
fn tap(server: &mut TestServer, time: u32) {
    send(server, InputEvent::TouchDown { event: sample(PANEL, time, true) });
    send(server, InputEvent::TouchFrame { event: sample(PANEL, time, true) });
    send(server, InputEvent::TouchUp { event: sample(PANEL, time + 1, false) });
    send(server, InputEvent::TouchFrame { event: sample(PANEL, time + 1, false) });
}

#[test]
fn a_touch_screen_is_present_from_plug_to_unplug() {
    let mut server = TestServer::new();
    assert_eq!(facts(&server), InputFacts::default());
    send(&mut server, InputEvent::DeviceAdded { device: MOUSE });
    assert!(!facts(&server).touch_present, "a mouse is not a touch screen");
    send(&mut server, InputEvent::DeviceAdded { device: PANEL });
    assert!(facts(&server).touch_present);
    assert_eq!(facts(&server).pointing, PointingKind::Pointer, "plugging a device in is not pointing with it");
    send(&mut server, InputEvent::DeviceRemoved { device: MOUSE });
    assert!(facts(&server).touch_present);
    send(&mut server, InputEvent::DeviceRemoved { device: PANEL });
    assert!(!facts(&server).touch_present);
}

#[test]
fn pointing_follows_touch_pen_and_pointer_devices() {
    let mut server = TestServer::new();
    tap(&mut server, 1);
    assert_eq!(facts(&server).pointing, PointingKind::Touch);
    assert!(facts(&server).touch_present, "a touch proves a touch screen even if it was never announced");

    send(&mut server, InputEvent::PointerMotion { event: sample(MOUSE, 10, false) });
    assert_eq!(facts(&server).pointing, PointingKind::Pointer);

    send(&mut server, InputEvent::TabletToolProximity { event: sample(PEN, 20, true) });
    assert_eq!(facts(&server).pointing, PointingKind::Pen);

    send(&mut server, InputEvent::PointerButton { event: sample(MOUSE, 30, true) });
    send(&mut server, InputEvent::PointerButton { event: sample(MOUSE, 31, false) });
    assert_eq!(facts(&server).pointing, PointingKind::Pointer);

    send(&mut server, InputEvent::TabletToolTip { event: sample(PEN, 40, true) });
    assert_eq!(facts(&server).pointing, PointingKind::Pen);
    send(&mut server, InputEvent::TabletToolTip { event: sample(PEN, 41, false) });
    send(&mut server, InputEvent::TabletToolProximity { event: sample(PEN, 42, false) });
    assert_eq!(facts(&server).pointing, PointingKind::Pen, "lifting the pen is not a new pointing device");

    // The end of a finger scroll is not a new use of the touchpad; scrolling is.
    send(&mut server, InputEvent::PointerAxis { event: sample(MOUSE, 50, false) });
    assert_eq!(facts(&server).pointing, PointingKind::Pen);
    send(&mut server, InputEvent::PointerAxis { event: Sample { scroll: 12.0, ..sample(MOUSE, 51, false) } });
    assert_eq!(facts(&server).pointing, PointingKind::Pointer);
}

#[test]
fn typing_and_compositor_pointer_motion_keep_the_pointing_kind() {
    let mut server = TestServer::new();
    tap(&mut server, 1);
    send(&mut server, InputEvent::Keyboard { event: sample(KEYBOARD, 10, true) });
    send(&mut server, InputEvent::Keyboard { event: sample(KEYBOARD, 11, false) });
    assert_eq!(facts(&server).pointing, PointingKind::Touch, "the keyboard is not a pointing device");

    // Warps and grab recovery call the pointer handlers without a backend event.
    server.state.on_pointer_motion((120.0, 90.0).into(), 20);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 21);
    server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 22);
    assert_eq!(facts(&server).pointing, PointingKind::Touch);
}

#[test]
fn the_tablet_mode_switch_is_reported_and_forgotten_with_its_device() {
    let mut server = TestServer::new();
    send(&mut server, InputEvent::SwitchToggle { event: sample(HINGE, 1, true) });
    assert!(facts(&server).tablet_mode);
    send(&mut server, InputEvent::SwitchToggle { event: sample(HINGE, 2, false) });
    assert!(!facts(&server).tablet_mode);

    // The lid switch keeps its own meaning.
    send(&mut server, InputEvent::SwitchToggle { event: Sample { lid: true, ..sample(HINGE, 3, true) } });
    assert!(server.state.primary_off.lid_closed);
    assert!(!facts(&server).tablet_mode);
    send(&mut server, InputEvent::SwitchToggle { event: Sample { lid: true, ..sample(HINGE, 4, false) } });
    assert!(!server.state.primary_off.lid_closed);

    // A removed device can never report its switch turning off.
    send(&mut server, InputEvent::SwitchToggle { event: sample(HINGE, 5, true) });
    assert!(facts(&server).tablet_mode);
    send(&mut server, InputEvent::DeviceRemoved { device: HINGE });
    assert!(!facts(&server).tablet_mode);
    assert_eq!(facts(&server).pointing, PointingKind::Pointer, "a switch is not a pointing device");
}

#[test]
fn status_reports_the_facts_and_hides_nothing_else_while_locked() {
    let mut server = TestServer::new();
    let status = server.state.handle_ipc_request(IpcRequest::Status);
    assert!(status.ends_with(
        r#","tablet_mode":false,"touch_present":false,"pointing":"pointer","text_input_active":false}"#
    ), "{status}");

    tap(&mut server, 1);
    send(&mut server, InputEvent::SwitchToggle { event: sample(HINGE, 5, true) });
    server.state.lock = crate::state::LockState::Locked;
    let status = server.state.handle_ipc_request(IpcRequest::Status);
    assert!(status.contains("\"locked\":true"), "{status}");
    assert!(status.ends_with(
        r#","tablet_mode":true,"touch_present":true,"pointing":"touch","text_input_active":false}"#
    ), "{status}");
}

fn next_line(lines: &mut BufReader<UnixStream>) -> String {
    let mut line = String::new();
    let read = lines.read_line(&mut line).expect("an IPC line before the read timeout");
    assert_ne!(read, 0, "the IPC stream closed");
    line
}

#[test]
fn subscribers_get_one_input_event_per_change() {
    let mut server = TestServer::new();
    let path = std::env::temp_dir().join(format!("mm-ipc-input-state-{}.sock", std::process::id()));
    server.state.ipc_server = Some(crate::ipc::IpcServer::bind(path.clone()).unwrap());
    let mut subscriber = UnixStream::connect(&path).unwrap();
    subscriber.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    subscriber.write_all(b"subscribe\n").unwrap();
    server.state.poll_ipc();
    let mut lines = BufReader::new(subscriber);
    assert_eq!(next_line(&mut lines), "{\"ok\":true,\"subscribed\":true}\n");

    // The event loop publishes after each dispatch; `pump` does the same.
    tap(&mut server, 1);
    server.pump();
    assert_eq!(
        next_line(&mut lines),
        "{\"event\":\"input\",\"tablet_mode\":false,\"touch_present\":true,\"pointing\":\"touch\",\"text_input_active\":false}\n"
    );

    // More of the same input changes nothing, so the next line is the next change.
    tap(&mut server, 10);
    server.pump();
    send(&mut server, InputEvent::SwitchToggle { event: sample(HINGE, 20, true) });
    server.pump();
    assert_eq!(
        next_line(&mut lines),
        "{\"event\":\"input\",\"tablet_mode\":true,\"touch_present\":true,\"pointing\":\"touch\",\"text_input_active\":false}\n"
    );

    send(&mut server, InputEvent::PointerMotion { event: sample(MOUSE, 30, false) });
    server.pump();
    assert_eq!(
        next_line(&mut lines),
        "{\"event\":\"input\",\"tablet_mode\":true,\"touch_present\":true,\"pointing\":\"pointer\",\"text_input_active\":false}\n"
    );
}
