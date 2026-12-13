// SPDX-License-Identifier: MIT
//! `--helper system-updates`: what the distribution (PackageKit) and the
//! firmware service (fwupd) report about available updates. Read only:
//! nothing is refreshed, downloaded, installed, scheduled or cancelled except
//! this helper's own unfinished query. No RefreshCache and no polkit prompt;
//! the two services may be D-Bus activated for this one explicit request, as
//! any update tool would. Only package and device names, versions and kinds
//! are reported: never a repository, serial, machine or device id, path or
//! error text.
use super::{power, shell_helpers::hidden, unique_owner, BUS, POWER, POWER_PATH};
use futures_util::{future::join_all, StreamExt};
use serde_json::{json, Map, Value};
use std::{collections::{BTreeMap, HashMap, HashSet}, future::Future, path::Path, time::Duration};
use tokio::time::{timeout, timeout_at, Instant};
use zbus::{message::Type, zvariant::{OwnedObjectPath, OwnedValue}, Connection, MatchRule, Message, MessageStream, Proxy};

const SCHEMA: u32 = 1;
const PACKAGEKIT: &str = "org.freedesktop.PackageKit";
const PACKAGEKIT_PATH: &str = "/org/freedesktop/PackageKit";
const OFFLINE: &str = "org.freedesktop.PackageKit.Offline";
const TRANSACTION: &str = "org.freedesktop.PackageKit.Transaction";
const FWUPD: &str = "org.freedesktop.fwupd";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
/// Debian and Ubuntu: written by package scripts that need a restart.
const REBOOT_REQUIRED: &str = "/run/reboot-required";

const CONNECT: Duration = Duration::from_secs(4);
/// A backend may load its metadata cache first. Well within the shell's 45 s.
const PACKAGES_LIMIT: Duration = Duration::from_secs(25);
/// The transaction's own deadline, leaving time to cancel it.
const TRANSACTION_LIMIT: Duration = Duration::from_secs(22);
const FIRMWARE_LIMIT: Duration = Duration::from_secs(12);
const POWER_LIMIT: Duration = Duration::from_secs(4);
const CALL: Duration = Duration::from_secs(4);
const MAX_ROWS: usize = 200;
const MAX_COLLECTED: usize = 20_000;
const MAX_DEVICES: usize = 64;

// PackageKit enums (pk-enum.h).
/// pk_bitfield_value(PK_FILTER_ENUM_NONE)
const FILTER_NONE: u64 = 1 << 1;
const ROLE_REFRESH_CACHE: u32 = 13;
const EXIT_SUCCESS: u32 = 1;
/// "Never" or unknown in GetTimeSinceAction.
const NEVER: u32 = u32::MAX;

// fwupd flags (fwupd-enums.h).
const DEVICE_UPDATABLE: u64 = 1 << 1;
/// Older fwupd; newer versions report a problem instead.
const DEVICE_REQUIRE_AC: u64 = 1 << 3;
const DEVICE_NEEDS_REBOOT: u64 = 1 << 8;
const DEVICE_NEEDS_SHUTDOWN: u64 = 1 << 17;
const PROBLEM_SYSTEM_POWER_TOO_LOW: u64 = 1 << 0;
const PROBLEM_POWER_TOO_LOW: u64 = 1 << 2;
const PROBLEM_UPDATE_PENDING: u64 = 1 << 3;
const PROBLEM_REQUIRE_AC_POWER: u64 = 1 << 4;
const RELEASE_TRUSTED_PAYLOAD: u64 = 1 << 0;
const RELEASE_TRUSTED_METADATA: u64 = 1 << 1;
const RELEASE_BLOCKED_VERSION: u64 = 1 << 4;
const RELEASE_BLOCKED_APPROVAL: u64 = 1 << 5;
const UPDATE_STATE_PENDING: u32 = 1;
const UPDATE_STATE_NEEDS_REBOOT: u32 = 4;

type Fields = HashMap<String, OwnedValue>;

// ---- outcomes ------------------------------------------------------------------

/// Why a section has no answer. "No updates" is an answer, never one of these.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Failure {
    /// The service is not installed, not running or lacks the interface.
    Unavailable,
    PermissionDenied,
    Timeout,
    /// With the service's own error number, if it gave one.
    Failed(Option<u32>),
}

impl Failure {
    fn value(self) -> Value {
        let state = match self {
            Failure::Unavailable => "unavailable",
            Failure::PermissionDenied => "permission-denied",
            Failure::Timeout => "timeout",
            Failure::Failed(_) => "failed",
        };
        let mut value = json!({"state": state});
        if let Failure::Failed(Some(code)) = self { value["serviceError"] = code.into(); }
        value
    }
}

fn failure_named(name: &str) -> Failure {
    match name {
        "org.freedesktop.DBus.Error.ServiceUnknown" | "org.freedesktop.DBus.Error.NameHasNoOwner"
            | "org.freedesktop.DBus.Error.UnknownObject" | "org.freedesktop.DBus.Error.UnknownInterface"
            | "org.freedesktop.DBus.Error.UnknownMethod" | "org.freedesktop.DBus.Error.UnknownProperty"
            | "org.freedesktop.DBus.Error.Spawn.ServiceNotFound" => Failure::Unavailable,
        "org.freedesktop.DBus.Error.NoReply" | "org.freedesktop.DBus.Error.Timeout"
            | "org.freedesktop.DBus.Error.TimedOut" => Failure::Timeout,
        // D-Bus policy, polkit and the services' own refusals.
        _ if [".AccessDenied", ".AuthFailed", ".PermissionDenied", ".NotAuthorized", ".Denied",
              ".InteractiveAuthorizationRequired"].iter().any(|suffix| name.ends_with(suffix)) => Failure::PermissionDenied,
        _ => Failure::Failed(None),
    }
}

