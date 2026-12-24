// SPDX-License-Identifier: GPL-3.0-or-later
//! Input routing: keybindings, pointer, scroll and touch.
//
// Adapted from Smithay's smallvil `input.rs` and anvil `input_handler.rs`
// (MIT); see PROVENANCE.md.

use smithay::{
    backend::input::{
        AbsolutePositionEvent, Axis, AxisSource, ButtonState, Device, DeviceCapability, Event, InputBackend, InputEvent,
        GestureBeginEvent, GestureEndEvent, GestureSwipeUpdateEvent, GesturePinchUpdateEvent,
        KeyState, KeyboardKeyEvent, PointerAxisEvent, PointerButtonEvent, PointerMotionEvent, TouchEvent,
        Switch, SwitchState, SwitchToggleEvent,
    },
    input::{
        keyboard::FilterResult,
        pointer::{AxisFrame, ButtonEvent, GrabStartData, MotionEvent, RelativeMotionEvent},
        touch::{DownEvent, MotionEvent as TouchMotionEvent},
    },
    utils::{Logical, Point, Rectangle, SERIAL_COUNTER},
    wayland::keyboard_shortcuts_inhibit::KeyboardShortcutsInhibitorSeat,
};
use tracing::{debug, info};

use crate::{
    activation::InputKind,
    client_gestures::Kind,
    config::{find_binding, Action, Modifiers},
    grabs::ResizeStart,
    overview::Manage,
    shell::Hit,
    spawn,
    state::State,
    wm::geometry::nearest_corner,
};

/// Map XKB `XF86_Switch_VT_1`..=`XF86_Switch_VT_12` keysyms to VT numbers 1..=12.
fn vt_switch_from_keysym(raw: u32) -> Option<u8> {
    const XF86_SWITCH_VT_1: u32 = 0x1008_fe01;
    const XF86_SWITCH_VT_12: u32 = 0x1008_fe0c;
    if (XF86_SWITCH_VT_1..=XF86_SWITCH_VT_12).contains(&raw) {
        Some((raw - XF86_SWITCH_VT_1 + 1) as u8)
    } else {
        None
    }
}

/// Runs a key through the screen-reader keyboard monitor and queues its
/// `KeyEvent` signals. Returns true when the focused client must not see it.
fn screen_reader_key(
    state: &State,
    keycode: u32,
    pressed: bool,
    time: u32,
    modifiers: &smithay::input::keyboard::ModifiersState,
    handle: &smithay::input::keyboard::KeysymHandle<'_>,
) -> bool {
    use crate::a11y_keyboard::{KeyContext, KeyInput};
    use smithay::input::keyboard::xkb;
    let decision = {
        let mut monitor = state.a11y.monitor();
        if !monitor.is_active() {
            return false;
        }
        let keysym = handle.modified_sym().raw();
        let raw_syms = handle.raw_syms();
        // Emergency keys stay with the compositor whatever a reader grabs.
        let exempt = vt_switch_from_keysym(keysym).is_some() || {
            let mut syms = raw_syms.clone();
            syms.extend(handle.raw_latin_sym_or_raw_current_sym());
            find_binding(&state.config.bindings, Modifiers::from(modifiers), &syms).is_some_and(|binding| {
                matches!(binding.action, Action::Quit | Action::ReleasePointer | Action::ToggleScreenReader)
            })
        };
        let mods = &modifiers.serialized;
        let key = KeyInput {
            keycode,
            keysym,
            raw_keysyms: raw_syms.iter().map(|sym| sym.raw()).collect(),
            unichar: xkb::keysym_to_utf32(handle.modified_sym()),
            modifiers: mods.depressed | mods.latched | mods.locked,
            pressed,
            time,
        };
        let repeat_delay = state.config.keyboard.repeat_delay.and_then(|delay| u32::try_from(delay).ok()).unwrap_or(200);
        monitor.process(&key, KeyContext { locked: state.lock.is_locked(), exempt, repeat_delay })
    };
    if let Some(bus) = &state.a11y_bus {
        bus.send(decision.deliveries);
    }
    decision.block
}

fn is_super_keysym(raw: u32) -> bool {
    raw == 0xffeb || raw == 0xffec
}

// Leave headroom for fixed-point conversion at the signed 24.8 boundary.
fn valid_pointer_wire_value(value: f64) -> bool {
    value.is_finite() && value.abs() <= 8_000_000.0
}

/// Preserve continuous pixel motion and discrete v120 independently, while
/// refusing values outside Wayland's signed fixed-point wire range.
fn axis_payload(amount: Option<f64>, v120: Option<f64>, source: AxisSource) -> (f64, Option<i32>, bool) {

    let wheel = matches!(source, AxisSource::Wheel | AxisSource::WheelTilt);
    let discrete = v120.filter(|v| wheel && valid_pointer_wire_value(*v) && v.abs() >= 1.0 && v.fract() == 0.0)
        .map(|v| v as i32);
    let pixels = amount.filter(|v| valid_pointer_wire_value(*v) && *v != 0.0)
        .or_else(|| discrete.map(|v| f64::from(v) * 15.0 / 120.0)).unwrap_or(0.0);
    let stop = source == AxisSource::Finger && amount == Some(0.0);
    (pixels, discrete, stop)
}

// Axis-stop is a lifecycle notification, not a new scroll intent.
fn axis_event_has_motion<B: InputBackend>(event: &B::PointerAxisEvent) -> bool {
    [Axis::Horizontal, Axis::Vertical].into_iter().any(|axis|
        axis_payload(event.amount(axis), event.amount_v120(axis), event.source()).0 != 0.0)
}

fn overview_axis(amount: Option<f64>, v120: Option<f64>, source: AxisSource) -> (f64, bool) {
    let (pixels, discrete, _) = axis_payload(amount, v120, source);
    match discrete {
        Some(value) => (f64::from(value) / 120.0, true),
        None => (pixels / 48.0, false),
    }
}

// Keep positions inside the output's half-open logical bounds, including on resize.
fn clamp_pointer(location: Point<f64, Logical>, output: Rectangle<i32, Logical>) -> Option<Point<f64, Logical>> {
    if !location.x.is_finite() || !location.y.is_finite() || output.size.w <= 0 || output.size.h <= 0 {
        return None;
    }
    let left = f64::from(output.loc.x);
    let top = f64::from(output.loc.y);
    let right = left + f64::from(output.size.w) - 1.0 / 1024.0;
    let bottom = top + f64::from(output.size.h) - 1.0 / 1024.0;
    Some((location.x.clamp(left, right), location.y.clamp(top, bottom)).into())
}

fn native_named_cursor_moved(
    previous: Point<f64, Logical>, current: Point<f64, Logical>,
    status: &smithay::input::pointer::CursorImageStatus, native_output: bool,
) -> bool {
    native_output && previous != current
        && matches!(status, smithay::input::pointer::CursorImageStatus::Named(_))
}

// A relative device cannot accumulate movement in an unmapped gap. When it
// pushes outward from an edge, cross to the nearest aligned output instead.
fn bridge_pointer_gap(
    current: Point<f64, Logical>, wanted: Point<f64, Logical>, outputs: &[Rectangle<i32, Logical>],
) -> Option<Point<f64, Logical>> {
    if outputs.iter().any(|output| output.to_f64().contains(wanted)) { return None; }
    let source = outputs.iter().find(|output| output.to_f64().contains(current))?;
    let left = f64::from(source.loc.x);
    let top = f64::from(source.loc.y);
    let right = left + f64::from(source.size.w);
    let bottom = top + f64::from(source.size.h);
    const EDGE: f64 = 1.0 / 1024.0;
    outputs.iter().filter_map(|output| {
        if output == source || output.size.w <= 0 || output.size.h <= 0 { return None; }
        let x = f64::from(output.loc.x);
        let y = f64::from(output.loc.y);
        let far_x = x + f64::from(output.size.w);
        let far_y = y + f64::from(output.size.h);
        let aligned_y = wanted.y >= y && wanted.y < far_y;
        let aligned_x = wanted.x >= x && wanted.x < far_x;
        if current.x >= right - EDGE && wanted.x > current.x && x > right && aligned_y {
            Some(Point::from((x, wanted.y)))
        } else if current.x <= left && wanted.x < current.x && far_x < left && aligned_y {
            Some(Point::from((far_x - EDGE, wanted.y)))
        } else if current.y >= bottom - EDGE && wanted.y > current.y && y > bottom && aligned_x {
            Some(Point::from((wanted.x, y)))
        } else if current.y <= top && wanted.y < current.y && far_y < top && aligned_x {
            Some(Point::from((wanted.x, far_y - EDGE)))
        } else {
            None
        }
    }).min_by(|a, b| {
        (current.x - a.x).hypot(current.y - a.y)
            .total_cmp(&(current.x - b.x).hypot(current.y - b.y))
    })
}

/// Ordinary motion within a mapped output needs neither a topology Vec nor
/// distance ranking. A zero-distance clamped point is the exact old winner,
/// including overlaps. Only a relative gap needs the full topology snapshot.
fn route_pointer<I>(
    current: Point<f64, Logical>,
    wanted: Point<f64, Logical>,
    relative: bool,
    outputs: impl Fn() -> I,
) -> Option<Point<f64, Logical>>
where
    I: Iterator<Item = Rectangle<i32, Logical>>,
{
    if let Some(exact) = outputs().filter_map(|output| clamp_pointer(wanted, output))
        .find(|point| *point == wanted)
    {
        return Some(exact);
    }
    let nearest = |a: &Point<f64, Logical>, b: &Point<f64, Logical>| {
        (wanted.x - a.x).hypot(wanted.y - a.y)
            .total_cmp(&(wanted.x - b.x).hypot(wanted.y - b.y))
    };
    if relative {
        let topology: Vec<_> = outputs().collect();
        bridge_pointer_gap(current, wanted, &topology)
            .or_else(|| topology.into_iter().filter_map(|output| clamp_pointer(wanted, output)).min_by(nearest))
    } else {
        outputs().filter_map(|output| clamp_pointer(wanted, output)).min_by(nearest)
    }
}

const BTN_LEFT: u32 = 0x110;
const BTN_RIGHT: u32 = 0x111;

// Sticky and bounce keys: owns `on_key` and `on_pointer_button`.
#[path = "input/sticky_keys.rs"]
mod sticky_keys;

#[cfg(test)]
#[path = "input/touch_tests.rs"]
mod touch_tests;
#[cfg(test)]
#[path = "input/layout_tests.rs"]
mod layout_tests;
#[cfg(test)]
#[path = "input/overview_tests.rs"]
mod overview_tests;
#[cfg(test)]
#[path = "input/popup_tests.rs"]
mod popup_tests;
#[cfg(test)]
#[path = "input/pointer_constraint_tests.rs"]
mod pointer_constraint_tests;
#[cfg(test)]
#[path = "input/cursor_render_tests.rs"]
mod cursor_render_tests;
#[cfg(test)]
#[path = "input/switcher_tests.rs"]
mod switcher_tests;
#[cfg(test)]
#[path = "input/ux_tests.rs"]
mod ux_tests;
#[cfg(test)]
#[path = "input/screen_reader_tests.rs"]
mod screen_reader_tests;
#[cfg(test)]
#[path = "input/quit_tests.rs"]
mod quit_tests;

/// A discarded contact cannot leak a late release into the next client.
/// A fresh down event with the same identifier begins a new transaction.
fn consume_discarded<T: PartialEq>(discarded: &mut Vec<T>, id: T, pressed: bool) -> bool {
    let Some(index) = discarded.iter().position(|old| old == &id) else { return false; };
    discarded.swap_remove(index);
    !pressed
}

/// Number shortcuts are intentionally exact: other desktop/app chords
/// must not become an Overview move merely because Shift is also held.
fn overview_number_action(searching: bool, modifiers: Modifiers, workspace: u8) -> Option<Action> {
    if !(1..=crate::wm::stack::WORKSPACE_COUNT).contains(&workspace) || modifiers.alt || modifiers.logo {
        return None;
    }
    match (searching, modifiers.ctrl, modifiers.shift) {
        (false, false, false) => Some(Action::OverviewWorkspace(workspace)),
        (false, false, true) | (true, true, true) => Some(Action::OverviewMove(workspace)),
        _ => None,
    }
}

impl State {
    /// Cancel actions without surrendering consumed physical button releases.
    pub(crate) fn cancel_ssd_interaction(&mut self) {
        if self.ssd_pending_move.take().is_some() { self.set_compositor_cursor_override(None); }
        self.ssd_pressed_button = None;
        self.last_titlebar_click = None;
        self.set_ssd_hover(None);
    }

    fn set_ssd_hover(&mut self, hit: Option<&(smithay::desktop::Window, crate::ssd::SsdHit)>) {
        use crate::ssd::SsdHit;
        use smithay::input::pointer::CursorIcon;
        let hovered = hit.and_then(|(window, hit)| match hit {
            SsdHit::Button(button) => Some((window.clone(), *button)),
            _ => None,
        });
        let cursor = hit.map(|(_, hit)| match hit {
            SsdHit::Button(_) => CursorIcon::Pointer,
            SsdHit::Titlebar => CursorIcon::Default,
            SsdHit::Resize(edges) => crate::grabs::cursor_icon_for_edges(*edges),
        });
        if self.ssd_hover != hovered || self.ssd_hover_cursor != cursor {
            self.ssd_hover = hovered;
            self.ssd_hover_cursor = cursor;
            self.update_pointer_cursor();
            self.needs_redraw = true;
        }
    }

    pub(crate) fn refresh_ssd_hover(&mut self) {
        let invalid = self.ssd_pending_move.as_ref().map(|(window, _)| window)
            .or_else(|| self.ssd_pressed_button.as_ref().map(|(window, _)| window))
            .is_some_and(|window| !self.ssd_input_allowed() || !self.stack.is_visible(window)
                || self.focused_window().as_ref() != Some(window)
                || !crate::ssd::window_has_ssd(window, crate::shell::window_is_fullscreen(window)));
        if invalid { self.cancel_ssd_interaction(); }
        if self.ssd_hover_cursor.is_none() && self.ssd_pressed_button.is_none() { return; }
        let hit = self.seat.get_pointer().and_then(|pointer|
            (!pointer.is_grabbed() && self.ssd_input_allowed())
                .then(|| self.ssd_hit_test(pointer.current_location())).flatten());
        self.set_ssd_hover(hit.as_ref());
    }

    fn ssd_input_allowed(&self) -> bool {
        !self.lock.is_locked() && !self.pointer_locked() && self.overview.is_none()
            && !self.assist_pointer.active() && !self.assist_touch.active()
            && !self.touch_window_grab_active() && self.dnd_icon.is_none()
    }

    fn toggle_ssd_maximized(&mut self, window: &smithay::desktop::Window) {
        use smithay::reexports::wayland_protocols::xdg::shell::server::xdg_toplevel;
        let maximized = window.toplevel().is_some_and(|surface|
            surface.with_pending_state(|state| state.states.contains(xdg_toplevel::State::Maximized)));
        self.set_maximized(window, !maximized);
    }

    fn close_window(&mut self, window: &smithay::desktop::Window) {
        if let Some(toplevel) = window.toplevel().cloned() {
            self.prepare_close_snapshot(window);
            toplevel.send_close();
        }
    }

