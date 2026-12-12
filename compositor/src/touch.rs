// SPDX-License-Identifier: GPL-3.0-or-later
//! Keep the last real sample of each physical contact across surface hiding and unmapping.

use smithay::{
    backend::input::TouchSlot,
    desktop::Window,
    input::touch::{MotionEvent, TouchDownGrab, TouchHandle, UpEvent},
    utils::{Logical, Point, Rectangle, Serial, SERIAL_COUNTER},
};
use wayland_server::{
    backend::ClientId,
    protocol::{wl_surface::WlSurface, wl_touch::WlTouch},
    Resource,
};

use crate::state::State;
use crate::wm::geometry::SnapSide;

#[derive(Default)]
pub(crate) struct TouchInputState {
    contacts: Vec<Contact>,
    origin: Option<(WlSurface, ClientId)>,
    /// A cancelled gesture ends only once every physical contact has lifted.
    /// New contacts during that interval belong to the same discarded gesture.
    draining: bool,
    finished_window_drop: Option<(Window, SnapSide, Rectangle<i32, Logical>, smithay::output::Output)>,
}

struct Contact {
    sample: MotionEvent,
    serial: Option<Serial>,
}

impl TouchInputState {
    pub(crate) fn has_contacts(&self) -> bool {
        !self.contacts.is_empty()
    }

    pub(crate) fn has_contact(&self, slot: TouchSlot) -> bool {
        !self.draining && self.contacts.iter().any(|contact| contact.sample.slot == slot)
    }

    pub(crate) fn is_single_contact(&self, slot: TouchSlot, serial: Serial) -> bool {
        !self.draining && matches!(self.contacts.as_slice(), [contact]
            if contact.sample.slot == slot && contact.serial == Some(serial))
    }

    pub(crate) fn begin(&mut self, sample: MotionEvent) -> bool {
        if self.contacts.iter().any(|contact| contact.sample.slot == sample.slot) {
            return false;
        }
        self.contacts.push(Contact { sample, serial: None });
        !self.draining
    }

    pub(crate) fn set_contact_serial(&mut self, slot: TouchSlot, serial: Serial) {
        if let Some(contact) = self.contacts.iter_mut().find(|contact| contact.sample.slot == slot) {
            contact.serial = Some(serial);
        }
    }

    fn motion(&mut self, sample: &MotionEvent) -> bool {
        let Some(contact) = self.contacts.iter_mut().find(|contact| contact.sample.slot == sample.slot) else {
            return false;
        };
        contact.sample = sample.clone();
        !self.draining
    }

    fn end(&mut self, slot: TouchSlot) -> bool {
        let Some(index) = self.contacts.iter().position(|contact| contact.sample.slot == slot) else {
            return false;
        };
        self.contacts.swap_remove(index);
        let forward = !self.draining;
        if self.contacts.is_empty() {
            self.draining = false;
            self.origin = None;
        }
        forward
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn contact_serial_tracks_lifetime_and_drain_boundary() {
        let mut state = TouchInputState::default();
        let first = Some(0).into();
        let second = Some(1).into();
        let sample = |slot| MotionEvent { slot, location: (10.0, 20.0).into(), time: 1 };
        let original = 10u32.into();
        let replacement = 11u32.into();
        assert!(state.begin(sample(first)));
        state.set_contact_serial(first, original);
        assert!(state.is_single_contact(first, original));
        assert!(!state.begin(sample(first)), "duplicate down must not replace the serial");
        assert!(state.is_single_contact(first, original));
        assert!(state.motion(&MotionEvent { time: 2, ..sample(first) }));
        assert!(state.is_single_contact(first, original));
        assert!(state.begin(sample(second)));
        assert!(!state.is_single_contact(first, original));
        assert!(state.end(first));
        assert!(state.begin(sample(first)));
        state.set_contact_serial(first, replacement);
        assert!(state.end(second));
        assert!(!state.is_single_contact(first, original));
        assert!(state.is_single_contact(first, replacement));
        state.draining = true;
        assert!(!state.is_single_contact(first, replacement));
        assert!(!state.end(first));
        assert!(state.begin(sample(first)));
        assert!(!state.is_single_contact(first, replacement));
    }
}

impl State {
    /// End application delivery but retain physical contacts for a compositor grab.
    pub(crate) fn take_over_touch_stream(&mut self) {
        let origin = self.touch_input.origin.clone();
        self.finish_touch_cancel(true);
        self.touch_input.origin = origin;
        self.touch_input.draining = false;
    }

    pub(crate) fn drain_touch_contacts(&mut self) {
        self.touch_input.origin = None;
        self.touch_input.draining = self.touch_input.has_contacts();
        self.touch_input.finished_window_drop = None;
    }

    pub(crate) fn queue_touch_window_drop(&mut self, window: Window, side: SnapSide, original: Rectangle<i32, Logical>,
        output: smithay::output::Output)
    {
        self.touch_input.finished_window_drop = Some((window, side, original, output));
    }

    pub(crate) fn remember_touch_origin(&mut self, surface: &WlSurface) {
        self.touch_input.origin = surface.client().map(|client| (surface.clone(), client.id()));
    }

    pub(crate) fn cancel_touch_on_surface_destruction(&mut self, surface: &WlSurface) {
        self.cancel_tablets_on_root(surface);
        if self.touch_input.origin.as_ref().is_some_and(|(origin, _)| origin == surface) {
            self.cancel_touch_stream();
        }
    }

