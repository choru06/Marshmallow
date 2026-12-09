// SPDX-License-Identifier: GPL-3.0-or-later
//! libinput touch slots are local to a device, not globally unique.
//! Assign collision-free seat slots without disturbing the common one-device case.
use smithay::backend::input::TouchSlot;
use std::collections::HashMap;

#[derive(Default)]
pub(crate) struct PhysicalTouches {
    devices: HashMap<String, HashMap<TouchSlot, TouchSlot>>,
    draining: bool,
}

impl PhysicalTouches {
    fn occupied(&self, slot: TouchSlot) -> bool {
        self.devices.values().any(|slots| slots.values().any(|value| *value == slot))
    }

    pub(crate) fn down(&mut self, device: &str, raw: TouchSlot) -> Option<TouchSlot> {
        if self.devices.get(device).is_some_and(|slots| slots.contains_key(&raw)) { return None; }
        let seat = if i32::from(raw) >= -1 && !self.occupied(raw) { raw } else {
            (0..=i32::MAX as u32).map(|id| Some(id).into()).find(|slot| !self.occupied(*slot))?
        };
        self.devices.entry(device.to_owned()).or_default().insert(raw, seat);
        (!self.draining).then_some(seat)
    }

    pub(crate) fn motion(&self, device: &str, raw: TouchSlot) -> Option<TouchSlot> {
        if self.draining { return None; }
        self.devices.get(device)?.get(&raw).copied()
    }

    pub(crate) fn up(&mut self, device: &str, raw: TouchSlot) -> Option<TouchSlot> {
        let slots = self.devices.get_mut(device)?;
        let seat = slots.remove(&raw)?;
        if slots.is_empty() { self.devices.remove(device); }
        let forward = !self.draining;
        if self.devices.is_empty() { self.draining = false; }
        forward.then_some(seat)
    }

    /// wl_touch.cancel cancels a client gesture as a whole. Retire only the
    /// removed device's physical contacts and drain the survivors until all
    /// have lifted. An unrelated device removal is a no-op.
    pub(crate) fn cancel_device(&mut self, device: &str) -> bool {
        if self.devices.remove(device).is_none() { return false; }
        let forward = !self.draining;
        self.draining = !self.devices.is_empty();
        forward
    }

    pub(crate) fn reset(&mut self) { *self = Self::default(); }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn slot(n: u32) -> TouchSlot { Some(n).into() }
    #[test]
    fn local_slot_collision_and_wrong_device_release_never_alias() {
        let mut s = PhysicalTouches::default();
        assert_eq!(s.down("a", slot(0)), Some(slot(0)));
        assert_eq!(s.down("b", slot(0)), Some(slot(1)));
        assert_eq!(s.down("a", slot(1)), Some(slot(2)));
        assert_eq!(s.down("a", slot(0)), None);
        assert_eq!(s.up("c", slot(0)), None);
        assert_eq!(s.motion("a", slot(0)), Some(slot(0)));
        assert_eq!(s.motion("b", slot(0)), Some(slot(1)));
        assert_eq!(s.up("a", slot(0)), Some(slot(0)));
        assert_eq!(s.motion("b", slot(0)), Some(slot(1)));
        assert_eq!(s.down("a", slot(0)), Some(slot(0)));
    }
    #[test]
    fn cancel_drains_survivors_and_new_contacts_then_reopens_once() {
        let mut s = PhysicalTouches::default();
        s.down("a", slot(0)); s.down("b", slot(0));
        assert!(!s.cancel_device("unrelated"));
        assert!(s.cancel_device("a"));
        assert_eq!(s.motion("b", slot(0)), None);
        assert_eq!(s.down("c", slot(0)), None);
        assert_eq!(s.up("b", slot(0)), None);
        assert_eq!(s.down("b", slot(0)), None);
        assert!(!s.cancel_device("c"));
        assert_eq!(s.up("b", slot(0)), None);
        assert_eq!(s.down("a", slot(0)), Some(slot(0)));
        assert!(s.cancel_device("a"));
        assert_eq!(s.down("a", slot(0)), Some(slot(0)));
        s.reset();
        assert_eq!(s.up("a", slot(0)), None);
    }
    #[test]
    fn hundreds_of_device_slots_are_unique_and_reusable() {
        let mut s = PhysicalTouches::default();
        let mut seen = std::collections::HashSet::new();
        for device in 0..12 {
            for local in 0..12 {
                let id = s.down(&device.to_string(), slot(local)).unwrap();
                assert!(seen.insert(id));
            }
        }
        assert_eq!(seen.len(), 144);
        for device in 0..12 {
            for local in 0..12 { assert!(s.up(&device.to_string(), slot(local)).is_some()); }
        }
        assert_eq!(s.down("last", slot(0)), Some(slot(0)));
    }
}
