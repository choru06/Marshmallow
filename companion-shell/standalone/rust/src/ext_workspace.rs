// SPDX-License-Identifier: MIT
//! Optional, independently validated ext-workspace-v1 state for Marshmallow.
//! Do not infer window membership from a read-only foreign-toplevel list.
//!
//! Marshmallow gives every display its own group of nine numbered
//! workspaces, with ids "marshmallow:<output>:<number>" (older compositors
//! send one group with "marshmallow:<number>"). With one group the shell
//! keeps the plain "marshmallow:<number>" references and no output; with
//! more, every reference names its display.
use serde_json::{json, Value};
use std::{collections::{BTreeMap, BTreeSet}, io};
use wayland_client::{Connection, Proxy};
use wayland_protocols::ext::workspace::v1::client::{
    ext_workspace_manager_v1 as manager, ext_workspace_group_handle_v1 as group,
    ext_workspace_handle_v1 as handle,
};

pub(crate) use {group::ExtWorkspaceGroupHandleV1 as Group, handle::ExtWorkspaceHandleV1 as Handle,
    manager::ExtWorkspaceManagerV1 as Manager};

/// Displays (and so groups) one snapshot may describe.
pub(crate) const MAX_GROUPS: usize = 32;
const PER_GROUP: usize = 9;

#[derive(Default)]
pub(crate) struct Row {
    pub proxy: Option<Handle>,
    pub id: Option<String>,
    pub name: Option<String>,
    pub active: Option<bool>,
    pub can_activate: Option<bool>,
}

#[derive(Default)]
pub(crate) struct GroupRow {
    pub proxy: Option<Group>,
    /// wl_output protocol ids the group entered.
    pub outputs: BTreeSet<u32>,
    pub members: BTreeSet<u32>,
    /// Announcement order; the first group stands in for the focused display.
    pub order: u64,
}

#[derive(Clone, Debug, PartialEq)]
struct Entry {
    id: String,
    index: u8,
    output: Option<String>,
    active: bool,
}

#[derive(Clone)]
pub(crate) struct Published {
    pub manager: Manager,
    entries: Vec<Entry>,
    pub handles: BTreeMap<String, Handle>,
    pub connection: Connection,
    pub can_activate: bool,
}

fn valid_output_name(name: &str) -> bool {
    !name.is_empty() && name.len() <= 48
        && name.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_' | b'.'))
}

/// "marshmallow:<n>" or "marshmallow:<output>:<n>", n in 1..=9.
pub(crate) fn parse_id(id: &str) -> Option<(Option<&str>, u8)> {
    let rest = id.strip_prefix("marshmallow:")?;
    let (output, value) = match rest.rsplit_once(':') {
        Some((output, value)) if valid_output_name(output) => (Some(output), value),
        Some(_) => return None,
        None => (None, rest),
    };
    if value.len() != 1 { return None; }
    let number = value.parse::<u8>().ok().filter(|n| (1..=9).contains(n))?;
    Some((output, number))
}

pub(crate) fn number(id: &str) -> Option<u8> {
    parse_id(id).map(|(_, number)| number)
}

/// One group's nine rows: every member known, the same output named by
/// every id, numbers 1-9 once each, names matching numbers, one active.
fn group_entries(group: &GroupRow, rows: &BTreeMap<u32, Row>)
                 -> Option<(Option<String>, Vec<(u8, bool, u32)>, bool)> {
    if group.members.len() != PER_GROUP { return None; }
    let mut output: Option<Option<&str>> = None;
    let mut numbered = BTreeMap::new();
    let mut active = 0;
    let mut can_activate = true;
    for key in &group.members {
        let row = rows.get(key)?;
        let id = row.id.as_deref()?;
        let (named, index) = parse_id(id)?;
        if *output.get_or_insert(named) != named { return None; }
        if row.name.as_deref()? != index.to_string() { return None; }
        let selected = row.active?;
        active += usize::from(selected);
        can_activate &= row.can_activate?;
        if numbered.insert(index, (selected, *key)).is_some() { return None; }
    }
    if active != 1 { return None; }
    let rows = numbered.into_iter().map(|(index, (selected, key))| (index, selected, key)).collect();
    Some((output.flatten().map(str::to_owned), rows, can_activate))
}