    /// A click must not restore a fixed window. Hand the physical stream to
    /// the existing move grab only once there is an actual drag delta.
    fn advance_ssd_move(&mut self, location: Point<f64, Logical>, time: u32) {
        if !self.ssd_pending_move.as_ref().is_some_and(|(_, start)| *start != location) { return; }
        let Some((window, start)) = self.ssd_pending_move.take() else { return; };
        self.last_titlebar_click = None;
        self.set_compositor_cursor_override(None);
        let Some(pointer) = self.seat.get_pointer() else { return; };
        if !self.ssd_input_allowed() || pointer.is_grabbed() { return; }
        let serial = SERIAL_COUNTER.next_serial();
        let seat = self.seat.clone();
        self.start_move(&seat, window, GrabStartData { focus: None, button: BTN_LEFT, location: start }, serial);
        if pointer.is_grabbed() {
            self.ssd_buttons.retain(|button| *button != BTN_LEFT);
            pointer.button(self, &ButtonEvent { button: BTN_LEFT, state: ButtonState::Pressed, serial, time });
            pointer.frame(self);
        }
    }

    /// Chrome owns both sides of a click. Real move/resize grabs still receive
    /// their physical button stream, so Smithay can drain all held buttons.
    fn on_ssd_button(&mut self, button: u32, state: ButtonState, time: u32) -> bool {
        use crate::ssd::{SsdButton, SsdHit};
        let Some(pointer) = self.seat.get_pointer() else { return false; };
        let location = pointer.current_location();
        if state == ButtonState::Released {
            let Some(index) = self.ssd_buttons.iter().position(|candidate| *candidate == button) else { return false; };
            self.ssd_buttons.remove(index);
            if button == BTN_LEFT {
                if self.ssd_pending_move.take().is_some() { self.set_compositor_cursor_override(None); }
                if let Some((window, armed)) = self.ssd_pressed_button.take() {
                    if self.ssd_input_allowed() && !pointer.is_grabbed()
                        && self.ssd_hit_test(location) == Some((window.clone(), SsdHit::Button(armed)))
                    {
                        match armed {
                            SsdButton::Close => self.close_window(&window),
                            SsdButton::Minimize => self.minimize(&window),
                            SsdButton::Maximize => self.toggle_ssd_maximized(&window),
                        }
                    }
                }
            }
            self.refresh_workspace_pointer();
            return true;
        }
        if !self.ssd_buttons.is_empty() {
            if self.ssd_pending_move.take().is_some() { self.set_compositor_cursor_override(None); }
            self.ssd_pressed_button = None;
            self.last_titlebar_click = None;
            if !self.ssd_buttons.contains(&button) { self.ssd_buttons.push(button); }
            return true;
        }
        if !self.ssd_input_allowed() || pointer.is_grabbed() { return false; }
        let Some((window, hit)) = self.ssd_hit_test(location) else { return false; };
        self.activate_window(&window);
        // A blocked parent's titlebar only raises its modal dialog.
        if self.focused_window().as_ref() != Some(&window) || self.modal_target(&window) != window {
            self.ssd_buttons.push(button);
            return true;
        }
        let serial = SERIAL_COUNTER.next_serial();
        let seat = self.seat.clone();
        let start = GrabStartData { focus: None, button, location };
        match (button, hit) {
            (BTN_LEFT, SsdHit::Button(action)) => {
                self.last_titlebar_click = None;
                self.ssd_pressed_button = Some((window, action));
            }
            (BTN_LEFT, SsdHit::Titlebar) => {
                let now = std::time::Instant::now();
                let double = self.last_titlebar_click.take().is_some_and(|(previous, instant)|
                    previous == window && now.saturating_duration_since(instant) <= std::time::Duration::from_millis(400));
                if double { self.toggle_ssd_maximized(&window); }
                else {
                    self.last_titlebar_click = Some((window.clone(), now));
                    self.ssd_pending_move = Some((window, location));
                    self.set_compositor_cursor_override(Some(smithay::input::pointer::CursorIcon::Grabbing));
                }
            }
            (BTN_LEFT, SsdHit::Resize(edges)) => {
                self.last_titlebar_click = None;
                self.start_resize(&seat, ResizeStart { window, edges, start }, serial);
            }
            (0x112, SsdHit::Titlebar) => {
                self.last_titlebar_click = None;
                self.minimize(&window);
            }
            _ => { self.last_titlebar_click = None; }
        }
        if pointer.is_grabbed() {
            self.set_ssd_hover(None);
            pointer.button(self, &ButtonEvent { button, state, serial, time });
            pointer.frame(self);
        } else { self.ssd_buttons.push(button); }
        true
    }

    /// Smithay preserves held modifiers and broadcasts the new layout group.
    pub fn switch_keyboard_layout(&mut self) {
        let before = self.active_keyboard_layout_name();
        if let Some(keyboard) = self.seat.get_keyboard() {
            keyboard.with_xkb_state(self, |mut context| context.cycle_next_layout());
        }
        if let Some(after) = self.active_keyboard_layout_name().filter(|name| Some(name) != before.as_ref()) {
            self.show_osd(crate::osd::OsdKind::Layout(after));
        }
    }

    // Smithay 0.7 requires mutable compositor data even for read-only XKB access.
    pub(crate) fn active_keyboard_layout_name(&mut self) -> Option<String> {
        let keyboard = self.seat.get_keyboard()?;
        keyboard.with_xkb_state(self, |context| {
            let xkb = context.xkb().lock().ok()?;
            Some(xkb.layout_name(xkb.active_layout()).to_owned())
        })
    }

    pub fn process_input_event<B: InputBackend>(&mut self, event: InputEvent<B>) {
        self.process_input_event_with_touch_location(event, None);
    }

    /// Winit delivers individual touch samples, without a TouchFrame event.
    pub(crate) fn process_nested_input_event<B: InputBackend>(
        &mut self, event: InputEvent<B>, touch_location: Option<Point<f64, Logical>>,
    ) {
        let frame = matches!(&event, InputEvent::TouchDown { .. }
            | InputEvent::TouchMotion { .. } | InputEvent::TouchUp { .. });
        if touch_location.is_some() {
            self.process_input_event_with_touch_location(event, touch_location);
        } else {
            self.process_input_event(event);
        }
        if frame { self.on_touch_frame(); }
    }

    /// Backends with physical touch coordinates can supply an already mapped
    /// location while retaining the common gesture, activation and lock policy.
    fn process_input_event_with_touch_location<B: InputBackend>(
        &mut self, event: InputEvent<B>, touch_location: Option<Point<f64, Logical>>,
    ) {
        if !matches!(&event, InputEvent::DeviceAdded { .. } | InputEvent::DeviceRemoved { .. }) {
            self.wake_outputs_on_input();
        }
        self.validate_overview();
        let axis_motion = matches!(&event, InputEvent::PointerAxis { event }
            if axis_event_has_motion::<B>(event));
        // A new deliberate input must interact with the native layout, not
        // a moving preview. Do not cancel on the release that ended Overview.
        match &event {
            InputEvent::Keyboard { event } if event.state() == KeyState::Pressed => {
                self.overview_input_epoch = self.overview_input_epoch.wrapping_add(1);
                self.cancel_overview_exit();
            }
            InputEvent::PointerButton { event } if event.state() == ButtonState::Pressed => {
                self.overview_input_epoch = self.overview_input_epoch.wrapping_add(1);
                self.cancel_overview_exit();
            }
            InputEvent::TouchDown { .. } => {
                self.overview_input_epoch = self.overview_input_epoch.wrapping_add(1);
                self.cancel_overview_exit();
            }
            InputEvent::PointerAxis { .. } if axis_motion => {
                self.overview_input_epoch = self.overview_input_epoch.wrapping_add(1);
                self.cancel_overview_exit();
            }
            _ => {}
        }
        // Plug/unplug is topology, not deliberate user activity.
        if !matches!(&event, InputEvent::DeviceAdded { .. } | InputEvent::DeviceRemoved { .. }) {
            self.idle_notifier_state.notify_activity(&self.seat);
        }
        self.observe_input_event(&event, axis_motion);
        match event {
            InputEvent::Keyboard { event } => {
                if event.state() == KeyState::Pressed {
                    self.cancel_client_gesture(event.time_msec());
                    self.abort_viewport_swipe();
                    self.overview_scroll.reset();
                }
                self.on_key(event.key_code(), event.state(), event.time_msec());
            }
            InputEvent::PointerMotion { event } => {
                self.on_relative_pointer_motion(RelativeMotionEvent {
                    delta: event.delta(),
                    delta_unaccel: event.delta_unaccel(),
                    utime: event.time(),
                }, event.time_msec());
            }
            InputEvent::PointerMotionAbsolute { event } => {
                if matches!(&self.backend, crate::backend::Backend::Winit(_)) {
                    // Winit positions already belong to the host window's
                    // coordinate plane, including its presentation transform.
                    let output = self.output_geometry();
                    let location = event.position_transformed(output.size) + output.loc.to_f64();
                    self.on_host_pointer_motion(location, event.time_msec(), event.time());
                } else {
                    // Native libinput absolute pointers use the same physical
                    // output mapping as pen and touch, not the rotated size
                    // alone. Relative mouse motion remains unchanged.
                    let location = self.map_direct_input::<B, _>(&event);
                    self.on_pointer_motion(location, event.time_msec());
                }
            }
            InputEvent::PointerButton { event } => {
                if event.state() == ButtonState::Pressed {
                    self.cancel_client_gesture(event.time_msec());
                    self.abort_viewport_swipe();
                }
                self.on_pointer_button(event.button_code(), event.state(), event.time_msec());
            }
            InputEvent::PointerAxis { event } => {
                if axis_motion {
                    self.super_tap_armed = None;
                    self.cancel_client_gesture(event.time_msec());
                    self.abort_viewport_swipe();
                }
                self.on_pointer_axis::<B>(&event, axis_motion);
            }
            InputEvent::GestureSwipeBegin { event } => self.begin_input_gesture(Kind::Swipe, event.device().id(), event.fingers(), event.time_msec()),
            InputEvent::GestureSwipeUpdate { event } => {
                let id = event.device().id();
                let desktop = self.desktop_swipe_owns(&id);
                if desktop { self.update_desktop_swipe(event.delta_x(), event.delta_y()); }
                if self.viewport_swipe.as_ref().is_some_and(|swipe| swipe.owns_device(&id)) {
                    self.update_viewport_swipe(event.delta_x(), event.delta_y(), event.time_msec());
                } else if !desktop {
                    self.update_client_swipe(&event.device().id(), event.delta_x(), event.delta_y(), event.time_msec());
                }
            }
            InputEvent::GestureSwipeEnd { event } => {
                let id = event.device().id();
                let desktop = self.desktop_swipe_owns(&id);
                if self.viewport_swipe.as_ref().is_some_and(|swipe| swipe.owns_device(&id)) {
                    self.end_viewport_swipe(event.cancelled(), event.time_msec());
                } else if !desktop {
                    self.end_client_gesture(Kind::Swipe, &id, event.cancelled(), event.time_msec());
                }
                if desktop { self.end_desktop_swipe(event.cancelled()); }
            }
            InputEvent::GesturePinchBegin { event } => self.begin_input_gesture(Kind::Pinch, event.device().id(), event.fingers(), event.time_msec()),
            InputEvent::GesturePinchUpdate { event } => self.update_client_pinch(&event.device().id(),
                event.delta_x(), event.delta_y(), event.scale(), event.rotation(), event.time_msec()),
            InputEvent::GesturePinchEnd { event } => self.end_client_gesture(Kind::Pinch, &event.device().id(), event.cancelled(), event.time_msec()),
            InputEvent::GestureHoldBegin { event } => self.begin_input_gesture(Kind::Hold, event.device().id(), event.fingers(), event.time_msec()),
            InputEvent::GestureHoldEnd { event } => self.end_client_gesture(Kind::Hold, &event.device().id(), event.cancelled(), event.time_msec()),
            InputEvent::DeviceAdded { device } => {
                self.register_input_device(&device);
                if device.has_capability(DeviceCapability::TabletTool) { self.register_tablet(&device); }
            }
            InputEvent::TabletToolProximity { event } => self.tablet_proximity::<B>(&event),
            InputEvent::TabletToolAxis { event } => self.tablet_axis::<B>(&event),
            InputEvent::TabletToolTip { event } => {
                self.super_tap_armed = None;
                self.tablet_tip::<B>(&event);
            }
            InputEvent::TabletToolButton { event } => {
                self.super_tap_armed = None;
                self.tablet_button::<B>(&event);
            }
            InputEvent::DeviceRemoved { device } => {
                if device.has_capability(DeviceCapability::Keyboard) {
                    self.cancel_quit();
                    self.super_tap_armed = None;
                    self.reset_a11y_keys();
                }
                let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
                if self.client_gesture.as_ref().is_some_and(|gesture| gesture.device == device.id()) {
                    self.cancel_client_gesture(time);
                }
                self.overview_scroll.remove_device(&device.id());
                if device.has_capability(DeviceCapability::TabletTool) { self.remove_tablet(&device, time); }
                if self.desktop_swipe_owns(&device.id()) { self.desktop_swipe = None; }
                if self.viewport_swipe.as_ref().is_some_and(|swipe| swipe.owns_device(&device.id())) {
                    self.abort_viewport_swipe();
                }
                if device.has_capability(DeviceCapability::Touch)
                    && self.physical_touches.cancel_device(&device.id()) {
                    self.cancel_physical_touch();
                }
                self.forget_input_device(&device.id());
            }
            InputEvent::TouchDown { event } => {
                self.super_tap_armed = None;
                self.cancel_client_gesture(event.time_msec());
                self.abort_viewport_swipe();
                let device = event.device().id();
                let fresh = !self.physical_touches.has_device(&device);
                let Some(slot) = self.physical_touches.down(&device, event.slot()) else { return; };
                let Some(location) = self.physical_touch_location::<B, _>(&event, touch_location, &device, fresh) else { return; };
                if !location.x.is_finite() || !location.y.is_finite() {
                    // A real down with unusable coordinates is still a contact.
                    // Never let it disappear from a single-finger transaction.
                    self.drain_physical_touch();
                    return;
                }
                self.assist_touch.forget_orphan(slot);
                self.discarded_overview_touches.retain(|old| *old != slot);
                if self.overview.is_some() || !self.overview_touches.is_empty() || !self.overview_buttons.is_empty() {
                    // A new contact is a different interaction, even if
                    // no axis event arrives while the contact is held.
                    self.overview_scroll.reset();
                    if self.overview.is_some() && self.overview_touches.is_empty() && self.overview_buttons.is_empty() {
                        self.overview_touch_press = Some((slot, self.begin_overview_press(location)));
                    } else {
                        self.cancel_overview_press(); // multi-touch or mixed input cancels the transaction
                    }
                    if !self.overview_touches.contains(&slot) { self.overview_touches.push(slot); }
                    return;
                }
                self.on_touch_down(slot, location, event.time_msec());
            }
            InputEvent::TouchMotion { event } => {
                let device = event.device().id();
                let Some(slot) = self.physical_touches.motion(&device, event.slot()) else { return; };
                let Some(location) = self.physical_touch_location::<B, _>(&event, touch_location, &device, false) else { return; };
                if self.assist_touch.is_orphaned(slot) || self.discarded_overview_touches.contains(&slot) {
                    return;
                }
                if self.overview_touches.contains(&slot) {
                    if let Some((slot, mut press)) = self.overview_touch_press.filter(|(contact, _)| *contact == slot) {
                        if !location.x.is_finite() || !location.y.is_finite() {
                            self.cancel_overview_press();
                            return;
                        }
                        press.advance(location, self.overview_hit(location));
                        self.overview_touch_press = Some((slot, press));
                        self.set_overview_drag(Some(press));
                    }
                    return;
                }
                self.on_touch_motion(slot, location, event.time_msec());
            }
            InputEvent::TouchUp { event } => {
                // Up has no coordinates. Check the mapping before forgetting
                // the last slot or committing a compositor-owned tap.
                self.revalidate_touch_mappings();
                let device = event.device().id();
                let Some(slot) = self.physical_touches.up(&device, event.slot()) else { return; };
                if !self.physical_touches.has_device(&device) {
                    self.direct_input.touch_mappings.remove(&device);
                }
                if self.assist_touch.forget_orphan(slot) { return; }
                if consume_discarded(&mut self.discarded_overview_touches, slot, false) { return; }
                if self.overview_touches.contains(&slot) {
                    self.overview_touches.retain(|contact| *contact != slot);
                    if let Some((_, press)) = self.overview_touch_press.take().filter(|(contact, _)| *contact == slot) {
                        self.release_overview_press(press);
                    }
                    return;
                }
                self.on_touch_up(slot, event.time_msec());
            }
            InputEvent::TouchFrame { .. } => self.on_touch_frame(),
            InputEvent::TouchCancel { event } => {
                if self.physical_touches.cancel_device(&event.device().id()) { self.cancel_physical_touch(); }
            }
            // A closed laptop lid hands the primary role to another display.
            InputEvent::SwitchToggle { event } => {
                if event.switch() == Some(Switch::Lid) {
                    self.set_lid_closed(event.state() == SwitchState::On);
                }
                if event.switch() == Some(Switch::TabletMode) {
                    self.input_state.set_tablet_mode(&event.device().id(), event.state() == SwitchState::On);
                }
            }
            // Other switches retain the existing stage-0 routing policy.
            _ => {}
        }
    }