fn failure(error: &zbus::Error) -> Failure {
    match error {
        zbus::Error::MethodError(name, _, _) => failure_named(name.as_str()),
        zbus::Error::FDO(error) => match **error {
            zbus::fdo::Error::ServiceUnknown(_) | zbus::fdo::Error::NameHasNoOwner(_) => Failure::Unavailable,
            zbus::fdo::Error::AccessDenied(_) | zbus::fdo::Error::AuthFailed(_) => Failure::PermissionDenied,
            zbus::fdo::Error::NoReply(_) | zbus::fdo::Error::Timeout(_) => Failure::Timeout,
            _ => Failure::Failed(None),
        },
        _ => Failure::Failed(None),
    }
}

/// fwupd's answers for a device without a newer release.
fn nothing_to_do(error: &zbus::Error) -> bool {
    matches!(error, zbus::Error::MethodError(name, _, _) if matches!(name.as_str(),
        "org.freedesktop.fwupd.NothingToDo" | "org.freedesktop.fwupd.NotSupported" | "org.freedesktop.fwupd.NotFound"))
}

fn dbus<T>(result: zbus::Result<T>) -> Result<T, Failure> { result.map_err(|error| failure(&error)) }

async fn by<T>(deadline: Instant, work: impl Future<Output = zbus::Result<T>>) -> Result<T, Failure> {
    match timeout_at(deadline, work).await { Ok(result) => dbus(result), Err(_) => Err(Failure::Timeout) }
}

async fn within<T>(limit: Duration, work: impl Future<Output = Result<T, Failure>>) -> Result<T, Failure> {
    timeout(limit, work).await.unwrap_or(Err(Failure::Timeout))
}

// ---- reading fields ------------------------------------------------------------

/// Properties of exactly the expected type.
fn flag(fields: &Fields, key: &str) -> Option<bool> { fields.get(key)?.downcast_ref::<bool>().ok() }
fn text(fields: &Fields, key: &str) -> Option<String> { fields.get(key)?.downcast_ref::<&str>().ok().map(str::to_owned) }
fn number(fields: &Fields, key: &str) -> Option<u32> { fields.get(key)?.downcast_ref::<u32>().ok() }
fn bits(fields: &Fields, key: &str) -> Option<u64> { fields.get(key)?.downcast_ref::<u64>().ok() }

/// Display text from a service: trimmed, bounded and without hidden characters.
fn label(text: &str, max: usize) -> Option<String> {
    let text = text.trim();
    (!text.is_empty() && text.chars().count() <= max && !text.chars().any(hidden)).then(|| text.to_owned())
}

/// A configuration name such as a backend or a firmware remote.
fn identifier(text: &str) -> Option<String> {
    ((1..=64).contains(&text.len()) && text.bytes().all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b)))
        .then(|| text.to_owned())
}

fn optional<T: Into<Value>>(value: Option<T>) -> Value { value.map_or(Value::Null, Into::into) }

/// A battery level or threshold; fwupd reports 101 for none.
fn percent(value: Option<u32>) -> Option<u32> { value.filter(|value| *value <= 100) }

async fn properties(conn: &Connection, owner: &str, path: &str, interface: &str) -> zbus::Result<Fields> {
    // Plain calls, never cached properties: each request is a fresh observation.
    let proxy = Proxy::new(conn, owner, path, PROPERTIES).await?;
    proxy.call("GetAll", &(interface,)).await
}

/// The unique owner of a running or activatable service, starting it if needed.
async fn activate(conn: &Connection, service: &str, deadline: Instant) -> Result<String, Failure> {
    let bus = by(deadline, Proxy::new(conn, BUS, "/org/freedesktop/DBus", BUS)).await?;
    let _started: u32 = by(deadline, bus.call("StartServiceByName", &(service, 0u32))).await?;
    // Never address the well-known name: it may change owner during the read.
    by(deadline, unique_owner(conn, service)).await?.ok_or(Failure::Unavailable)
}

// ---- distribution packages (PackageKit) ----------------------------------------

#[derive(Debug, PartialEq)]
struct Update { name: String, version: String, arch: Option<String>, kind: &'static str, severity: Option<&'static str> }

/// PkInfoEnum in the low 16 bits of a GetUpdates row.
fn info_kind(info: u32) -> &'static str {
    match info & 0xffff {
        3 => "low", 4 => "enhancement", 5 => "normal", 6 => "bugfix", 7 => "important",
        8 => "security", 9 => "blocked", 26 => "critical", _ => "other",
    }
}

/// PackageKit 1.2.4 and later put the update severity in the high 16 bits.
fn severity(info: u32) -> Option<&'static str> {
    match info >> 16 { 3 => Some("low"), 5 => Some("normal"), 7 => Some("important"), 26 => Some("critical"), _ => None }
}

