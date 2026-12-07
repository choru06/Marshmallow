// SPDX-License-Identifier: GPL-3.0-or-later
//! Input routing: keybindings, pointer, scroll and touch.
//
// Adapted from Smithay's smallvil `input.rs` and anvil `input_handler.rs`
// (MIT); see PROVENANCE.md.

use smithay::{
    backend::input::{
        AbsolutePositionEvent, Axis, AxisSource, ButtonState, Event, InputBackend, InputEvent,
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
                self.on_key(event.key_code(), event.state(), event.time_msec());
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
                if self.assist_touch.is_orphaned(event.slot()) { return; }
                let output = self.output_geometry();
                let location = event.position_transformed(output.size) + output.loc.to_f64();
                if self.assist_touch.active() {
                    self.assist_touch.motion(location);
                    if self.assist_card_at(location).is_none() { self.assist_touch.cancel(); }
                    return;
                }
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
                if self.assist_touch.forget_orphan(event.slot()) { return; }
                if self.assist_touch.active() {
                    let point = self.assist_touch.last_point();
                    if let Some(card) = self.assist_touch.release(event.slot()) {
                        if point.and_then(|p| self.assist_card_at(p)).as_ref() == Some(&card) {
                            self.accept_assist_card(card);
                        }
                    }
                    return;
                }
                self.client_touch_slots.remove(&event.slot());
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
                // Flush prior client events even if a chooser press began in the same frame.
                if let Some(touch) = self.seat.get_touch() {
                    touch.frame(self);
                }
            }
            InputEvent::TouchCancel { .. } => {
                self.assist_touch.reset();
                self.client_touch_slots.clear();
                if let Some(touch) = self.seat.get_touch() {
                    touch.cancel(self);
                }
            }
            // Relative motion, gestures, tablets and switches arrive with the
            // libinput backend in stage 1/2.
            _ => {}
        }
    }

    fn on_key(&mut self, keycode: smithay::input::keyboard::Keycode, key_state: KeyState, time: u32) {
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
            if matches!(&binding.action, Action::SnapGroupNext | Action::SnapGroupMinimize
                | Action::SnapGroupRestore | Action::SnapGroupDissolve | Action::SnapGroupCreate
                | Action::SnapGroupMoveToWorkspace(_) | Action::SnapGroupSaveSession | Action::SnapGroupRestoreSession
                | Action::SnapGroupSaveProfile(_) | Action::SnapGroupRestoreProfile(_) | Action::SnapGroupLaunchProfile(_))
                && !state.can_snap_group_action(&binding.action) {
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
            if matches!(&binding.action, Action::SwitchWorkspace(_) | Action::MoveToWorkspace(_))
                && (!state.can_toggle_desktop() || (matches!(&binding.action, Action::MoveToWorkspace(_))
                    && state.focused_window().is_none()))
            {
                return FilterResult::Forward;
            }
            state.suppressed_keys.push(keycode);
            FilterResult::Intercept(Some(binding.action.clone()))
        });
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
        if let Some(Some(action)) = action {
            self.run_action(action);
        }
    }

    pub fn run_action(&mut self, action: Action) {
        if !matches!(&action, Action::SnapAssistNext | Action::SnapAssistAccept | Action::SnapAssistCancel) {
            self.clear_snap_assist();
        }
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
            Action::SnapAssistNext => self.next_snap_assist(),
            Action::SnapAssistAccept => self.accept_snap_assist(),
            Action::SnapAssistCancel => self.clear_snap_assist(),
            Action::SnapGroupNext => self.next_snap_group(),
            Action::SnapGroupMinimize => self.minimize_snap_group(),
            Action::SnapGroupRestore => self.restore_snap_group(),
            Action::SnapGroupDissolve => self.dissolve_snap_group(),
            Action::SnapGroupCreate => self.create_snap_group(),
            Action::SnapGroupSaveSession => self.save_snap_group_session(None),
            Action::SnapGroupRestoreSession => self.restore_snap_group_session(None),
            Action::SnapGroupSaveProfile(name) => self.save_snap_group_session(Some(&name)),
            Action::SnapGroupRestoreProfile(name) => self.restore_snap_group_session(Some(&name)),
            Action::SnapGroupLaunchProfile(name) => self.launch_snap_group_profile(&name),
            Action::SnapGroupMoveToWorkspace(destination) => self.move_snap_group_to_workspace(destination),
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
        if self.assist_pointer.active() { self.assist_pointer.motion(location); }
        let under = if self.assist_pointer.active() || (!pointer.is_grabbed() && self.assist_card_at(location).is_some()) {
            None
        } else { self.hit_test(location).map(|(_, surface, loc)| (surface, loc)) };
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
        if self.assist_pointer.forget_orphan(button) && button_state == ButtonState::Released { return; }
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
        if button_state == ButtonState::Pressed {
            if button == BTN_LEFT && !pointer.is_grabbed() && !self.assist_touch.active()
                && self.client_touch_slots.is_empty() {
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
        if self.assist_pointer.active() { return; }
        if self.snap_assist.is_some() {
            self.clear_snap_assist();
            self.refresh_workspace_pointer();
        }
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
        self.assist_touch.forget_orphan(slot);
        let Some(touch) = self.seat.get_touch() else {
            return;
        };
        if self.assist_touch.active() {
            self.assist_touch.extra(slot);
            return;
        }
        if self.client_touch_slots.is_empty() && !touch.is_grabbed() && !self.assist_pointer.active() {
            if let Some(card) = self.assist_card_at(location) {
                self.assist_touch.begin(slot,card,location);
                return;
            }
        }
        self.clear_snap_assist();
        self.client_touch_slots.insert(slot);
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