    /// A layout or device change can invalidate a stationary finger or pen
    /// without any further motion, even if the output later comes back.
    pub(crate) fn revalidate_direct_input(&mut self) {
        self.revalidate_touch_mappings();
        self.validate_tablet_input();
    }

    fn revalidate_touch_mappings(&mut self) {
        if self.direct_input.touch_mappings.iter().any(|(device, start)| *start != self.direct_mapping(device)) {
            self.drain_physical_touch();
        }
    }

    fn physical_touch_location<B: InputBackend, E: AbsolutePositionEvent<B>>(
        &mut self, event: &E, host: Option<Point<f64, Logical>>, device: &str, fresh: bool,
    ) -> Option<Point<f64, Logical>> {
        let mapping = self.direct_mapping(device);
        if !mapping.available() || (!fresh && self.direct_input.touch_mappings.get(device) != Some(&mapping)) {
            debug!(device, "touch mapping changed or unavailable");
            self.drain_physical_touch();
            return None;
        }
        // A tap hits what the magnifier shows under the finger. The pointer
        // stays the focal point; touch never moves the magnified view.
        let location = match host {
            // Winit has already placed host samples on the layout primary
            // (its one output), as seen in the possibly magnified window.
            Some(screen) => self.screen_to_scene(&self.layout_primary(), screen),
            None => self.screen_to_scene(mapping.output(), mapping.location::<B, _>(event)),
        };
        if fresh { self.direct_input.touch_mappings.insert(device.to_owned(), mapping); }
        Some(location)
    }

    fn drain_physical_touch(&mut self) {
        self.physical_touches.drain();
        self.overview_scroll.reset();
        self.cancel_physical_touch();
    }

    fn cancel_physical_touch(&mut self) {
        self.direct_input.touch_mappings.clear();
        self.overview_touches.clear();
        self.discarded_overview_touches.clear();
        self.cancel_overview_press();
        self.on_touch_cancel();
    }

    /// Retain ownership of consumed contacts whose releases may arrive late.
    pub(crate) fn close_overview_on_host_focus_loss(&mut self) {
        for button in self.overview_buttons.drain(..) {
            if !self.discarded_overview_buttons.contains(&button) {
                self.discarded_overview_buttons.push(button);
            }
        }
        for slot in self.overview_touches.drain(..) {
            if !self.discarded_overview_touches.contains(&slot) {
                self.discarded_overview_touches.push(slot);
            }
        }
        self.close_overview();
    }

    /// Recover the nested seat when the host withdraws focus. Cancel
    /// compositor-owned selections before synthesizing releases, so losing
    /// focus cannot select an Overview card or commit an edge snap.
    /// Ordinary client presses still receive matching releases via their grab.
    pub(crate) fn recover_host_input(&mut self, keys: &[smithay::input::keyboard::Keycode], buttons: &[u32], time: u32) {
        self.cancel_quit();
        self.cancel_ssd_interaction();
        self.cancel_switcher();
        self.set_compositor_cursor_override(None);
        self.cancel_client_gesture(time);
        self.reset_tablet_devices(time);
        self.physical_touches.reset();
        self.direct_input.touch_mappings.clear();
        self.overview_scroll.reset();
        self.super_tap_armed = None;
        self.abort_viewport_swipe();
        self.release_pointer_constraint();
        self.abandon_snap_assist();
        self.invalidate_activation_tokens();
        self.close_overview_on_host_focus_loss();
        self.cancel_overview_exit();
        self.clear_drag_snap();
        // The last synthetic button release must not commit a strip drop.
        self.cancel_strip_reorder();

        if self.touch_input.has_contacts() {
            // Host focus loss terminates the stream: future Ups may never
            // arrive. Treat it like device cancellation, not policy draining.
            self.on_touch_cancel();
        }
        // Modal contacts were not routed through the regular touch stream.
        // Their late Ups are ignored because there is no active contact.
        self.discarded_overview_touches.clear();
        self.assist_touch.reset();

        for &key in keys {
            self.on_key(key, KeyState::Released, time);
        }
        self.reset_a11y_keys();
        for &button in buttons {
            self.on_pointer_button(button, ButtonState::Released, time);
        }
        self.refresh_workspace_pointer();
    }

