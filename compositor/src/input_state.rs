// SPDX-License-Identifier: GPL-3.0-or-later
//! Input facts for the shell: tablet mode, whether a touch screen is
//! connected, what the user last pointed with and whether the focused client
//! wants text. The shell reads them through IPC `status` and the `input`
//! event to decide when its on-screen keyboard should appear.
//!
//! [`model`] holds the rules without compositor types. This file feeds it
//! from backend input events and the seat.

mod model;
#[cfg(test)]
mod tests;

use smithay::backend::input::{
    Device, DeviceCapability, Event, InputBackend, InputEvent, ProximityState,
    TabletToolProximityEvent, TabletToolTipEvent, TabletToolTipState,
};

pub(crate) use model::{InputFacts, InputState};
use model::PointingKind;

use crate::state::State;

impl State {
    /// Records which devices exist and which kind the user pointed with.
    ///
    /// Only backend events come through here. Pointer motion the compositor
    /// makes itself (warps, grab recovery, releases on unplug) calls the
    /// pointer handlers directly, and touch is delivered as touch rather than
    /// as an emulated pointer, so neither can be mistaken for a mouse.
    /// Keyboard events are ignored: typing does not change the pointing kind.
    pub(crate) fn observe_input_event<B: InputBackend>(&mut self, event: &InputEvent<B>, axis_motion: bool) {
        match event {
            InputEvent::DeviceAdded { device } => {
                self.input_state.device_added(&device.id(), device.has_capability(DeviceCapability::Touch));
            }
            InputEvent::DeviceRemoved { device } => self.input_state.device_removed(&device.id()),
            InputEvent::PointerMotion { .. }
            | InputEvent::PointerMotionAbsolute { .. }
            | InputEvent::PointerButton { .. } => self.input_state.pointed_with(PointingKind::Pointer),
            // An axis stop ends a scroll; it is not a new use of the device.
            InputEvent::PointerAxis { .. } if axis_motion => self.input_state.pointed_with(PointingKind::Pointer),
            InputEvent::TouchDown { event } => self.input_state.touched(&event.device().id()),
            InputEvent::TabletToolProximity { event } if matches!(event.state(), ProximityState::In) => {
                self.input_state.pointed_with(PointingKind::Pen);
            }
            InputEvent::TabletToolTip { event } if matches!(event.tip_state(), TabletToolTipState::Down) => {
                self.input_state.pointed_with(PointingKind::Pen);
            }
            _ => {}
        }
    }

    /// The facts as IPC reports them right now.
    pub(crate) fn input_facts(&self) -> InputFacts {
        self.input_state.facts(self.text_input_active(), self.lock.is_locked())
    }
}