/// Display order: what matters most first, so a cut list keeps it.
fn rank(kind: &str) -> u8 {
    match kind {
        "critical" => 0, "security" => 1, "important" => 2, "bugfix" => 3, "enhancement" => 4,
        "normal" => 5, "low" => 6, "other" => 7, _ => 8,
    }
}

/// `name;version;arch;data`. The data field names a repository and is never reported.
fn update(info: u32, id: &str) -> Option<Update> {
    let fields: Vec<&str> = id.split(';').collect();
    let [name, version, arch, _data] = fields[..] else { return None };
    Some(Update {
        name: label(name, 256)?,
        version: label(version, 128)?,
        arch: if arch.is_empty() { None } else { Some(label(arch, 32)?) },
        kind: info_kind(info),
        severity: severity(info),
    })
}

/// The rows of one GetUpdates transaction, counted and ordered.
fn listing(rows: &[(u32, String)]) -> Value {
    let mut seen = HashSet::new();
    let mut updates = Vec::new();
    let mut skipped = 0usize;
    for (info, id) in rows {
        if !seen.insert(id.as_str()) { continue; }
        match update(*info, id) { Some(update) => updates.push(update), None => skipped += 1 }
    }
    updates.sort_by(|a, b| (rank(a.kind), &a.name, &a.version).cmp(&(rank(b.kind), &b.name, &b.version)));
    let mut kinds = BTreeMap::new();
    for update in &updates { *kinds.entry(update.kind).or_insert(0usize) += 1; }
    // A held update is listed, but it is not one that can be applied.
    let count = updates.iter().filter(|update| update.kind != "blocked").count();
    let truncated = updates.len() > MAX_ROWS;
    let shown: Vec<Value> = updates.iter().take(MAX_ROWS).map(|update| json!({
        "name": update.name, "version": update.version, "arch": update.arch,
        "kind": update.kind, "severity": update.severity})).collect();
    json!({"state": if count > 0 { "updates-available" } else { "up-to-date" }, "count": count,
           "kinds": kinds, "updates": shown, "truncated": truncated, "skipped": skipped})
}

fn offline_value(fields: &Fields) -> Value {
    let action = text(fields, "TriggerAction").filter(|action| matches!(action.as_str(), "reboot" | "power-off"));
    let triggered = flag(fields, "UpdateTriggered").unwrap_or(false) || flag(fields, "UpgradeTriggered").unwrap_or(false);
    json!({"updatePrepared": optional(flag(fields, "UpdatePrepared")), "upgradePrepared": optional(flag(fields, "UpgradePrepared")),
           "triggered": triggered, "action": optional(action)})
}

fn packages_value(meta: &Fields, cache_age: Option<u32>, offline: Option<&Fields>, rows: &[(u32, String)]) -> Value {
    let mut value = listing(rows);
    value["backend"] = optional(text(meta, "BackendName").as_deref().and_then(identifier));
    let version = [number(meta, "VersionMajor"), number(meta, "VersionMinor"), number(meta, "VersionMicro")];
    value["version"] = match version {
        [Some(major), Some(minor), Some(micro)] => format!("{major}.{minor}.{micro}").into(),
        _ => Value::Null,
    };
    // Seconds since the last successful refresh by anyone; null when never or unknown.
    value["cacheAgeSeconds"] = optional(cache_age.filter(|age| *age != NEVER));
    value["offline"] = offline.map_or(Value::Null, offline_value);
    value
}

#[derive(Debug, PartialEq)]
enum Event { Package(u32, String), ErrorCode(u32), Finished(u32), Destroy }

fn event(message: &Message) -> Option<Event> {
    let header = message.header();
    let body = message.body();
    match header.member()?.as_str() {
        "Package" => body.deserialize::<(u32, String, String)>().ok().map(|(info, id, _summary)| Event::Package(info, id)),
        "ErrorCode" => body.deserialize::<(u32, String)>().ok().map(|(code, _details)| Event::ErrorCode(code)),
        "Finished" => body.deserialize::<(u32, u32)>().ok().map(|(exit, _runtime)| Event::Finished(exit)),
        "Destroy" => Some(Event::Destroy),
        _ => None,
    }
}

#[derive(Default)]
struct Transaction { rows: Vec<(u32, String)>, error: Option<u32>, overflow: bool }

impl Transaction {
    /// The result once the transaction has ended.
    fn step(&mut self, event: Event) -> Option<Result<Vec<(u32, String)>, Failure>> {
        match event {
            Event::Package(info, id) => {
                if self.rows.len() < MAX_COLLECTED { self.rows.push((info, id)); } else { self.overflow = true; }
                None
            }
            Event::ErrorCode(code) => { self.error.get_or_insert(code); None }
            Event::Finished(EXIT_SUCCESS) if self.error.is_none() && !self.overflow => Some(Ok(std::mem::take(&mut self.rows))),
            Event::Finished(_) | Event::Destroy => Some(Err(Failure::Failed(self.error))),
        }
    }
}