    /// Keys as the seat sees them; physical keys enter through `on_key`.
    pub(crate) fn dispatch_key(&mut self, keycode: smithay::input::keyboard::Keycode, key_state: KeyState, time: u32) {
        let Some(keyboard) = self.seat.get_keyboard() else {
            return;
        };
        let old_shift_mode = if self.drag_snap.is_some() && self.config.drag_snap_zones {
            let mods = keyboard.modifier_state();
            Some(mods.shift && !mods.ctrl && !mods.alt && !mods.logo)
        } else {
            None
        };
        let serial = SERIAL_COUNTER.next_serial();
        let activation_focus = if keyboard.is_grabbed() { None } else { keyboard.current_focus() };
        // Keys delivered through a live popup grab authorize nested menus,
        // but never mint activation tokens for other windows.
        let popup_keyboard = keyboard.with_grab(|_, grab| grab.is::<smithay::desktop::PopupKeyboardGrab<Self>>())
            .unwrap_or(false) && self.popup_grab.as_ref().is_some_and(|grab| !grab.has_ended());
        let popup_focus = popup_keyboard.then(|| keyboard.current_focus()).flatten();
        // The state *before* dispatch distinguishes a lone new Super press
        // from a chord that began with a normal key, another Super, or repeat.
        let held = keyboard.pressed_keys();
        let lone_press = held.is_empty();
        let lone_release = held.len() == 1;
        let tap_available = !keyboard.is_grabbed()
            && self.configuration_grabs_idle()
            && self.client_gesture.is_none() && !self.tablet_contact_active();
        if key_state == KeyState::Pressed {
            self.super_tap_armed = None;
        }
        let mut super_tap_spawn: Option<Vec<String>> = None;
        let mut switcher_command: Option<crate::switcher::SwitcherKey> = None;
        let action = keyboard.input(self, keycode, key_state, serial, time, |state, modifiers, handle| {
            let shortcut_syms = || {
                let mut syms = handle.raw_syms();
                syms.extend(handle.raw_latin_sym_or_raw_current_sym());
                syms
            };
            // A held key cannot become an exit shortcut on repeat. Check
            // before the reader: a new grab must not steal the release from
            // either the compositor or the app that received the press.
            if key_state == KeyState::Pressed && (state.suppressed_keys.contains(&keycode)
                || (held.contains(&keycode)
                    && find_binding(&state.config.bindings, Modifiers::from(modifiers), &shortcut_syms())
                        .is_some_and(|b| matches!(b.action, Action::Quit | Action::ConfirmQuit))))
            {
                return FilterResult::Intercept(None);
            }
            // The screen reader sees keys first (it is told about bindings
            // too) and owns the ones it grabbed, releases included.
            if screen_reader_key(state, keycode.raw(), key_state == KeyState::Pressed, time, modifiers, &handle) {
                if key_state == KeyState::Pressed {
                    state.super_tap_armed = None;
                }
                return FilterResult::Intercept(None);
            }
            if key_state == KeyState::Released {
                if state.super_tap_armed == Some(keycode) {
                    state.super_tap_armed = None;
                    if lone_release && tap_available && !state.lock.is_locked()
                        && !state.seat.keyboard_shortcuts_inhibited()
                        && state.overview.is_none()
                    {
                        super_tap_spawn = state.config.super_tap_command.clone();
                    }
                }
                if let Some(index) = state.suppressed_keys.iter().position(|key| *key == keycode) {
                    state.suppressed_keys.remove(index);
                    return FilterResult::Intercept(None);
                }
                return FilterResult::Forward;
            }
            let syms = shortcut_syms();
            if lone_press && tap_available && is_super_keysym(handle.modified_sym().raw())
                && !modifiers.ctrl
                && !modifiers.alt
                && !modifiers.shift
                && state.config.super_tap_command.is_some()
                && !state.lock.is_locked()
                && !state.seat.keyboard_shortcuts_inhibited()
                && state.overview.is_none()
            {
                state.super_tap_armed = Some(keycode);
            } else {
                state.super_tap_armed = None;
            }
            // Standard Linux Ctrl+Alt+F1..F12 (XF86_Switch_VT_1..12) stays
            // reachable even when a client inhibits shortcuts or locks input.
            if let Some(vt) = vt_switch_from_keysym(handle.modified_sym().raw()) {
                state.suppressed_keys.push(keycode);
                return FilterResult::Intercept(Some(Action::SwitchVt(vt)));
            }
            // Reserved escape remains available even with custom bindings or
            // client shortcut inhibition; a client cannot trap the pointer.
            if state.pointer_constrained()
                && Modifiers::from(modifiers) == (Modifiers { logo: true, ..Modifiers::default() })
                && syms.contains(&smithay::input::keyboard::xkb::keysym_from_name(
                    "Escape", smithay::input::keyboard::xkb::KEYSYM_CASE_INSENSITIVE))
            {
                state.suppressed_keys.push(keycode);
                return FilterResult::Intercept(Some(Action::ReleasePointer));
            }
            let binding = find_binding(&state.config.bindings, Modifiers::from(modifiers), &syms);
            // A deliberate quit is independent of the shell and must beat
            // the switcher's Escape handler. Confirmation is NOT exempt.
            if binding.is_some_and(|b| b.action == Action::Quit) {
                state.super_tap_armed = None;
                state.suppressed_keys.push(keycode);
                return FilterResult::Intercept(Some(Action::Quit));
            }
            if state.switcher.is_some() && state.overview.is_none() && !state.lock.is_locked()
                && !state.seat.keyboard_shortcuts_inhibited()
            {
                use smithay::input::keyboard::xkb;
                use crate::switcher::SwitcherKey;
                let has = |name| syms.contains(&xkb::keysym_from_name(name, xkb::KEYSYM_CASE_INSENSITIVE));
                let command = if has("Escape") { Some(SwitcherKey::Cancel) }
                    else if has("Return") || has("KP_Enter") || has("space") { Some(SwitcherKey::Confirm) }
                    else if has("Left") || has("Up") { Some(SwitcherKey::Step(true)) }
                    else if has("Right") || has("Down") { Some(SwitcherKey::Step(false)) }
                    else { None };
                let cycling = binding.is_some_and(|b| matches!(b.action, Action::CycleWindows { .. }));
                let modifier = ["Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Super_L", "Super_R",
                    "Meta_L", "Meta_R", "ISO_Level3_Shift", "Caps_Lock", "Num_Lock"].iter().any(|name| has(name));
                if command.is_some() || !(cycling || modifier) {
                    // The HUD owns the keyboard: nothing leaks to the focused client.
                    switcher_command = command;
                    state.suppressed_keys.push(keycode);
                    return FilterResult::Intercept(None);
                }
            }
            if state.overview.is_some() && !state.lock.is_locked() && !state.seat.keyboard_shortcuts_inhibited() {
                use smithay::input::keyboard::xkb;
                let has = |name| syms.contains(&xkb::keysym_from_name(name, xkb::KEYSYM_CASE_INSENSITIVE));
                let searching = state.overview.as_ref().is_some_and(|view| view.search.is_some());
                let chord = Modifiers::from(modifiers);
                let bare = chord == Modifiers::default();
                let ctrl_only = chord == Modifiers { ctrl: true, ..Modifiers::default() };
                let shift_only = chord == Modifiers { shift: true, ..Modifiers::default() };
                let workspace_action = ["1", "2", "3", "4", "5", "6", "7", "8", "9"].iter()
                    .position(|key| has(key))
                    .and_then(|number| overview_number_action(searching, chord, number as u8 + 1));
                let action = if binding.is_some_and(|b| b.action == Action::ToggleOverview) {
                    binding.map(|b| b.action.clone())
                } else if has("Escape") {
                    Some(Action::OverviewCancel)
                } else if ctrl_only && has("m") {
                    Some(Action::OverviewManage(Manage::ToggleMinimized))
                } else if ctrl_only && has("q") {
                    Some(Action::OverviewManage(Manage::Close))
                } else if ctrl_only && has("f") {
                    Some(Action::OverviewSearch)
                } else if searching && (bare || ctrl_only) && has("BackSpace") {
                    Some(Action::OverviewSearchEdit(if ctrl_only { crate::overview::SearchEdit::Clear } else { crate::overview::SearchEdit::Backspace }))
                } else if !searching && bare && has("slash") {
                    Some(Action::OverviewSearch)
                } else if workspace_action.is_some() {
                    workspace_action
                } else if bare && (has("Return") || has("KP_Enter")) {
                    Some(Action::OverviewConfirm)
                } else if (bare || shift_only) && (has("Tab") || has("ISO_Left_Tab")) {
                    Some(Action::OverviewStep { reverse: shift_only, page: false })
                } else if let Some((_, direction)) = [
                    ("Left", crate::overview::Direction::Left), ("Right", crate::overview::Direction::Right),
                    ("Up", crate::overview::Direction::Up), ("Down", crate::overview::Direction::Down),
                ].into_iter().find(|(key, _)| bare && has(key)) {
                    Some(Action::OverviewDirection(direction))
                } else if bare && (has("Page_Up") || has("Page_Down")) {
                    Some(Action::OverviewStep { reverse: has("Page_Up"), page: true })
                } else if ["Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Super_L", "Super_R", "Meta_L", "Meta_R", "ISO_Level3_Shift", "Caps_Lock", "Num_Lock"].iter().any(|name| has(name)) {
                    return FilterResult::Forward;
                } else {
                    if searching && !modifiers.ctrl && !modifiers.alt && !modifiers.logo {
                        char::from_u32(xkb::keysym_to_utf32(handle.modified_sym())).filter(|ch| !ch.is_control())
                            .map(|ch| Action::OverviewSearchEdit(crate::overview::SearchEdit::Insert(ch)))
                    } else { None }
                };
                // Unrecognized chords must not leave an armed close behind.
                // Modifier-only presses remain forwarded above, allowing the
                // intentional second Ctrl+Q after releasing Ctrl.
                if action.is_none() && state.overview.as_mut().is_some_and(|view| view.disarm_close()) {
                    state.needs_redraw = true;
                }
                state.suppressed_keys.push(keycode);
                return FilterResult::Intercept(action);
            }
            let Some(binding) = binding else {
                // Revoke a pending request even while the shell is opening.
                // There may be no shell: leave both Escape edges to the app.
                if state.quit_offer.pending() && Modifiers::from(modifiers) == Modifiers::default()
                    && handle.modified_sym() == smithay::input::keyboard::Keysym::Escape
                {
                    state.cancel_quit();
                }
                return FilterResult::Forward;
            };
            // Never take a confirmation shortcut from the lock surface,
            // even for a custom binding marked allow_when_locked.
            let allowed = binding.action == Action::ReleasePointer
                || (!state.seat.keyboard_shortcuts_inhibited()
                    && (!state.lock.is_locked() || binding.action == Action::SwitchKeyboardLayout
                        || (binding.allow_when_locked && binding.action != Action::ConfirmQuit)));
            if !allowed {
                return FilterResult::Forward;
            }
            // The live switcher can restore minimized windows even if the
            // desktop has no focus. An exclusive layer still owns its keys.
            if matches!(&binding.action, Action::CycleWindows { .. })
                && !state.can_cycle_windows(modifiers.alt || modifiers.logo)
            {
                return FilterResult::Forward;
            }
            if let Action::FocusDirection(direction) = &binding.action {
                if state.directional_focus_target(*direction).is_none() {
                    return FilterResult::Forward;
                }
            }
            if let Action::AppWindow(action) = &binding.action {
                if !state.can_app_window_action(*action) {
                    return FilterResult::Forward;
                }
            }
            if binding.action == Action::ToggleOverview && !state.can_open_overview() {
                return FilterResult::Forward;
            }
            if binding.action == Action::ToggleFocusIsolation && !state.can_toggle_focus_isolation() {
                return FilterResult::Forward;
            }
            if let Action::SwapTile(direction) = &binding.action {
                if !state.can_swap_tile(*direction) {
                    return FilterResult::Forward;
                }
            }
            if let Action::FocusTile { next } = &binding.action {
                if state.ordered_tile_focus_target(*next).is_none() {
                    return FilterResult::Forward;
                }
            }
            if matches!(&binding.action, Action::FocusOutput { .. } | Action::MoveToOutput { .. })
                && !state.can_switch_outputs()
            {
                return FilterResult::Forward;
            }
            if let Action::FocusPage { next } = &binding.action {
                if state.page_focus_target(*next).is_none() { return FilterResult::Forward; }
            }
            if let Action::SetViewportWidth(width) = &binding.action {
                if state.viewport_width_target(*width).is_none() { return FilterResult::Forward; }
            }
            if let Action::AdjustViewportWidth(change) = &binding.action {
                if !state.can_adjust_viewport_width(*change) { return FilterResult::Forward; }
            }
            if binding.action == Action::CycleViewportColumns && !state.can_cycle_viewport_columns() {
                return FilterResult::Forward;
            }
            if binding.action == Action::ToggleDesktop && !state.can_toggle_desktop() {
                return FilterResult::Forward;
            }
            if let Action::SnapGroup(action) = &binding.action {
                if !state.can_snap_group_action(*action) {
                    return FilterResult::Forward;
                }
            }
            if matches!(&binding.action, Action::SnapGroupSaveSession | Action::SnapGroupRestoreSession
                | Action::SnapGroupSaveProfile(_) | Action::SnapGroupRestoreProfile(_) | Action::SnapGroupLaunchProfile(_))
                && !state.can_snap_group_session_action(&binding.action)
            {
                return FilterResult::Forward;
            }
            if binding.action == Action::SnapAssistNext && !state.can_offer_snap_assist() {
                return FilterResult::Forward;
            }
            if matches!(&binding.action, Action::SnapAssistAccept | Action::SnapAssistCancel)
                && (state.snap_assist.is_none() || !state.can_toggle_desktop()) {
                return FilterResult::Forward;
            }
            if matches!(&binding.action, Action::Snap(_) | Action::RestoreFloating)
                && (!state.can_toggle_desktop() || state.focused_window().is_none())
            {
                return FilterResult::Forward;
            }
            if matches!(&binding.action, Action::NudgeFloating { .. } | Action::PresetFloating(_))
                && state.keyboard_geometry_target(binding.action.clone()).is_none()
            {
                return FilterResult::Forward;
            }
            if let Action::ArrangeWindows(layout) = &binding.action {
                if state.batch_layout_plan(*layout).is_none() {
                    return FilterResult::Forward;
                }
            }
            if binding.action == Action::RestoreArrangedWindows && !state.can_restore_arranged_windows() {
                return FilterResult::Forward;
            }
            if let Action::PlaceFloating(anchor) = &binding.action {
                if state.floating_anchor_target(*anchor).is_none() {
                    return FilterResult::Forward;
                }
            }
            if let Action::NavigateWorkspace { target, follow } = &binding.action {
                if state.workspace_navigation_target(*target, *follow).is_none() {
                    return FilterResult::Forward;
                }
            }
            if matches!(&binding.action, Action::SwitchWorkspace(_) | Action::MoveToWorkspace(_))
                && (!state.can_toggle_desktop() || (matches!(&binding.action, Action::MoveToWorkspace(_))
                    && state.focused_window().is_none()))
            {
                return FilterResult::Forward;
            }
            if binding.action == Action::ConfirmRecording
                && !state.recording_control.as_ref().is_some_and(|control| control.awaiting_confirmation())
            {
                return FilterResult::Forward;
            }
            if let Action::AdjacentWorkspace { next, move_window } = &binding.action {
                let screen = state.focused_window().filter(|_| *move_window)
                    .map(|window| state.window_screen(&window))
                    .unwrap_or_else(|| state.focused_screen());
                if !state.can_toggle_desktop() || state.stack.adjacent_workspace_on(screen, *next).is_none()
                    || (*move_window && state.focused_window().is_none())
                {
                    return FilterResult::Forward;
                }
            }
            if binding.action == Action::LastWorkspace
                && (!state.can_toggle_desktop() || state.stack.last_workspace_on(state.focused_screen()).is_none())
            {
                return FilterResult::Forward;
            }
            if let Action::TileVisible(mode) = &binding.action {
                if state.workspace_tile_targets(*mode).is_none() {
                    return FilterResult::Forward;
                }
            }
            if binding.action == Action::RestoreSnapped && !state.can_restore_snapped() {
                return FilterResult::Forward;
            }
            if matches!(&binding.action, Action::ToggleAutoLayout | Action::ToggleViewport | Action::ToggleStrip) && !state.can_toggle_auto_layout() {
                return FilterResult::Forward;
            }
            // An explicit binding wins over the implicit tap. Its release
            // remains owned by the binding, never by the launcher.
            state.super_tap_armed = None;
            state.suppressed_keys.push(keycode);
            FilterResult::Intercept(Some(binding.action.clone()))
        });
        if key_state == KeyState::Pressed && action.is_none() {
            if let Some(surface) = activation_focus.filter(|surface| keyboard.current_focus().as_ref() == Some(surface)) {
                self.record_activation_input(InputKind::Keyboard, serial, &surface);
            }
            if let Some(surface) = popup_focus.filter(|surface| keyboard.current_focus().as_ref() == Some(surface)) {
                self.record_popup_input(InputKind::Keyboard, serial, &surface);
            }
        }
        // Modifier-only changes must repaint the stationary pointer's preview.
        // Read after keyboard.input so the preview and button release use
        // the same live seat state; do not intercept the modifier itself.
        if let Some(before) = old_shift_mode {
            let mods = keyboard.modifier_state();
            let after = mods.shift && !mods.ctrl && !mods.alt && !mods.logo;
            if before != after {
                self.needs_redraw = true;
            }
        }
        if let Some(argv) = super_tap_spawn {
            spawn::spawn_with_env(&argv, &self.socket_name, self.xwayland_display(), Some(&self.config.cursor));
        }
        if let Some(command) = switcher_command {
            self.switcher_key(command);
        }
        if let Some(Some(action)) = action {
            self.overview_scroll.reset();
            self.run_action(action);
        }
        // Releasing the Alt/Super chord that opened the HUD commits the selection.
        if let Some(switcher) = self.switcher.as_mut() {
            let mods = keyboard.modifier_state();
            switcher.active_modifier_held = mods.alt || mods.logo;
            if !switcher.active_modifier_held {
                self.commit_switcher();
            }
        }
    }

    pub fn run_action(&mut self, action: Action) {
        if !matches!(&action, Action::SnapAssistNext | Action::SnapAssistAccept | Action::SnapAssistCancel) {
            self.clear_snap_assist();
        }
        debug!(?action, "keybinding");
        match action {
            Action::ReloadConfig => self.request_config_reload(),
            Action::ReleasePointer => self.release_pointer_constraint(),
            Action::SwitchVt(vt) => self.request_vt_switch(vt),
            Action::SwitchKeyboardLayout => self.switch_keyboard_layout(),
            Action::ConfirmQuit => self.request_quit(),
            Action::Quit => {
                info!("quit requested");
                self.loop_signal.stop();
            }
            Action::Spawn(argv) => spawn::spawn_with_env(&argv, &self.socket_name, self.xwayland_display(), Some(&self.config.cursor)),
            Action::Screenshot => self.take_user_screenshot(),
            Action::ConfirmRecording => {
                if !self.lock.is_locked()
                    && self.recording_control.as_ref().is_some_and(|control| control.awaiting_confirmation())
                {
                    if let Some(mut control) = self.recording_control.take() {
                        control.confirm(self);
                        self.recording_control = Some(control);
                    }
                }
            }
            Action::CloseWindow => {
                if let Some(window) = self.focused_window() {
                    self.close_window(&window);
                }
            }
            Action::Minimize => {
                if let Some(window) = self.focused_window() {
                    self.minimize(&window);
                }
            }
            Action::RestoreMinimized => {
                if let Some(window) = self.stack.last_minimized().cloned() {
                    self.restore(&window);
                }
            }
            Action::ToggleMaximize => {
                if let Some(window) = self.focused_window() {
                    let maximized = window.toplevel().is_some_and(|t| {
                        t.with_pending_state(|s| {
                            s.states
                                .contains(smithay::reexports::wayland_protocols::xdg::shell::server::xdg_toplevel::State::Maximized)
                        })
                    });
                    self.set_maximized(&window, !maximized);
                }
            }
            Action::CycleWindows { reverse } => self.cycle_windows_action(reverse),
            Action::FocusDirection(direction) => self.focus_direction(direction),
            Action::AppWindow(action) => self.app_window_action(action),
            Action::ToggleDesktop => self.toggle_desktop(),
            Action::ToggleFocusIsolation => self.toggle_focus_isolation(),
            Action::ToggleOverview => self.toggle_overview(),
            Action::ZoomIn => self.step_zoom(1),
            Action::ZoomOut => self.step_zoom(-1),
            Action::ZoomReset => self.reset_zoom(),
            Action::ReducedMotion(request) => self.request_reduced_motion(request),
            Action::ToggleScreenReader => self.toggle_screen_reader(),
            Action::OverviewStep { reverse, page } => self.step_overview(reverse, page),
            Action::OverviewConfirm => self.confirm_overview(),
            Action::OverviewWorkspace(workspace) => self.browse_overview(workspace),
            Action::OverviewMove(workspace) => self.move_selected_overview_window(workspace),
            Action::OverviewDirection(direction) => self.navigate_overview(direction),
            Action::OverviewCancel => self.cancel_overview_or_search(),
            Action::OverviewSearch => self.toggle_overview_search(),
            Action::OverviewManage(action) => self.manage_selected_overview_window(action),
            Action::OverviewSearchEdit(edit) => self.edit_overview_search(edit),
            Action::SwitchWorkspace(workspace) => { self.switch_focused_workspace(workspace); }
            Action::MoveToWorkspace(workspace) => self.move_focused_to_workspace(workspace),
            Action::NavigateWorkspace { target, follow } => self.navigate_workspace(target, follow),
            Action::SwapTile(direction) => self.swap_tile(direction),
            Action::FocusTile { next } => self.focus_tile(next),
            Action::FocusOutput { next } => self.focus_output(next),
            Action::MoveToOutput { next } => self.move_focused_to_output(next),
            Action::TileVisible(mode) => self.tile_workspace(mode),
            Action::RestoreSnapped => self.restore_snapped_workspace(),
            Action::ToggleAutoLayout => self.toggle_auto_layout(),
            Action::ToggleViewport => self.toggle_viewport(),
            Action::ToggleStrip => self.toggle_strip(),
            Action::FocusPage { next } => self.focus_page(next),
            Action::CycleViewportColumns => self.cycle_viewport_columns(),
            Action::AdjustViewportWidth(change) => self.adjust_viewport_width(change),
            Action::SetViewportWidth(width) => self.set_viewport_width(width),
            Action::AdjacentWorkspace { next, move_window } => {
                // A moved window steps from its own screen's workspace.
                let screen = self.focused_window().filter(|_| move_window)
                    .map(|window| self.window_screen(&window))
                    .unwrap_or_else(|| self.focused_screen());
                if let Some(workspace) = self.stack.adjacent_workspace_on(screen, next) {
                    if move_window {
                        self.move_focused_to_workspace(workspace);
                    } else {
                        self.switch_workspace_on(screen, workspace);
                    }
                }
            }
            Action::LastWorkspace => {
                let screen = self.focused_screen();
                if let Some(workspace) = self.stack.last_workspace_on(screen) {
                    self.switch_workspace_on(screen, workspace);
                }
            }
            Action::Snap(side) => {
                if self.can_toggle_desktop() {
                    if let Some(window) = self.focused_window() {
                        self.snap_window(&window, side);
                    }
                }
            }
            Action::SnapAssistNext => self.next_snap_assist(),
            Action::SnapAssistAccept => self.accept_snap_assist(),
            Action::SnapAssistCancel => self.clear_snap_assist(),
            Action::SnapGroup(action) => self.snap_group_action(action),
            Action::SnapGroupSaveSession => self.save_snap_group_session(None),
            Action::SnapGroupRestoreSession => self.restore_snap_group_session(None),
            Action::SnapGroupSaveProfile(name) => self.save_snap_group_session(Some(&name)),
            Action::SnapGroupRestoreProfile(name) => self.restore_snap_group_session(Some(&name)),
            Action::SnapGroupLaunchProfile(name) => self.launch_snap_group_profile(&name),
            Action::PlaceFloating(anchor) => self.place_focused_floating(anchor),
            action @ (Action::NudgeFloating { .. } | Action::PresetFloating(_)) => self.apply_keyboard_geometry(action),
            Action::ArrangeWindows(layout) => self.arrange_windows(layout),
            Action::RestoreArrangedWindows => self.restore_arranged_windows(),
            Action::RestoreFloating => {
                if self.can_toggle_desktop() {
                    if let Some(window) = self.focused_window() {
                        self.restore_floating(&window);
                    }
                }
            }
            Action::ToggleFloating => self.toggle_floating_focused(),
            Action::TogglePin => self.toggle_pin_focused(),
            Action::MoveToScratchpad => self.move_focused_to_scratchpad(),
            Action::ToggleScratchpad => self.toggle_scratchpad(),
            Action::ToggleFullscreen => {
                if let Some(window) = self.focused_window() {
                    let fullscreen = self.top_fullscreen_window().as_ref() == Some(&window);
                    self.set_fullscreen(&window, !fullscreen);
                }
            }
        }
    }

