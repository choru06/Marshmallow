// SPDX-License-Identifier: MIT
//! App permissions and device use for the privacy panel.
//!
//! `--helper app-permissions` reads what portals stored in the
//! xdg-desktop-portal permission store, per app. `--helper app-permission-revoke
//! TABLE ID APP_ID --confirm` removes one app's entry for one resource and reads
//! it back. `--helper device-usage` lists this user's processes that hold a
//! camera node open. The store is never started just to look, a screen-sharing
//! restore token is never printed, and no other user's process is inspected.
use super::{shell_helpers::{hidden, home, on_bus, refusal, Refusal, Reply}, unique_owner};
use crate::output_control::sha256_hex;
use serde_json::{json, Value};
use std::{collections::{BTreeMap, BTreeSet, HashMap}, env, fs, io, os::unix::fs::MetadataExt,
          path::{Path, PathBuf}, time::{Duration, Instant}};
use zbus::{Connection, Proxy, zvariant::OwnedValue};

const STORE: &str = "org.freedesktop.impl.portal.PermissionStore";
const STORE_PATH: &str = "/org/freedesktop/impl/portal/PermissionStore";
const NOT_FOUND: &str = "org.freedesktop.portal.Error.NotFound";
const DBUS: &str = "org.freedesktop.DBus";
const DBUS_PATH: &str = "/org/freedesktop/DBus";
const READ_LIMIT: Duration = Duration::from_secs(10);
const REVOKE_LIMIT: Duration = Duration::from_secs(15);
const SCAN_LIMIT: Duration = Duration::from_secs(2);
const MAX_IDS: usize = 256;
const MAX_ROWS: usize = 1024;
const MAX_FDS: usize = 8192;
const MAX_USERS: usize = 32;
const UNKNOWN: &str = "unknown";

// ---- the permission store ------------------------------------------------------

/// How the strings stored for one app read.
#[derive(Clone, Copy, Debug, PartialEq)]
enum Values {
    /// One of `yes`, `no` or `ask`.
    Choice,
    /// An accuracy name, then optionally a timestamp.
    Location,
    /// A saved screen-sharing selection keyed by its restore token.
    Restore,
}

/// A table that portals write, and the resource IDs it keys. Restore tables key tokens.
struct Table { name: &'static str, ids: &'static [&'static str], values: Values }

/// Only these tables are read or written; IDs as flatpak's permission tools know them.
static TABLES: [Table; 8] = [
    Table { name: "devices", ids: &["camera", "microphone", "speakers"], values: Values::Choice },
    Table { name: "notifications", ids: &["notification"], values: Values::Choice },
    Table { name: "location", ids: &["location"], values: Values::Location },
    Table { name: "background", ids: &["background"], values: Values::Choice },
    Table { name: "screenshot", ids: &["screenshot"], values: Values::Choice },
    Table { name: "wallpaper", ids: &["wallpaper"], values: Values::Choice },
    Table { name: "screencast", ids: &[], values: Values::Restore },
    Table { name: "remote-desktop", ids: &[], values: Values::Restore },
];

const ACCURACIES: [(&str, &str); 6] = [("NONE", "none"), ("COUNTRY", "country"), ("CITY", "city"),
    ("NEIGHBORHOOD", "neighborhood"), ("STREET", "street"), ("EXACT", "exact")];

/// A reverse-DNS application ID. An empty one is a host app the portal could not name.
fn app_id(id: &str) -> bool {
    let mut parts = 0;
    id.len() <= 255 && id.split('.').all(|part| {
        parts += 1;
        part.bytes().next().is_some_and(|b| b.is_ascii_alphabetic() || b == b'_')
            && part.bytes().all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
    }) && parts >= 2
}

/// A resource ID that may be shown as it is.
fn plain(id: &str) -> bool {
    (1..=64).contains(&id.len()) && id.bytes().all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b))
}

/// A restore token as the portal issues them.
fn token_id(id: &str) -> bool {
    (1..=128).contains(&id.len()) && id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')
}

/// The token itself restores sharing without asking; only this digest is shown.
fn token_ref(table: &str, id: &str) -> String {
    format!("token-{}", &sha256_hex(format!("{table}\0{id}").as_bytes())[..16])
}

fn token_ref_shape(id: &str) -> bool {
    id.strip_prefix("token-").is_some_and(|hex| hex.len() == 16 && hex.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)))
}

