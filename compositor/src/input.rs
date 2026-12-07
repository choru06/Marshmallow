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
    overview::Manage,
    shell::Hit,
    spawn,
    state::State,
    wm::geometry::nearest_corner,
};

const BTN_LEFT: u32 = 0x110;
const BTN_RIGHT: u32 = 0x111;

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
    pub fn process_input_event<B: InputBackend>(&mut self, event: InputEvent<B>) {
        self.validate_overview();
        // A new deliberate input must interact with the native layout, not
        // a moving preview. Do not cancel on the release that ended Overview.
        match &event {
            InputEvent::Keyboard { event } if event.state() == KeyState::Pressed => self.cancel_overview_exit(),
            InputEvent::PointerButton { event } if event.state() == ButtonState::Pressed => self.cancel_overview_exit(),
            InputEvent::TouchDown { .. } | InputEvent::PointerAxis { .. } => self.cancel_overview_exit(),
            _ => {}
        }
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
                let slot = event.slot();
                self.discarded_overview_touches.retain(|old| *old != slot);
                if self.overview.is_some() || !self.overview_touches.is_empty() || !self.overview_buttons.is_empty() {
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
                let output = self.output_geometry();
                let location = event.position_transformed(output.size) + output.loc.to_f64();
                if self.discarded_overview_touches.contains(&event.slot()) { return; }
                if self.overview_touches.contains(&event.slot()) {
                    if let Some((slot, mut press)) = self.overview_touch_press.filter(|(slot, _)| *slot == event.slot()) {
                        press.advance(location, self.overview_hit(location));
                        self.overview_touch_press = Some((slot, press));
                        self.set_overview_drag(Some(press));
                    }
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
                if consume_discarded(&mut self.discarded_overview_touches, event.slot(), false) { return; }
                if self.overview_touches.contains(&event.slot()) {
                    self.overview_touches.retain(|slot| *slot != event.slot());
                    if let Some((_, press)) = self.overview_touch_press.take().filter(|(slot, _)| *slot == event.slot()) {
                        self.release_overview_press(press);
                    }
                    return;
                }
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
                self.overview_touches.clear();
                self.discarded_overview_touches.clear();
                self.cancel_overview_press();
                if let Some(touch) = self.seat.get_touch() {
                    touch.cancel(self);
                }
            }
            // Relative motion, gestures, tablets and switches arrive with the
            // libinput backend in stage 1/2.
            _ => {}
        }
    }

    /// Winit drops synthetic keyboard events on focus change. Release the
    /// internal XKB state before restoring Overview's client focus, and
    /// retain ownership of any consumed pointer/touch releases that arrive late.
    pub fn host_focus_lost(&mut self) {
        if let Some(keyboard) = self.seat.get_keyboard() {
            let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
            for key in keyboard.pressed_keys() {
                // Bypass the late-release filter for this synthetic release.
                self.dispatch_key(key, KeyState::Released, time);
                if !self.discarded_host_keys.contains(&key) {
                    self.discarded_host_keys.push(key);
                }
            }
        }
        self.suppressed_keys.clear();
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

    fn on_key(&mut self, keycode: smithay::input::keyboard::Keycode, key_state: KeyState, time: u32) {
        if consume_discarded(&mut self.discarded_host_keys, keycode, key_state == KeyState::Pressed) {
            return;
        }
        self.dispatch_key(keycode, key_state, time);
    }

    fn dispatch_key(&mut self, keycode: smithay::input::keyboard::Keycode, key_state: KeyState, time: u32) {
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
            let binding = find_binding(&state.config.bindings, Modifiers::from(modifiers), &syms);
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
                let action = if binding.is_some_and(|b| b.action == Action::Quit || b.action == Action::ToggleOverview) {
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
            if binding.action == Action::ToggleOverview && !state.can_open_overview() {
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
            self.overview_scroll.reset();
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
            Action::ToggleOverview => self.toggle_overview(),
            Action::OverviewStep { reverse, page } => self.step_overview(reverse, page),
            Action::OverviewConfirm => self.confirm_overview(),
            Action::OverviewWorkspace(workspace) => self.browse_overview(workspace),
            Action::OverviewMove(workspace) => self.move_selected_overview_window(workspace),
            Action::OverviewDirection(direction) => self.navigate_overview(direction),
            Action::OverviewCancel => self.cancel_overview_or_search(),
            Action::OverviewSearch => self.toggle_overview_search(),
            Action::OverviewManage(action) => self.manage_selected_overview_window(action),
            Action::OverviewSearchEdit(edit) => self.edit_overview_search(edit),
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
        let Some(pointer) = self.seat.get_pointer() else {
            return;
        };
        if let Some((button, mut press)) = self.overview_pointer_press {
            press.advance(location, self.overview_hit(location));
            self.overview_pointer_press = Some((button, press));
            self.set_overview_drag(Some(press));
        }
        let under = if self.overview.is_some() { None } else { self.hit_test(location).map(|(_, surface, loc)| (surface, loc)) };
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
        self.refresh_overview_cursor();
        if !matches!(self.cursor_status, smithay::input::pointer::CursorImageStatus::Named(_)) {
            self.needs_redraw = true;
        }
    }

    fn on_pointer_button(&mut self, button: u32, button_state: ButtonState, time: u32) {
        let Some(pointer) = self.seat.get_pointer() else {
            return;
        };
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
        if self.overview.is_some() {
            let vertical = event.amount_v120(Axis::Vertical);
            let horizontal = event.amount_v120(Axis::Horizontal);
            let discrete = vertical.is_some() || horizontal.is_some();
            let step = |axis, wheel: Option<f64>| {
                if discrete { wheel.unwrap_or(0.0) / 120.0 }
                else { event.amount(axis).unwrap_or(0.0) / 48.0 }
            };
            self.scroll_overview(step(Axis::Vertical, vertical), step(Axis::Horizontal, horizontal),
                discrete, event.time_msec());
            return;
        }
        // A consumed drag may have closed the modal but still own contacts.
        if !self.overview_buttons.is_empty() || !self.overview_touches.is_empty() { return; }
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
}