    /// Refresh pointer focus at the same coordinates after changing workspaces;
    /// otherwise the next click could still go to an unmapped surface.
    pub fn refresh_workspace_pointer(&mut self) {
        if let Some(pointer) = self.seat.get_pointer() {
            if !pointer.is_grabbed() {
                let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
                self.on_pointer_motion(pointer.current_location(), time);
            }
        }
    }

    pub(crate) fn on_pointer_motion(&mut self, location: Point<f64, Logical>, time: u32) {
        self.dispatch_pointer_motion(location, time, None);
    }

    /// Smithay's nested backend supplies host positions, not raw device
    /// deltas. Keep a separate baseline while the guest cursor is locked.
    /// These deltas remain limited by the host window and its acceleration.
    fn on_host_pointer_motion(&mut self, location: Point<f64, Logical>, time: u32, utime: u64) {
        if !location.x.is_finite() || !location.y.is_finite() { return; }
        let previous = self.pointer_constraint_state.last_host_position.replace(location);
        if self.pointer_locked() {
            if let Some(previous) = previous {
                let delta = location - previous;
                self.on_relative_pointer_motion(RelativeMotionEvent { delta, delta_unaccel: delta, utime }, time);
            }
        } else {
            self.on_pointer_motion(location, time);
        }
    }

    fn on_relative_pointer_motion(&mut self, event: RelativeMotionEvent, time: u32) {
        // Both accelerated and raw deltas travel over Wayland as signed
        // 24.8 fixed-point values. Reject the whole malformed sample before
        // changing cursor/focus/grab state; clipping axes independently
        // would fabricate a different motion vector.
        if ![event.delta.x, event.delta.y, event.delta_unaccel.x, event.delta_unaccel.y]
            .into_iter().all(valid_pointer_wire_value)
        {
            return;
        }
        if let Some(pointer) = self.seat.get_pointer() {
            self.dispatch_pointer_motion(pointer.current_location() + event.delta, time, Some(event));
        }
    }

    fn dispatch_pointer_motion(&mut self, location: Point<f64, Logical>, time: u32, relative: Option<RelativeMotionEvent>) {
        if !location.x.is_finite() || !location.y.is_finite() { return; }
        let Some(pointer) = self.seat.get_pointer() else {
            return;
        };
        let previous = pointer.current_location();
        let constrained = self.constrain_pointer_motion(location);
        let Some(mut location) = constrained.as_ref().map(|(position, _, _)| *position)
            .or_else(|| {
                let space = &self.space;
                route_pointer(previous, location, relative.is_some(),
                    || space.outputs().filter_map(move |output| space.output_geometry(output)))
            }) else { return; };
        if let Some((position, surface, origin)) = &constrained {
            location = *position;
            if self.pointer_locked() {
                self.cancel_client_gesture(time);
                if let Some(event) = relative {
                    pointer.relative_motion(self, Some((surface.clone(), *origin)), &event);
                    pointer.frame(self);
                }
                return;
            }
        }
        if let Some((button, mut press)) = self.overview_pointer_press {
            press.advance(location, self.overview_hit(location));
            self.overview_pointer_press = Some((button, press));
            self.set_overview_drag(Some(press));
        }
        if self.assist_pointer.active() { self.assist_pointer.motion(location); }
        self.advance_ssd_move(location, time);
        let ssd = if constrained.is_none() && !pointer.is_grabbed() && self.ssd_input_allowed() {
            self.ssd_hit_test(location)
        } else { None };
        self.set_ssd_hover(ssd.as_ref());
        let mut hovered_window = None;
        let under = if let Some((_, surface, origin)) = constrained {
            Some((surface, origin))
        } else if self.overview.is_some() || self.assist_pointer.active()
            || (!pointer.is_grabbed() && self.assist_card_at(location).is_some()) {
            None
        } else {
            self.hit_test(location).map(|(hit, surface, loc)| {
                if let Hit::Window(window) = hit {
                    hovered_window = Some(window);
                }
                (surface, loc)
            })
        };
        // Passive pointer hover is not permission to interrupt another
        // direct contact. Keep keyboard focus/stacking stable through a pen
        // stroke or touch sequence, while still routing the mouse normally.
        if self.config.focus_follows_mouse
            && !self.lock.is_locked()
            && self.overview.is_none()
            && self.popup_grab.is_none()
            && !pointer.is_grabbed()
            && !self.assist_pointer.active()
            && !self.assist_touch.active()
            && !self.touch_input.has_contacts()
            && !self.tablet_contact_active()
        {
            if let Some(window) = hovered_window {
                // Hovering a parent blocked by its focused modal dialog is a no-op.
                if self.stack.is_on_active_workspace(&window)
                    && self.focused_window() != Some(self.modal_target(&window))
                {
                    self.activate_window(&window);
                }
            }
        }
        // End before sending leave/enter. A different surface must never
        // inherit a partially completed gesture (even in the same client).
        if self.client_gesture.as_ref().is_some_and(|gesture|
            under.as_ref().map(|(surface, _)| surface) != Some(&gesture.surface)
            || previous != location || pointer.is_grabbed())
        {
            self.cancel_client_gesture(time);
        }
        let relative_focus = relative.as_ref().and_then(|_| under.clone());
        pointer.motion(
            self,
            under,
            &MotionEvent {
                location,
                serial: SERIAL_COUNTER.next_serial(),
                time,
            },
        );
        if let Some(event) = relative {
            pointer.relative_motion(self, relative_focus, &event);
        }
        pointer.frame(self);
        self.refresh_pointer_constraints();
        self.refresh_overview_cursor();
        self.update_hot_corner(location);
        // A magnified scene pans with the pointer, so every move repaints.
        if crate::zoom::is_zoomed(self.zoom_factor) { self.needs_redraw = true; }
        if self.dnd_icon.is_some() || self.pointer_constrained()
            || !matches!(self.effective_cursor_status(), smithay::input::pointer::CursorImageStatus::Named(_))
            || native_named_cursor_moved(previous, pointer.current_location(), &self.effective_cursor_status(),
                self.software_named_cursor() || self.extra_outputs.iter().any(|output| output.backend.is_native()))
        {
            self.needs_redraw = true;
        }
    }

    /// A physical unplug is not an intentional release of a shell action.
    /// Keep ordinary client button balancing, but disarm compositor picks.
    #[cfg_attr(not(any(feature = "native-session", test)), allow(dead_code))]
    pub(crate) fn release_removed_buttons(&mut self, buttons: &[u32], time: u32) {
        if buttons.is_empty() { return; }
        if buttons.contains(&BTN_LEFT) { self.ssd_pressed_button = None; self.last_titlebar_click = None; }
        if self.overview_pointer_press.is_some_and(|(button, _)| buttons.contains(&button)) {
            self.cancel_overview_press();
        }
        if buttons.iter().any(|button| self.assist_pointer.owns(*button)) {
            self.assist_pointer.cancel();
        }
        self.clear_drag_snap();
        // Reorder commits on the last pointer release; discard its preview
        // before an unplug can be mistaken for a deliberate drop.
        self.cancel_strip_reorder();
        self.invalidate_activation_tokens();
        for &button in buttons { self.on_pointer_button(button, ButtonState::Released, time); }
    }

    pub(crate) fn dispatch_pointer_button(&mut self, button: u32, button_state: ButtonState, time: u32) {
        match button_state {
            ButtonState::Pressed => if !self.buttons_down.contains(&button) { self.buttons_down.push(button); },
            ButtonState::Released => self.buttons_down.retain(|held| *held != button),
        }
        if button_state == ButtonState::Pressed {
            self.super_tap_armed = None;
        }
        let Some(pointer) = self.seat.get_pointer() else {
            return;
        };
        if button_state == ButtonState::Released && self.ssd_buttons.contains(&button) {
            self.on_ssd_button(button, button_state, time);
            return;
        }
        if button_state == ButtonState::Released {
            if let Some(index) = self.modal_blocked_buttons.iter().position(|held| *held == button) {
                self.modal_blocked_buttons.swap_remove(index);
                return;
            }
        }
        if self.assist_pointer.forget_orphan(button) && button_state == ButtonState::Released { return; }
        if consume_discarded(&mut self.discarded_overview_buttons, button, button_state == ButtonState::Pressed) {
            return;
        }
        if button_state == ButtonState::Released && self.overview_buttons.contains(&button) {
            self.overview_buttons.retain(|b| *b != button);
            if let Some((_, mut press)) = self.overview_pointer_press.take().filter(|(b, _)| *b == button) {
                let location = pointer.current_location();
                press.advance(location, self.overview_hit(location));
                self.release_overview_press(press);
            }
            return;
        }
        if self.overview.is_some() || !self.overview_buttons.is_empty() || !self.overview_touches.is_empty() {
            if button_state == ButtonState::Pressed {
                self.overview_scroll.reset();
                if self.overview.is_some() && self.overview_buttons.is_empty() && self.overview_touches.is_empty() && button == BTN_LEFT {
                    let location = pointer.current_location();
                    self.overview_pointer_press = Some((button, self.begin_overview_press(location)));
                } else {
                    self.cancel_overview_press();
                }
                if !self.overview_buttons.contains(&button) { self.overview_buttons.push(button); }
            }
            return;
        }
        if self.assist_pointer.active() {
            if button_state == ButtonState::Pressed { self.assist_pointer.extra(button); }
            else {
                let location = pointer.current_location();
                self.assist_pointer.motion(location);
                if let Some(card) = self.assist_pointer.release(button) {
                    if self.assist_card_at(location).as_ref() == Some(&card) { self.accept_assist_card(card); }
                }
                if !self.assist_pointer.active() { self.refresh_workspace_pointer(); }
            }
            return;
        }
        let popup_ended = self.refresh_popup_grab();
        let outside_popup = button_state == ButtonState::Pressed
            && pointer.with_grab(|_, grab| grab.is::<smithay::desktop::PopupPointerGrab<Self>>()).unwrap_or(false)
            && self.popup_grab.as_ref().is_some_and(|grab| {
                let root = grab.keyboard_grab_start_data().focus.as_ref();
                self.hit_test(pointer.current_location()).map_or(true, |(_, surface, _)| {
                    root.map_or(true, |root| !self.surface_belongs_to_root(&surface, root))
                })
            });
        if outside_popup {
            // Dismiss before delivering the press: the normal path below must
            // both focus its recipient and establish the implicit click grab.
            // A still-held older button remains owned by the drain grab.
            self.dismiss_popup_grab();
        }
        if popup_ended || outside_popup {
            self.update_focus();
            self.refresh_workspace_pointer();
        }
        if self.on_ssd_button(button, button_state, time) { return; }
        if button_state == ButtonState::Pressed { self.last_titlebar_click = None; }
        if button_state == ButtonState::Pressed {
            let modified = self.seat.get_keyboard().is_some_and(|keyboard| {
                let mods = keyboard.modifier_state();
                mods.logo || mods.ctrl || mods.alt || mods.shift
            });
            if button == BTN_LEFT && !modified && !pointer.is_grabbed() && !self.assist_touch.active()
                && !self.touch_input.has_contacts() {
                if let Some(card) = self.assist_card_at(pointer.current_location()) {
                    self.assist_pointer.begin(button,card,pointer.current_location());
                    self.refresh_workspace_pointer();
                    return;
                }
            }
            self.clear_snap_assist();
            // Hover over a card had no client focus. Refresh before a normal
            // outside/secondary click so its press and release stay paired.
            self.refresh_workspace_pointer();
        }
        let serial = SERIAL_COUNTER.next_serial();
        let was_grabbed = pointer.is_grabbed();
        if button_state == ButtonState::Pressed && !was_grabbed {
            let location = pointer.current_location();
            let hit = self.hit_test(location);
            let modifiers = self.seat.get_keyboard().map(|keyboard| keyboard.modifier_state());
            let super_held = modifiers.as_ref().is_some_and(|mods| mods.logo);
            let shift_held = modifiers.as_ref().is_some_and(|mods| mods.shift);
            if let (true, Some((Hit::Window(window), _, _))) = (super_held, &hit) {
                if !self.lock.is_locked() && (button == BTN_LEFT || button == BTN_RIGHT) {
                    let start = GrabStartData {
                        focus: None,
                        button,
                        location,
                    };
                    let seat = self.seat.clone();
                    if button == BTN_LEFT {
                        if shift_held && self.stack.strip_enabled() && self.config.strip_pointer_reorder {
                            self.start_strip_reorder(&seat, window, start, serial);
                        } else {
                            self.start_move(&seat, window.clone(), start, serial);
                        }
                    } else if self.start_viewport_boundary_resize(&seat, window, GrabStartData { focus: None, button, location }, serial) {
                        // The dedicated grab consumes the press and release.
                    } else if self.stack.strip_enabled() && self.config.viewport_boundary_resize {
                        // Do not silently abandon strip mode on a rejected divider.
                    } else if let Some(geometry) = self.space.element_geometry(window) {
                        let edges = nearest_corner(geometry, location);
                        self.start_resize(
                            &seat,
                            ResizeStart {
                                window: window.clone(),
                                edges,
                                start,
                            },
                            serial,
                        );
                    }
                }
            } else if let Some((hit, surface, _)) = &hit {
                self.focus_on_press(hit);
                // A parent blocked by its modal dialog only raises the dialog.
                if self.input_blocked_by_modal(surface) {
                    if !self.modal_blocked_buttons.contains(&button) { self.modal_blocked_buttons.push(button); }
                    return;
                }
            }
        }
        pointer.button(
            self,
            &ButtonEvent {
                button,
                state: button_state,
                serial,
                time,
            },
        );
        pointer.frame(self);
        if button_state == ButtonState::Released {
            // Finish the current drop before the next move in this dispatch.
            self.poll_zone_profile();
        }
        if button_state == ButtonState::Pressed
            && pointer.with_grab(|_, grab| grab.is::<smithay::input::pointer::ClickGrab<Self>>()).unwrap_or(false)
        {
            if let Some(surface) = pointer.current_focus() {
                self.record_activation_input(InputKind::Pointer, serial, &surface);
            }
        }
        // A press inside a live popup grab may open a submenu; it is recorded
        // separately so it cannot mint an activation token.
        if button_state == ButtonState::Pressed
            && pointer.with_grab(|_, grab| grab.is::<smithay::desktop::PopupPointerGrab<Self>>()
                && self.popup_grab.as_ref().is_some_and(|grab| !grab.has_ended())).unwrap_or(false)
        {
            if let Some(surface) = pointer.current_focus() {
                self.record_popup_input(InputKind::Pointer, serial, &surface);
            }
        }
        if button_state == ButtonState::Pressed && button == BTN_LEFT
            && self.seat.get_keyboard().is_some_and(|keyboard| Modifiers::from(&keyboard.modifier_state()) == Modifiers::default())
        {
            self.rearm_pointer_constraint();
        }
        if was_grabbed && !pointer.is_grabbed() {
            // Re-hit-test after releasing a compositor grab. Its last motion
            // may have moved the cell boundary underneath the stationary mouse.
            self.refresh_workspace_pointer();
        }
    }