/// How a resource is shown and what it is, or None when its ID cannot be shown.
fn resource(table: &Table, id: &str) -> Option<(String, &'static str)> {
    if table.values == Values::Restore {
        return Some((token_ref(table.name, id), if token_id(id) { table.name } else { UNKNOWN }));
    }
    if let Some(known) = table.ids.iter().find(|known| **known == id) { return Some((id.to_owned(), *known)); }
    plain(id).then(|| (id.to_owned(), UNKNOWN))
}

/// The state and, for location, the accuracy that the stored strings grant; None if unreadable.
fn grant(values: Values, stored: &[String]) -> Option<(&'static str, Option<&'static str>)> {
    match values {
        Values::Choice => match stored {
            [one] => Some((match one.as_str() { "yes" => "allowed", "no" => "denied", "ask" => "ask", _ => return None }, None)),
            _ => None,
        },
        Values::Location => {
            let (accuracy, rest) = stored.split_first()?;
            if rest.len() > 1 || !rest.iter().all(|time| (1..=20).contains(&time.len()) && time.bytes().all(|b| b.is_ascii_digit())) {
                return None;
            }
            let accuracy = ACCURACIES.iter().find(|(name, _)| *name == accuracy.as_str())?.1;
            Some(if accuracy == "none" { ("denied", None) } else { ("allowed", Some(accuracy)) })
        }
        // The portal only checks that the token is recorded for this app.
        Values::Restore => Some(("saved", None)),
    }
}

/// One app's stored strings for each app ID.
type Granted = HashMap<String, Vec<String>>;

/// What one table held: `listed` is None when it could not be listed, and an
/// entry's map is None when that resource could not be read.
struct TableRead { listed: Option<Vec<(String, Option<Granted>)>>, file: bool, cut: bool }

fn unobserved(store: &str) -> Value {
    json!({"store": store, "version": null, "tables": [], "apps": [], "unidentified": [], "unreadableEntries": 0, "truncated": false})
}

/// Rows per identified app, and rows that no app can be named for.
fn organize(version: Option<u32>, reads: Vec<(&Table, TableRead)>) -> Value {
    // DeletePermission arrived in version 2 of the store.
    let writable = version.is_some_and(|version| version >= 2);
    let (mut tables, mut apps, mut unidentified) = (Vec::new(), BTreeMap::<String, Vec<Value>>::new(), Vec::new());
    let (mut unreadable, mut rows, mut truncated) = (0usize, 0usize, false);
    for (table, read) in reads {
        truncated |= read.cut;
        let state = match &read.listed {
            None => "unreadable",
            Some(entries) if entries.iter().any(|(_, granted)| granted.is_none()) => "partial",
            // An absent database file reads as an empty table.
            Some(entries) if entries.is_empty() && !read.file => "missing",
            Some(entries) if entries.is_empty() => "empty",
            Some(_) => "ready",
        };
        tables.push(json!({"table": table.name, "state": state}));
        for (id, granted) in read.listed.into_iter().flatten() {
            let Some(granted) = granted else { continue };
            let Some((shown, kind)) = resource(table, &id) else { unreadable += granted.len(); continue };
            let mut granted: Vec<(String, Vec<String>)> = granted.into_iter().collect();
            granted.sort();
            for (app, stored) in granted {
                if rows == MAX_ROWS { truncated = true; break; }
                let identified = app_id(&app);
                if !identified && !app.is_empty() { unreadable += 1; continue; }
                rows += 1;
                let reading = if kind == UNKNOWN { None } else { grant(table.values, &stored) };
                let mut row = json!({"table": table.name, "id": shown, "kind": kind,
                    "state": reading.map_or(UNKNOWN, |(state, _)| state), "revocable": identified && writable && reading.is_some()});
                if let Some((_, Some(accuracy))) = reading { row["accuracy"] = accuracy.into(); }
                if identified { apps.entry(app).or_default().push(row); } else { unidentified.push(row); }
            }
        }
    }
    let order = |a: &Value, b: &Value| (a["table"].as_str(), a["id"].as_str()).cmp(&(b["table"].as_str(), b["id"].as_str()));
    let apps: Vec<Value> = apps.into_iter().map(|(app, mut rows)| {
        rows.sort_by(order);
        json!({"appId": app, "permissions": rows})
    }).collect();
    unidentified.sort_by(order);
    json!({"store": "ready", "version": version, "tables": tables, "apps": apps, "unidentified": unidentified,
           "unreadableEntries": unreadable, "truncated": truncated})
}

enum Store { Missing, Inactive, Running(String) }

