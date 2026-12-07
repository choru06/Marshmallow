// SPDX-License-Identifier: GPL-3.0-or-later
//! Input routing: keybindings, pointer, scroll and touch.
//
// Adapted from Smithay's smallvil `input.rs` and anvil `input_handler.rs`
// (MIT); see PROVENANCE.md.

use smithay::{
    backend::input::{
        AbsolutePositionEvent, Axis, AxisSource, ButtonState, Event, InputBackend, InputEvent,
        KeyState, KeyboardKeyEvent, PointerAxisEvent, PointerButtonEvent, PointerMotionEvent, TouchEvent,
    },
    input::{
        keyboard::FilterResult,
        pointer::{AxisFrame, ButtonEvent, GrabStartData, MotionEvent, RelativeMotionEvent},
        touch::{DownEvent, MotionEvent as TouchMotionEvent, UpEvent},
    },
    utils::{Logical, Point, Rectangle, SERIAL_COUNTER},
    wayland::keyboard_shortcuts_inhibit::KeyboardShortcutsInhibitorSeat,
};
use tracing::{debug, info};

use crate::{
    config::{find_binding, Action, Modifiers},
    grabs::ResizeStart,
    shell::Hit,
    spawn,
    state::State,
    wm::geometry::nearest_corner,
};

const BTN_LEFT: u32 = 0x110;
const BTN_RIGHT: u32 = 0x111;

/// Keep the pointer inside the current output's half-open logical bounds.
/// Non-finite samples can be produced by a nested host during zero-size
/// transitions and must not reach hit testing or a move/resize grab.
fn clamp_pointer(location: Point<f64, Logical>, output: Rectangle<i32, Logical>) -> Option<Point<f64, Logical>> {
    if !location.x.is_finite() || !location.y.is_finite() || output.size.w <= 0 || output.size.h <= 0 {
        return None;
    }
    let left = f64::from(output.loc.x);
    let top = f64::from(output.loc.y);
    // Stay inside the last logical pixel without rounding subpixel motion.
    let right = left + f64::from(output.size.w) - 1.0 / 1024.0;
    let bottom = top + f64::from(output.size.h) - 1.0 / 1024.0;
    Some((location.x.clamp(left, right), location.y.clamp(top, bottom)).into())
}

fn clamp_to_outputs(location: Point<f64, Logical>, outputs: impl Iterator<Item = Rectangle<i32, Logical>>) -> Option<Point<f64, Logical>> {
    outputs.filter_map(|rect| clamp_pointer(location, rect)).min_by(|a,b| {
        let da = (a.x-location.x).powi(2)+(a.y-location.y).powi(2);
        let db = (b.x-location.x).powi(2)+(b.y-location.y).powi(2);
        da.total_cmp(&db)
    })
}

impl State {
    fn clamp_desktop_pointer(&self, location: Point<f64, Logical>) -> Option<Point<f64, Logical>> {
        clamp_to_outputs(location, self.outputs().filter_map(|output| self.space.output_geometry(output)))
    }

    pub fn process_input_event<B: InputBackend>(&mut self, event: InputEvent<B>) {
        self.idle_notifier_state.notify_activity(&self.seat);
        match event {
            InputEvent::Keyboard { event } => {
                self.on_key(event.key_code(), event.state(), event.time_msec());
            }
            InputEvent::PointerMotion { event } => {
                if let Some(pointer) = self.seat.get_pointer() {
                    let delta = event.delta();
                    let delta_unaccel = event.delta_unaccel();
                    let location = pointer.current_location() + delta;
                    if delta_unaccel.x.is_finite() && delta_unaccel.y.is_finite() {
                        if let Some(location) = self.clamp_desktop_pointer(location) {
                            let under = self.hit_test(location).map(|(_, surface, loc)| (surface, loc));
                            pointer.motion(self, under.clone(), &MotionEvent {
                                location,
                                serial: SERIAL_COUNTER.next_serial(),
                                time: event.time_msec(),
                            });
                            pointer.relative_motion(self, under, &RelativeMotionEvent {
                                delta,
                                delta_unaccel,
                                utime: event.time(),
                            });
                            pointer.frame(self);
                            self.pointer_motion_damage();
                        }
                    }
                }
            }
            InputEvent::PointerMotionAbsolute { event } => {
                let output = self.output_geometry();
                let location = event.position_transformed(output.size) + output.loc.to_f64();
                self.on_pointer_motion(location, event.time_msec());
            }
            InputEvent::PointerButton { event } => {
                self.on_pointer_button(event.button_code(), event.state(), event.time_msec());
            }
            InputEvent::PointerAxis { event } => self.on_pointer_axis::<B>(&event),
            InputEvent::TouchDown { event } => {
                let output = self.output_geometry();
                let location = event.position_transformed(output.size) + output.loc.to_f64();
                self.on_touch_down(event.slot(), location, event.time_msec());
            }
            InputEvent::TouchMotion { event } => {
                let output = self.output_geometry();
                let location = event.position_transformed(output.size) + output.loc.to_f64();
                if let Some(touch) = self.seat.get_touch() {
                    let under = self.hit_test(location).map(|(_, surface, loc)| (surface, loc));
                    touch.motion(
                        self,
                        under,
                        &TouchMotionEvent {
                            slot: event.slot(),
                            location,
                            time: event.time_msec(),
                        },
                    );
                }
            }
            InputEvent::TouchUp { event } => {
                if let Some(touch) = self.seat.get_touch() {
                    touch.up(
                        self,
                        &UpEvent {
                            slot: event.slot(),
                            serial: SERIAL_COUNTER.next_serial(),
                            time: event.time_msec(),
                        },
                    );
                }
            }
            InputEvent::TouchFrame { .. } => {
                if let Some(touch) = self.seat.get_touch() {
                    touch.frame(self);
                }
            }
            InputEvent::TouchCancel { .. } => {
                if let Some(touch) = self.seat.get_touch() {
                    touch.cancel(self);
                }
            }
            // Gestures, tablets and switches arrive with the libinput backend.
            _ => {}
        }
    }