async fn run_transaction(conn: &Connection, owner: &str, path: &OwnedObjectPath, transaction: &Proxy<'_>,
                         deadline: Instant) -> Result<Vec<(u32, String)>, Failure> {
    // Subscribe before asking, so no row can be missed.
    let rule = dbus(MatchRule::builder().msg_type(Type::Signal).sender(owner)
        .and_then(|rule| rule.path(path.as_str())).and_then(|rule| rule.interface(TRANSACTION)).map(|rule| rule.build()))?;
    let mut signals = by(deadline, MessageStream::for_match_rule(rule, conn, Some(4096))).await?;
    // Never use the network for this: keep any cache, however old, and ask nothing of the user.
    let hints = vec!["background=true", "interactive=false", "cache-age=4294967295"];
    let hinted: Result<zbus::Result<()>, _> = timeout_at(deadline, transaction.call("SetHints", &(hints,))).await;
    if hinted.is_err() { return Err(Failure::Timeout); }
    let _: () = by(deadline, transaction.call("GetUpdates", &(FILTER_NONE,))).await?;
    let mut state = Transaction::default();
    loop {
        let message = match timeout_at(deadline, signals.next()).await {
            Err(_) => return Err(Failure::Timeout),
            Ok(None) => return Err(Failure::Failed(None)),
            Ok(Some(Err(_))) => continue,
            Ok(Some(Ok(message))) => message,
        };
        if let Some(result) = event(&message).and_then(|event| state.step(event)) { return result; }
    }
}

async fn updates(conn: &Connection, owner: &str, deadline: Instant) -> Result<Vec<(u32, String)>, Failure> {
    let root = by(deadline, Proxy::new(conn, owner, PACKAGEKIT_PATH, PACKAGEKIT)).await?;
    let path: OwnedObjectPath = by(deadline, root.call("CreateTransaction", &())).await?;
    let transaction = by(deadline, Proxy::new(conn, owner, path.as_str(), TRANSACTION)).await?;
    let result = run_transaction(conn, owner, &path, &transaction, deadline).await;
    if result.is_err() {
        // Leave nothing queued behind a query that is no longer waited for.
        let _ = timeout(Duration::from_secs(1), transaction.call_method("Cancel", &())).await;
    }
    result
}

async fn packages(conn: &Connection) -> Result<Value, Failure> {
    let deadline = Instant::now() + TRANSACTION_LIMIT;
    let owner = activate(conn, PACKAGEKIT, deadline).await?;
    let root = by(deadline, Proxy::new(conn, owner.as_str(), PACKAGEKIT_PATH, PACKAGEKIT)).await?;
    let (meta, age, offline): (Result<Fields, Failure>, Result<u32, Failure>, Result<Fields, Failure>) = tokio::join!(
        by(deadline, properties(conn, &owner, PACKAGEKIT_PATH, PACKAGEKIT)),
        by(deadline, root.call("GetTimeSinceAction", &(ROLE_REFRESH_CACHE,))),
        // Absent before PackageKit 0.9.
        by(deadline, properties(conn, &owner, PACKAGEKIT_PATH, OFFLINE)));
    let meta = meta?;
    let rows = updates(conn, &owner, deadline).await?;
    Ok(packages_value(&meta, age.ok(), offline.as_ref().ok(), &rows))
}

// ---- firmware (fwupd) ----------------------------------------------------------

#[derive(Debug, Default, PartialEq)]
struct Release { version: String, urgency: u32, flags: u64, remote: Option<String> }

#[derive(Debug, Default, PartialEq)]
struct Device {
    name: String, vendor: Option<String>, version: Option<String>,
    flags: u64, problems: u64, update_state: u32, battery: Option<u32>, threshold: Option<u32>,
    release: Option<Release>, checked: bool,
}

/// One GetDevices entry and the id to ask about it; the id is never reported.
fn device(fields: &Fields) -> Option<(String, Device)> {
    let id = text(fields, "DeviceId").filter(|id| (1..=128).contains(&id.len()) && id.bytes().all(|b| b.is_ascii_graphic()))?;
    Some((id, Device {
        name: label(&text(fields, "Name")?, 128)?,
        vendor: text(fields, "Vendor").and_then(|vendor| label(&vendor, 128)),
        version: text(fields, "Version").and_then(|version| label(&version, 64)),
        flags: bits(fields, "Flags").unwrap_or(0),
        // fwupd 1.8.1 and later.
        problems: bits(fields, "Problems").unwrap_or(0),
        update_state: number(fields, "UpdateState").unwrap_or(0),
        battery: percent(number(fields, "BatteryLevel")),
        threshold: percent(number(fields, "BatteryThreshold")),
        release: None,
        checked: false,
    }))
}

fn release(fields: &Fields) -> Option<Release> {
    Some(Release {
        version: label(&text(fields, "Version")?, 64)?,
        urgency: number(fields, "Urgency").unwrap_or(0),
        flags: bits(fields, "Flags").unwrap_or(0),
        remote: text(fields, "RemoteId").as_deref().and_then(identifier),
    })
}

fn urgency(value: u32) -> Option<&'static str> {
    match value { 1 => Some("low"), 2 => Some("medium"), 3 => Some("high"), 4 => Some("critical"), _ => None }
}

/// What power the device's update needs now: "ok", "connect-ac" or "battery-low".
fn device_power(device: &Device, on_battery: Option<bool>) -> &'static str {
    if device.problems & (PROBLEM_SYSTEM_POWER_TOO_LOW | PROBLEM_POWER_TOO_LOW) != 0 { return "battery-low"; }
    if device.problems & PROBLEM_REQUIRE_AC_POWER != 0 { return "connect-ac"; }
    if device.flags & DEVICE_REQUIRE_AC != 0 && on_battery != Some(false) { return "connect-ac"; }
    match (device.battery, device.threshold) {
        (Some(level), Some(threshold)) if level < threshold => "battery-low",
        _ => "ok",
    }
}