/// Whether the store runs, could be started, or is not installed.
async fn locate(conn: &Connection) -> zbus::Result<Store> {
    if let Some(owner) = unique_owner(conn, STORE).await? { return Ok(Store::Running(owner)); }
    let bus = Proxy::new(conn, DBUS, DBUS_PATH, DBUS).await?;
    let names = bus.call::<_, _, Vec<String>>("ListActivatableNames", &()).await?;
    Ok(if names.iter().any(|name| name == STORE) { Store::Inactive } else { Store::Missing })
}

async fn version(conn: &Connection, owner: &str) -> Option<u32> {
    let properties = Proxy::new(conn, owner, STORE_PATH, "org.freedesktop.DBus.Properties").await.ok()?;
    let value = properties.call::<_, _, OwnedValue>("Get", &(STORE, "version")).await.ok()?;
    u32::try_from(value).ok()
}

/// Every app's strings for one resource: Some(None) when it no longer exists.
async fn lookup(store: &Proxy<'_>, table: &str, id: &str) -> Option<Option<Granted>> {
    match store.call::<_, _, (Granted, OwnedValue)>("Lookup", &(table, id)).await {
        Ok((granted, _)) => Some(Some(granted)),
        Err(zbus::Error::MethodError(name, _, _)) if name.as_str() == NOT_FOUND => Some(None),
        Err(_) => None,
    }
}

/// Whether the store keeps a database file for the table; it lists a missing one as empty.
fn table_file(table: &str) -> bool {
    let data = env::var_os("XDG_DATA_HOME").map(PathBuf::from).filter(|path| path.is_absolute())
        .or_else(|| home().map(|home| home.join(".local/share")));
    data.is_some_and(|data| fs::symlink_metadata(data.join("flatpak/db").join(table)).is_ok_and(|info| info.is_file()))
}

async fn read_table(store: &Proxy<'_>, table: &Table) -> TableRead {
    let file = table_file(table.name);
    let Ok(mut ids) = store.call::<_, _, Vec<String>>("List", &(table.name,)).await else {
        return TableRead { listed: None, file, cut: false };
    };
    let cut = ids.len() > MAX_IDS;
    ids.truncate(MAX_IDS);
    let mut listed = Vec::new();
    for id in ids {
        match lookup(store, table.name, &id).await {
            Some(Some(granted)) => listed.push((id, Some(granted))),
            // Removed since it was listed.
            Some(None) => (),
            None => listed.push((id, None)),
        }
    }
    TableRead { listed: Some(listed), file, cut }
}

async fn snapshot(conn: &Connection) -> zbus::Result<Value> {
    let owner = match locate(conn).await? {
        Store::Missing => return Ok(unobserved("unavailable")),
        // Not started just to look: a session that never used a portal has nothing stored.
        Store::Inactive => return Ok(unobserved("inactive")),
        Store::Running(owner) => owner,
    };
    let version = version(conn, &owner).await;
    let store = Proxy::new(conn, owner.as_str(), STORE_PATH, STORE).await?;
    let mut reads = Vec::new();
    for table in &TABLES { reads.push((table, read_table(&store, table).await)); }
    // A replaced store may have answered only part of the listing.
    if unique_owner(conn, STORE).await?.as_deref() != Some(owner.as_str()) { return Ok(unobserved(UNKNOWN)); }
    Ok(organize(version, reads))
}

pub(super) fn permissions() -> Reply<Value> {
    Ok(on_bus(READ_LIMIT, async { snapshot(&Connection::session().await?).await }).unwrap_or_else(|| unobserved(UNKNOWN)))
}

const INVALID: Refusal = refusal("app-permission-invalid", "이 권한은 여기에서 철회할 수 없습니다.");
const NO_STORE: Refusal = refusal("app-permission-unavailable", "권한 저장소를 확인하지 못했습니다. 다시 확인하세요.");
const UNSUPPORTED: Refusal = refusal("app-permission-unsupported", "이 권한 저장소는 앱별 철회를 지원하지 않습니다.");
const GONE: Refusal = refusal("app-permission-changed", "권한 정보가 바뀌었습니다. 다시 확인하세요.");
const UNCONFIRMED: Refusal = refusal("app-permission-unconfirmed", "권한 철회 결과를 확인하지 못했습니다. 다시 확인하세요.");

/// The stored ID behind a shown one: a restore token is matched by its digest.
async fn resolve(store: &Proxy<'_>, table: &Table, shown: &str) -> Reply<String> {
    if table.values != Values::Restore { return Ok(shown.to_owned()); }
    let ids = store.call::<_, _, Vec<String>>("List", &(table.name,)).await.map_err(|_| NO_STORE)?;
    let mut found = ids.into_iter().filter(|id| token_id(id) && token_ref(table.name, id) == shown);
    match (found.next(), found.next()) { (Some(id), None) => Ok(id), _ => Err(GONE) }
}

