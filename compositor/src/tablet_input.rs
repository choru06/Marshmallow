// SPDX-License-Identifier: GPL-3.0-or-later
//! Native tablet-v2 input. Do not emulate a mouse or infer tip from pressure.
//! Smithay owns wire events; the compositor owns physical device/contact lifetime.
use std::collections::{HashMap, HashSet};
use smithay::{
    backend::input::{AbsolutePositionEvent, ButtonState, Device, Event, InputBackend, ProximityState,
        TabletToolButtonEvent, TabletToolCapabilities as Caps, TabletToolDescriptor, TabletToolEvent,
        TabletToolProximityEvent, TabletToolTipEvent, TabletToolTipState},
    utils::{Logical, Point, Rectangle, SERIAL_COUNTER},
    wayland::seat::WaylandFocus,
    wayland::tablet_manager::{TabletDescriptor, TabletSeatTrait, TabletToolHandle},
    reexports::wayland_server::{protocol::wl_surface::WlSurface, Resource},
};
use crate::{input_mapping::DirectMapping, state::State};

#[derive(Default)]
pub(crate) struct TabletInput {
    devices: HashMap<String, TabletDescriptor>,
    active: HashMap<TabletToolDescriptor, Contact>,
}

struct Contact {
    device: String,
    /// Keep the original coordinates until the tool leaves proximity.
    mapping: DirectMapping,
    location: Point<f64, Logical>,
    focus: Option<(WlSurface, Point<f64, Logical>)>,
    root_geometry: Option<(WlSurface, Rectangle<i32, Logical>)>,
    down: bool,
    buttons: HashSet<u32>,
    // Cancel rather than retarget a physical stroke at a modal/lifecycle boundary.
    blocked_until_out: bool,
}

fn finite_axis(value: f64, min: f64, max: f64) -> Option<f64> {
    value.is_finite().then(|| value.clamp(min, max))
}

fn inside(location: Point<f64, Logical>, bounds: Rectangle<i32, Logical>) -> bool {
    location.x.is_finite() && location.y.is_finite()
        && location.x >= f64::from(bounds.loc.x) && location.y >= f64::from(bounds.loc.y)
        && location.x < f64::from(bounds.loc.x) + f64::from(bounds.size.w)
        && location.y < f64::from(bounds.loc.y) + f64::from(bounds.size.h)
}

fn flush_axes<B: InputBackend, E: TabletToolEvent<B>>(tool: &TabletToolHandle, event: &E, full: bool) {
    let caps = event.tool().capabilities;
    if caps.contains(Caps::PRESSURE) && (full || event.pressure_has_changed()) {
        if let Some(value) = finite_axis(event.pressure(), 0.0, 1.0) { tool.pressure(value); }
    }
    if caps.contains(Caps::DISTANCE) && (full || event.distance_has_changed()) {
        if let Some(value) = finite_axis(event.distance(), 0.0, 1.0) { tool.distance(value); }
    }
    if caps.contains(Caps::TILT) && (full || event.tilt_has_changed()) {
        let (x, y) = event.tilt();
        if let (Some(x), Some(y)) = (finite_axis(x, -90.0, 90.0), finite_axis(y, -90.0, 90.0)) {
            tool.tilt((x, y));
        }
    }
    if caps.contains(Caps::ROTATION) && (full || event.rotation_has_changed()) && event.rotation().is_finite() {
        tool.rotation(event.rotation().rem_euclid(360.0));
    }
    if caps.contains(Caps::SLIDER) && (full || event.slider_has_changed()) {
        if let Some(value) = finite_axis(event.slider_position(), -1.0, 1.0) { tool.slider_position(value); }
    }
    if caps.contains(Caps::WHEEL) {
        if event.wheel_has_changed() {
            if let Some(value) = finite_axis(event.wheel_delta(), -3600.0, 3600.0) {
                tool.wheel(value, event.wheel_delta_discrete().clamp(-1000, 1000));
            }
        } else if full {
            // Clear any undelivered relative axis from the previous focus.
            tool.wheel(0.0, 0);
        }
    }
}

fn release(tool: &TabletToolHandle, contact: &mut Contact, time: u32) {
    for button in contact.buttons.drain() {
        tool.button(button, ButtonState::Released, SERIAL_COUNTER.next_serial(), time);
    }
    if contact.down { tool.tip_up(time); }
    tool.proximity_out(time);
    contact.down = false;
    contact.focus = None;
    contact.root_geometry = None;
}

impl State {
    /// Native direct devices map to their output's logical geometry, including
    /// transform, scale and origin (see `input_mapping`). Nested Winit already
    /// maps host samples.
    pub(crate) fn map_direct_input<B: InputBackend, E: AbsolutePositionEvent<B>>(&self, event: &E) -> Point<f64, Logical> {
        self.direct_mapping(&event.device().id()).location::<B, _>(event)
    }

    pub(crate) fn register_tablet<D: Device>(&mut self, device: &D) {
        let id = device.id();
        if self.tablet_input.devices.contains_key(&id) { return; }
        let desc = TabletDescriptor::from(device);
        self.seat.tablet_seat().add_tablet::<Self>(&self.display_handle, &desc);
        self.tablet_input.devices.insert(id, desc);
    }