fn pending(device: &Device) -> bool {
    matches!(device.update_state, UPDATE_STATE_PENDING | UPDATE_STATE_NEEDS_REBOOT) || device.problems & PROBLEM_UPDATE_PENDING != 0
}

struct Firmware { daemon: Fields, devices: Vec<Device>, truncated: bool }

fn firmware_value(firmware: &Firmware, on_battery: Option<bool>) -> Value {
    let rows: Vec<Value> = firmware.devices.iter().filter_map(|device| {
        let release = device.release.as_ref()?;
        Some(json!({"name": device.name, "vendor": device.vendor, "version": device.version, "update": release.version,
            "urgency": urgency(release.urgency), "remote": release.remote,
            // Signatures fwupd itself verified: the payload and the metadata it came with.
            "trusted": {"payload": release.flags & RELEASE_TRUSTED_PAYLOAD != 0,
                        "metadata": release.flags & RELEASE_TRUSTED_METADATA != 0},
            "blocked": release.flags & (RELEASE_BLOCKED_VERSION | RELEASE_BLOCKED_APPROVAL) != 0,
            "requiresAc": device.flags & DEVICE_REQUIRE_AC != 0 || device.problems & PROBLEM_REQUIRE_AC_POWER != 0,
            "needsReboot": device.flags & DEVICE_NEEDS_REBOOT != 0, "needsShutdown": device.flags & DEVICE_NEEDS_SHUTDOWN != 0,
            "batteryLevel": device.battery, "batteryThreshold": device.threshold,
            "power": device_power(device, on_battery)}))
    }).collect();
    let updatable = firmware.devices.iter().filter(|device| device.flags & DEVICE_UPDATABLE != 0).count();
    let unchecked = firmware.devices.iter().filter(|device| device.flags & DEVICE_UPDATABLE != 0 && !device.checked).count();
    json!({"state": if rows.is_empty() { "up-to-date" } else { "updates-available" },
           "version": optional(text(&firmware.daemon, "DaemonVersion").and_then(|version| label(&version, 32))),
           // Whether fwupd refuses firmware without a verified signature.
           "onlyTrusted": optional(flag(&firmware.daemon, "OnlyTrusted")),
           "batteryThreshold": optional(percent(number(&firmware.daemon, "BatteryThreshold"))),
           "count": rows.len(), "devices": rows, "updatable": updatable, "unchecked": unchecked,
           "pendingReboot": firmware.devices.iter().any(pending), "truncated": firmware.truncated})
}

enum Upgrades { Found(Vec<Fields>), Nothing, Unchecked, NotUpdatable }

async fn firmware(conn: &Connection) -> Result<Firmware, Failure> {
    let deadline = Instant::now() + FIRMWARE_LIMIT - Duration::from_millis(500);
    let owner = activate(conn, FWUPD, deadline).await?;
    let daemon = by(deadline, properties(conn, &owner, "/", FWUPD)).await?;
    let proxy = by(deadline, Proxy::new(conn, owner.as_str(), "/", FWUPD)).await?;
    let found: Vec<Fields> = match timeout_at(deadline, proxy.call("GetDevices", &())).await {
        Err(_) => return Err(Failure::Timeout),
        Ok(Ok(found)) => found,
        // No supported hardware at all.
        Ok(Err(error)) if nothing_to_do(&error) => Vec::new(),
        Ok(Err(error)) => return Err(failure(&error)),
    };
    let mut devices: Vec<(String, Device)> = found.iter().filter_map(device).collect();
    let truncated = devices.len() > MAX_DEVICES;
    devices.truncate(MAX_DEVICES);
    let reads = devices.iter().map(|(id, device)| {
        let proxy = &proxy;
        let wanted = device.flags & DEVICE_UPDATABLE != 0;
        async move {
            if !wanted { return Upgrades::NotUpdatable; }
            let reply: Result<zbus::Result<Vec<Fields>>, _> = timeout(CALL, proxy.call("GetUpgrades", &(id.as_str(),))).await;
            match reply {
                Ok(Ok(list)) => Upgrades::Found(list),
                Ok(Err(error)) if nothing_to_do(&error) => Upgrades::Nothing,
                _ => Upgrades::Unchecked,
            }
        }
    });
    let upgrades = timeout_at(deadline, join_all(reads)).await.map_err(|_| Failure::Timeout)?;
    let devices = devices.into_iter().zip(upgrades).map(|((_, mut device), upgrades)| {
        match upgrades {
            // Newest first; the first readable one is what an update installs.
            Upgrades::Found(list) => { device.release = list.iter().find_map(release); device.checked = true; }
            Upgrades::Nothing => device.checked = true,
            Upgrades::Unchecked | Upgrades::NotUpdatable => (),
        }
        device
    }).collect();
    Ok(Firmware { daemon, devices, truncated })
}

// ---- power ---------------------------------------------------------------------