async fn revoke_on(conn: &Connection, table: &Table, shown: &str, app: &str) -> Reply<Value> {
    let Ok(Store::Running(owner)) = locate(conn).await else { return Err(NO_STORE) };
    if !version(conn, &owner).await.is_some_and(|version| version >= 2) { return Err(UNSUPPORTED); }
    let store = Proxy::new(conn, owner.as_str(), STORE_PATH, STORE).await.map_err(|_| NO_STORE)?;
    let id = resolve(&store, table, shown).await?;
    match lookup(&store, table.name, &id).await {
        Some(Some(granted)) if granted.contains_key(app) => (),
        Some(_) => return Err(GONE),
        None => return Err(NO_STORE),
    }
    // Only the store that was just read is asked to write.
    if unique_owner(conn, STORE).await.ok().flatten().as_deref() != Some(owner.as_str()) { return Err(GONE); }
    let deleted = store.call::<_, _, ()>("DeletePermission", &(table.name, id.as_str(), app)).await.is_ok();
    // A method reply alone is not proof that the entry is gone.
    let after = lookup(&store, table.name, &id).await;
    let gone = matches!(&after, Some(None)) || matches!(&after, Some(Some(granted)) if !granted.contains_key(app));
    if !gone {
        let code = if deleted { UNCONFIRMED } else { refusal("app-permission-failed", "권한을 철회하지 못했습니다. 다시 확인하세요.") };
        return Err(Refusal { value: snapshot(conn).await.ok(), ..code });
    }
    Ok(json!({"revoked": {"table": table.name, "id": shown, "appId": app}, "permissions": snapshot(conn).await.ok()}))
}

/// Remove one identified app's entry for one resource in an allowed table.
/// Portals that cached the old answer may only notice it on their next request.
pub(super) fn revoke(table: &str, shown: &str, app: &str) -> Reply<Value> {
    let table = TABLES.iter().find(|known| known.name == table).ok_or(INVALID)?;
    let known = match table.values {
        Values::Restore => token_ref_shape(shown),
        _ => table.ids.contains(&shown),
    };
    if !known || !app_id(app) { return Err(INVALID); }
    on_bus(REVOKE_LIMIT, async { Ok(revoke_on(&Connection::session().await?, table, shown, app).await) }).unwrap_or(Err(UNCONFIRMED))
}

// ---- devices in use ------------------------------------------------------------

/// Camera access through PipeWire or the camera portal shows up as these.
const RELAYS: [&str; 3] = ["pipewire", "wireplumber", "pipewire-media-session"];

fn video_node(name: &str) -> bool {
    name.strip_prefix("video").is_some_and(|number| (1..=4).contains(&number.len()) && number.bytes().all(|b| b.is_ascii_digit()))
}

fn camera_link(target: &Path) -> Option<&str> {
    target.to_str()?.strip_prefix("/dev/").filter(|name| video_node(name))
}

/// The application ID in a systemd scope or service name, as in
/// `app-flatpak-org.example.App-1234.scope` or `app-org.example.App@1.service`.
/// Any process of the same user can name its own unit, so this is a label, not proof.
fn cgroup_app(cgroup: &str) -> Option<String> {
    let path = cgroup.lines().find_map(|line| line.strip_prefix("0::"))?;
    let unit = path.rsplit('/').next()?.strip_prefix("app-")?;
    let name = match unit.strip_suffix(".scope") {
        Some(scope) => scope.rsplit_once('-')?.0,
        None => {
            let service = unit.strip_suffix(".service")?;
            service.split_once('@').map_or(service, |(name, _)| name)
        }
    };
    // A launcher name may come first; a dash in the ID itself is escaped.
    let id = name.split_once('-').map_or(name, |(_, id)| id);
    if id.contains('-') { return None; }
    let id = id.replace("\\x2d", "-");
    (!id.contains('\\') && app_id(&id)).then_some(id)
}

/// Whether /proc hides other users' processes; None when its mount is not found.
fn proc_hidden(mountinfo: &str) -> Option<bool> {
    let mut found = None;
    for line in mountinfo.lines() {
        let Some((left, right)) = line.split_once(" - ") else { continue };
        if left.split(' ').nth(4) != Some("/proc") { continue; }
        let mut right = right.split(' ');
        if right.next() != Some("proc") { continue; }
        let options = right.nth(1).unwrap_or("");
        // The last mount on /proc is the visible one.
        found = Some(options.split(',').any(|option| option.strip_prefix("hidepid=").is_some_and(|level| !matches!(level, "0" | "off"))));
    }
    found
}

