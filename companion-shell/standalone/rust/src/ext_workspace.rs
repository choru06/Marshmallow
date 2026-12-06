// SPDX-License-Identifier: MIT
//! Optional, independently validated ext-workspace-v1 state for Marshmallow.
//! Do not infer window membership from a read-only foreign-toplevel list.
use serde_json::{json, Value};
use std::{collections::{BTreeMap, BTreeSet}, io};
use wayland_client::{Connection, Proxy};
use wayland_protocols::ext::workspace::v1::client::{
    ext_workspace_manager_v1 as manager, ext_workspace_group_handle_v1 as group,
    ext_workspace_handle_v1 as handle,
};

pub(crate) use {group::ExtWorkspaceGroupHandleV1 as Group, handle::ExtWorkspaceHandleV1 as Handle,
    manager::ExtWorkspaceManagerV1 as Manager};

#[derive(Default)]
pub(crate) struct Row {
    pub proxy: Option<Handle>,
    pub id: Option<String>,
    pub name: Option<String>,
    pub active: Option<bool>,
    pub can_activate: Option<bool>,
}

#[derive(Clone)]
pub(crate) struct Published {
    pub manager: Manager,
    pub rows: Value,
    pub handles: BTreeMap<String, Handle>,
    pub connection: Connection,
    pub can_activate: bool,
}

pub(crate) fn number(id: &str) -> Option<u8> {
    let value = id.strip_prefix("marshmallow:")?;
    if value.len() != 1 { return None; }
    value.parse::<u8>().ok().filter(|n| (1..=9).contains(n))
}

fn normalized(rows: &BTreeMap<u32, Row>, members: &BTreeSet<u32>) -> Option<(Value, bool)> {
    if rows.len() != 9 || members.len() != 9 { return None; }
    let mut numbered = BTreeMap::new();
    let mut active = 0;
    let mut can_activate = true;
    for (key, row) in rows {
        if !members.contains(key) { return None; }
        let id = row.id.as_deref()?;
        let index = number(id)?;
        let name = row.name.as_deref()?;
        if name != index.to_string() { return None; }
        let selected = row.active?;
        active += usize::from(selected);
        can_activate &= row.can_activate?;
        if numbered.insert(index, json!({"id":id,"index":index,"name":name,
            "output":null,"active":selected,"focused":selected})).is_some() { return None; }
    }
    if active != 1 { return None; }
    Some((json!(numbered.into_values().collect::<Vec<_>>()), can_activate))
}

pub(crate) fn publish(manager: &Manager, rows: &BTreeMap<u32, Row>, members: &BTreeSet<u32>,
                      connection: &Connection) -> Option<Published> {
    let (value, can_activate) = normalized(rows, members)?;
    let mut handles = BTreeMap::new();
    for row in rows.values() {
        handles.insert(row.id.clone()?, row.proxy.clone()?);
    }
    Some(Published { manager:manager.clone(), rows:value, handles, connection:connection.clone(), can_activate })
}

impl Published {
    pub fn focus(&self, id: &str) -> io::Result<()> {
        if !self.can_activate || number(id).is_none() || !self.manager.is_alive() {
            return Err(crate::invalid());
        }
        let handle = self.handles.get(id).filter(|handle| handle.is_alive()).ok_or_else(crate::invalid)?;
        handle.activate();
        self.manager.commit();
        self.connection.flush().map_err(|error| io::Error::other(error.to_string()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn fixture() -> (BTreeMap<u32, Row>, BTreeSet<u32>) {
        let rows = (1..=9).map(|n| (n, Row {id:Some(format!("marshmallow:{n}")),
            name:Some(n.to_string()), active:Some(n==2), can_activate:Some(true), proxy:None})).collect();
        (rows, (1..=9).collect())
    }
    #[test]
    fn numbered_snapshot_requires_complete_unique_rows_and_one_active() {
        let (mut rows, members) = fixture();
        let (value, can_activate) = normalized(&rows,&members).unwrap();
        assert!(can_activate);
        assert_eq!(value[1]["focused"], true);
        rows.get_mut(&3).unwrap().active = Some(true);
        assert!(normalized(&rows,&members).is_none());
        rows.get_mut(&3).unwrap().active = Some(false);
        rows.get_mut(&3).unwrap().id = Some("marshmallow:2".into());
        assert!(normalized(&rows,&members).is_none());
    }
    #[test]
    fn missing_group_or_capability_never_enables_switching() {
        let (mut rows, mut members) = fixture();
        rows.get_mut(&9).unwrap().can_activate = Some(false);
        assert!(!normalized(&rows,&members).unwrap().1);
        members.remove(&9);
        assert!(normalized(&rows,&members).is_none());
        for id in ["marshmallow:0","marshmallow:01","marshmallow:10","niri:2","marshmallow:2;exec"] {
            assert_eq!(number(id),None);
        }
    }
}