/// Whether the system runs on battery, and the battery's charge if it has one.
async fn power_source(conn: &Connection) -> Result<(bool, Option<u32>), Failure> {
    // UPower is observed, never started, as elsewhere in the daemon.
    let owner = dbus(unique_owner(conn, POWER).await)?.ok_or(Failure::Unavailable)?;
    let upower = dbus(Proxy::new(conn, owner.as_str(), POWER_PATH, POWER).await)?;
    let on_battery: bool = dbus(upower.get_property("OnBattery").await)?;
    let battery = power(conn, &owner).await.ok()
        .and_then(|value| value["battery"]["percent"].as_u64()).and_then(|percent| u32::try_from(percent).ok());
    Ok((on_battery, battery))
}

// ---- the reply -----------------------------------------------------------------

fn compose(packages: Result<Value, Failure>, firmware: Result<Firmware, Failure>,
           power: Result<(bool, Option<u32>), Failure>, reboot_file: bool) -> Value {
    let on_battery = power.as_ref().ok().map(|(on_battery, _)| *on_battery);
    let packages = packages.unwrap_or_else(Failure::value);
    let firmware = firmware.map_or_else(Failure::value, |firmware| firmware_value(&firmware, on_battery));
    let power = match power {
        Ok((on_battery, percent)) => json!({"state": "ok", "source": if on_battery { "battery" } else { "ac" }, "percent": percent}),
        Err(failure) => { let mut value = failure.value(); value["source"] = "unknown".into(); value }
    };
    // Each source only says yes: a missing file or service is not a "no".
    let mut reasons = Vec::new();
    if reboot_file { reasons.push("distribution"); }
    if packages["offline"]["triggered"] == true { reasons.push("offline-update"); }
    if firmware["pendingReboot"] == true { reasons.push("firmware"); }
    let mut value = Map::new();
    value.insert("schemaVersion".into(), SCHEMA.into());
    value.insert("packages".into(), packages);
    value.insert("firmware".into(), firmware);
    value.insert("power".into(), power);
    value.insert("reboot".into(), json!({"pending": !reasons.is_empty(), "reasons": reasons}));
    Value::Object(value)
}

/// Every section answers on its own: one slow or missing service never hides another.
pub(super) fn status() -> Value {
    let reboot_file = Path::new(REBOOT_REQUIRED).exists();
    let Ok(runtime) = tokio::runtime::Builder::new_current_thread().enable_all().build() else {
        return compose(Err(Failure::Failed(None)), Err(Failure::Failed(None)), Err(Failure::Failed(None)), reboot_file);
    };
    runtime.block_on(async {
        let conn = match timeout(CONNECT, Connection::system()).await {
            Ok(Ok(conn)) => conn,
            Ok(Err(_)) => return compose(Err(Failure::Unavailable), Err(Failure::Unavailable), Err(Failure::Unavailable), reboot_file),
            Err(_) => return compose(Err(Failure::Timeout), Err(Failure::Timeout), Err(Failure::Timeout), reboot_file),
        };
        let (packages, firmware, power) = tokio::join!(
            within(PACKAGES_LIMIT, packages(&conn)),
            within(FIRMWARE_LIMIT, firmware(&conn)),
            within(POWER_LIMIT, power_source(&conn)));
        compose(packages, firmware, power, reboot_file)
    })
}

#[cfg(test)]
#[path = "system_updates_tests.rs"]
mod tests;
// SPDX-License-Identifier: MIT
//! `--helper system-updates`: what the operating system and its firmware
//! services already know about available updates, read only.
//!
//! PackageKit answers from its cached package lists: one new transaction runs
//! GetUpdates with a cache age that never asks for new metadata. Nothing here
//! calls RefreshCache, downloads, installs or removes a package. fwupd answers
//! from metadata it has already downloaded (GetDevices, then GetUpgrades for
//! updatable devices); its metadata is never refreshed here. A service that is
//! installed but idle may be started by D-Bus activation, as any client would.
//! The Marshmallow bundle has its own update path (docs/UPDATES.ko.md).
use super::{shell_helpers::{refusal, Refusal, Reply}, unique_owner, BUS};
use futures_util::StreamExt;
use serde_json::{json, Value};
use std::{collections::HashMap, time::Duration};
use tokio::time::{timeout, timeout_at, Instant};
use zbus::{message::Type, zvariant::{OwnedObjectPath, OwnedValue}, Connection, MatchRule, MessageStream, Proxy};

