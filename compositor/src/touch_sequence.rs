// SPDX-License-Identifier: GPL-3.0-or-later
//! Track physical contacts independently of the Wayland touch grab. A cancelled
//! stream must not deliver its remaining events to a newly focused client.

#[cfg(test)]
mod tests {
    use super::Contacts;

    #[test]
    fn only_the_original_live_single_contact_can_start_a_window_grab() {
        let mut contacts = Contacts::default();
        assert!(contacts.down(1, 10));
        assert!(contacts.single(1, 10));
        assert!(!contacts.single(1, 9));
        assert!(contacts.down(2, 11));
        assert!(!contacts.single(1, 10));
        assert!(contacts.up(1));
        assert!(!contacts.single(1, 10));
        assert!(contacts.single(2, 11));
        assert!(contacts.down(1, 12));
        assert!(contacts.up(2));
        assert!(!contacts.single(1, 10));
        assert!(contacts.single(1, 12));
    }

    #[test]
    fn captured_stream_stays_blocked_until_every_finger_is_lifted() {
        let mut contacts = Contacts::default();
        assert!(contacts.down(1, 10));
        contacts.suppress();
        assert!(!contacts.down(2, 11));
        assert!(contacts.contains(2));
        assert!(contacts.up(1));
        assert!(contacts.blocked());
        assert!(!contacts.single(2, 11));
        assert!(!contacts.down(3, 12));
        assert!(contacts.up(2));
        assert!(contacts.blocked());
        assert!(contacts.up(3));
        assert!(!contacts.blocked());
        assert!(contacts.down(1, 13));
        assert!(contacts.single(1, 13));
    }

    #[test]
    fn duplicate_down_and_unknown_up_cannot_change_capture_lifetime() {
        let mut contacts = Contacts::default();
        assert!(contacts.down(1, 10));
        contacts.suppress();
        assert!(!contacts.down(1, 11));
        assert!(!contacts.up(2));
        assert!(contacts.blocked());
        assert!(contacts.up(1));
        assert!(!contacts.blocked());
        assert!(!contacts.up(1));
    }

    #[test]
    fn device_cancel_clears_slots_without_replaying_them() {
        let mut contacts = Contacts::default();
        contacts.down(1, 10);
        contacts.suppress();
        contacts.reset();
        assert!(!contacts.contains(1));
        assert!(!contacts.up(1));
        assert!(!contacts.blocked());
        assert!(contacts.down(1, 11));
        assert!(contacts.single(1, 11));
    }

    #[test]
    fn lock_without_contacts_does_not_block_the_next_touch() {
        let mut contacts = Contacts::default();
        contacts.suppress();
        assert!(contacts.down(1, 10));
        assert!(contacts.single(1, 10));
    }
}

pub struct Contacts<S, T> {
    active: Vec<(S, T)>,
    blocked: bool,
}

impl<S, T> Default for Contacts<S, T> {
    fn default() -> Self {
        Self { active: Vec::new(), blocked: false }
    }
}

impl<S: Copy + PartialEq, T: Copy + PartialEq> Contacts<S, T> {
    pub fn down(&mut self, slot: S, serial: T) -> bool {
        if self.contains(slot) {
            return false;
        }
        self.active.push((slot, serial));
        !self.blocked
    }

    pub fn up(&mut self, slot: S) -> bool {
        let Some(index) = self.active.iter().position(|(id, _)| *id == slot) else {
            return false;
        };
        self.active.swap_remove(index);
        if self.active.is_empty() {
            self.blocked = false;
        }
        true
    }

    pub fn contains(&self, slot: S) -> bool {
        self.active.iter().any(|(id, _)| *id == slot)
    }

    pub fn single(&self, slot: S, serial: T) -> bool {
        !self.blocked && self.active.as_slice() == [(slot, serial)]
    }

    pub fn empty(&self) -> bool {
        self.active.is_empty()
    }

    pub fn blocked(&self) -> bool {
        self.blocked
    }

    pub fn suppress(&mut self) {
        self.blocked = !self.active.is_empty();
    }

    pub fn reset(&mut self) {
        self.active.clear();
        self.blocked = false;
    }
}