#[derive(Debug, Default)]
struct Holders { rows: Vec<Value>, unreadable: usize, others: usize, partial: bool, truncated: bool }

/// The camera nodes one process holds, and whether it had too many descriptors to check.
fn open_cameras(process: &Path) -> io::Result<(BTreeSet<String>, bool)> {
    let mut devices = BTreeSet::new();
    for (count, fd) in fs::read_dir(process.join("fd"))?.enumerate() {
        if count == MAX_FDS { return Ok((devices, true)); }
        if let Some(name) = fs::read_link(fd?.path()).ok().as_deref().and_then(camera_link) { devices.insert(name.to_owned()); }
    }
    Ok((devices, false))
}

/// This user's processes with a camera node open. Others are only counted.
fn holders(deadline: Instant) -> Option<Holders> {
    // SAFETY: no arguments.
    let uid = unsafe { libc::getuid() };
    let own = std::process::id();
    let mut found = Holders::default();
    for entry in fs::read_dir("/proc").ok()? {
        if Instant::now() >= deadline { found.partial = true; break; }
        let Ok(entry) = entry else { found.partial = true; continue };
        let name = entry.file_name();
        let Some(pid) = name.to_str().filter(|name| name.bytes().all(|b| b.is_ascii_digit())).and_then(|name| name.parse::<u32>().ok()) else { continue };
        if pid == own { continue; }
        let process = entry.path();
        let Ok(info) = fs::metadata(&process) else { continue };
        if info.uid() != uid {
            // Kernel threads and zombies have no command line and hold no device.
            if fs::read(process.join("cmdline")).map_or(true, |line| !line.is_empty()) { found.others += 1; }
            continue;
        }
        let devices = match open_cameras(&process) {
            Ok((devices, cut)) => { found.partial |= cut; devices }
            Err(error) if error.kind() == io::ErrorKind::NotFound => continue,
            Err(_) => { found.unreadable += 1; continue }
        };
        if devices.is_empty() { continue; }
        if found.rows.len() == MAX_USERS { found.truncated = true; continue; }
        let label = fs::read_to_string(process.join("comm")).ok().map(|name| name.trim_end_matches('\n').to_owned())
            .filter(|name| (1..=64).contains(&name.len()) && !name.chars().any(hidden));
        let relay = fs::read_link(process.join("exe")).ok()
            .is_some_and(|exe| exe.file_name().and_then(|name| name.to_str()).is_some_and(|name| RELAYS.contains(&name)));
        let app = fs::read_to_string(process.join("cgroup")).ok().and_then(|text| cgroup_app(&text));
        found.rows.push(json!({"pid": pid, "name": label, "appId": app, "relay": relay,
                               "identified": app.is_some() && !relay, "devices": devices}));
    }
    Some(found)
}

/// In use only when seen; idle only when nothing could have been missed.
fn camera(nodes: Option<usize>, visible: bool, found: Option<Holders>) -> Value {
    let Some(found) = found else { return json!({"state": "unverified", "reason": "proc-unreadable", "devices": nodes}) };
    let own_idle = found.rows.is_empty() && found.unreadable == 0 && !found.partial;
    let state = if !found.rows.is_empty() { "in-use" }
        else if nodes == Some(0) { "no-device" }
        else if own_idle && nodes.is_some() && visible && found.others == 0 { "idle" }
        else { "unverified" };
    json!({"state": state, "devices": nodes, "users": found.rows, "ownIdle": own_idle, "otherUserProcesses": found.others,
           "unreadableProcesses": found.unreadable, "processesHidden": !visible, "partial": found.partial, "truncated": found.truncated})
}

/// Read only. Microphone and screen-sharing streams are PipeWire's to report;
/// the shell observes audio input there, so this answers them as unverified.
pub(super) fn device_usage() -> Reply<Value> {
    let nodes = fs::read_dir("/dev").ok()
        .map(|entries| entries.flatten().filter(|entry| entry.file_name().to_str().is_some_and(video_node)).count());
    let visible = fs::read_to_string("/proc/self/mountinfo").ok().and_then(|text| proc_hidden(&text)) == Some(false);
    let unverified = json!({"state": "unverified", "reason": "pipewire-required"});
    Ok(json!({"camera": camera(nodes, visible, holders(Instant::now() + SCAN_LIMIT)),
              "microphone": unverified, "screenShare": unverified}))
}

#[cfg(test)]
#[path = "app_permissions_tests.rs"]
mod tests;