pub(super) const PACKAGEKIT: &str = "org.freedesktop.PackageKit";
pub(super) const PACKAGEKIT_PATH: &str = "/org/freedesktop/PackageKit";
pub(super) const TRANSACTION: &str = "org.freedesktop.PackageKit.Transaction";
pub(super) const FWUPD: &str = "org.freedesktop.fwupd";
pub(super) const FWUPD_PATH: &str = "/";
/// PkRoleEnum REFRESH_CACHE: only asked when it last ran, never started.
pub(super) const ROLE_REFRESH_CACHE: u32 = 13;
/// PkFilterEnum NONE as a filter bitfield.
pub(super) const FILTER_NONE: u64 = 1 << 1;
/// PkInfoEnum SECURITY. Newer PackageKit puts a severity in the upper 16 bits.
const INFO_SECURITY: u32 = 8;
/// PkExitEnum SUCCESS.
const EXIT_SUCCESS: u32 = 1;
/// A background, non-interactive read that accepts cached metadata of any age.
pub(super) const HINTS: [&str; 3] = ["background=true", "interactive=false", "cache-age=4294967295"];
/// FwupdDeviceFlags UPDATABLE and NEEDS_REBOOT.
const DEVICE_UPDATABLE: u64 = 1 << 1;
const DEVICE_NEEDS_REBOOT: u64 = 1 << 8;
/// FwupdUpdateState PENDING and NEEDS_REBOOT: applied at the next restart.
const STATE_PENDING: u32 = 1;
const STATE_NEEDS_REBOOT: u32 = 4;
const NOTHING_TO_DO: &str = "org.freedesktop.fwupd.NothingToDo";
/// Each service gets this long, side by side; the shell waits a little longer.
const LIMIT: Duration = Duration::from_secs(8);
const CONNECT_LIMIT: Duration = Duration::from_secs(4);
const CANCEL_LIMIT: Duration = Duration::from_secs(1);
const MAX_PACKAGES: usize = 100_000;
const MAX_DEVICES: usize = 128;
const DEVICE_READS: usize = 8;
const FAILED: Refusal = refusal("system-updates-failed", "업데이트 상태를 확인하지 못했습니다. 다시 시도하세요.");

type Fields = HashMap<String, OwnedValue>;

/// "ok" replies carry counts; anything else says why there are none.
pub(super) fn missing(state: &str) -> Value { json!({"state": state}) }

// ---- PackageKit ----------------------------------------------------------------

/// Distinct package IDs, and whether any report for one called it a security update.
#[derive(Debug, Default)]
pub(super) struct Tally { packages: HashMap<String, bool> }

impl Tally {
    pub(super) fn add(&mut self, info: u32, id: &str) {
        if id.is_empty() || id.len() > 1024 || id.chars().any(char::is_control) { return; }
        if self.packages.len() >= MAX_PACKAGES && !self.packages.contains_key(id) { return; }
        *self.packages.entry(id.to_owned()).or_default() |= security(info);
    }
    pub(super) fn count(&self) -> usize { self.packages.len() }
    pub(super) fn security(&self) -> usize { self.packages.values().filter(|security| **security).count() }
}

pub(super) fn security(info: u32) -> bool { info & 0xffff == INFO_SECURITY }

/// The service's unique name. An installed but idle service is started by
/// D-Bus activation; one that is neither running nor installed is None.
async fn service(conn: &Connection, name: &str) -> zbus::Result<Option<String>> {
    if let Some(owner) = unique_owner(conn, name).await? { return Ok(Some(owner)); }
    let bus = Proxy::new(conn, BUS, "/org/freedesktop/DBus", BUS).await?;
    let names: Vec<String> = bus.call("ListActivatableNames", &()).await?;
    if !names.iter().any(|known| known == name) { return Ok(None); }
    let _started: u32 = bus.call("StartServiceByName", &(name, 0u32)).await?;
    unique_owner(conn, name).await
}

/// Package signals of one GetUpdates transaction until it finishes; None if it failed.
async fn updates(conn: &Connection, owner: &str, transaction: &OwnedObjectPath) -> zbus::Result<Option<Tally>> {
    // Subscribe before asking, so no early signal is lost.
    let rule = MatchRule::builder().msg_type(Type::Signal).sender(owner)?.path(transaction.as_str())?
        .interface(TRANSACTION)?.build();
    let mut signals = MessageStream::for_match_rule(rule, conn, Some(256)).await?;
    let proxy = Proxy::new(conn, owner, transaction.as_str(), TRANSACTION).await?;
    // Older daemons may refuse a hint; the read itself is the same.
    let _ = proxy.call_method("SetHints", &(HINTS.to_vec(),)).await;
    let filter = (FILTER_NONE,);
    let mut call = std::pin::pin!(proxy.call_method("GetUpdates", &filter));
    let (mut called, mut tally) = (false, Tally::default());
    loop {
        tokio::select! {
            reply = &mut call, if !called => {
                let _reply = reply?;
                called = true;
            }
            message = signals.next() => {
                let Some(message) = message else { return Err(zbus::Error::Failure("PackageKit signals ended".into())) };
                let message = message?;
                let member = message.header().member().map(|member| member.as_str().to_owned());
                match member.as_deref() {
                    Some("Package") => {
                        if let Ok((info, id, _summary)) = message.body().deserialize::<(u32, String, String)>() { tally.add(info, &id); }
                    }
                    Some("Finished") => {
                        let (exit, _runtime) = message.body().deserialize::<(u32, u32)>()?;
                        return Ok((exit == EXIT_SUCCESS).then_some(tally));
                    }
                    _ => (),
                }
            }
        }
    }
}

/// Stops our own read when it ran out of time. Best effort.
async fn cancel(conn: &Connection, owner: &str, transaction: &OwnedObjectPath) {
    let stop = async {
        let proxy = Proxy::new(conn, owner, transaction.as_str(), TRANSACTION).await?;
        proxy.call_method("Cancel", &()).await
    };
    let _ = timeout(CANCEL_LIMIT, stop).await;
}