    fn on_pointer_axis<B: InputBackend>(&mut self, event: &B::PointerAxisEvent, axis_motion: bool) {
        let source = event.source();
        if self.overview.is_some() {
            let device = event.device().id();
            for axis in [Axis::Horizontal, Axis::Vertical] {
                if axis_payload(event.amount(axis), event.amount_v120(axis), source).2 {
                    self.overview_scroll.stop_stream(&device, source, axis);
                }
            }
            // Do not select a stream or hit-test a modal for a passive
            // frame. In particular a trailing stop from another pad or axis
            // must not erase the current fractional scroll.
            if !axis_motion { return; }
            let step = |axis| overview_axis(event.amount(axis), event.amount_v120(axis), source);
            self.scroll_overview_axes(step(Axis::Vertical), step(Axis::Horizontal),
                Some((&device, source)), event.time_msec());
            return;
        }
        // A consumed drag may have closed the modal but still own contacts.
        if !self.overview_buttons.is_empty() || !self.overview_touches.is_empty() { return; }
        if self.assist_pointer.active() { return; }
        if self.snap_assist.is_some() {
            if !axis_motion { return; }
            self.clear_snap_assist();
            self.refresh_workspace_pointer();
        }
        let Some(pointer) = self.seat.get_pointer() else {
            return;
        };
        let mut frame = AxisFrame::new(event.time_msec()).source(source);
        let mut nonempty = false;
        for axis in [Axis::Horizontal, Axis::Vertical] {
            let (amount, v120, stop) = axis_payload(event.amount(axis), event.amount_v120(axis), source);
            if amount != 0.0 {
                nonempty = true;
                frame = frame.value(axis, amount).relative_direction(axis, event.relative_direction(axis));
                if let Some(discrete) = v120 {
                    frame = frame.v120(axis, discrete);
                }
            } else if stop {
                nonempty = true;
                frame = frame.stop(axis);
            }
        }
        // Scrolling over a parent blocked by its modal dialog does nothing.
        if nonempty && !pointer.current_focus().is_some_and(|surface| self.input_blocked_by_modal(&surface)) {
            pointer.axis(self, frame);
            pointer.frame(self);
        }
    }

    pub(crate) fn on_touch_down(&mut self, slot: smithay::backend::input::TouchSlot, location: Point<f64, Logical>, time: u32) {
        if !location.x.is_finite() || !location.y.is_finite() { return; }
        let Some(touch) = self.seat.get_touch() else {
            return;
        };
        if self.assist_touch.active() {
            self.assist_touch.extra(slot);
            return;
        }
        if !self.touch_input.has_contacts() && !touch.is_grabbed() && !self.assist_pointer.active() {
            if let Some(card) = self.assist_card_at(location) {
                self.assist_touch.begin(slot,card,location);
                return;
            }
        }
        self.clear_snap_assist();
        if !self.touch_input.begin(TouchMotionEvent { slot, location, time }) {
            return;
        }
        let hit = self.hit_test(location);
        if !touch.is_grabbed() {
            if let Some((target, _, _)) = &hit {
                self.focus_on_press(target);
            }
        }
        // A touch on a parent blocked by its modal dialog has no client target.
        let under = hit
            .filter(|(_, surface, _)| !self.input_blocked_by_modal(surface))
            .map(|(_, surface, loc)| (surface, loc));
        let serial = SERIAL_COUNTER.next_serial();
        self.touch_input.set_contact_serial(slot, serial);
        let activation_focus = if touch.is_grabbed() { None } else { under.as_ref().map(|(surface, _)| surface.clone()) };
        touch.down(
            self,
            under,
            &DownEvent {
                slot,
                location,
                serial,
                time,
            },
        );
        if touch.has_grab(serial) {
            if let Some(surface) = activation_focus {
                self.remember_touch_origin(&surface);
                let popup_owned = self.popup_grab.as_ref().is_some_and(|grab| {
                    !grab.has_ended() && grab.keyboard_grab_start_data().focus.as_ref()
                        .is_some_and(|root| self.surface_belongs_to_root(&surface, root))
                });
                if popup_owned {
                    self.record_popup_input(InputKind::Touch, serial, &surface);
                } else {
                    self.record_activation_input(InputKind::Touch, serial, &surface);
                }
            }
        }
    }
}

#[cfg(test)]
mod activation_tests {
    use super::*;
    use crate::test_support::{TestClient, TestServer};
    use wayland_client::protocol::wl_surface::WlSurface;

    fn ssd_click(server: &mut TestServer, point: Point<f64, Logical>, button: u32) {
        server.state.on_pointer_motion(point, 1);
        server.state.on_pointer_button(button, ButtonState::Pressed, 2);
        server.state.on_pointer_button(button, ButtonState::Released, 3);
    }