/// The published view, with each entry's handle key. `names` maps wl_output
/// protocol ids to their names.
fn normalized(groups: &BTreeMap<u32, GroupRow>, rows: &BTreeMap<u32, Row>,
              names: &BTreeMap<u32, String>) -> Option<(Vec<(Entry, u32)>, bool)> {
    if groups.is_empty() || groups.len() > MAX_GROUPS || rows.len() != groups.len() * PER_GROUP {
        return None;
    }
    let mut ordered: Vec<_> = groups.values().collect();
    ordered.sort_by_key(|group| group.order);
    let single = ordered.len() == 1;
    let mut claimed = BTreeSet::new();
    let mut outputs = BTreeSet::new();
    let mut can_activate = true;
    let mut published = Vec::new();
    for group in ordered {
        let (output, numbered, activatable) = group_entries(group, rows)?;
        can_activate &= activatable;
        let output = if single {
            // One display: plain references, as before displays had groups.
            None
        } else {
            // Every display's group names an output the group entered, once.
            let output = output?;
            let entered = group.outputs.iter().any(|id| names.get(id) == Some(&output));
            if !entered || !outputs.insert(output.clone()) { return None; }
            Some(output)
        };
        for (index, active, key) in numbered {
            if !claimed.insert(key) { return None; }
            let id = match &output {
                Some(output) => format!("marshmallow:{output}:{index}"),
                None => format!("marshmallow:{index}"),
            };
            published.push((Entry { id, index, output: output.clone(), active }, key));
        }
    }
    Some((published, can_activate))
}

fn finish(manager: &Manager, view: Vec<(Entry, u32)>, rows: &BTreeMap<u32, Row>,
          connection: &Connection, can_activate: bool) -> Option<Published> {
    let mut handles = BTreeMap::new();
    let mut entries = Vec::new();
    for (entry, key) in view {
        handles.insert(entry.id.clone(), rows.get(&key)?.proxy.clone()?);
        entries.push(entry);
    }
    Some(Published { manager:manager.clone(), entries, handles, connection:connection.clone(), can_activate })
}

/// A client that accepts exactly one group (the plain foreign-toplevel
/// backend, which cannot tell windows' displays apart).
pub(crate) fn publish(manager: &Manager, rows: &BTreeMap<u32, Row>, members: &BTreeSet<u32>,
                      connection: &Connection) -> Option<Published> {
    let group = GroupRow { members: members.clone(), ..GroupRow::default() };
    let (view, can_activate) = normalized(&BTreeMap::from([(0, group)]), rows, &BTreeMap::new())?;
    finish(manager, view, rows, connection, can_activate)
}

/// Every display's group.
pub(crate) fn publish_groups(manager: &Manager, groups: &BTreeMap<u32, GroupRow>, rows: &BTreeMap<u32, Row>,
                             names: &BTreeMap<u32, String>, connection: &Connection) -> Option<Published> {
    let (view, can_activate) = normalized(groups, rows, names)?;
    finish(manager, view, rows, connection, can_activate)
}

/// The shell's rows. `focus` is the display the user works on (the active
/// window's); without it, the first display stands in.
fn rows_value(entries: &[Entry], focus: Option<&str>) -> Value {
    let focus = focus
        .filter(|name| entries.iter().any(|entry| entry.output.as_deref() == Some(*name)))
        .or_else(|| entries.first().and_then(|entry| entry.output.as_deref()));
    json!(entries.iter().map(|entry| json!({
        "id": entry.id, "index": entry.index, "name": entry.index.to_string(),
        "output": entry.output, "active": entry.active,
        "focused": entry.active && entry.output.as_deref() == focus,
    })).collect::<Vec<_>>())
}

