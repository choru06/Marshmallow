// SPDX-License-Identifier: GPL-3.0-or-later
//! Input routing: keybindings, pointer, scroll and touch.
//
// Adapted from Smithay's smallvil `input.rs` and anvil `input_handler.rs`
// (MIT); see PROVENANCE.md.

use smithay::{
    backend::input::{
        AbsolutePositionEvent, Axis, AxisSource, ButtonState, Device, Event, InputBackend, InputEvent,
        GestureBeginEvent, GestureEndEvent, GestureSwipeUpdateEvent,
        KeyState, KeyboardKeyEvent, PointerAxisEvent, PointerButtonEvent, TouchEvent,
    },
    input::{
        keyboard::FilterResult,
        pointer::{AxisFrame, ButtonEvent, GrabStartData, MotionEvent},
        touch::{DownEvent, MotionEvent as TouchMotionEvent, UpEvent},
    },
    utils::{Logical, Point, SERIAL_COUNTER},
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

impl State {
    pub fn process_input_event<B: InputBackend>(&mut self, event: InputEvent<B>) {
        self.idle_notifier_state.notify_activity(&self.seat);
        match event {
            InputEvent::Keyboard { event } => {
                if event.state() == KeyState::Pressed { self.abort_viewport_swipe(); }
                self.on_key(event.key_code(), event.state(), event.time_msec());
            }
            InputEvent::PointerMotionAbsolute { event } => {
                let output = self.output_geometry();
                let location = event.position_transformed(output.size) + output.loc.to_f64();
                self.on_pointer_motion(location, event.time_msec());
            }
            InputEvent::PointerButton { event } => {
                if event.state() == ButtonState::Pressed { self.abort_viewport_swipe(); }
                self.on_pointer_button(event.button_code(), event.state(), event.time_msec());
            }
            InputEvent::PointerAxis { event } => {
                self.abort_viewport_swipe();
                self.on_pointer_axis::<B>(&event);
            }
            InputEvent::GestureSwipeBegin { event } => self.begin_viewport_swipe(event.device().id(), event.fingers(), event.time_msec()),
            InputEvent::GestureSwipeUpdate { event } => {
                if self.viewport_swipe.as_ref().is_some_and(|swipe| swipe.owns_device(&event.device().id())) {
                    self.update_viewport_swipe(event.delta_x(), event.delta_y(), event.time_msec());
                }
            }
            InputEvent::GestureSwipeEnd { event } => {
                if self.viewport_swipe.as_ref().is_some_and(|swipe| swipe.owns_device(&event.device().id())) {
                    self.end_viewport_swipe(event.cancelled(), event.time_msec());
                }
            }
            InputEvent::DeviceRemoved { device } => {
                if self.viewport_swipe.as_ref().is_some_and(|swipe| swipe.owns_device(&device.id())) {
                    self.abort_viewport_swipe();
                }
            }
            InputEvent::TouchDown { event } => {
                self.abort_viewport_swipe();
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
            // Other gesture types, relative motion, tablets and switches
            // retain the existing stage-0 routing policy.
            _ => {}
        }
    }

    fn on_key(&mut self, keycode: smithay::input::keyboard::Keycode, key_state: KeyState, time: u32) {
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
            if let Action::FocusDirection(direction) = &binding.action {
                if state.directional_focus_target(*direction).is_none() {
                    return FilterResult::Forward;
                }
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
            if let Action::FocusPage { next } = &binding.action {
                if state.page_focus_target(*next).is_none() { return FilterResult::Forward; }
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
            if let Action::AdjacentWorkspace { next, move_window } = &binding.action {
                if !state.can_toggle_desktop() || state.stack.adjacent_workspace(*next).is_none()
                    || (*move_window && state.focused_window().is_none())
                {
                    return FilterResult::Forward;
                }
            }
            if binding.action == Action::LastWorkspace
                && (!state.can_toggle_desktop() || state.stack.last_workspace().is_none())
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
                if let Some(window) = self.focused_window() {
                    if let Some(toplevel) = window.toplevel().cloned() {
                        self.prepare_close_snapshot(&window);
                        toplevel.send_close();
                    }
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
            Action::FocusDirection(direction) => self.focus_direction(direction),
            Action::SwapTile(direction) => self.swap_tile(direction),
            Action::FocusTile { next } => self.focus_tile(next),
            Action::ToggleDesktop => self.toggle_desktop(),
            Action::TileVisible(mode) => self.tile_workspace(mode),
            Action::RestoreSnapped => self.restore_snapped_workspace(),
            Action::ToggleAutoLayout => self.toggle_auto_layout(),
            Action::ToggleViewport => self.toggle_viewport(),
            Action::ToggleStrip => self.toggle_strip(),
            Action::FocusPage { next } => self.focus_page(next),
            Action::CycleViewportColumns => self.cycle_viewport_columns(),
            Action::AdjustViewportWidth(change) => self.adjust_viewport_width(change),
            Action::SwitchWorkspace(workspace) => { self.switch_workspace(workspace); }
            Action::MoveToWorkspace(workspace) => self.move_focused_to_workspace(workspace),
            Action::AdjacentWorkspace { next, move_window } => {
                if let Some(workspace) = self.stack.adjacent_workspace(next) {
                    if move_window {
                        self.move_focused_to_workspace(workspace);
                    } else {
                        self.switch_workspace(workspace);
                    }
                }
            }
            Action::LastWorkspace => {
                if let Some(workspace) = self.stack.last_workspace() {
                    self.switch_workspace(workspace);
                }
            }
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
        if !matches!(self.cursor_status, smithay::input::pointer::CursorImageStatus::Named(_)) {
            self.needs_redraw = true;
        }
    }

    fn on_pointer_button(&mut self, button: u32, button_state: ButtonState, time: u32) {
        let Some(pointer) = self.seat.get_pointer() else {
            return;
        };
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
        if was_grabbed && !pointer.is_grabbed() {
            // Re-hit-test after releasing a compositor grab. Its last motion
            // may have moved the cell boundary underneath the stationary mouse.
            self.refresh_workspace_pointer();
        }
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