    pub(crate) fn on_key(&mut self, keycode: smithay::input::keyboard::Keycode, key_state: KeyState, time: u32) {
        let Some(keyboard) = self.seat.get_keyboard() else {
            return;
        };
        let serial = SERIAL_COUNTER.next_serial();
        let action = keyboard.input(self, keycode, key_state, serial, time, |state, modifiers, handle| {
            if key_state == KeyState::Released {
                if let Some(index) = state.suppressed_keys.iter().position(|key| *key == keycode) {
                    state.suppressed_keys.remove(index);
                    return FilterResult::Intercept(None);
                }
                return FilterResult::Forward;
            }
            // A consumed press owns the matching release. Ignore repeated
            // presses even if modifiers or keyboard focus have since changed.
            if state.suppressed_keys.contains(&keycode) {
                return FilterResult::Intercept(None);
            }
            let mut syms = handle.raw_syms();
            syms.extend(handle.raw_latin_sym_or_raw_current_sym());
            let Some(binding) = find_binding(&state.config.bindings, Modifiers::from(modifiers), &syms) else {
                return FilterResult::Forward;
            };
            // Quit always works so a broken client can never trap the user.
            let allowed = binding.action == Action::Quit
                || !(state.lock.is_locked() || state.seat.keyboard_shortcuts_inhibited());
            if !allowed {
                return FilterResult::Forward;
            }
            // A layer surface or an empty desktop must not consume the window
            // cycle shortcut or let it change the hidden stacking order.
            if matches!(&binding.action, Action::CycleWindows { .. }) && state.focused_window().is_none() {
                return FilterResult::Forward;
            }
            if binding.action == Action::ToggleDesktop && !state.can_toggle_desktop() {
                return FilterResult::Forward;
            }
            if matches!(&binding.action, Action::Snap(_) | Action::RestoreFloating)
                && (!state.can_toggle_desktop() || state.focused_window().is_none())
            {
                return FilterResult::Forward;
            }
            if matches!(&binding.action, Action::SwitchWorkspace(_) | Action::MoveToWorkspace(_))
                && (!state.can_toggle_desktop() || (matches!(&binding.action, Action::MoveToWorkspace(_))
                    && state.focused_window().is_none()))
            {
                return FilterResult::Forward;
            }
            state.suppressed_keys.push(keycode);
            FilterResult::Intercept(Some(binding.action.clone()))
        });
        if let Some(Some(action)) = action {
            self.run_action(action);
        }
    }