    #[test]
    fn ssd_close_click_sends_close_without_client_pointer_buttons() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.ssd_window(&mut client, 300, 200);
        server.state.space.map_element(window.window.clone(), (100, 100), true);
        client.data.pointer_buttons.clear();
        assert!(server.state.ssd_pressed_button.is_none());
        assert!(server.state.ssd_buttons.is_empty());
        assert!(server.state.last_titlebar_click.is_none());
        assert!(server.state.ssd_hit_test((116.0, 84.0).into()).is_some());
        ssd_click(&mut server, (116.0, 84.0).into(), BTN_LEFT);
        server.roundtrip(&mut client);
        assert!(client.data.close_requests.contains(&window.toplevel));
        assert!(client.data.pointer_buttons.is_empty());
    }

    #[test]
    fn ssd_buttons_toggle_maximize_inside_work_area_and_minimize() {
        use smithay::reexports::wayland_protocols::xdg::shell::server::xdg_toplevel;
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.ssd_window(&mut client, 300, 200);
        server.state.space.map_element(window.window.clone(), (100, 100), true);
        ssd_click(&mut server, (156.0, 84.0).into(), BTN_LEFT);
        assert!(window.window.toplevel().unwrap().with_pending_state(|state|
            state.states.contains(xdg_toplevel::State::Maximized)));
        let area = server.state.usable_area();
        assert_eq!(server.state.space.element_location(&window.window).unwrap().y, area.loc.y + 32);
        ssd_click(&mut server, (f64::from(area.loc.x + 56), f64::from(area.loc.y + 16)).into(), BTN_LEFT);
        assert!(!window.window.toplevel().unwrap().with_pending_state(|state|
            state.states.contains(xdg_toplevel::State::Maximized)));
        let loc = server.state.space.element_location(&window.window).unwrap();
        ssd_click(&mut server, (f64::from(loc.x + 36), f64::from(loc.y - 16)).into(), BTN_LEFT);
        assert!(server.state.stack.is_minimized(&window.window));
    }

    #[test]
    fn ssd_outer_border_hover_and_drag_reuse_directional_resize_grab() {
        use smithay::input::pointer::{CursorIcon, CursorImageStatus};
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.ssd_window(&mut client, 300, 200);
        server.state.space.map_element(window.window.clone(), (100, 100), true);
        server.state.on_pointer_motion((402.0, 180.0).into(), 1);
        assert!(matches!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::EResize)));
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
        server.state.on_pointer_motion((442.0, 180.0).into(), 3);
        assert!(matches!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::EResize)));
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 4);
        server.roundtrip(&mut client);
        assert_eq!(client.latest_toplevel_size(&window.toplevel), Some((340, 200)));
        server.state.on_pointer_motion((200.0, 180.0).into(), 5);
        assert!(!matches!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::EResize)));
    }

    #[test]
    fn ssd_double_titlebar_click_toggles_maximize_and_middle_click_minimizes() {
        use smithay::reexports::wayland_protocols::xdg::shell::server::xdg_toplevel;
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.ssd_window(&mut client, 300, 200);
        server.state.space.map_element(window.window.clone(), (100, 100), true);
        ssd_click(&mut server, (250.0, 84.0).into(), BTN_LEFT);
        ssd_click(&mut server, (250.0, 84.0).into(), BTN_LEFT);
        assert!(window.window.toplevel().unwrap().with_pending_state(|state|
            state.states.contains(xdg_toplevel::State::Maximized)));
        let loc = server.state.space.element_location(&window.window).unwrap();
        ssd_click(&mut server, (f64::from(loc.x + 150), f64::from(loc.y - 16)).into(), 0x112);
        assert!(server.state.stack.is_minimized(&window.window));
    }

    #[test]
    fn ssd_button_release_outside_or_after_device_loss_cannot_activate() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.ssd_window(&mut client, 300, 200);
        server.state.space.map_element(window.window.clone(), (100, 100), true);
        server.state.on_pointer_motion((116.0, 84.0).into(), 1);
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
        server.state.on_pointer_motion((220.0, 160.0).into(), 3);
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 4);
        server.roundtrip(&mut client);
        assert!(client.data.close_requests.is_empty());
        server.state.on_pointer_motion((116.0, 84.0).into(), 5);
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 6);
        server.state.release_removed_buttons(&[BTN_LEFT], 7);
        server.roundtrip(&mut client);
        assert!(client.data.close_requests.is_empty());
        assert!(client.data.pointer_buttons.is_empty());
    }

    #[test]
    fn csd_and_undecorated_windows_never_acquire_ssd_hover_or_offsets() {
        use wayland_protocols::xdg::decoration::zv1::client::zxdg_toplevel_decoration_v1::Mode;
        let mut server = TestServer::new();
        let mut client = server.connect();
        let csd = server.decorated_window(&mut client, 300, 200, Mode::ClientSide);
        let plain = server.window(&mut client, 300, 200);
        for window in [&csd, &plain] {
            server.state.activate_window(&window.window);
            server.state.space.map_element(window.window.clone(), (100, 100), true);
            assert!(!crate::ssd::window_has_ssd(&window.window, false));
            server.state.on_pointer_motion((116.0, 84.0).into(), 1);
            assert!(server.state.ssd_hover.is_none());
            assert!(server.state.ssd_hover_cursor.is_none());
            assert_eq!(server.state.space.element_location(&window.window), Some((100, 100).into()));
        }
    }

    #[test]
    fn ssd_hover_is_cleared_by_lock_and_closed_or_occluded_windows() {
        use smithay::input::pointer::{CursorIcon, CursorImageStatus};
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.ssd_window(&mut client, 300, 200);
        server.state.space.map_element(window.window.clone(), (100, 100), true);
        server.state.on_pointer_motion((116.0, 84.0).into(), 1);
        assert!(server.state.ssd_hover.is_some());
        assert!(matches!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::Pointer)));
        server.state.lock = crate::state::LockState::Locked;
        server.state.on_pointer_motion((116.0, 84.0).into(), 2);
        assert!(server.state.ssd_hover.is_none());
        assert!(server.state.ssd_hover_cursor.is_none());
        server.state.lock = crate::state::LockState::Unlocked;
        let cover = server.window(&mut client, 300, 200);
        server.state.space.map_element(cover.window.clone(), (90, 60), true);
        server.state.on_pointer_motion((116.0, 84.0).into(), 3);
        assert!(server.state.ssd_hover.is_none(), "an upper CSD client owns these pixels");
        server.state.minimize(&cover.window);
        server.state.on_pointer_motion((116.0, 84.0).into(), 4);
        assert!(server.state.ssd_hover.is_some());
        window.toplevel.destroy();
        window.xdg.destroy();
        window.surface.destroy();
        server.roundtrip(&mut client);
        server.state.refresh_workspace_pointer();
        assert!(server.state.ssd_hover.is_none());
    }

    #[test]
    fn ssd_move_drag_keeps_titlebar_reachable_and_cancels_double_click_intent() {
        use smithay::input::pointer::{CursorIcon, CursorImageStatus};
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.ssd_window(&mut client, 300, 200);
        server.state.space.map_element(window.window.clone(), (100, 100), true);
        server.state.on_pointer_motion((250.0, 84.0).into(), 1);
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
        assert!(matches!(server.state.effective_cursor_status(), CursorImageStatus::Named(CursorIcon::Grabbing)));
        server.state.on_pointer_motion((250.0, 0.0).into(), 3);
        assert_eq!(server.state.space.element_location(&window.window).unwrap().y, server.state.usable_area().loc.y + 32);
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 4);
        assert!(server.state.last_titlebar_click.is_none());
        assert!(client.data.pointer_buttons.is_empty());
    }

    #[test]
    fn ssd_armed_release_is_drained_after_overview_opens() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.ssd_window(&mut client, 300, 200);
        server.state.space.map_element(window.window.clone(), (100, 100), true);
        server.state.on_pointer_motion((116.0, 84.0).into(), 1);
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
        server.state.toggle_overview();
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 3);
        server.roundtrip(&mut client);
        assert!(server.state.ssd_buttons.is_empty());
        assert!(server.state.ssd_pressed_button.is_none());
        assert!(client.data.close_requests.is_empty());
    }

    #[test]
    fn ssd_double_click_requires_same_window_within_four_hundred_milliseconds() {
        use smithay::reexports::wayland_protocols::xdg::shell::server::xdg_toplevel;
        let mut server = TestServer::new();
        let mut client = server.connect();
        let first = server.ssd_window(&mut client, 200, 160);
        let second = server.ssd_window(&mut client, 200, 160);
        server.state.space.map_element(first.window.clone(), (50, 100), true);
        server.state.space.map_element(second.window.clone(), (400, 100), true);
        ssd_click(&mut server, (200.0, 84.0).into(), BTN_LEFT);
        ssd_click(&mut server, (550.0, 84.0).into(), BTN_LEFT);
        assert!(!second.window.toplevel().unwrap().with_pending_state(|state|
            state.states.contains(xdg_toplevel::State::Maximized)));
        server.state.last_titlebar_click = Some((second.window.clone(),
            std::time::Instant::now() - std::time::Duration::from_millis(401)));
        ssd_click(&mut server, (550.0, 84.0).into(), BTN_LEFT);
        assert!(!second.window.toplevel().unwrap().with_pending_state(|state|
            state.states.contains(xdg_toplevel::State::Maximized)));
    }

    #[test]
    fn ssd_double_click_on_a_maximized_titlebar_restores_instead_of_remaximizing() {
        use smithay::reexports::wayland_protocols::xdg::shell::server::xdg_toplevel;
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.ssd_window(&mut client, 300, 200);
        server.state.space.map_element(window.window.clone(), (100, 100), true);
        server.state.set_maximized(&window.window, true);
        ssd_click(&mut server, (150.0, 16.0).into(), BTN_LEFT);
        ssd_click(&mut server, (150.0, 16.0).into(), BTN_LEFT);
        assert!(!window.window.toplevel().unwrap().with_pending_state(|state|
            state.states.contains(xdg_toplevel::State::Maximized)));
    }

    #[test]
    fn ssd_single_titlebar_click_preserves_fixed_placement_until_real_drag() {
        use smithay::reexports::wayland_protocols::xdg::shell::server::xdg_toplevel;
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.ssd_window(&mut client, 300, 200);
        server.state.set_maximized(&window.window, true);
        ssd_click(&mut server, (150.0, 16.0).into(), BTN_LEFT);
        assert!(window.window.toplevel().unwrap().with_pending_state(|state|
            state.states.contains(xdg_toplevel::State::Maximized)));
        server.state.set_maximized(&window.window, false);
        server.state.snap_window(&window.window, crate::wm::geometry::SnapSide::Left);
        server.state.last_titlebar_click = None;
        ssd_click(&mut server, (150.0, 16.0).into(), BTN_LEFT);
        assert!(server.state.is_snapped(&window.window));
        server.state.last_titlebar_click = None;
        server.state.on_pointer_motion((150.0, 16.0).into(), 5);
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 6);
        server.state.on_pointer_motion((180.0, 50.0).into(), 7);
        assert!(!server.state.is_snapped(&window.window));
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 8);
    }

    #[test]
    fn ssd_overview_roundtrip_permanently_cancels_an_armed_close() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.ssd_window(&mut client, 300, 200);
        server.state.space.map_element(window.window.clone(), (100, 100), true);
        server.state.on_pointer_motion((116.0, 84.0).into(), 1);
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 2);
        server.state.toggle_overview();
        server.state.close_overview();
        server.state.cancel_overview_exit();
        server.state.on_pointer_motion((116.0, 84.0).into(), 3);
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 4);
        server.roundtrip(&mut client);
        assert!(client.data.close_requests.is_empty());
    }

    #[test]
    fn super_tap_arms_only_for_an_isolated_new_press() {
        let mut server = TestServer::new();
        // Do not launch anything: inspect the pending authorization before
        // each release, then explicitly retire the positive test case.
        server.state.config.super_tap_command = Some(vec!["true".into()]);
        let left = 133u32.into();
        let right = 134u32.into();
        let a = 38u32.into();
        server.state.on_key(left, KeyState::Pressed, 1);
        assert_eq!(server.state.super_tap_armed, Some(left));
        server.state.super_tap_armed = None;
        server.state.on_key(left, KeyState::Released, 2);

        for (first, second) in [(a, left), (left, a), (left, right), (right, left)] {
            server.state.on_key(first, KeyState::Pressed, 3);
            server.state.on_key(second, KeyState::Pressed, 4);
            assert!(server.state.super_tap_armed.is_none());
            server.state.on_key(first, KeyState::Released, 5);
            assert!(server.state.super_tap_armed.is_none());
            server.state.on_key(second, KeyState::Released, 6);
        }

        // Direct backend-independent button and gesture paths must revoke
        // the pending tap, even when the rest of the interaction is rejected.
        server.state.on_key(left, KeyState::Pressed, 7);
        assert_eq!(server.state.super_tap_armed, Some(left));
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 8);
        assert!(server.state.super_tap_armed.is_none());
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 9);
        server.state.on_key(left, KeyState::Released, 10);

        server.state.on_key(left, KeyState::Pressed, 11);
        assert_eq!(server.state.super_tap_armed, Some(left));
        server.state.begin_input_gesture(Kind::Pinch, "test".into(), 2, 12);
        assert!(server.state.super_tap_armed.is_none());
        server.state.on_key(left, KeyState::Released, 13);
    }

    #[test]
    fn axis_payload_keeps_high_resolution_motion_stop_and_wire_bounds() {
        assert_eq!(axis_payload(Some(0.5), Some(8.0), AxisSource::Wheel), (0.5, Some(8), false));
        assert_eq!(axis_payload(None, Some(30.0), AxisSource::Wheel), (3.75, Some(30), false));
        assert_eq!(axis_payload(Some(0.0), Some(-120.0), AxisSource::WheelTilt), (-15.0, Some(-120), false));
        assert_eq!(axis_payload(Some(-0.25), None, AxisSource::Finger), (-0.25, None, false));
        assert_eq!(axis_payload(Some(0.0), None, AxisSource::Finger), (0.0, None, true));
        assert_eq!(axis_payload(None, None, AxisSource::Finger), (0.0, None, false));
        for invalid in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY, 1e30] {
            assert_eq!(axis_payload(Some(invalid), Some(invalid), AxisSource::Wheel), (0.0, None, false));
            assert_eq!(axis_payload(Some(invalid), None, AxisSource::Finger), (0.0, None, false));
        }
        assert_eq!(axis_payload(Some(2.0), Some(0.5), AxisSource::Wheel), (2.0, None, false));
        assert_eq!(axis_payload(Some(2.0), Some(120.0), AxisSource::Finger), (2.0, None, false));
        assert_eq!(overview_axis(None, Some(30.0), AxisSource::Wheel), (0.25, true));
        assert_eq!(overview_axis(Some(12.0), None, AxisSource::Finger), (0.25, false));
    }

    #[test]
    fn non_finite_touch_down_does_not_create_a_contact() {
        for location in [(f64::NAN, 10.0), (10.0, f64::INFINITY)] {
            let mut server = TestServer::new();
            server.state.on_touch_down(Some(0).into(), location.into(), 1);
            assert!(!server.state.touch_input.has_contacts());
        }
    }

    #[test]
    fn touch_window_request_does_not_reactivate_an_unfocused_window() {
        let mut server = TestServer::new();
        let mut app = server.connect();
        let target = server.window(&mut app, 300, 200);
        let other = server.window(&mut app, 300, 200);
        server.state.activate_window(&target.window);
        let location = server.state.space.element_geometry(&target.window).unwrap().loc.to_f64()
            + Point::from((30.0, 30.0));
        server.state.on_touch_down(Some(0).into(), location, 1);
        let seat = server.state.seat.clone();
        let serial = seat.get_touch().unwrap().with_grab(|serial, _| serial).unwrap();
        let start = crate::grabs::client_touch_grab_start(&server.state, &seat, &target.server_surface, serial).unwrap();
        server.state.activate_window(&other.window);
        server.state.start_touch_move(&seat, target.window, start, serial);
        assert_eq!(server.state.focused_window(), Some(other.window));
        assert!(!server.state.touch_window_grab_active());
    }

    #[test]
    fn touch_window_requests_reject_multiple_contacts_and_reused_initiating_slot() {
        use wayland_client::protocol::wl_touch;
        use wayland_protocols::xdg::shell::client::xdg_toplevel::ResizeEdge;

        for resize in [false, true] {
            let mut server = TestServer::new();
            let mut app = server.connect();
            let window = server.window(&mut app, 300, 200);
            server.state.space.map_element(window.window.clone(), (100, 100), true);
            let first = Some(0).into();
            let second = Some(1).into();
            server.state.on_touch_down(first, (120.0, 120.0).into(), 1);
            server.state.on_touch_frame();
            server.roundtrip(&mut app);
            let serial = app.data.touch_events.iter().find_map(|event| match event {
                wl_touch::Event::Down { serial, id: 0, .. } => Some(*serial),
                _ => None,
            }).unwrap();
            server.state.on_touch_down(second, (140.0, 140.0).into(), 2);
            server.state.on_touch_frame();
            for reused in [false, true] {
                if reused {
                    server.state.on_touch_up(first, 3);
                    server.state.on_touch_down(first, (120.0, 120.0).into(), 4);
                    server.state.on_touch_up(second, 5);
                    server.state.on_touch_frame();
                }
                if resize {
                    window.toplevel.resize(app.data.seat.as_ref().unwrap(), serial, ResizeEdge::Right);
                } else {
                    window.toplevel._move(app.data.seat.as_ref().unwrap(), serial);
                }
                server.roundtrip(&mut app);
                assert!(!server.state.touch_window_grab_active(), "resize={resize}, reused={reused}");
                assert!(!app.data.touch_events.iter().any(|event| matches!(event, wl_touch::Event::Cancel)));
                assert_eq!(server.state.space.element_location(&window.window), Some((100, 100).into()));
            }
        }
    }

    #[test]
    fn new_single_touch_sequence_authorizes_a_window_move_after_slot_reuse() {
        use wayland_client::protocol::wl_touch;

        let mut server = TestServer::new();
        let mut app = server.connect();
        let window = server.window(&mut app, 300, 200);
        server.state.space.map_element(window.window.clone(), (100, 100), true);
        let slot = Some(0).into();
        server.state.on_touch_down(slot, (120.0, 120.0).into(), 1);
        server.state.on_touch_up(slot, 2);
        server.state.on_touch_frame();
        server.roundtrip(&mut app);
        app.data.touch_events.clear();
        server.state.on_touch_down(slot, (120.0, 120.0).into(), 3);
        server.state.on_touch_frame();
        server.roundtrip(&mut app);
        let serial = app.data.touch_events.iter().find_map(|event| match event {
            wl_touch::Event::Down { serial, id: 0, .. } => Some(*serial),
            _ => None,
        }).unwrap();
        window.toplevel._move(app.data.seat.as_ref().unwrap(), serial);
        server.roundtrip(&mut app);
        assert!(server.state.touch_window_grab_active());
        server.state.on_touch_motion(slot, (170.0, 150.0).into(), 4);
        server.state.on_touch_up(slot, 5);
        assert_eq!(server.state.space.element_location(&window.window), Some((150, 130).into()));
    }

    fn token_for(server: &mut TestServer, client: &mut TestClient, serial: u32, surface: Option<&WlSurface>) -> String {
        let manager = client.data.activation.as_ref().expect("activation manager");
        let token = manager.get_activation_token(&client.queue.handle(), ());
        token.set_serial(serial, client.data.seat.as_ref().expect("seat"));
        if let Some(surface) = surface { token.set_surface(surface); }
        token.commit();
        server.roundtrip(client);
        let value = client.data.activation_tokens.pop().expect("activation token");
        token.destroy();
        value
    }

    #[test]
    fn delivered_keyboard_press_authorizes_cross_client_launch_once_without_optional_surface() {
        let mut server = TestServer::new();
        let mut launcher = server.connect();
        let source = server.window(&mut launcher, 300, 200);
        let mut app = server.connect();
        let target = server.window(&mut app, 300, 200);
        server.state.activate_window(&source.window);
        server.state.on_key(38u32.into(), KeyState::Pressed, 1);
        server.roundtrip(&mut launcher);
        let serial = launcher.data.keyboard_keys.last().expect("delivered key press").0;
        let token = token_for(&mut server, &mut launcher, serial, None);

        app.data.activation.as_ref().unwrap().activate(token.clone(), &target.surface);
        server.roundtrip(&mut app);
        assert_eq!(server.state.focused_window().as_ref(), Some(&target.window));
        server.state.activate_window(&source.window);
        app.data.activation.as_ref().unwrap().activate(token, &target.surface);
        server.roundtrip(&mut app);
        assert_eq!(server.state.focused_window().as_ref(), Some(&source.window));
    }

    #[test]
    fn release_applies_a_ready_profile_before_the_next_drag_without_a_refresh() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let state = &mut server.state;
        state.config.drag_snap_zones = true;
        state.config.snap_zones = crate::config::parse_zone_profile(
            "version = 1\n[snap_zones]\nbefore = [0, 0, 6000, 10000]",
        ).unwrap();

        let seat = state.seat.clone();
        let geometry = state.space.element_geometry(&window.window).unwrap();
        let location = (geometry.loc.x as f64 + 30.0, geometry.loc.y as f64 + 30.0).into();
        let start = GrabStartData { focus: None, button: BTN_LEFT, location };
        state.start_move(&seat, window.window.clone(), start.clone(), SERIAL_COUNTER.next_serial());
        state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 1);
        assert!(state.drag_snap.is_some());
        state.zone_profile_monitor = Some(crate::zone_profile::Monitor::with_sample(
            "version = 1\n[snap_zones]\nafter = [0, 0, 7000, 10000]",
        ));
        state.refresh();
        assert!(state.config.snap_zones.contains_key("before"));

        state.on_pointer_button(BTN_LEFT, ButtonState::Released, 2);
        state.start_move(&seat, window.window, start, SERIAL_COUNTER.next_serial());

        assert!(state.drag_snap.is_some());
        assert!(state.config.snap_zones.contains_key("after"));
    }

    #[test]
    fn pointer_routing_fast_path_preserves_exact_gap_and_overlap_semantics() {
        use std::cell::Cell;
        let layouts = [
            vec![Rectangle::new((0, 0).into(), (800, 600).into())],
            vec![Rectangle::new((0, 0).into(), (800, 600).into()),
                Rectangle::new((1000, 100).into(), (400, 300).into()),
                Rectangle::new((-400, -300).into(), (400, 300).into())],
            vec![Rectangle::new((0, 0).into(), (800, 600).into()),
                Rectangle::new((500, 100).into(), (400, 300).into())],
            vec![Rectangle::new((0, 0).into(), (0, 600).into())],
            vec![],
        ];
        let edge = 1.0 / 1024.0;
        let xs = [-500.0, -400.0, -edge, 0.0, 499.0, 500.0, 799.0, 800.0-edge,
            800.0-edge/2.0, 800.0, 850.0, 999.0, 1000.0, 1399.99, 1400.0];
        let ys = [-300.0, -edge, 0.0, 99.0, 100.0, 399.0, 400.0, 600.0-edge/2.0, 600.0];
        for outputs in &layouts {
            for x in xs {
                for y in ys {
                    let wanted = Point::from((x,y));
                    for current in [Point::from((0.0,150.0)), Point::from((800.0-edge,150.0)),
                        Point::from((1000.0,150.0)), Point::from((-edge,-150.0))] {
                        for relative in [false,true] {
                            let expected = if relative { bridge_pointer_gap(current,wanted,outputs) } else { None }
                                .or_else(|| outputs.iter().filter_map(|&output| clamp_pointer(wanted,output))
                                    .min_by(|a,b| (wanted.x-a.x).hypot(wanted.y-a.y)
                                        .total_cmp(&(wanted.x-b.x).hypot(wanted.y-b.y))));
                            assert_eq!(route_pointer(current,wanted,relative,|| outputs.iter().copied()), expected);
                        }
                    }
                }
            }
        }
        let visits=Cell::new(0);
        let scans=Cell::new(0);
        let wanted=Point::from((300.5,200.5));
        assert_eq!(route_pointer(wanted,wanted,true,|| {
            scans.set(scans.get()+1);
            layouts[1].iter().copied().inspect(|_| visits.set(visits.get()+1))
        }), Some(wanted));
        assert_eq!(scans.get(),1);
        assert_eq!(visits.get(),1);
    }

    #[test]
    fn pointer_motion_stays_inside_output_and_rejects_invalid_positions() {
        let mut server = TestServer::new();
        let pointer = server.state.seat.get_pointer().unwrap();
        server.state.on_pointer_motion((9000.0, -100.0).into(), 1);
        let location = pointer.current_location();
        assert!(location.x > 799.0 && location.x < 800.0, "{location:?}");
        assert_eq!(location.y, 0.0);
        server.state.on_pointer_motion((f64::NAN, 100.0).into(), 2);
        assert_eq!(pointer.current_location(), location);
    }

    #[test]
    fn pointer_motion_uses_mapped_outputs_and_never_stops_in_a_gap() {
        use smithay::{output::{Mode, Output, PhysicalProperties, Subpixel}, utils::Transform};

        let mut server = TestServer::new();
        let extra = Output::new("pointer-test".into(), PhysicalProperties {
            size: (0, 0).into(), subpixel: Subpixel::Unknown, make: "test".into(), model: "test".into(),
        });
        extra.change_current_state(Some(Mode { size: (400, 300).into(), refresh: 60_000 }),
            Some(Transform::Normal), None, Some((800, 100).into()));
        server.state.space.map_output(&extra, (800, 100));
        let pointer = server.state.seat.get_pointer().unwrap();
        server.state.on_pointer_motion((950.0, 150.0).into(), 1);
        assert_eq!(pointer.current_location(), (950.0, 150.0).into());
        server.state.on_relative_pointer_motion(RelativeMotionEvent {
            delta: (-200.0, 0.0).into(), delta_unaccel: (-200.0, 0.0).into(), utime: 2000,
        }, 2);
        assert_eq!(pointer.current_location(), (750.0, 150.0).into());

        server.state.space.map_output(&extra, (1000, 100));
        server.state.on_pointer_motion((850.0, 150.0).into(), 3);
        let gap_edge = pointer.current_location();
        assert!(gap_edge.x < 800.0 && gap_edge.x > 799.0);
        assert_eq!(gap_edge.y, 150.0);
        server.state.on_relative_pointer_motion(RelativeMotionEvent {
            delta: (10.0, 0.0).into(), delta_unaccel: (10.0, 0.0).into(), utime: 3500,
        }, 3);
        assert_eq!(pointer.current_location(), (1000.0, 150.0).into());
        server.state.on_pointer_motion((1100.0, 150.0).into(), 4);
        assert_eq!(pointer.current_location(), (1100.0, 150.0).into());

        server.state.space.map_output(&extra, (-400, -300));
        server.state.on_pointer_motion((-250.0, -200.0).into(), 5);
        assert_eq!(pointer.current_location(), (-250.0, -200.0).into());
        server.state.on_pointer_motion((f64::NAN, 0.0).into(), 6);
        assert_eq!(pointer.current_location(), (-250.0, -200.0).into());
    }

    #[test]
    fn pointer_constraints_activate_and_clip_on_extra_outputs() {
        use wayland_protocols::wp::pointer_constraints::zv1::client::zwp_pointer_constraints_v1::Lifetime;

        for output_origin in [(800, 100), (-400, -300)] {
            for locked in [false, true] {
                let mut server = TestServer::new();
                let extra = crate::backend::headless::virtual_outputs(&server.state.output, &[((400, 300), 60_000)]).unwrap();
                server.state.add_extra_outputs(extra);
                let output = server.state.extra_outputs[0].output.clone();
                server.state.space.map_output(&output, output_origin);
                let mut app = server.connect();
                let window = server.window(&mut app, 300, 200);
                let window_origin = (output_origin.0 + 250, output_origin.1 + 60);
                server.state.space.map_element(window.window.clone(), window_origin, true);
                server.state.activate_window(&window.window);
                let start = Point::from((f64::from(output_origin.0 + 300), f64::from(output_origin.1 + 100)));
                server.state.on_pointer_motion(start, 1);
                server.roundtrip(&mut app);
                assert_eq!(server.state.seat.get_pointer().unwrap().current_focus().as_ref(), Some(&window.server_surface));

                let manager = app.data.pointer_constraints.as_ref().unwrap();
                let pointer = app.data.pointer.as_ref().unwrap();
                let qh = app.queue.handle();
                if locked {
                    let object = manager.lock_pointer(&window.surface, pointer, None, Lifetime::Persistent, &qh, ());
                    server.roundtrip(&mut app);
                    assert_eq!(app.data.locked_events, vec![(object, true)]);
                    server.state.on_pointer_motion((f64::from(output_origin.0 + 600), start.y).into(), 2);
                    assert_eq!(server.state.seat.get_pointer().unwrap().current_location(), start);
                } else {
                    let object = manager.confine_pointer(&window.surface, pointer, None, Lifetime::Persistent, &qh, ());
                    server.roundtrip(&mut app);
                    assert_eq!(app.data.confined_events, vec![(object, true)]);
                    server.state.on_pointer_motion((f64::from(output_origin.0 + 600), start.y).into(), 2);
                    let position = server.state.seat.get_pointer().unwrap().current_location();
                    let right = f64::from(output_origin.0 + 400);
                    assert!(position.x < right && position.x > right - 1.0, "{position:?}");
                    assert_eq!(position.y, start.y);
                }
            }
        }
    }

    #[test]
    fn native_named_cursor_requests_redraw_only_when_position_changes() {
        use smithay::input::pointer::{CursorIcon, CursorImageStatus};
        let named = CursorImageStatus::Named(CursorIcon::Default);
        let start = (100.0, 100.0).into();
        let moved = (120.0, 110.0).into();
        assert!(native_named_cursor_moved(start, moved, &named, true));
        assert!(!native_named_cursor_moved(start, start, &named, true));
        assert!(!native_named_cursor_moved(start, moved, &named, false));
        assert!(!native_named_cursor_moved(start, moved, &CursorImageStatus::Hidden, true));
    }

    #[test]
    fn named_cursor_motion_keeps_headless_idle_but_confined_motion_redraws() {
        use smithay::input::pointer::{CursorIcon, CursorImageStatus};
        use wayland_protocols::wp::pointer_constraints::zv1::client::zwp_pointer_constraints_v1::Lifetime;
        let mut server = TestServer::new();
        let mut app = server.connect();
        let window = server.window(&mut app, 300, 200);
        let origin = server.state.space.element_geometry(&window.window).unwrap().loc.to_f64();
        server.state.cursor_status = CursorImageStatus::Named(CursorIcon::Default);
        let start = origin + Point::from((60.0, 60.0));
        server.state.on_pointer_motion(start, 1);
        server.state.needs_redraw = false;
        server.state.on_pointer_motion(start + Point::from((10.0, 0.0)), 2);
        assert!(!server.state.needs_redraw, "unconstrained headless output does not paint the named cursor");
        server.state.on_pointer_motion(start + Point::from((10.0, 0.0)), 3);
        assert!(!server.state.needs_redraw, "stationary input must not schedule a frame");

        let confined = app.data.pointer_constraints.as_ref().unwrap().confine_pointer(
            &window.surface, app.data.pointer.as_ref().unwrap(), None, Lifetime::Persistent, &app.queue.handle(), (),
        );
        server.roundtrip(&mut app);
        assert!(server.state.pointer_constrained());
        server.state.needs_redraw = false;
        server.state.on_pointer_motion(start + Point::from((20.0, 0.0)), 4);
        assert!(server.state.needs_redraw, "confinement paints a software cursor");

        confined.destroy();
        server.roundtrip(&mut app);
        let _locked = app.data.pointer_constraints.as_ref().unwrap().lock_pointer(
            &window.surface, app.data.pointer.as_ref().unwrap(), None, Lifetime::Persistent, &app.queue.handle(), (),
        );
        server.roundtrip(&mut app);
        assert!(server.state.pointer_locked());
        server.state.needs_redraw = false;
        server.state.on_pointer_motion(start + Point::from((30.0, 0.0)), 5);
        assert!(!server.state.needs_redraw, "a locked, hidden cursor did not move");
    }

    #[test]
    fn recording_approval_shortcut_is_forwarded_without_a_pending_request() {
        let mut server = TestServer::new();
        let mut app = server.connect();
        let window = server.window(&mut app, 300, 200);
        server.state.activate_window(&window.window);
        server.roundtrip(&mut app);
        app.data.keyboard_keys.clear();
        for key in [133u32, 64, 27] {
            server.state.on_key(key.into(), KeyState::Pressed, 1);
        }
        for key in [27u32, 64, 133] {
            server.state.on_key(key.into(), KeyState::Released, 2);
        }
        server.roundtrip(&mut app);
        assert!(app.data.keyboard_keys.iter().any(|(_, key, state)|
            *key == 19 && *state == wayland_client::WEnum::Value(wayland_client::protocol::wl_keyboard::KeyState::Pressed)));
        assert!(app.data.keyboard_keys.iter().any(|(_, key, state)|
            *key == 19 && *state == wayland_client::WEnum::Value(wayland_client::protocol::wl_keyboard::KeyState::Released)));
    }

    #[test]
    fn native_relative_motion_reaches_the_focused_wayland_client() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let app = server.window(&mut client, 300, 200);
        let geometry = server.state.space.element_geometry(&app.window).unwrap();
        let location = geometry.loc.to_f64() + Point::from((80.0, 70.0));
        server.state.on_pointer_motion(location, 1);
        let _relative = client.data.relative_pointer.as_ref().expect("relative pointer manager")
            .get_relative_pointer(client.data.pointer.as_ref().unwrap(), &client.queue.handle(), ());
        server.roundtrip(&mut client);

        server.state.on_relative_pointer_motion(RelativeMotionEvent {
            delta: (1.5, -2.25).into(),
            delta_unaccel: (1.0, -2.0).into(),
            utime: 2100,
        }, 2);
        server.roundtrip(&mut client);
        assert_eq!(client.data.relative_motion, [(1.5, -2.25, 1.0, -2.0)]);
        assert_eq!(server.state.seat.get_pointer().unwrap().current_location(), location + Point::from((1.5, -2.25)));
    }

    #[test]
    fn delivered_pointer_press_is_accepted_but_another_issuer_cannot_reuse_its_serial() {
        let mut server = TestServer::new();
        let mut launcher = server.connect();
        let source = server.window(&mut launcher, 300, 200);
        let mut app = server.connect();
        let target = server.window(&mut app, 300, 200);
        server.state.activate_window(&source.window);
        let geometry = server.state.space.element_geometry(&source.window).unwrap();
        server.state.on_pointer_motion((geometry.loc.x as f64 + 30.0, geometry.loc.y as f64 + 30.0).into(), 1);
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Pressed, 1);
        server.roundtrip(&mut launcher);
        let serial = launcher.data.pointer_buttons.last().expect("delivered button").0;
        let stolen = token_for(&mut server, &mut app, serial, Some(&target.surface));
        app.data.activation.as_ref().unwrap().activate(stolen, &target.surface);
        server.roundtrip(&mut app);
        assert_eq!(server.state.focused_window().as_ref(), Some(&source.window));

        let valid = token_for(&mut server, &mut launcher, serial, Some(&source.surface));
        server.state.on_pointer_button(BTN_LEFT, ButtonState::Released, 2);
        app.data.activation.as_ref().unwrap().activate(valid, &target.surface);
        server.roundtrip(&mut app);
        assert_eq!(server.state.focused_window().as_ref(), Some(&target.window));
    }

    #[test]
    fn boundary_revocation_prevents_prelock_token_and_input_reuse() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let target = server.window(&mut client, 300, 200);
        let source = server.window(&mut client, 300, 200);
        server.state.on_key(38u32.into(), KeyState::Pressed, 1);
        server.roundtrip(&mut client);
        let serial = client.data.keyboard_keys.last().expect("delivered key").0;
        let token = token_for(&mut server, &mut client, serial, Some(&source.surface));
        server.state.invalidate_activation_tokens();
        client.data.activation.as_ref().unwrap().activate(token, &target.surface);
        server.roundtrip(&mut client);
        assert_eq!(server.state.focused_window().as_ref(), Some(&source.window));
        let old_input = token_for(&mut server, &mut client, serial, None);
        client.data.activation.as_ref().unwrap().activate(old_input, &target.surface);
        server.roundtrip(&mut client);
        assert_eq!(server.state.focused_window().as_ref(), Some(&source.window));
    }
}

