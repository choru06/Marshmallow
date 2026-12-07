// SPDX-License-Identifier: GPL-3.0-or-later
//! Keep the last real sample of each physical contact across layer unmapping.

use smithay::{
    backend::input::TouchSlot,
    input::touch::{MotionEvent, TouchDownGrab, UpEvent},
    utils::{Logical, Point, SERIAL_COUNTER},
};

use crate::state::State;

#[derive(Default)]
pub(crate) struct TouchInputState {
    contacts: Vec<MotionEvent>,
    /// A cancelled gesture ends only once every physical contact has lifted.
    /// New contacts during that interval belong to the same discarded gesture.
    draining: bool,
}

impl TouchInputState {
    pub(crate) fn begin(&mut self, sample: MotionEvent) -> bool {
        if self.contacts.iter().any(|contact| contact.slot == sample.slot) {
            return false;
        }
        self.contacts.push(sample);
        !self.draining
    }

    fn motion(&mut self, sample: &MotionEvent) -> bool {
        let Some(contact) = self.contacts.iter_mut().find(|contact| contact.slot == sample.slot) else {
            return false;
        };
        *contact = sample.clone();
        !self.draining
    }

    fn end(&mut self, slot: TouchSlot) -> bool {
        let Some(index) = self.contacts.iter().position(|contact| contact.slot == slot) else {
            return false;
        };
        self.contacts.swap_remove(index);
        let forward = !self.draining;
        if self.contacts.is_empty() {
            self.draining = false;
        }
        forward
    }
}

impl State {
    pub(crate) fn on_touch_motion(&mut self, slot: TouchSlot, location: Point<f64, Logical>, time: u32) {
        let sample = MotionEvent { slot, location, time };
        if !self.touch_input.motion(&sample) {
            return;
        }
        if let Some(touch) = self.seat.get_touch() {
            let under = self.hit_test(location).map(|(_, surface, loc)| (surface, loc));
            touch.motion(self, under, &sample);
        }
    }

    pub(crate) fn on_touch_up(&mut self, slot: TouchSlot, time: u32) {
        if !self.touch_input.end(slot) {
            return;
        }
        if let Some(touch) = self.seat.get_touch() {
            touch.up(self, &UpEvent { slot, serial: SERIAL_COUNTER.next_serial(), time });
        }
    }

    pub(crate) fn on_touch_frame(&mut self) {
        if !self.touch_input.draining {
            if let Some(touch) = self.seat.get_touch() {
                touch.frame(self);
            }
        }
    }

    pub(crate) fn on_touch_cancel(&mut self) {
        self.cancel_touch_stream();
        // A device cancellation terminates all physical contacts. Unlike a
        // compositor policy cancellation, no matching Up events are required.
        self.touch_input.contacts.clear();
        self.touch_input.draining = false;
    }

    /// Cancel an owned input stream and discard the remainder of its gesture.
    pub(crate) fn cancel_touch_stream(&mut self) {
        let Some(touch) = self.seat.get_touch() else {
            return;
        };
        // State installs Smithay's built-in default with seat.add_touch(). A
        // missing explicit grab is equally safe and can retain slot focus after
        // Smithay discarded a dead surface's implicit grab on an earlier event.
        let standard_grab = touch.with_grab(|_, grab| grab.is::<TouchDownGrab<State>>()).unwrap_or(true);
        if standard_grab {
            // Smithay 0.7 TouchInternal::cancel skips slots whose latest event
            // was already framed. Finish pending Up frames, then mark each live
            // slot pending with its actual last sample. The default touch grab
            // cannot change policy or coordinates when receiving these samples.
            // Never replay motion into an arbitrary explicit grab: it could
            // move a window or update a drag-and-drop operation.
            touch.frame(self);
            for sample in self.touch_input.contacts.clone() {
                touch.motion(self, None, &sample);
            }
        }
        touch.cancel(self);
        touch.unset_grab(self);
        self.touch_input.draining = !self.touch_input.contacts.is_empty();
    }
}