    pub(crate) fn remove_tablet<D: Device>(&mut self, device: &D, time: u32) {
        let id = device.id();
        let seat = self.seat.tablet_seat();
        let keys: Vec<_> = self.tablet_input.active.iter().filter(|(_, c)| c.device == id)
            .map(|(key, _)| key.clone()).collect();
        for key in keys {
            if let Some(mut contact) = self.tablet_input.active.remove(&key) {
                if let Some(tool) = seat.get_tool(&key) { release(&tool, &mut contact, time); }
            }
            seat.remove_tool(&key);
        }
        if let Some(desc) = self.tablet_input.devices.remove(&id) {
            if !self.tablet_input.devices.values().any(|other| other == &desc) { seat.remove_tablet(&desc); }
        }
        if self.tablet_input.devices.is_empty() { seat.clear_tools(); }
    }

    pub(crate) fn tablet_contact_active(&self) -> bool {
        self.tablet_input.active.values().any(|contact| !contact.blocked_until_out
            && (contact.down || !contact.buttons.is_empty()))
    }

    fn tablet_allowed(&self) -> bool {
        !self.lock.is_locked() && self.overview.is_none() && self.snap_assist.is_none()
            && !self.assist_pointer.active() && !self.assist_touch.active()
            && !self.pointer_locked() && !self.seat.get_pointer().is_some_and(|p| p.is_grabbed())
            && !self.popup_grab.as_ref().is_some_and(|grab| !grab.has_ended())
            && self.viewport_swipe.is_none()
    }

    fn cancel_tablet_where(&mut self, time: u32, mut select: impl FnMut(&Contact) -> bool) {
        let seat = self.seat.tablet_seat();
        for (key, contact) in &mut self.tablet_input.active {
            if !contact.blocked_until_out && select(contact) {
                if let Some(tool) = seat.get_tool(key) { release(&tool, contact, time); }
                contact.blocked_until_out = true;
            }
        }
    }

    pub(crate) fn cancel_all_tablets(&mut self, time: u32) {
        self.cancel_tablet_where(time, |_| true);
    }

    /// Physical backend withdrawal may never deliver proximity-out. Retire
    /// descriptors as well so a reused device ID starts a fresh generation.
    pub(crate) fn reset_tablet_devices(&mut self, time: u32) {
        self.cancel_all_tablets(time);
        self.tablet_input.active.clear();
        self.tablet_input.devices.clear();
        let seat = self.seat.tablet_seat();
        seat.clear_tools();
        seat.clear_tablets();
    }

    pub(crate) fn cancel_tablets_on_root(&mut self, root: &WlSurface) {
        let keys: HashSet<_> = self.tablet_input.active.iter()
            .filter(|(_, c)| c.focus.as_ref().is_some_and(|(surface, _)| self.surface_belongs_to_root(surface, root)))
            .map(|(key, _)| key.clone()).collect();
        let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
        let seat = self.seat.tablet_seat();
        for key in keys {
            if let Some(contact) = self.tablet_input.active.get_mut(&key) {
                if let Some(tool) = seat.get_tool(&key) { release(&tool, contact, time); }
                contact.blocked_until_out = true;
            }
        }
    }

    pub(crate) fn validate_tablet_input(&mut self) {
        if self.tablet_input.active.is_empty() { return; }
        let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
        if !self.tablet_allowed() {
            self.cancel_all_tablets(time);
        } else {
            // Neither the original output nor a pinned window may change
            // coordinates under a stationary tool or a button release.
            let invalid: HashSet<_> = self.tablet_input.active.iter()
                .filter(|(_, contact)| !contact.blocked_until_out)
                .filter(|(_, contact)| self.direct_mapping(&contact.device) != contact.mapping
                    || contact.focus.as_ref().is_some_and(|(surface, _)| !surface.is_alive())
                    || ((contact.down || !contact.buttons.is_empty()) && contact.root_geometry.as_ref()
                        .is_some_and(|(root, geometry)| self.surface_geometry(root) != Some(*geometry))))
                .map(|(key, _)| key.clone()).collect();
            let seat = self.seat.tablet_seat();
            for key in invalid {
                if let Some(contact) = self.tablet_input.active.get_mut(&key) {
                    if let Some(tool) = seat.get_tool(&key) { release(&tool, contact, time); }
                    contact.blocked_until_out = true;
                }
            }
        }
    }

    pub(crate) fn tablet_proximity<B: InputBackend>(&mut self, event: &B::TabletToolProximityEvent) {
        let key = event.tool();
        let device = event.device();
        let id = device.id();
        let time = event.time_msec();
        let seat = self.seat.tablet_seat();
        if event.state() == ProximityState::Out {
            if self.tablet_input.active.get(&key).is_some_and(|contact| contact.device == id) {
                if let Some(mut contact) = self.tablet_input.active.remove(&key) {
                    if let Some(tool) = seat.get_tool(&key) { release(&tool, &mut contact, time); }
                }
            }
            return;
        }
        // The same physical tool descriptor cannot be active on two devices.
        if self.tablet_input.active.contains_key(&key) { return; }
        self.register_tablet(&device);
        let mapping = self.direct_mapping(&id);
        if !mapping.available() { return; }
        let screen = mapping.location::<B, _>(event);
        let blocked = !self.tablet_allowed() || !inside(screen, mapping.bounds);
        let location = self.screen_to_scene(mapping.output(), screen);
        let dh = self.display_handle.clone();
        seat.add_tool::<Self>(self, &dh, &key);
        self.tablet_input.active.insert(key, Contact {
            device: id, mapping, location, focus: None, root_geometry: None,
            down: false, buttons: HashSet::new(), blocked_until_out: blocked,
        });
        self.tablet_sample::<B, _>(event);
    }

