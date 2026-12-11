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
        // TouchSlot stores Option<u32>, but Wayland uses a signed wire ID.
        self.devices.values().any(|slots| slots.values().any(|value| i32::from(*value) == i32::from(slot)))
    }

    pub(crate) fn down(&mut self, device: &str, raw: TouchSlot) -> Option<TouchSlot> {
        if self.devices.get(device).is_some_and(|slots| slots.contains_key(&raw)) { return None; }
        let raw_valid = i32::from(raw) >= 0 || raw == TouchSlot::default();
        let seat = if raw_valid && !self.occupied(raw) { raw } else {
            // Among N+1 nonnegative IDs at least one is free for N contacts.
            // Bound the search by live contacts, not an attacker-sized raw ID.
            // Build the wire-ID set only for collisions or invalid raw IDs.
            // The usual raw-slot path keeps its allocation-free lookup.
            // Searching N+1 candidates must not rescan all N contacts each time.
            let occupied: std::collections::HashSet<i32> = self.devices.values()
                .flat_map(|slots| slots.values().map(|slot| i32::from(*slot)))
                .collect();
            let limit = occupied.len().min(i32::MAX as usize) as u32;
            (0..=limit).find(|id| !occupied.contains(&(*id as i32))).map(|id| Some(id).into())?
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

    /// Whether this device still holds a physical contact.
    pub(crate) fn has_device(&self, device: &str) -> bool { self.devices.contains_key(device) }

    /// Cancel delivery without forgetting any still-held physical contacts.
    pub(crate) fn drain(&mut self) {
        self.draining = !self.devices.is_empty();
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
    fn signed_wire_id_and_anonymous_slot_do_not_alias() {
        let mut s = PhysicalTouches::default();
        let anonymous = TouchSlot::default();
        assert_eq!(s.down("a", anonymous), Some(anonymous));
        assert_eq!(s.down("b", slot(u32::MAX)), Some(slot(0)));
        assert_eq!(s.down("c", slot(0)), Some(slot(1)));
        assert_eq!(s.down("d", slot(i32::MAX as u32 + 1)), Some(slot(2)));
        assert_eq!(s.up("b", slot(u32::MAX)), Some(slot(0)));
        assert_eq!(s.up("a", anonymous), Some(anonymous));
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
    fn explicit_drain_preserves_every_physical_contact_until_release_or_removal() {
        let mut s = PhysicalTouches::default();
        s.drain();
        assert_eq!(s.down("a", slot(0)), Some(slot(0)));
        assert_eq!(s.down("b", slot(0)), Some(slot(1)));
        s.drain();
        assert_eq!(s.motion("a", slot(0)), None);
        assert_eq!(s.up("a", slot(0)), None);
        assert_eq!(s.down("a", slot(0)), None);
        assert!(!s.cancel_device("b"));
        assert_eq!(s.down("c", slot(0)), None);
        assert_eq!(s.up("a", slot(0)), None);
        assert_eq!(s.up("c", slot(0)), None);
        assert_eq!(s.down("a", slot(0)), Some(slot(0)));
    }

    #[test]
    fn sparse_collisions_reuse_the_lowest_free_signed_wire_id() {
        let mut s = PhysicalTouches::default();
        let anon = TouchSlot::default();
        assert_eq!(s.down("a", anon), Some(anon));
        assert_eq!(s.down("a", slot(i32::MAX as u32)), Some(slot(i32::MAX as u32)));
        assert_eq!(s.down("b", slot(i32::MAX as u32)), Some(slot(0)));
        assert_eq!(s.down("c", slot(0)), Some(slot(1)));
        assert_eq!(s.down("d", slot(0)), Some(slot(2)));
        assert_eq!(s.up("c", slot(0)), Some(slot(1)));
        assert_eq!(s.down("e", slot(u32::MAX)), Some(slot(1)));
        assert!(s.cancel_device("b"));
        assert_eq!(s.down("f", slot(0)), None);
        assert_eq!(s.devices["f"][&slot(0)], slot(0));
        assert_eq!(s.up("f", slot(0)), None);
        s.reset();
        assert_eq!(s.down("z", slot(0)), Some(slot(0)));
    }
    #[test]
    fn dense_wire_collisions_match_linear_reference_after_removals() {
        let mut s = PhysicalTouches::default();
        for n in 0..256 {
            assert_eq!(s.down(&n.to_string(), slot(0)), Some(slot(n)));
        }
        for n in (0..256).step_by(3) {
            assert_eq!(s.up(&n.to_string(), slot(0)), Some(slot(n)));
        }
        for n in (0..256).step_by(3) {
            assert_eq!(s.down(&format!("new-{n}"), slot(0)), Some(slot(n)));
        }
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