fn reference(entries: &[Entry], output: Option<&str>, number: u8) -> Option<String> {
    entries.iter()
        .find(|entry| entry.index == number && (entry.output.is_none() || entry.output.as_deref() == output))
        .map(|entry| entry.id.clone())
}

impl Published {
    pub fn rows(&self, focus: Option<&str>) -> Value {
        rows_value(&self.entries, focus)
    }

    /// The workspace a window on `output` with membership `number` is on.
    /// With several displays a window that spans two has none.
    pub fn reference(&self, output: Option<&str>, number: u8) -> Option<String> {
        reference(&self.entries, output, number)
    }

    pub fn focus(&self, id: &str) -> io::Result<()> {
        if !self.can_activate || parse_id(id).is_none() || !self.manager.is_alive() {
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
    /// Rows for `outputs` (protocol ids 100, 101, ...), keys from `base`.
    fn fixture(outputs: &[&str], active: &[u8]) -> (BTreeMap<u32, GroupRow>, BTreeMap<u32, Row>, BTreeMap<u32, String>) {
        let mut groups = BTreeMap::new();
        let mut rows = BTreeMap::new();
        let mut names = BTreeMap::new();
        for (g, output) in outputs.iter().enumerate() {
            let wl_output = 100 + g as u32;
            names.insert(wl_output, output.to_string());
            let mut group = GroupRow { order: g as u64, outputs: BTreeSet::from([wl_output]), ..GroupRow::default() };
            for n in 1..=9u8 {
                let key = (g as u32) * 10 + u32::from(n);
                rows.insert(key, Row {id:Some(format!("marshmallow:{output}:{n}")), name:Some(n.to_string()),
                    active:Some(n == active[g]), can_activate:Some(true), proxy:None});
                group.members.insert(key);
            }
            groups.insert(g as u32 + 1, group);
        }
        (groups, rows, names)
    }
    fn view(outputs: &[&str], active: &[u8]) -> Option<Vec<Entry>> {
        let (groups, rows, names) = fixture(outputs, active);
        normalized(&groups, &rows, &names).map(|(view, _)| view.into_iter().map(|(entry, _)| entry).collect())
    }

    #[test]
    fn ids_name_a_number_and_optionally_a_display() {
        assert_eq!(parse_id("marshmallow:3"), Some((None, 3)));
        assert_eq!(parse_id("marshmallow:eDP-1:3"), Some((Some("eDP-1"), 3)));
        assert_eq!(parse_id("marshmallow:HDMI-A-1:9"), Some((Some("HDMI-A-1"), 9)));
        for id in ["marshmallow:0","marshmallow:01","marshmallow:10","niri:2","marshmallow:2;exec",
                   "marshmallow::2","marshmallow:a:b:2","marshmallow:DP 1:2","marshmallow:eDP-1:10"] {
            assert_eq!(parse_id(id), None, "{id}");
        }
    }

    #[test]
    fn one_display_keeps_plain_references() {
        let entries = view(&["eDP-1"], &[2]).unwrap();
        let rows = rows_value(&entries, None);
        assert_eq!(rows.as_array().unwrap().len(), 9);
        assert_eq!(rows[1], json!({"id":"marshmallow:2","index":2,"name":"2","output":null,"active":true,"focused":true}));
        assert_eq!(reference(&entries, Some("eDP-1"), 4).as_deref(), Some("marshmallow:4"));
        assert_eq!(reference(&entries, None, 4).as_deref(), Some("marshmallow:4"));
    }

    #[test]
    fn older_compositors_single_group_still_reads() {
        let (mut groups, mut rows, names) = fixture(&["eDP-1"], &[1]);
        for (key, row) in &mut rows { row.id = Some(format!("marshmallow:{key}")); }
        assert!(normalized(&groups, &rows, &names).is_some());
        groups.get_mut(&1).unwrap().outputs.clear();
        assert!(normalized(&groups, &rows, &names).is_some(), "one group needs no output");
    }

    #[test]
    fn every_display_gets_its_own_rows_and_one_focus() {
        let entries = view(&["eDP-1", "HDMI-A-1"], &[2, 5]).unwrap();
        let rows = rows_value(&entries, None);
        assert_eq!(rows.as_array().unwrap().len(), 18);
        assert_eq!(rows[1]["id"], "marshmallow:eDP-1:2");
        assert_eq!(rows[1]["output"], "eDP-1");
        assert_eq!(rows[13]["id"], "marshmallow:HDMI-A-1:5");
        let focused = |rows: &Value| rows.as_array().unwrap().iter()
            .filter(|row| row["focused"] == true).map(|row| row["id"].as_str().unwrap().to_owned()).collect::<Vec<_>>();
        let active = rows.as_array().unwrap().iter().filter(|row| row["active"] == true).count();
        assert_eq!(active, 2);
        assert_eq!(focused(&rows), ["marshmallow:eDP-1:2"]);
        assert_eq!(focused(&rows_value(&entries, Some("HDMI-A-1"))), ["marshmallow:HDMI-A-1:5"]);
        assert_eq!(focused(&rows_value(&entries, Some("gone"))), ["marshmallow:eDP-1:2"]);
        assert_eq!(reference(&entries, Some("HDMI-A-1"), 3).as_deref(), Some("marshmallow:HDMI-A-1:3"));
        assert_eq!(reference(&entries, None, 3), None, "a window spanning displays has no workspace");
        assert_eq!(reference(&entries, Some("DP-9"), 3), None);
    }

    #[test]
    fn malformed_display_groups_publish_nothing() {
        // Two active rows in one group.
        let (groups, mut rows, names) = fixture(&["eDP-1", "DP-2"], &[1, 1]);
        rows.get_mut(&13).unwrap().active = Some(true);
        assert!(normalized(&groups, &rows, &names).is_none());
        // An id naming another display than the group entered.
        let (groups, mut rows, names) = fixture(&["eDP-1", "DP-2"], &[1, 1]);
        rows.get_mut(&14).unwrap().id = Some("marshmallow:eDP-1:4".into());
        assert!(normalized(&groups, &rows, &names).is_none());
        // Plain ids need a single group.
        let (groups, mut rows, names) = fixture(&["eDP-1", "DP-2"], &[1, 1]);
        for (key, row) in &mut rows { row.id = Some(format!("marshmallow:{}", key % 10)); }
        assert!(normalized(&groups, &rows, &names).is_none());
        // A group that has not entered its output yet.
        let (mut groups, rows, names) = fixture(&["eDP-1", "DP-2"], &[1, 1]);
        groups.get_mut(&2).unwrap().outputs.clear();
        assert!(normalized(&groups, &rows, &names).is_none());
        // Two groups for one display.
        let (groups, mut rows, mut names) = fixture(&["eDP-1", "DP-2"], &[1, 1]);
        for row in rows.values_mut() { row.id = row.id.as_ref().map(|id| id.replace("DP-2", "eDP-1")); }
        names.insert(101, "eDP-1".into());
        assert!(normalized(&groups, &rows, &names).is_none());
        // A row shared by two groups, or missing.
        let (mut groups, rows, names) = fixture(&["eDP-1", "DP-2"], &[1, 1]);
        groups.get_mut(&2).unwrap().members.remove(&19);
        groups.get_mut(&2).unwrap().members.insert(9);
        assert!(normalized(&groups, &rows, &names).is_none());
    }

    #[test]
    fn missing_group_or_capability_never_enables_switching() {
        let (mut groups, mut rows, names) = fixture(&["eDP-1"], &[2]);
        rows.get_mut(&9).unwrap().can_activate = Some(false);
        assert!(!normalized(&groups, &rows, &names).unwrap().1);
        groups.get_mut(&1).unwrap().members.remove(&9);
        assert!(normalized(&groups, &rows, &names).is_none());
        assert!(normalized(&BTreeMap::new(), &BTreeMap::new(), &names).is_none());
    }
}