    pub(crate) fn tablet_axis<B: InputBackend>(&mut self, event: &B::TabletToolAxisEvent) {
        self.tablet_sample::<B, _>(event);
    }

    fn tablet_sample<B: InputBackend, E: TabletToolEvent<B>>(&mut self, event: &E) {
        let key = event.tool();
        let id = event.device().id();
        let time = event.time_msec();
        let Some(mut contact) = self.tablet_input.active.remove(&key) else { return; };
        if contact.device != id || contact.blocked_until_out {
            self.tablet_input.active.insert(key, contact);
            return;
        }
        let seat = self.seat.tablet_seat();
        let Some(tool) = seat.get_tool(&key) else { return; };
        // Bounds apply to the panel as seen; focus and coordinates to the
        // scene the magnifier shows there (the pointer stays the focal point).
        let screen = contact.mapping.location::<B, _>(event);
        if !self.tablet_allowed() || self.direct_mapping(&id) != contact.mapping || !inside(screen, contact.mapping.bounds)
            || contact.focus.as_ref().is_some_and(|(surface, _)| !surface.is_alive())
            || ((contact.down || !contact.buttons.is_empty()) && contact.root_geometry.as_ref()
                .is_some_and(|(root, geometry)| self.surface_geometry(root) != Some(*geometry))) {
            release(&tool, &mut contact, time);
            contact.blocked_until_out = true;
        } else if let Some(tablet) = self.tablet_input.devices.get(&id).and_then(|desc| seat.get_tablet(desc)) {
            let location = self.screen_to_scene(contact.mapping.output(), screen);
            // Keep an implicit stroke/side-button grab on its original surface.
            // Hover can move across surfaces, but drawing never starts on a peer.
            let focus = if contact.down || !contact.buttons.is_empty() {
                contact.focus.clone()
            } else {
                let hit = self.hit_test(location);
                contact.root_geometry = hit.as_ref().and_then(|(target, _, _)| {
                    let root = match target {
                        crate::shell::Hit::Window(window) => window.wl_surface()?.into_owned(),
                        crate::shell::Hit::Layer(surface) => surface.clone(),
                        crate::shell::Hit::Lock => return None,
                    };
                    self.surface_geometry(&root).map(|geometry| (root, geometry))
                });
                hit.map(|(_, surface, origin)| (surface, origin))
            };
            let changed = contact.focus.as_ref().map(|(surface, _)| surface) != focus.as_ref().map(|(surface, _)| surface);
            if changed && contact.focus.is_some() { tool.proximity_out(time); }
            if let Some(target) = focus.clone() {
                if changed { tool.proximity_in(location, target.clone(), &tablet, SERIAL_COUNTER.next_serial(), time); }
                // Flush axes after proximity-in; Smithay's initial motion
                // does not flush pending axes on a focus transition.
                flush_axes::<B, _>(&tool, event, changed);
                tool.motion(location, Some(target), &tablet, SERIAL_COUNTER.next_serial(), time);
            }
            contact.focus = focus;
            contact.location = location;
        }
        self.tablet_input.active.insert(key, contact);
    }

    pub(crate) fn tablet_tip<B: InputBackend>(&mut self, event: &B::TabletToolTipEvent) {
        let key = event.tool();
        let id = event.device().id();
        let time = event.time_msec();
        self.tablet_sample::<B, _>(event);
        let Some(contact) = self.tablet_input.active.get_mut(&key) else { return; };
        if contact.device != id || contact.blocked_until_out { return; }
        let Some(tool) = self.seat.tablet_seat().get_tool(&key) else { return; };
        match event.tip_state() {
            TabletToolTipState::Down if !contact.down => {
                // A down outside a client must not start a stroke on entering one.
                if contact.focus.is_none() { contact.blocked_until_out = true; return; }
                contact.down = true;
                tool.tip_down(SERIAL_COUNTER.next_serial(), time);
                let point = contact.location;
                // This is a real pen contact, not a synthetic pointer button.
                let owner = contact.focus.as_ref().map(|(surface, _)| surface.clone());
                if let Some((hit, surface, _)) = self.hit_test(point) {
                    if owner.as_ref() == Some(&surface) { self.focus_on_press(&hit); }
                }
                self.cancel_client_gesture(time);
                self.abort_viewport_swipe();
            }
            TabletToolTipState::Up if contact.down => { tool.tip_up(time); contact.down = false; }
            _ => {}
        }
    }