    pub fn run_action(&mut self, action: Action) {
        debug!(?action, "keybinding");
        match action {
            Action::Quit => {
                info!("quit requested");
                self.loop_signal.stop();
            }
            Action::Spawn(argv) => spawn::spawn(&argv, &self.socket_name),
            Action::CloseWindow => {
                if let Some(toplevel) = self.focused_window().and_then(|w| w.toplevel().cloned()) {
                    toplevel.send_close();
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
            Action::CycleWindows { reverse } => self.cycle_windows(reverse),
            Action::ToggleDesktop => self.toggle_desktop(),
            Action::SwitchWorkspace(workspace) => { self.switch_workspace(workspace); }
            Action::MoveToWorkspace(workspace) => self.move_focused_to_workspace(workspace),
            Action::Snap(side) => {
                if self.can_toggle_desktop() {
                    if let Some(window) = self.focused_window() {
                        self.snap_window(&window, side);
                    }
                }
            }
            Action::RestoreFloating => {
                if self.can_toggle_desktop() {
                    if let Some(window) = self.focused_window() {
                        self.restore_floating(&window);
                    }
                }
            }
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

    fn on_pointer_motion(&mut self, location: Point<f64, Logical>, time: u32) {
        let Some(location) = self.clamp_desktop_pointer(location) else {
            return;
        };
        let Some(pointer) = self.seat.get_pointer() else {
            return;
        };
        let under = self.hit_test(location).map(|(_, surface, loc)| (surface, loc));
        pointer.motion(
            self,
            under,
            &MotionEvent {
                location,
                serial: SERIAL_COUNTER.next_serial(),
                time,
            },
        );
        pointer.frame(self);
        self.pointer_motion_damage();
    }

    fn pointer_motion_damage(&mut self) {
        // Native host cursors need no compositor repaint, but drag icons
        // are composited regardless of the cursor type.
        if self.dnd_icon.is_some()
            || matches!(self.cursor_status, smithay::input::pointer::CursorImageStatus::Surface(_))
            || (self.backend.is_native_output() && matches!(self.cursor_status, smithay::input::pointer::CursorImageStatus::Named(_)))
        {
            self.needs_redraw = true;
        }
    }

    pub(crate) fn on_pointer_button(&mut self, button: u32, button_state: ButtonState, time: u32) {
        let Some(pointer) = self.seat.get_pointer() else {
            return;
        };
        let serial = SERIAL_COUNTER.next_serial();
        if button_state == ButtonState::Pressed && !pointer.is_grabbed() {
            let location = pointer.current_location();
            let hit = self.hit_test(location);
            let super_held = self
                .seat
                .get_keyboard()
                .is_some_and(|keyboard| keyboard.modifier_state().logo);
            if let (true, Some((Hit::Window(window), _, _))) = (super_held, &hit) {
                if !self.lock.is_locked() && (button == BTN_LEFT || button == BTN_RIGHT) {
                    let start = GrabStartData {
                        focus: None,
                        button,
                        location,
                    };
                    let seat = self.seat.clone();
                    if button == BTN_LEFT {
                        self.start_move(&seat, window.clone(), start, serial);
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
            } else if let Some((hit, _, _)) = &hit {
                self.focus_on_press(hit);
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
    }

    fn on_pointer_axis<B: InputBackend>(&mut self, event: &B::PointerAxisEvent) {
        let Some(pointer) = self.seat.get_pointer() else {
            return;
        };
        let source = event.source();
        let mut frame = AxisFrame::new(event.time_msec()).source(source);
        for axis in [Axis::Horizontal, Axis::Vertical] {
            let v120 = event.amount_v120(axis);
            let amount = event
                .amount(axis)
                .unwrap_or_else(|| v120.unwrap_or(0.0) * 15.0 / 120.0);
            if amount != 0.0 {
                frame = frame.value(axis, amount);
                if let Some(discrete) = v120 {
                    frame = frame.v120(axis, discrete as i32);
                }
            } else if source == AxisSource::Finger && event.amount(axis) == Some(0.0) {
                frame = frame.stop(axis);
            }
        }
        pointer.axis(self, frame);
        pointer.frame(self);
    }

    fn on_touch_down(&mut self, slot: smithay::backend::input::TouchSlot, location: Point<f64, Logical>, time: u32) {
        let Some(touch) = self.seat.get_touch() else {
            return;
        };
        let hit = self.hit_test(location);
        if let Some((target, _, _)) = &hit {
            self.focus_on_press(target);
        }
        let under = hit.map(|(_, surface, loc)| (surface, loc));
        touch.down(
            self,
            under,
            &DownEvent {
                slot,
                location,
                serial: SERIAL_COUNTER.next_serial(),
                time,
            },
        );
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pointer_stays_inside_offset_output_and_preserves_subpixel_motion() {
        let output = Rectangle::new((-200, 100).into(), (300, 200).into());
        assert_eq!(clamp_pointer((-199.75, 100.25).into(), output), Some((-199.75, 100.25).into()));
        let clamped = clamp_pointer((800.0, -100.0).into(), output).unwrap();
        assert!(clamped.x < 100.0 && clamped.x > 99.0);
        assert_eq!(clamped.y, 100.0);
        assert_eq!(clamp_pointer((-800.0, 200.0).into(), output), Some((-200.0, 200.0).into()));
    }

    #[test]
    fn pointer_crosses_outputs_without_entering_empty_desktop_gap() {
        let outputs = [Rectangle::new((0,0).into(), (1280,800).into()), Rectangle::new((1280,0).into(), (800,600).into())];
        assert_eq!(clamp_to_outputs((1300.0, 100.0).into(), outputs.into_iter()), Some((1300.0,100.0).into()));
        let gap = clamp_to_outputs((1500.0,750.0).into(), outputs.into_iter()).unwrap();
        assert!(gap.y < 600.0 && gap.x == 1500.0);
        assert!(clamp_to_outputs((f64::NAN,0.0).into(), outputs.into_iter()).is_none());
    }

    #[test]
    fn invalid_samples_and_empty_outputs_are_rejected() {
        let output = Rectangle::new((0, 0).into(), (100, 100).into());
        assert!(clamp_pointer((f64::NAN, 0.0).into(), output).is_none());
        assert!(clamp_pointer((0.0, f64::INFINITY).into(), output).is_none());
        assert!(clamp_pointer((0.0, 0.0).into(), Rectangle::new((0, 0).into(), (0, 100).into())).is_none());
    }
}