/// `{"state":"ok","count":N,"security":N,"refreshedAgo":seconds|null}`, or a reason.
pub(super) async fn packages(conn: &Connection, limit: Duration) -> Value {
    let deadline = Instant::now() + limit;
    let owner = match timeout_at(deadline, service(conn, PACKAGEKIT)).await {
        Ok(Ok(Some(owner))) => owner,
        Ok(Ok(None)) => return missing("absent"),
        Ok(Err(_)) => return missing("failed"),
        Err(_) => return missing("timeout"),
    };
    let start = async {
        let engine = Proxy::new(conn, owner.as_str(), PACKAGEKIT_PATH, PACKAGEKIT).await?;
        // Seconds since PackageKit last refreshed its lists; G_MAXUINT when unknown.
        let since: zbus::Result<u32> = engine.call("GetTimeSinceAction", &(ROLE_REFRESH_CACHE,)).await;
        let transaction: OwnedObjectPath = engine.call("CreateTransaction", &()).await?;
        zbus::Result::Ok((since.ok().filter(|seconds| *seconds != u32::MAX), transaction))
    };
    let (since, transaction) = match timeout_at(deadline, start).await {
        Ok(Ok(started)) => started,
        Ok(Err(_)) => return missing("failed"),
        Err(_) => return missing("timeout"),
    };
    match timeout_at(deadline, updates(conn, &owner, &transaction)).await {
        Ok(Ok(Some(tally))) => json!({"state": "ok", "count": tally.count(), "security": tally.security(), "refreshedAgo": since}),
        Ok(_) => missing("failed"),
        Err(_) => {
            cancel(conn, &owner, &transaction).await;
            missing("timeout")
        }
    }
}

// ---- fwupd ---------------------------------------------------------------------

#[derive(Debug, PartialEq)]
pub(super) struct Device { pub(super) id: String, pub(super) updatable: bool, pub(super) reboot: bool }

pub(super) fn device(fields: &Fields) -> Option<Device> {
    let id = fields.get("DeviceId")?.downcast_ref::<&str>().ok()?;
    if id.is_empty() || id.len() > 256 || id.chars().any(char::is_control) { return None; }
    let flags = fields.get("Flags").and_then(|value| value.downcast_ref::<u64>().ok()).unwrap_or(0);
    let state = fields.get("UpdateState").and_then(|value| value.downcast_ref::<u32>().ok());
    Some(Device {
        id: id.to_owned(),
        updatable: flags & DEVICE_UPDATABLE != 0,
        reboot: flags & DEVICE_NEEDS_REBOOT != 0 || matches!(state, Some(STATE_PENDING | STATE_NEEDS_REBOOT)),
    })
}

/// `{"state":"ok","count":devices with an upgrade,"rebootPending":bool}`, or a reason.
pub(super) async fn firmware(conn: &Connection, limit: Duration) -> Value {
    let deadline = Instant::now() + limit;
    let owner = match timeout_at(deadline, service(conn, FWUPD)).await {
        Ok(Ok(Some(owner))) => owner,
        Ok(Ok(None)) => return missing("absent"),
        Ok(Err(_)) => return missing("failed"),
        Err(_) => return missing("timeout"),
    };
    let read = async {
        let daemon = Proxy::new(conn, owner.as_str(), FWUPD_PATH, FWUPD).await?;
        let listed: zbus::Result<Vec<Fields>> = daemon.call("GetDevices", &()).await;
        let listed = match listed {
            Ok(listed) => listed,
            // fwupd reports "no devices" as an error.
            Err(zbus::Error::MethodError(name, _, _)) if name.as_str() == NOTHING_TO_DO => Vec::new(),
            Err(error) => return Err(error),
        };
        let devices: Vec<Device> = listed.iter().take(MAX_DEVICES).filter_map(device).collect();
        let reboot = devices.iter().any(|device| device.reboot);
        let daemon = &daemon;
        // Releases newer than the installed version, from local metadata only.
        // fwupd answers NothingToDo or NotSupported when there are none.
        let reads = futures_util::stream::iter(devices.iter().filter(|device| device.updatable).map(|device| async move {
            let releases: zbus::Result<Vec<Fields>> = daemon.call("GetUpgrades", &(device.id.as_str(),)).await;
            releases.is_ok_and(|releases| !releases.is_empty())
        })).buffered(DEVICE_READS);
        futures_util::pin_mut!(reads);
        let mut count = 0usize;
        while let Some(found) = reads.next().await {
            if found { count += 1; }
        }
        zbus::Result::Ok(json!({"state": "ok", "count": count, "rebootPending": reboot}))
    };
    match timeout_at(deadline, read).await {
        Ok(Ok(value)) => value,
        Ok(Err(_)) => missing("failed"),
        Err(_) => missing("timeout"),
    }
}

// ---- the reply -----------------------------------------------------------------

pub(super) async fn read(conn: &Connection, limit: Duration) -> Value {
    let (packages, firmware) = tokio::join!(packages(conn, limit), firmware(conn, limit));
    json!({"packages": packages, "firmware": firmware})
}

pub(super) fn status() -> Reply<Value> {
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().map_err(|_| FAILED)?;
    Ok(runtime.block_on(async {
        let Some(conn) = timeout(CONNECT_LIMIT, Connection::system()).await.ok().and_then(Result::ok) else {
            return json!({"packages": missing("failed"), "firmware": missing("failed")});
        };
        read(&conn, LIMIT).await
    }))
}

#[cfg(test)]
#[path = "system_updates_tests.rs"]
mod tests;