    pub(crate) fn tablet_button<B: InputBackend>(&mut self, event: &B::TabletToolButtonEvent) {
        let key = event.tool();
        let id = event.device().id();
        let time = event.time_msec();
        self.validate_tablet_input();
        // The first side-button press owns the current pen sample, not
        // the last hover target. libinput supplies current axes on button
        // events even when no separate motion event preceded the press.
        // Existing tip/button grabs remain pinned until physical release.
        if event.button_state() == ButtonState::Pressed
            && self.tablet_input.active.get(&key).is_some_and(|contact|
                contact.device == id && !contact.blocked_until_out
                    && !contact.down && contact.buttons.is_empty()) {
            self.tablet_sample::<B, _>(event);
        }
        let Some(contact) = self.tablet_input.active.get_mut(&key) else { return; };
        if contact.device != id || contact.blocked_until_out { return; }
        if contact.focus.is_none() {
            // Match unowned tip-down: a side-button press on the desktop
            // must not acquire a client when the held tool moves over it.
            if event.button_state() == ButtonState::Pressed {
                contact.blocked_until_out = true;
            }
            return;
        }
        let button = event.button();
        let changed = match event.button_state() {
            ButtonState::Pressed => contact.buttons.insert(button),
            ButtonState::Released => contact.buttons.remove(&button),
        };
        if changed {
            if let Some(tool) = self.seat.tablet_seat().get_tool(&key) {
                tool.button(button, event.button_state(), SERIAL_COUNTER.next_serial(), time);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use smithay::backend::input::{
        DeviceCapability, TabletToolAxisEvent, TabletToolType, UnusedEvent,
    };
    use std::path::PathBuf;
    use crate::test_support::{TestClient, TestServer};
    use wayland_protocols::wp::tablet::zv2::client::{zwp_tablet_seat_v2::ZwpTabletSeatV2,
        zwp_tablet_tool_v2 as protocol};

    #[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
    struct DeviceId(&'static str);
    impl Device for DeviceId {
        fn id(&self) -> String { self.0.into() }
        fn name(&self) -> String { self.0.into() }
        fn has_capability(&self, cap: DeviceCapability) -> bool { cap == DeviceCapability::TabletTool }
        fn usb_id(&self) -> Option<(u32, u32)> { None }
        fn syspath(&self) -> Option<PathBuf> { None }
    }

    #[derive(Clone, Copy, Debug)]
    struct Sample { device: DeviceId, time: u32, x: f64, y: f64, pressure: f64, in_range: bool, down: bool }
    impl Event<Backend> for Sample {
        fn time(&self) -> u64 { u64::from(self.time) * 1000 }
        fn device(&self) -> DeviceId { self.device }
    }
    impl AbsolutePositionEvent<Backend> for Sample {
        fn x(&self) -> f64 { self.x }
        fn y(&self) -> f64 { self.y }
        fn x_transformed(&self, width: i32) -> f64 { self.x * f64::from(width) / 800.0 }
        fn y_transformed(&self, height: i32) -> f64 { self.y * f64::from(height) / 600.0 }
    }
    impl TabletToolEvent<Backend> for Sample {
        fn tool(&self) -> TabletToolDescriptor {
            TabletToolDescriptor { tool_type: TabletToolType::Pen, hardware_serial: 42,
                hardware_id_wacom: 0, capabilities: Caps::PRESSURE | Caps::TILT | Caps::DISTANCE }
        }
        fn delta_x(&self) -> f64 { 0.0 }
        fn delta_y(&self) -> f64 { 0.0 }
        fn pressure(&self) -> f64 { self.pressure }
        fn pressure_has_changed(&self) -> bool { true }
        fn distance(&self) -> f64 { 0.25 }
        fn distance_has_changed(&self) -> bool { true }
        fn tilt_x(&self) -> f64 { -25.0 }
        fn tilt_y(&self) -> f64 { 30.0 }
        fn tilt_x_has_changed(&self) -> bool { true }
        fn tilt_y_has_changed(&self) -> bool { true }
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
        fn state(&self) -> ProximityState { if self.in_range { ProximityState::In } else { ProximityState::Out } }
    }
    impl TabletToolTipEvent<Backend> for Sample {
        fn tip_state(&self) -> TabletToolTipState { if self.down { TabletToolTipState::Down } else { TabletToolTipState::Up } }
    }
    impl TabletToolButtonEvent<Backend> for Sample {
        fn button(&self) -> u32 { 0x14b }
        fn seat_button_count(&self) -> u32 { u32::from(self.down) }
        fn button_state(&self) -> ButtonState { if self.down { ButtonState::Pressed } else { ButtonState::Released } }
    }
    struct Backend;
    impl InputBackend for Backend {
        type Device = DeviceId;
        type KeyboardKeyEvent = UnusedEvent;
        type PointerAxisEvent = UnusedEvent;
        type PointerButtonEvent = UnusedEvent;
        type PointerMotionEvent = UnusedEvent;
        type PointerMotionAbsoluteEvent = UnusedEvent;
        type GestureSwipeBeginEvent = UnusedEvent;
        type GestureSwipeUpdateEvent = UnusedEvent;
        type GestureSwipeEndEvent = UnusedEvent;
        type GesturePinchBeginEvent = UnusedEvent;
        type GesturePinchUpdateEvent = UnusedEvent;
        type GesturePinchEndEvent = UnusedEvent;
        type GestureHoldBeginEvent = UnusedEvent;
        type GestureHoldEndEvent = UnusedEvent;
        type TouchDownEvent = UnusedEvent;
        type TouchUpEvent = UnusedEvent;
        type TouchMotionEvent = UnusedEvent;
        type TouchCancelEvent = UnusedEvent;
        type TouchFrameEvent = UnusedEvent;
        type TabletToolAxisEvent = Sample;
        type TabletToolProximityEvent = Sample;
        type TabletToolTipEvent = Sample;
        type TabletToolButtonEvent = Sample;
        type SwitchToggleEvent = UnusedEvent;
        type SpecialEvent = UnusedEvent;
    }

    fn subscribe(server: &mut TestServer, client: &mut TestClient) -> ZwpTabletSeatV2 {
        let manager = client.data.tablet_manager.as_ref().expect("tablet manager global");
        let seat = manager.get_tablet_seat(client.data.seat.as_ref().unwrap(), &client.queue.handle(), ());
        server.roundtrip(client);
        seat
    }

    #[test]
    fn physical_pen_grab_protects_desktop_topology_until_tip_or_button_release() {
        use smithay::backend::input::InputEvent;
        for side_button in [false, true] {
            let mut server = TestServer::new();
            let mut client = server.connect();
            let window = server.window(&mut client, 300, 200);
            let _subscription = subscribe(&mut server, &mut client);
            let origin = server.state.space.element_location(&window.window).unwrap();
            let hover = Sample { device: DeviceId("pen"), time: 1,
                x: f64::from(origin.x+60), y: f64::from(origin.y+60),
                pressure: 0.0, in_range: true, down: false };
            server.state.process_input_event::<Backend>(InputEvent::TabletToolProximity { event: hover });
            assert!(!server.state.tablet_contact_active());
            assert!(server.state.can_toggle_desktop());
            assert!(server.state.can_open_overview(), "hover alone must not block navigation");

            let press = Sample { time: 2, down: true, ..hover };
            if side_button {
                server.state.process_input_event::<Backend>(InputEvent::TabletToolButton { event: press });
            } else {
                server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: press });
            }
            assert!(server.state.tablet_contact_active());
            assert!(!server.state.can_toggle_desktop());
            assert!(!server.state.can_open_overview());
            server.state.toggle_overview();
            assert!(server.state.overview.is_none());
            server.state.toggle_desktop();
            assert_eq!(server.state.space.element_location(&window.window), Some(origin));
            assert!(!server.state.switch_workspace(2));
            assert!(server.state.tablet_contact_active(), "navigation may not cancel a stroke");

            let release = Sample { time: 3, ..hover };
            if side_button {
                server.state.process_input_event::<Backend>(InputEvent::TabletToolButton { event: release });
            } else {
                server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: release });
            }
            assert!(!server.state.tablet_contact_active());
            assert!(server.state.can_toggle_desktop());
            assert!(server.state.can_open_overview());
            server.state.toggle_overview();
            assert!(server.state.overview.is_some());
            server.roundtrip(&mut client);
            assert!(client.data.tablet_events.iter().any(|event| {
                if side_button { matches!(event, protocol::Event::Button { .. }) }
                else { matches!(event, protocol::Event::Down { .. }) }
            }));
        }
    }

