// SPDX-License-Identifier: MIT
//! Validate complete membership snapshots; identifiers never escape the adapter.
use std::{collections::BTreeMap, io};
use wayland_client::{Connection, Proxy};
mod protocol {
    use wayland_client;
    pub mod __interfaces {
        wayland_scanner::generate_interfaces!("../../../protocols/marshmallow-window-workspace-v1.xml");
    }
    use self::__interfaces::*;
    wayland_scanner::generate_client_code!("../../../protocols/marshmallow-window-workspace-v1.xml");
}
pub(crate) use protocol::marshmallow_window_workspace_manager_v1::{Event, MarshmallowWindowWorkspaceManagerV1 as Manager};

#[derive(Clone)]
pub(crate) struct Membership {
    pub rows: BTreeMap<String, u8>,
    pub can_move: bool,
}
// Distinguish idle, a completeable batch and an invalid batch. In
// particular, a nested begin cannot erase the invalidity of its prefix.
#[derive(Default)]
enum Batch {
    #[default]
    Idle,
    Reading(Membership),
    Unavailable,
    Invalid,
}

#[derive(Default)]
pub(crate) struct Feed {
    pending: Batch,
    pub current: Option<Membership>,
}
fn valid_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 32 && id.bytes().all(|b| (0x20..=0x7e).contains(&b))
}
impl Feed {
    fn invalidate(&mut self) {
        self.pending = Batch::Invalid;
        self.current = None;
    }

    pub fn begin(&mut self, available: u32, can_move: u32) {
        if !matches!(self.pending, Batch::Idle) {
            self.invalidate();
            return;
        }
        self.pending = match (available, can_move) {
            (1, 0 | 1) => Batch::Reading(Membership {
                rows: BTreeMap::new(), can_move: can_move == 1,
            }),
            (0, 0) => Batch::Unavailable,
            _ => {
                self.current = None;
                Batch::Invalid
            }
        };
    }
    pub fn member(&mut self, identifier: String, workspace: u32) {
        let Batch::Reading(pending) = &mut self.pending else {
            self.invalidate();
            return;
        };
        if !valid_id(&identifier) || !(1..=9).contains(&workspace) || pending.rows.len() >= 4096
            || pending.rows.insert(identifier, workspace as u8).is_some() {
            self.invalidate();
        }
    }
    pub fn done(&mut self) {
        self.current = match std::mem::take(&mut self.pending) {
            Batch::Reading(rows) => Some(rows),
            _ => None,
        };
    }
}

pub(crate) fn move_window(manager: &Manager, connection: &Connection, identifier: &str,
                          source: u8, destination: u8) -> io::Result<()> {
    if !manager.is_alive() || !valid_id(identifier) || !(1..=9).contains(&source)
        || !(1..=9).contains(&destination) || source == destination {
        return Err(crate::invalid());
    }
    manager.move_window(identifier.to_owned(), u32::from(source), u32::from(destination));
    connection.flush().map_err(|e| io::Error::other(e.to_string()))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn snapshot_is_atomic_and_bad_rows_disable_membership() {
        let mut feed = Feed::default();
        feed.begin(1, 0); feed.member("one".into(), 1); feed.done();
        assert_eq!(feed.current.as_ref().unwrap().rows["one"], 1);
        assert!(!feed.current.as_ref().unwrap().can_move);
        feed.begin(1, 1); feed.member("one".into(), 3);
        assert_eq!(feed.current.as_ref().unwrap().rows["one"], 1);
        feed.done();
        assert_eq!(feed.current.as_ref().unwrap().rows["one"], 3);
        assert!(feed.current.as_ref().unwrap().can_move);
        feed.begin(1, 1); feed.member("one".into(), 2); feed.member("one".into(), 3); feed.done();
        assert!(feed.current.is_none());
        feed.begin(1, 1); feed.member("one".into(), 10); feed.done();
        assert!(feed.current.is_none());
        feed.begin(0, 1); feed.done(); assert!(feed.current.is_none());
    }

    #[test]
    fn malformed_batches_revoke_authority_until_a_new_complete_batch() {
        let mut feed = Feed::default();
        feed.begin(1, 1);
        feed.member("first".into(), 1);
        feed.done();
        assert!(feed.current.as_ref().unwrap().can_move);
        // An unframed member cannot leave the prior move authority alive.
        feed.member("first".into(), 2);
        assert!(feed.current.is_none());
        feed.done();
        feed.begin(1, 1);
        feed.member("first".into(), 2);
        feed.done();
        assert_eq!(feed.current.as_ref().unwrap().rows["first"], 2);

        // Nested begin cannot truncate a prefix and publish the suffix.
        feed.begin(1, 1);
        feed.member("first".into(), 3);
        feed.begin(1, 1);
        feed.member("second".into(), 4);
        assert!(feed.current.is_none());
        feed.done();
        assert!(feed.current.is_none());
        // Valid complete batches recover, including valid empty snapshots.
        feed.begin(1, 0);
        feed.done();
        assert!(feed.current.as_ref().unwrap().rows.is_empty());
        assert!(!feed.current.as_ref().unwrap().can_move);

        for (available, can_move) in [(0, 1), (2, 0), (1, 2)] {
            feed.begin(available, can_move);
            assert!(feed.current.is_none());
            feed.done();
            assert!(feed.current.is_none());
            feed.begin(1, 1);
            feed.member("first".into(), 1);
            feed.done();
        }
        feed.begin(0, 0);
        feed.member("first".into(), 1);
        assert!(feed.current.is_none());
        feed.done();
        assert!(feed.current.is_none());
        feed.begin(1, 1);
        feed.member("first".into(), 1);
        feed.member("first".into(), 2);
        assert!(feed.current.is_none());
        // Another begin before the rejected batch is terminated is not a reset.
        feed.begin(1, 1);
        feed.done();
        assert!(feed.current.is_none());
        feed.begin(1, 1);
        feed.member("first".into(), 1);
        feed.done();
        assert!(feed.current.is_some());
        feed.done();
        assert!(feed.current.is_none());
    }
}