    /// Cancel while a hidden target still has a live surface and role.
    pub(crate) fn cancel_touch_on_hidden_root(&mut self, root: &WlSurface) {
        self.cancel_tablets_on_root(root);
        if self.touch_belongs_to_root(root) {
            self.cancel_touch_stream();
        }
    }

    /// Role destruction can precede wl_surface destruction in the same batch.
    /// Deliver cancellation at removal even when the client keeps its surface.
    pub(crate) fn cancel_touch_on_removed_root(&mut self, root: &WlSurface) {
        self.cancel_tablets_on_root(root);
        if self.touch_belongs_to_root(root) {
            self.finish_touch_cancel(false);
        }
    }

    fn touch_belongs_to_root(&self, root: &WlSurface) -> bool {
        // The saved origin survives loss of the implicit grab. The grab check
        // covers explicit grabs with a different target.
        self.touch_input.origin.as_ref()
            .is_some_and(|(surface, _)| self.surface_belongs_to_root(surface, root))
            || self.seat.get_touch()
                .and_then(|touch| touch.grab_start_data())
                .and_then(|start| start.focus)
                .is_some_and(|(surface, _)| self.surface_belongs_to_root(&surface, root))
    }

    pub(crate) fn on_touch_motion(&mut self, slot: TouchSlot, location: Point<f64, Logical>, time: u32) {
        if !location.x.is_finite() || !location.y.is_finite() {
            // A malformed sample from the owner is not a pause. Cancel the
            // pending action and keep draining the physical releases. Never
            // publish non-finite coordinates or overwrite last real samples.
            if self.assist_touch.owns(slot) {
                self.assist_touch.cancel();
            } else if self.touch_input.has_contact(slot) {
                self.cancel_touch_stream();
            }
            return;
        }
        if self.assist_touch.active() {
            // Motion without a matching down does not belong to the chooser.
            // In particular, it must not replace the held contact's last point.
            if !self.assist_touch.owns(slot) {
                return;
            }
            self.assist_touch.motion(location);
            if self.assist_card_at(location).is_none() {
                self.assist_touch.cancel();
            }
            return;
        }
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
        if self.assist_touch.active() {
            let point = self.assist_touch.last_point();
            if let Some(card) = self.assist_touch.release(slot) {
                if point.and_then(|point| self.assist_card_at(point)).as_ref() == Some(&card) {
                    self.accept_assist_card(card);
                }
            }
            return;
        }
        if !self.touch_input.end(slot) {
            return;
        }
        if let Some(touch) = self.seat.get_touch() {
            touch.up(self, &UpEvent { slot, serial: SERIAL_COUNTER.next_serial(), time });
        }
        if let Some((window, side, original, output)) = self.touch_input.finished_window_drop.take() {
            self.snap_window_from_drag(&window, side, original, &output);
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
        self.assist_touch.reset();
        self.cancel_touch_stream();
        // A device cancellation terminates all physical contacts. Unlike a
        // compositor policy cancellation, no matching Up events are required.
        self.touch_input.contacts.clear();
        self.touch_input.draining = false;
    }

    /// Cancel an owned input stream and discard the remainder of its gesture.
    pub(crate) fn cancel_touch_stream(&mut self) {
        self.finish_touch_cancel(true);
    }

    fn finish_touch_cancel(&mut self, replay_samples: bool) {
        let Some(touch) = self.seat.get_touch() else {
            return;
        };
        // State installs Smithay's built-in default with seat.add_touch(). A
        // missing explicit grab is equally safe and can retain slot focus after
        // Smithay discarded a dead surface's implicit grab on an earlier event.
        let standard_grab = touch.with_grab(|_, grab| grab.is::<TouchDownGrab<State>>()).unwrap_or(true);
        let origin = self.touch_input.origin.take();
        if standard_grab {
            // Smithay 0.7 TouchInternal::cancel skips slots whose latest event
            // was already framed. Finish pending Up frames, then mark each live
            // slot pending with its actual last sample. The default touch grab
            // cannot change policy or coordinates when receiving these samples.
            // Never replay motion into an arbitrary explicit grab: it could
            // move a window or update a drag-and-drop operation.
            touch.frame(self);
            if replay_samples {
                let samples: Vec<_> = self.touch_input.contacts.iter().map(|contact| contact.sample.clone()).collect();
                for sample in samples {
                    touch.motion(self, None, &sample);
                }
            }
        }
        touch.cancel(self);
        touch.unset_grab(self);
        if let Some((surface, client)) = origin {
            // A removed role receives only cancel. After frame(), Smithay
            // skips the completed slots, so notify the recorded client directly.
            // Use the same fallback when a dead wl_surface has lost its owner.
            if standard_grab && (!replay_samples || !surface.is_alive()) {
                self.cancel_touch_for_origin_client(&touch, client);
            }
        }
        self.touch_input.draining = !self.touch_input.contacts.is_empty();
    }

    fn cancel_touch_for_origin_client(&self, touch: &TouchHandle<Self>, client: ClientId) {
        // Cancel on the original client's surviving touch resources for this seat.
        let mut resources = Vec::new();
        let _ = self.display_handle.backend_handle().with_all_objects_for(client, |id| {
            if id.interface().name == WlTouch::interface().name {
                resources.push(id);
            }
        });
        for id in resources {
            if let Ok(resource) = WlTouch::from_id(&self.display_handle, id) {
                if TouchHandle::from_resource(&resource).as_ref() == Some(touch) {
                    resource.cancel();
                }
            }
        }
    }
}