    #[test]
    fn native_tool_pressure_hover_tip_buttons_and_unplug_are_independent_of_mouse() {
        use smithay::backend::input::InputEvent;
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let _subscription = subscribe(&mut server, &mut client);
        let point = server.state.space.element_location(&window.window).unwrap();
        let sample = Sample { device: DeviceId("pen"), time: 1, x: f64::from(point.x + 60),
            y: f64::from(point.y + 60), pressure: 0.5, in_range: true, down: false };
        let pointer = server.state.seat.get_pointer().unwrap();
        let initial_pointer = pointer.current_location();
        client.data.pointer_buttons.clear();
        server.state.process_input_event::<Backend>(InputEvent::DeviceAdded { device: sample.device });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolProximity { event: sample });
        server.roundtrip(&mut client);
        assert!(client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::ProximityIn { surface, .. } if surface == &window.surface)));
        assert!(client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::Pressure { pressure: 32768 })));
        assert!(client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::Tilt { tilt_x, tilt_y } if (*tilt_x, *tilt_y) == (-25.0, 30.0))));
        assert!(!client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::Down { .. })));
        client.data.tablet_events.clear();
        let down = Sample { down: true, time: 2, ..sample };
        server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: down });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: down });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolButton { event: down });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolAxis { event: Sample { device: DeviceId("other"), pressure: 1.0, ..down } });
        server.state.process_input_event::<Backend>(InputEvent::DeviceRemoved { device: sample.device });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: Sample { down: false, ..sample } });
        server.roundtrip(&mut client);
        assert_eq!(client.data.tablet_events.iter().filter(|e| matches!(e, protocol::Event::Down { .. })).count(), 1);
        assert_eq!(client.data.tablet_events.iter().filter(|e| matches!(e, protocol::Event::Up)).count(), 1);
        assert_eq!(client.data.tablet_events.iter().filter(|e| matches!(e, protocol::Event::Button { .. })).count(), 2);
        assert!(client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::ProximityOut)));
        assert!(!client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::Pressure { pressure: 65535 })));
        assert_eq!(pointer.current_location(), initial_pointer);
        assert!(client.data.pointer_buttons.is_empty());
    }

    #[test]
    fn mapped_panel_edge_is_valid_for_pen_but_an_outside_sample_ends_the_stroke() {
        use smithay::{backend::input::InputEvent, utils::Transform};
        let mut server = TestServer::new();
        server.state.output.change_current_state(None, Some(Transform::_180), None, None);
        let mut client = server.connect();
        let window = server.window(&mut client, 200, 180);
        server.state.space.map_element(window.window.clone(), (600, 420), true);
        let _subscription = subscribe(&mut server, &mut client);
        let edge = Sample { device: DeviceId("pen"), time: 1, x: 0.0, y: 0.0,
            pressure: 0.0, in_range: true, down: false };
        server.state.process_input_event::<Backend>(InputEvent::TabletToolProximity { event: edge });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: Sample { time: 2, down: true, ..edge } });
        server.roundtrip(&mut client);
        assert!(client.data.tablet_events.iter().any(|e| matches!(e,
            protocol::Event::ProximityIn { surface, .. } if surface == &window.surface)));
        assert!(server.state.tablet_contact_active());

        server.state.process_input_event::<Backend>(InputEvent::TabletToolAxis {
            event: Sample { time: 3, x: -1.0, down: true, ..edge }
        });
        server.roundtrip(&mut client);
        assert!(!server.state.tablet_contact_active());
        assert!(client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::Up)));
        assert!(client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::ProximityOut)));
    }

    #[test]
    fn axis_contract_and_half_open_output_bounds() {
        for bad in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            assert_eq!(finite_axis(bad, 0.0, 1.0), None);
            assert!(!inside((bad, 20.0).into(), Rectangle::new((0, 0).into(), (100, 100).into())));
        }
        assert_eq!(finite_axis(-0.5, 0.0, 1.0), Some(0.0));
        assert_eq!(finite_axis(1.5, 0.0, 1.0), Some(1.0));
        assert_eq!(finite_axis(0.374, 0.0, 1.0), Some(0.374));
        let bounds = Rectangle::new((-100, 30).into(), (100, 200).into());
        assert!(inside((-100.0, 30.0).into(), bounds));
        assert!(inside((-0.01, 229.99).into(), bounds));
        assert!(!inside((0.0, 30.0).into(), bounds));
        assert!(!inside((-100.0, 230.0).into(), bounds));
    }

    #[test]
    fn passive_mouse_focus_does_not_steal_active_pen_contact() {
        use smithay::backend::input::InputEvent;
        for side_button in [false, true] {
            let mut server = TestServer::new();
            let mut client = server.connect();
            let first = server.window(&mut client, 240, 180);
            let second = server.window(&mut client, 240, 180);
            server.state.space.map_element(first.window.clone(), (60, 80), true);
            server.state.space.map_element(second.window.clone(), (410, 80), true);
            server.state.activate_window(&first.window);
            server.state.config.focus_follows_mouse = true;
            let _subscription = subscribe(&mut server, &mut client);
            let hover = Sample { device: DeviceId("pen"), time: 1, x: 120.0, y: 140.0,
                pressure: 0.0, in_range: true, down: false };
            server.state.process_input_event::<Backend>(InputEvent::TabletToolProximity { event: hover });
            let press = Sample { time: 2, down: true, ..hover };
            if side_button {
                server.state.process_input_event::<Backend>(InputEvent::TabletToolButton { event: press });
            } else {
                server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: press });
            }
            assert!(server.state.tablet_contact_active());
            server.state.on_pointer_motion((470.0, 140.0).into(), 3);
            assert_eq!(server.state.focused_window().as_ref(), Some(&first.window));
            // The mouse still has its own pointer focus; only passive window
            // activation is suspended, not ordinary hover or pointer motion.
            let pointer = server.state.seat.get_pointer().unwrap();
            assert_eq!(pointer.current_focus().as_ref(), Some(&second.server_surface));
            assert!(server.state.tablet_contact_active());
            let release = Sample { time: 4, ..hover };
            if side_button {
                server.state.process_input_event::<Backend>(InputEvent::TabletToolButton { event: release });
            } else {
                server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: release });
            }
            assert!(!server.state.tablet_contact_active());
            server.state.on_pointer_motion((471.0, 141.0).into(), 5);
            assert_eq!(server.state.focused_window().as_ref(), Some(&second.window));
        }
    }

    #[test]
    fn unowned_side_button_cannot_acquire_a_client_before_new_proximity() {
        use smithay::backend::input::InputEvent;
        for hover_before_press in [false, true] {
            let mut server = TestServer::new();
            let mut client = server.connect();
            let window = server.window(&mut client, 240, 180);
            server.state.space.map_element(window.window.clone(), (60, 80), true);
            let _subscription = subscribe(&mut server, &mut client);
            let inside = Sample { device: DeviceId("pen"), time: 1, x: 120.0, y: 140.0,
                pressure: 0.0, in_range: true, down: false };
            let outside = Sample { x: 760.0, y: 550.0, ..inside };
            assert!(server.state.hit_test((outside.x, outside.y).into()).is_none());
            let initial = if hover_before_press { inside } else { outside };
            server.state.process_input_event::<Backend>(InputEvent::TabletToolProximity { event: initial });
            server.roundtrip(&mut client);
            client.data.tablet_events.clear();
            server.state.process_input_event::<Backend>(InputEvent::TabletToolButton {
                event: Sample { time: 2, down: true, ..outside }
            });
            server.roundtrip(&mut client);
            assert!(!server.state.tablet_contact_active());
            assert!(!client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::Button { .. })));
            client.data.tablet_events.clear();

            // Neither a held-button duplicate nor a new tip-down may bind
            // the rejected proximity to the window under the pen.
            server.state.process_input_event::<Backend>(InputEvent::TabletToolAxis {
                event: Sample { time: 3, ..inside }
            });
            let pressed = Sample { time: 4, down: true, ..inside };
            server.state.process_input_event::<Backend>(InputEvent::TabletToolButton { event: pressed });
            server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: pressed });
            server.state.process_input_event::<Backend>(InputEvent::TabletToolButton {
                event: Sample { time: 5, ..inside }
            });
            server.state.process_input_event::<Backend>(InputEvent::TabletToolTip {
                event: Sample { time: 6, ..inside }
            });
            server.roundtrip(&mut client);
            assert!(!server.state.tablet_contact_active());
            assert!(!client.data.tablet_events.iter().any(|e| matches!(e,
                protocol::Event::ProximityIn { .. } | protocol::Event::Button { .. }
                | protocol::Event::Down { .. } | protocol::Event::Up)));

            server.state.process_input_event::<Backend>(InputEvent::TabletToolProximity {
                event: Sample { time: 7, in_range: false, ..inside }
            });
            server.state.process_input_event::<Backend>(InputEvent::TabletToolProximity {
                event: Sample { time: 8, ..inside }
            });
            server.state.process_input_event::<Backend>(InputEvent::TabletToolButton {
                event: Sample { time: 9, down: true, ..inside }
            });
            server.state.process_input_event::<Backend>(InputEvent::TabletToolButton {
                event: Sample { time: 10, ..inside }
            });
            server.roundtrip(&mut client);
            assert!(client.data.tablet_events.iter().any(|e| matches!(e,
                protocol::Event::ProximityIn { surface, .. } if surface == &window.surface)));
            assert_eq!(client.data.tablet_events.iter().filter(|e| matches!(e, protocol::Event::Button { .. })).count(), 2);
        }
    }

    #[test]
    fn first_side_button_uses_current_sample_and_keeps_owner_until_release() {
        use smithay::backend::input::InputEvent;
        let mut server = TestServer::new();
        let mut client = server.connect();
        let first = server.window(&mut client, 240, 180);
        let second = server.window(&mut client, 240, 180);
        server.state.space.map_element(first.window.clone(), (60, 80), true);
        server.state.space.map_element(second.window.clone(), (410, 80), true);
        let _subscription = subscribe(&mut server, &mut client);
        let hover = Sample { device: DeviceId("pen"), time: 1, x: 120.0, y: 140.0,
            pressure: 0.0, in_range: true, down: false };
        server.state.process_input_event::<Backend>(InputEvent::TabletToolProximity { event: hover });
        server.roundtrip(&mut client);
        assert!(client.data.tablet_events.iter().any(|e| matches!(e,
            protocol::Event::ProximityIn { surface, .. } if surface == &first.surface)));
        client.data.tablet_events.clear();
        // A button event carries the current device axes even if no separate
        // axis event preceded it. Press belongs to the new hovered target.
        let press = Sample { x: 470.0, time: 2, down: true, ..hover };
        server.state.process_input_event::<Backend>(InputEvent::TabletToolButton { event: press });
        server.roundtrip(&mut client);
        let events = &client.data.tablet_events;
        let enter = events.iter().position(|e| matches!(e,
            protocol::Event::ProximityIn { surface, .. } if surface == &second.surface));
        let button = events.iter().position(|e| matches!(e, protocol::Event::Button { .. }));
        assert!(matches!((enter, button), (Some(a), Some(b)) if a < b));
        assert_eq!(events.iter().filter(|e| matches!(e, protocol::Event::Button { .. })).count(), 1);
        client.data.tablet_events.clear();

        // Physical motion back over the first window must not retarget
        // the held side button. Only a fresh hover after release may enter it.
        server.state.process_input_event::<Backend>(InputEvent::TabletToolAxis {
            event: Sample { time: 3, ..hover }
        });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolButton {
            event: Sample { time: 4, ..hover }
        });
        server.roundtrip(&mut client);
        assert!(!client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::ProximityIn { .. })));
        assert_eq!(client.data.tablet_events.iter().filter(|e| matches!(e, protocol::Event::Button { .. })).count(), 1);
        client.data.tablet_events.clear();
        server.state.process_input_event::<Backend>(InputEvent::TabletToolAxis {
            event: Sample { time: 5, ..hover }
        });
        server.roundtrip(&mut client);
        assert!(client.data.tablet_events.iter().any(|e| matches!(e,
            protocol::Event::ProximityIn { surface, .. } if surface == &first.surface)));
    }

    #[test]
    fn output_change_releases_only_the_affected_pen_and_waits_for_fresh_proximity() {
        use smithay::{backend::input::InputEvent, utils::Transform};
        let mut server = TestServer::new();
        let extra = crate::backend::headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)]).unwrap();
        let other = extra[0].output.clone();
        server.state.add_extra_outputs(extra);
        let mut client = server.connect();
        let window = server.window(&mut client, 800, 600);
        server.state.space.map_element(window.window.clone(), (0, 0), true);
        let _subscription = subscribe(&mut server, &mut client);
        let hover = Sample { device: DeviceId("pen"), time: 1, x: 160.0, y: 120.0,
            pressure: 0.0, in_range: true, down: false };
        let press = Sample { time: 2, down: true, ..hover };
        server.state.process_input_event::<Backend>(InputEvent::TabletToolProximity { event: hover });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: press });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolButton { event: press });
        server.roundtrip(&mut client);
        assert!(client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::Down { .. })));
        client.data.tablet_events.clear();

        other.change_current_state(None, Some(Transform::_180), None, None);
        server.state.output_layout_changed();
        server.roundtrip(&mut client);
        assert!(server.state.tablet_contact_active());
        assert!(client.data.tablet_events.is_empty());

        // A stationary pen cannot rely on another axis event to release the tip.
        server.state.output.change_current_state(None, Some(Transform::_180), None, None);
        server.state.output_layout_changed();
        assert!(!server.state.tablet_contact_active());
        server.roundtrip(&mut client);
        let events = &client.data.tablet_events;
        assert_eq!(events.iter().filter(|e| matches!(e, protocol::Event::Button { .. })).count(), 1);
        assert_eq!(events.iter().filter(|e| matches!(e, protocol::Event::Up)).count(), 1);
        assert_eq!(events.iter().filter(|e| matches!(e, protocol::Event::ProximityOut)).count(), 1);
        assert!(!events.iter().any(|e| matches!(e, protocol::Event::Motion { .. })));
        client.data.tablet_events.clear();

        server.state.process_input_event::<Backend>(InputEvent::TabletToolAxis { event: press });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolButton { event: hover });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: hover });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: press });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolProximity { event: Sample { in_range: false, ..hover } });
        server.roundtrip(&mut client);
        assert!(client.data.tablet_events.is_empty());
        assert!(client.data.pointer_buttons.is_empty());
        server.state.process_input_event::<Backend>(InputEvent::TabletToolProximity { event: hover });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: press });
        server.roundtrip(&mut client);
        assert!(client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::Down { .. })));
    }

    #[test]
    fn pen_follows_map_to_output_and_a_stroke_ends_when_that_output_goes_away() {
        use smithay::backend::input::InputEvent;
        let mut server = TestServer::new();
        let extra = crate::backend::headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)]).unwrap();
        let output = extra[0].output.clone();
        server.state.add_extra_outputs(extra);
        server.state.config.input_devices = vec![crate::input_mapping::InputDeviceRule {
            name: "pen".into(), map_to_output: Some(output.name()), input: Default::default(),
        }];
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        server.state.space.map_element(window.window.clone(), (900, 100), true);
        let _subscription = subscribe(&mut server, &mut client);
        server.state.process_input_event::<Backend>(InputEvent::DeviceAdded { device: DeviceId("pen") });
        // Output-local (110, 160), inside the window at (900, 100), at panel scale 800x600.
        let hover = Sample { device: DeviceId("pen"), time: 1, x: 137.5, y: 200.0,
            pressure: 0.0, in_range: true, down: false };
        server.state.process_input_event::<Backend>(InputEvent::TabletToolProximity { event: hover });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: Sample { time: 2, down: true, ..hover } });
        server.roundtrip(&mut client);
        assert!(client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::ProximityIn { surface, .. } if surface == &window.surface)));
        assert!(client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::Down { .. })));
        assert!(server.state.tablet_contact_active());
        client.data.tablet_events.clear();

        server.state.space.unmap_output(&output);
        server.state.process_input_event::<Backend>(InputEvent::TabletToolAxis { event: Sample { time: 3, down: true, ..hover } });
        server.roundtrip(&mut client);
        assert!(client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::Up)));
        assert!(client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::ProximityOut)));
        assert!(!client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::Motion { .. })));
        assert!(!server.state.tablet_contact_active());
    }

    #[test]
    fn pen_on_a_zoomed_output_targets_the_magnified_window_without_moving_the_focal_point() {
        use smithay::backend::input::InputEvent;
        let mut server = TestServer::new();
        let mut client = server.connect();
        // At 200% around the pointer (400, 300), screen (100, 100) shows
        // scene (250, 200): inside `target`, while `decoy` is drawn there at 100%.
        let decoy = server.window(&mut client, 160, 120);
        server.state.space.map_element(decoy.window.clone(), (20, 20), false);
        let target = server.window(&mut client, 120, 80);
        server.state.space.map_element(target.window.clone(), (220, 170), false);
        let _subscription = subscribe(&mut server, &mut client);
        server.state.process_input_event::<Backend>(InputEvent::DeviceAdded { device: DeviceId("pen") });
        server.pointer_motion((400.0, 300.0).into());
        server.state.zoom_factor = 2.0;

        let hover = Sample { device: DeviceId("pen"), time: 1, x: 100.0, y: 100.0,
            pressure: 0.0, in_range: true, down: false };
        server.state.process_input_event::<Backend>(InputEvent::TabletToolProximity { event: hover });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: Sample { time: 2, down: true, ..hover } });
        // The stroke continues through the same inverse: (140, 120) shows (270, 210).
        server.state.process_input_event::<Backend>(InputEvent::TabletToolAxis {
            event: Sample { time: 3, x: 140.0, y: 120.0, down: true, ..hover } });
        server.roundtrip(&mut client);
        assert!(client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::ProximityIn { surface, .. } if surface == &target.surface)));
        assert!(!client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::ProximityIn { surface, .. } if surface == &decoy.surface)));
        assert!(client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::Down { .. })));
        let motions: Vec<_> = client.data.tablet_events.iter().filter_map(|e| match e {
            protocol::Event::Motion { x, y } => Some((*x, *y)),
            _ => None,
        }).collect();
        assert_eq!(motions.first(), Some(&(30.0, 30.0)), "{motions:?}");
        assert_eq!(motions.last(), Some(&(50.0, 40.0)), "{motions:?}");
        assert_eq!(server.state.seat.get_pointer().unwrap().current_location(), Point::<f64, Logical>::from((400.0, 300.0)),
            "the pen never moves the pointer, which stays the focal point");

        // At 100% the same panel point reaches the window drawn there again.
        server.state.process_input_event::<Backend>(InputEvent::TabletToolTip { event: Sample { time: 4, ..hover } });
        server.state.process_input_event::<Backend>(InputEvent::TabletToolProximity { event: Sample { time: 5, in_range: false, ..hover } });
        server.state.zoom_factor = 1.0;
        client.data.tablet_events.clear();
        server.state.process_input_event::<Backend>(InputEvent::TabletToolProximity { event: Sample { time: 6, ..hover } });
        server.roundtrip(&mut client);
        assert!(client.data.tablet_events.iter().any(|e| matches!(e, protocol::Event::ProximityIn { surface, .. } if surface == &decoy.surface)));
    }
}