#[cfg(test)]
mod tests {
    use super::{consume_discarded, overview_number_action, Action, Modifiers};

    #[test]
    fn overview_number_shortcuts_match_only_documented_chords() {
        for searching in [false, true] {
            for mask in 0..16 {
                let mods = Modifiers {
                    shift: mask & 1 != 0, ctrl: mask & 2 != 0,
                    alt: mask & 4 != 0, logo: mask & 8 != 0,
                };
                for workspace in 1..=9 {
                    let expected = match (searching, mask) {
                        (false, 0) => Some(Action::OverviewWorkspace(workspace)),
                        (false, 1) | (true, 3) => Some(Action::OverviewMove(workspace)),
                        _ => None,
                    };
                    assert_eq!(overview_number_action(searching, mods, workspace), expected);
                }
            }
        }
        assert_eq!(overview_number_action(false, Modifiers::default(), 0), None);
        assert_eq!(overview_number_action(false, Modifiers::default(), 10), None);
    }

    #[test]
    fn host_reset_only_filters_releases_of_explicitly_reset_keys() {
        let mut reset = vec![125u32, 29]; // Super and Ctrl reset by the host.
        assert!(!consume_discarded(&mut reset, 30, false)); // unrelated release
        assert!(consume_discarded(&mut reset, 125, false));
        assert!(!consume_discarded(&mut reset, 29, true)); // fresh Ctrl press
        assert!(!consume_discarded(&mut reset, 29, false)); // its real release
        assert!(reset.is_empty());
    }

    #[test]
    fn discarded_contact_release_is_consumed_but_fresh_press_is_not() {
        let mut discarded = vec![1u32, 2, 3];
        assert!(consume_discarded(&mut discarded, 2, false));
        assert!(!consume_discarded(&mut discarded, 2, false));
        assert!(!consume_discarded(&mut discarded, 1, true));
        assert!(!discarded.contains(&1));
        assert!(discarded.contains(&3));
        assert!(!consume_discarded(&mut discarded, 9, false));
    }

    #[test]
    fn vt_switch_keysym_maps_f1_through_f12_only() {
        assert_eq!(super::vt_switch_from_keysym(0x1008_fe00), None);
        for vt in 1u8..=12 {
            assert_eq!(super::vt_switch_from_keysym(0x1008_fe00 + u32::from(vt)), Some(vt));
        }
        assert_eq!(super::vt_switch_from_keysym(0x1008_fe0d), None);
        assert_eq!(super::vt_switch_from_keysym(0xff1b), None); // Escape
    }
}
