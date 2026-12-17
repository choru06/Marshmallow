// SPDX-License-Identifier: MIT
//! Read-only disk checks: the SMART state UDisks already holds for each drive
//! (`disk-health`), free space on mounted disk filesystems (`disk-space`) and
//! which diagnostic tools are installed (`disk-tools`). Nothing is written,
//! refreshed, tested or launched: no SmartUpdate, self-test or tool run.
//! Usage per folder stays in apps/native/disk_scan.py.
use super::{shell_helpers::{hidden, home, on_bus, refusal, which, Refusal, Reply}, unique_owner};
use crate::capture::which_in;
use futures_util::stream::{self, StreamExt};
use serde_json::{json, Value};
use std::{collections::HashMap, ffi::{CString, OsStr}, fs::File, io::Read, os::unix::ffi::OsStrExt,
          path::{Path, PathBuf}, sync::mpsc, thread, time::{Duration, Instant}};
use tokio::time::timeout;
use zbus::{Connection, Proxy, zvariant::{ObjectPath, OwnedObjectPath, OwnedValue, Value as Variant}};

/// The largest integer JavaScript represents exactly.
const SAFE_INTEGER: u64 = (1 << 53) - 1;

// ---- SMART through UDisks --------------------------------------------------------

const UDISKS: &str = "org.freedesktop.UDisks2";
const UDISKS_PATH: &str = "/org/freedesktop/UDisks2";
const BLOCKS: &str = "/org/freedesktop/UDisks2/block_devices/";
const DRIVES: &str = "/org/freedesktop/UDisks2/drives/";
const BLOCK: &str = "org.freedesktop.UDisks2.Block";
const PARTITION: &str = "org.freedesktop.UDisks2.Partition";
const DRIVE: &str = "org.freedesktop.UDisks2.Drive";
const ATA: &str = "org.freedesktop.UDisks2.Drive.Ata";
const NVME: &str = "org.freedesktop.UDisks2.NVMe.Controller";
const MAX_DRIVES: usize = 32;
const MAX_DEVICES: usize = 32;
const MAX_OBJECTS: usize = 4096;
/// Last second representable by a JavaScript Date.
const MAX_UPDATED: u64 = 8_640_000_000_000;
const BUS_LIMIT: Duration = Duration::from_secs(10);
const LOG_BUDGET: Duration = Duration::from_secs(4);
const LOG_LIMIT: Duration = Duration::from_secs(2);
const NO_SERVICE: Refusal = refusal("disk-health-no-service", "디스크 관리 서비스(UDisks)가 실행 중이 아니어서 디스크 상태를 확인할 수 없습니다.");
const DENIED: Refusal = refusal("disk-health-denied", "디스크 상태를 읽을 권한이 없습니다. 시스템 권한 설정을 확인하세요.");
const UNREADABLE: Refusal = refusal("disk-health-unavailable", "디스크 상태를 확인하지 못했습니다. 다시 확인하세요.");

type Fields = HashMap<String, OwnedValue>;
type Objects = HashMap<OwnedObjectPath, HashMap<String, Fields>>;
/// An NVMe health log, or why it was not read: "denied" or "unavailable".
type Log = Result<Fields, &'static str>;

/// What UDisks reports about one drive's SMART data; None for an absent or mistyped property.
#[derive(Debug, Default, PartialEq)]
struct Smart {
    /// "ata", "nvme", or empty when UDisks offers neither interface.
    kind: &'static str,
    supported: Option<bool>, enabled: Option<bool>, updated: Option<u64>, failing: Option<bool>,
    failing_attributes: Option<i64>, failed_in_past: Option<i64>, bad_sectors: Option<i64>, warnings: Option<Vec<String>>,
    kelvin: Option<f64>, power_on_hours: Option<u64>, self_test: Option<String>,
    /// NVMe health log: "read", "denied", "unavailable", "skipped", or empty for ATA.
    log: &'static str,
    percent_used: Option<u64>, available_spare: Option<u64>, spare_threshold: Option<u64>, media_errors: Option<u64>,
    missing: Vec<&'static str>,
}

/// Properties of exactly the expected type.
fn flag(fields: &Fields, key: &str) -> Option<bool> { fields.get(key)?.downcast_ref::<bool>().ok() }
fn text(fields: &Fields, key: &str) -> Option<String> { fields.get(key)?.downcast_ref::<&str>().ok().map(str::to_owned) }
fn unsigned(fields: &Fields, key: &str) -> Option<u64> { fields.get(key)?.downcast_ref::<u64>().ok() }
fn real(fields: &Fields, key: &str) -> Option<f64> { fields.get(key)?.downcast_ref::<f64>().ok() }
fn signed(fields: &Fields, key: &str) -> Option<i64> {
    let value = fields.get(key)?;
    value.downcast_ref::<i64>().or_else(|_| value.downcast_ref::<i32>().map(i64::from)).ok()
}

/// A short machine word such as a self-test status or a warning name.
fn word(text: &str) -> bool { (1..=32).contains(&text.len()) && text.bytes().all(|b| b.is_ascii_lowercase() || b == b'_') }

fn words(fields: &Fields, key: &str) -> Option<Vec<String>> {
    let list: Vec<String> = fields.get(key)?.try_clone().ok()?.try_into().ok()?;
    (list.len() <= 16 && list.iter().all(|item| word(item))).then_some(list)
}

/// Log values are typed by UDisks' version: accept any unsigned width.
fn number(value: &OwnedValue) -> Option<u64> {
    value.downcast_ref::<u8>().map(u64::from)
        .or_else(|_| value.downcast_ref::<u16>().map(u64::from))
        .or_else(|_| value.downcast_ref::<u32>().map(u64::from))
        .or_else(|_| value.downcast_ref::<u64>()).ok()
}

fn absent(checks: &[(&'static str, bool)]) -> Vec<&'static str> {
    checks.iter().filter(|(_, present)| !present).map(|(key, _)| *key).collect()
}

fn ata(fields: &Fields) -> Smart {
    let mut smart = Smart {
        kind: "ata", supported: flag(fields, "SmartSupported"), enabled: flag(fields, "SmartEnabled"),
        updated: unsigned(fields, "SmartUpdated"), failing: flag(fields, "SmartFailing"),
        failing_attributes: signed(fields, "SmartNumAttributesFailing"),
        failed_in_past: signed(fields, "SmartNumAttributesFailedInThePast"), bad_sectors: signed(fields, "SmartNumBadSectors"),
        kelvin: real(fields, "SmartTemperature"),
        power_on_hours: unsigned(fields, "SmartPowerOnSeconds").map(|seconds| seconds / 3600),
        self_test: text(fields, "SmartSelftestStatus").filter(|status| word(status)), ..Smart::default()
    };
    smart.missing = absent(&[
        ("SmartSupported", smart.supported.is_some()), ("SmartEnabled", smart.enabled.is_some()),
        ("SmartUpdated", smart.updated.is_some()), ("SmartFailing", smart.failing.is_some()),
        ("SmartNumAttributesFailing", smart.failing_attributes.is_some()),
        ("SmartNumBadSectors", smart.bad_sectors.is_some()), ("SmartTemperature", smart.kelvin.is_some()),
        ("SmartPowerOnSeconds", smart.power_on_hours.is_some()),
    ]);
    smart
}

fn nvme(fields: &Fields) -> Smart {
    let mut smart = Smart {
        kind: "nvme", updated: unsigned(fields, "SmartUpdated"), warnings: words(fields, "SmartCriticalWarning"),
        kelvin: fields.get("SmartTemperature").and_then(|value| value.downcast_ref::<u16>().ok()).map(f64::from),
        power_on_hours: unsigned(fields, "SmartPowerOnHours"),
        self_test: text(fields, "SmartSelftestStatus").filter(|status| word(status)), log: "skipped", ..Smart::default()
    };
    smart.missing = absent(&[
        ("SmartUpdated", smart.updated.is_some()), ("SmartCriticalWarning", smart.warnings.is_some()),
        ("SmartTemperature", smart.kelvin.is_some()), ("SmartPowerOnHours", smart.power_on_hours.is_some()),
    ]);
    smart
}

fn read_log(smart: &mut Smart, log: Option<&Log>) {
    match log {
        None => (),
        Some(Err(state)) => smart.log = *state,
        Some(Ok(fields)) => {
            let get = |key: &str| fields.get(key).and_then(number);
            smart.log = "read";
            smart.percent_used = get("percent_used").filter(|v| *v <= u64::from(u8::MAX));
            smart.available_spare = get("avail_spare").filter(|v| *v <= 100);
            smart.spare_threshold = get("spare_thresh").filter(|v| *v <= 100);
            smart.media_errors = get("media_errors");
        }
    }
}

/// Incomplete evidence can still establish a warning, but never a clean bill of health.
fn complete(smart: &Smart) -> bool {
    if !smart.missing.is_empty() || !matches!(smart.updated, Some(1..=MAX_UPDATED))
        || celsius(smart.kelvin).is_none() {
        return false;
    }
    match smart.kind {
        "ata" => smart.supported == Some(true) && smart.enabled == Some(true) && smart.failing.is_some()
            && [smart.failing_attributes, smart.bad_sectors].iter().all(|n| n.is_some_and(|n| (0..=SAFE_INTEGER as i64).contains(&n))),
        "nvme" => smart.warnings.is_some() && smart.log == "read" && smart.percent_used.is_some()
            && smart.available_spare.is_some() && smart.spare_threshold.is_some()
            && smart.media_errors.is_some_and(|n| n <= SAFE_INTEGER),
        _ => false,
    }
}

/// One word for the drive: never "ok" from data UDisks did not collect.
fn verdict(smart: &Smart) -> &'static str {
    match (smart.kind, smart.supported, smart.enabled) {
        ("ata", Some(false), _) => return "unsupported",
        ("ata", Some(true), Some(false)) => return "disabled",
        ("ata", Some(true), Some(true)) | ("nvme", _, _) => (),
        ("ata", _, _) => return "unknown",
        _ => return "not-reported",
    }
    match smart.updated { None => return "unknown", Some(0) => return "not-collected", Some(_) => () }
    if smart.kind == "nvme" {
        let warnings = smart.warnings.as_deref().unwrap_or_default();
        // Spare, reliability, read-only or backup memory: everything but heat.
        if warnings.iter().any(|warning| warning.as_str() != "temperature") { return "failing"; }
        let worn = smart.percent_used.is_some_and(|used| used >= 100)
            || matches!((smart.available_spare, smart.spare_threshold), (Some(spare), Some(least)) if spare < least);
        if !warnings.is_empty() || worn || smart.media_errors.is_some_and(|errors| errors > 0) { return "warning"; }
        return if complete(smart) { "ok" } else { "unknown" };
    }
    // UDisks reports -1 for a count it does not know: not a warning, and no proof either.
    let above = |count: Option<i64>| count.is_some_and(|count| count > 0);
    match smart.failing {
        Some(true) => "failing",
        _ if above(smart.failing_attributes) || above(smart.bad_sectors) => "warning",
        Some(false) if complete(smart) => "ok",
        _ => "unknown",
    }
}

/// Zero means unknown; anything outside a drive's range is not believed.
fn celsius(kelvin: Option<f64>) -> Option<i64> {
    let degrees = (kelvin.filter(|kelvin| kelvin.is_finite() && *kelvin > 0.0)? - 273.15).round();
    (-40.0..=150.0).contains(&degrees).then_some(degrees as i64)
}

fn smart_value(smart: &Smart) -> Value {
    let state = verdict(smart);
    let source = if smart.kind.is_empty() { Value::Null } else { smart.kind.into() };
    let mut row = json!({"source": source, "state": state});
    if !smart.missing.is_empty() { row["missing"] = json!(smart.missing); }
    if !smart.log.is_empty() { row["log"] = smart.log.into(); }
    // Values kept for a drive that was not or cannot be read say nothing.
    if matches!(state, "unsupported" | "disabled" | "not-collected" | "not-reported") { return row; }
    let count = |count: Option<i64>| count.filter(|count| (0..=SAFE_INTEGER as i64).contains(count)).map(Value::from);
    let small = |value: Option<u64>| value.filter(|value| *value <= SAFE_INTEGER).map(Value::from);
    for (key, value) in [
        ("updatedAt", small(smart.updated.filter(|v| *v <= MAX_UPDATED))),
        ("temperatureC", celsius(smart.kelvin).map(Value::from)),
        ("powerOnHours", small(smart.power_on_hours.filter(|hours| *hours > 0))),
        ("failingAttributes", count(smart.failing_attributes)),
        ("attributesFailedInPast", count(smart.failed_in_past)),
        ("badSectors", count(smart.bad_sectors)),
        ("criticalWarnings", smart.warnings.as_ref().map(|warnings| json!(warnings))),
        ("selfTest", smart.self_test.as_deref().map(Value::from)),
        ("percentUsed", small(smart.percent_used)),
        ("availableSpare", small(smart.available_spare)),
        ("spareThreshold", small(smart.spare_threshold)),
        ("mediaErrors", small(smart.media_errors)),
    ] {
        if let Some(value) = value { row[key] = value; }
    }
    row
}

#[derive(Debug, PartialEq)]
struct Disk { devices: Vec<String>, vendor: String, model: String, size: u64, bus: String, removable: bool, smart: Smart }

impl Disk {
    fn value(&self) -> Value {
        json!({"devices": self.devices, "vendor": self.vendor, "model": self.model, "size": self.size,
               "bus": self.bus, "removable": self.removable, "smart": smart_value(&self.smart)})
    }
}

fn device_id(device: &str) -> bool {
    (1..=64).contains(&device.len()) && device.bytes().all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
}

/// Display text only: no serial, WWN or object path is ever shown.
fn label(raw: &str) -> String {
    let clean: String = raw.chars().map(|c| if hidden(c) { ' ' } else { c }).collect();
    clean.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(64).collect()
}

/// Object paths are for the optional read only; never serialize them.
#[derive(Default)]
struct Inventory {
    rows: Vec<(String, Disk)>,
    partial: bool,
    truncated: bool,
}

impl Inventory {
    fn value(&self) -> Value {
        let partial = self.partial || self.truncated || self.rows.iter().any(|(_, disk)| !complete(&disk.smart));
        json!({"drives": self.rows.iter().map(|(_, disk)| disk.value()).collect::<Vec<_>>(),
               "truncated": self.truncated, "partial": partial})
    }

    /// Enrich only displayed controllers. Include proxy creation in each timeout;
    /// a slow controller must not discard other drives or consume the bus deadline.
    async fn read_logs<F, Fut>(&mut self, deadline: Instant, fetch: F)
    where F: Fn(String) -> Fut, Fut: std::future::Future<Output = Log> {
        let deadline = deadline.min(Instant::now() + LOG_BUDGET);
        let wanted = self.rows.iter_mut().filter(|(_, disk)| {
            disk.smart.kind == "nvme" && disk.smart.updated.is_some_and(|time| time > 0)
        });
        stream::iter(wanted).for_each_concurrent(4, |(path, disk)| {
            let fetch = &fetch;
            async move {
                let Some(left) = deadline.checked_duration_since(Instant::now()) else { return };
                let log = timeout(left.min(LOG_LIMIT), fetch(path.clone())).await.unwrap_or(Err("unavailable"));
                read_log(&mut disk.smart, Some(&log));
            }
        }).await;
    }
}

fn drive_info(interfaces: &HashMap<String, Fields>) -> Option<Disk> {
    let drive = interfaces.get(DRIVE)?;
    let size = unsigned(drive, "Size").filter(|size| *size <= SAFE_INTEGER)?;
    let bus = text(drive, "ConnectionBus")?;
    let bus = if bus.len() <= 16 && bus.bytes().all(|b| b.is_ascii_alphanumeric()) { bus } else { String::new() };
    let smart = match (interfaces.get(ATA), interfaces.get(NVME)) {
        (Some(fields), _) => ata(fields),
        (None, Some(fields)) => nvme(fields),
        (None, None) => Smart::default(),
    };
    Some(Disk { devices: Vec::new(), vendor: label(&text(drive, "Vendor")?), model: label(&text(drive, "Model")?),
                size, bus, removable: flag(drive, "Removable")?, smart })
}

/// Only trust a well-formed row or association. A bad sibling is not a reason
/// to lose a known warning; a malformed-only list is not an empty machine.
fn list_disks(objects: &Objects) -> Option<Inventory> {
    if objects.len() > MAX_OBJECTS { return None; }
    let mut inventory = Inventory::default();
    let mut whole: HashMap<String, Vec<String>> = HashMap::new();
    for (path, interfaces) in objects {
        let Some(device) = path.as_str().strip_prefix(BLOCKS) else { continue };
        let Some(block) = interfaces.get(BLOCK) else { continue };
        if interfaces.contains_key(PARTITION) { continue; }
        let Some(drive) = block.get("Drive").and_then(|v| v.downcast_ref::<ObjectPath>().ok()) else {
            inventory.partial = true;
            continue;
        };
        if drive.as_str() == "/" { continue; }
        if !device_id(device) || !drive.as_str().starts_with(DRIVES) {
            inventory.partial = true;
            continue;
        }
        whole.entry(drive.as_str().to_owned()).or_default().push(device.to_owned());
    }
    for (path, interfaces) in objects {
        if !path.as_str().starts_with(DRIVES) { continue; }
        let mut devices = whole.remove(path.as_str()).unwrap_or_default();
        // No media: an empty reader does not have to report a model.
        if interfaces.get(DRIVE).and_then(|drive| unsigned(drive, "Size")) == Some(0) { continue; }
        let Some(mut disk) = drive_info(interfaces) else { inventory.partial = true; continue };
        devices.sort();
        if devices.len() > MAX_DEVICES {
            inventory.truncated = true;
            devices.truncate(MAX_DEVICES);
        }
        disk.devices = devices;
        inventory.rows.push((path.as_str().to_owned(), disk));
    }
    inventory.partial |= !whole.is_empty();
    if inventory.rows.is_empty() && inventory.partial { return None; }
    inventory.rows.sort_by(|(p, a), (q, b)| (a.devices.first(), &a.model, p).cmp(&(b.devices.first(), &b.model, q)));
    if inventory.rows.len() > MAX_DRIVES {
        // Prefer known failures and warnings to a healthy alphabetic prefix.
        inventory.rows.sort_by_key(|(_, disk)| match verdict(&disk.smart) {
            "failing" => 0, "warning" => 1, _ => 2,
        });
        inventory.truncated = true;
        inventory.rows.truncate(MAX_DRIVES);
    }
    Some(inventory)
}

fn refused_name(name: &str) -> bool {
    name == "org.freedesktop.DBus.Error.AccessDenied" || name.starts_with("org.freedesktop.UDisks2.Error.NotAuthorized")
}

fn denied(error: &zbus::Error) -> bool {
    matches!(error, zbus::Error::MethodError(name, _, _) if refused_name(name.as_str()))
}

enum Bus { Absent, Denied, Read(Option<Value>) }

fn read_udisks() -> Option<Bus> {
    on_bus(BUS_LIMIT, async {
        let deadline = Instant::now() + BUS_LIMIT - LOG_LIMIT;
        let conn = Connection::system().await?;
        // UDisks is not started just to look.
        let Some(owner) = unique_owner(&conn, UDISKS).await? else { return Ok(Bus::Absent) };
        let manager = Proxy::new(&conn, owner.clone(), UDISKS_PATH, "org.freedesktop.DBus.ObjectManager").await?;
        let objects = match manager.call::<_, _, Objects>("GetManagedObjects", &()).await {
            Ok(objects) => objects,
            Err(error) if denied(&error) => return Ok(Bus::Denied),
            Err(error) => return Err(error),
        };
        let Some(mut inventory) = list_disks(&objects) else { return Ok(Bus::Read(None)) };
        inventory.read_logs(deadline, |path| async {
            // The cached log only: never SmartUpdate, which would query the device.
            let options = HashMap::from([("auth.no_user_interaction", Variant::from(true))]);
            let reply = async {
                let controller = Proxy::new(&conn, owner.clone(), path, NVME).await?;
                controller.call::<_, _, Fields>("SmartGetAttributes", &(options,)).await
            }.await;
            match reply {
                Ok(fields) => Ok(fields),
                Err(error) if denied(&error) => Err("denied"),
                Err(_) => Err("unavailable"),
            }
        }).await;
        Ok(Bus::Read(Some(inventory.value())))
    })
}

pub(super) fn health() -> Reply<Value> {
    match read_udisks() {
        Some(Bus::Read(value)) => value.ok_or(UNREADABLE),
        Some(Bus::Absent) => Err(NO_SERVICE),
        Some(Bus::Denied) => Err(DENIED),
        None => Err(UNREADABLE),
    }
}

// ---- free space ----------------------------------------------------------------

const GIB: u64 = 1 << 30;
const MAX_FILESYSTEMS: usize = 64;
/// Below this size a fixed byte threshold would always warn (/boot, the EFI partition).
const ABSOLUTE_FROM: u64 = 8 * GIB;
const LOW_PERCENT: u64 = 10;
const LOW_BYTES: u64 = 2 * GIB;
const CRITICAL_PERCENT: u64 = 5;
const CRITICAL_BYTES: u64 = 512 << 20;
/// Images and memory: always full, read-only or not on a disk.
const NOT_DISKS: [&str; 6] = ["squashfs", "erofs", "iso9660", "udf", "overlay", "tmpfs"];
const NO_SPACE: Refusal = refusal("disk-space-unavailable", "저장 공간을 확인하지 못했습니다. 다시 확인하세요.");

#[derive(Debug, PartialEq)]
struct Mount { key: String, point: PathBuf, kind: String, source: String, read_only: bool }

#[derive(Clone, Copy, Debug, PartialEq)]
struct Space { total: u64, used: u64, available: u64, reserved: u64 }

/// mountinfo's octal escapes (\040 for a space).
fn unescape(field: &str) -> Option<Vec<u8>> {
    let bytes = field.as_bytes();
    let (mut out, mut at) = (Vec::with_capacity(bytes.len()), 0);
    while at < bytes.len() {
        if bytes[at] == b'\\' {
            let digits = bytes.get(at + 1..at + 4)?;
            if !digits.iter().all(|digit| (b'0'..=b'7').contains(digit)) { return None; }
            out.push(u8::try_from(digits.iter().fold(0u32, |value, digit| value * 8 + u32::from(digit - b'0'))).ok()?);
            at += 4;
        } else {
            out.push(bytes[at]);
            at += 1;
        }
    }
    Some(out)
}

/// One /proc/self/mountinfo line: ID PARENT MAJ:MIN ROOT POINT OPTIONS [OPTIONAL...] - TYPE SOURCE SUPER-OPTIONS
fn mount(line: &str) -> Option<Mount> {
    let fields: Vec<&str> = line.split(' ').collect();
    let separator = fields.iter().skip(6).position(|field| *field == "-")? + 6;
    let (kind, source, options) = (*fields.get(separator + 1)?, *fields.get(separator + 2)?, *fields.get(separator + 3)?);
    let (major, minor) = fields.get(2)?.split_once(':')?;
    let (major, minor) = (major.parse::<u32>().ok()?, minor.parse::<u32>().ok()?);
    let point = PathBuf::from(OsStr::from_bytes(&unescape(fields.get(4)?)?));
    if !point.is_absolute() { return None; }
    let (kind, source) = (String::from_utf8(unescape(kind)?).ok()?, String::from_utf8(unescape(source)?).ok()?);
    let read_only = [*fields.get(5)?, options].iter().any(|list| list.split(',').any(|option| option == "ro"));
    // Every ZFS dataset is its own filesystem, but all of a pool's datasets share its space.
    let key = if kind == "zfs" { format!("zfs:{}", source.split('/').next().unwrap_or_default()) } else { format!("{major}:{minor}") };
    Some(Mount { key, point, kind, source, read_only })
}

/// Mounts in order, and whether any line was not understood.
fn parse_mounts(text: &str) -> (Vec<Mount>, bool) {
    let (mut mounts, mut malformed) = (Vec::new(), false);
    for line in text.lines().filter(|line| !line.is_empty()) {
        match mount(line) { Some(found) => mounts.push(found), None => malformed = true }
    }
    (mounts, malformed)
}

fn on_disk(mount: &Mount) -> bool {
    !NOT_DISKS.contains(&mount.kind.as_str()) && (mount.source.starts_with("/dev/") || mount.kind == "zfs")
}

fn shown(path: &Path) -> Option<&str> {
    path.to_str().filter(|text| text.len() <= 4096 && !text.chars().any(hidden))
}

fn device_label(source: &str) -> &str {
    let label = source.strip_prefix("/dev/").unwrap_or(source);
    if label.chars().count() <= 128 && !label.chars().any(hidden) { label } else { "" }
}

/// Bytes as df counts them: "available" excludes blocks reserved for root.
fn space(fragment: u64, block: u64, blocks: u64, free: u64, available: u64) -> Option<Space> {
    let unit = if fragment != 0 { fragment } else { block };
    if unit == 0 || blocks == 0 || free > blocks || available > free { return None; }
    let bytes = |count: u64| unit.checked_mul(count).filter(|bytes| *bytes <= SAFE_INTEGER);
    Some(Space { total: bytes(blocks)?, used: bytes(blocks - free)?, available: bytes(available)?,
                 reserved: bytes(free - available)? })
}

fn used_percent(space: &Space) -> u64 {
    let room = space.used + space.available;
    if room == 0 { 100 } else { (space.used * 100).div_ceil(room) }
}

/// "low" below 10% or 2 GiB, "critical" below 5% or 512 MiB; the byte limits only from 8 GiB.
fn level(space: &Space, read_only: bool) -> &'static str {
    if read_only { return "read-only"; }
    let (room, available) = (space.used + space.available, space.available);
    let sized = space.total >= ABSOLUTE_FROM;
    if available == 0 || available * 100 < room * CRITICAL_PERCENT || (sized && available < CRITICAL_BYTES) { "critical" }
    else if available * 100 < room * LOW_PERCENT || (sized && available < LOW_BYTES) { "low" }
    else { "ok" }
}

/// Space and the read-only flag, or None when statvfs fails.
fn statvfs(path: &Path) -> Option<(Space, bool)> {
    let path = CString::new(path.as_os_str().as_bytes()).ok()?;
    // SAFETY: a valid C string and a zeroed struct the call fills in.
    let info = unsafe {
        let mut info: libc::statvfs = std::mem::zeroed();
        if libc::statvfs(path.as_ptr(), &mut info) != 0 { return None; }
        info
    };
    let read_only = info.f_flag & libc::ST_RDONLY != 0;
    let space = space(u64::from(info.f_frsize), u64::from(info.f_bsize), u64::from(info.f_blocks),
                      u64::from(info.f_bfree), u64::from(info.f_bavail))?;
    Some((space, read_only))
}

/// A stuck filesystem (FUSE, a failing disk) must not hold the reply: what is
/// not measured in time is left unmeasured and its worker left behind.
fn measure_all(points: Vec<PathBuf>, limit: Duration) -> Vec<Option<(Space, bool)>> {
    let mut found = vec![None; points.len()];
    let (sender, receiver) = mpsc::channel();
    let worker = thread::Builder::new().name("disk-space".into()).spawn(move || {
        for (at, point) in points.iter().enumerate() {
            if sender.send((at, statvfs(point))).is_err() { return; }
        }
    });
    if worker.is_err() { return found; }
    let deadline = Instant::now() + limit;
    while let Some(left) = deadline.checked_duration_since(Instant::now()) {
        match receiver.recv_timeout(left) {
            Ok((at, measured)) => if let Some(slot) = found.get_mut(at) { *slot = measured },
            Err(_) => break,
        }
    }
    found
}

/// Shortage ("level") and incomplete measurement ("partial") are reported apart.
fn space_report(mounts: Vec<Mount>, malformed: bool, measure: impl FnOnce(Vec<PathBuf>) -> Vec<Option<(Space, bool)>>) -> Value {
    let mut partial = malformed;
    // statvfs sees only the top mount. Never attribute its bytes to a covered
    // filesystem, including when the covering mount itself is not a disk.
    let mut repeated = HashMap::new();
    for mount in &mounts {
        repeated.entry(&mount.point).and_modify(|duplicate| *duplicate = true).or_insert(false);
    }
    // Bind mounts and btrfs subvolumes can share space but not their read-only flag.
    let mut groups: HashMap<&str, Vec<&Mount>> = HashMap::new();
    for mount in mounts.iter().filter(|mount| on_disk(mount)) {
        if repeated.get(&mount.point) == Some(&true) || shown(&mount.point).is_none() { partial = true; continue; }
        groups.entry(&mount.key).or_default().push(mount);
    }
    let mut named = Vec::new();
    for mut aliases in groups.into_values() {
        // Prefer the shortest writable path. Probe and report the same mount:
        // statvfs on a read-only alias would hide an actionable shortage.
        aliases.sort_by_key(|mount| (mount.read_only, mount.point.components().count(), &mount.point));
        named.push((aliases.remove(0), aliases));
    }
    named.sort_by_key(|(mount, _)| (&mount.point, &mount.key));
    if named.len() > MAX_FILESYSTEMS { partial = true; named.truncate(MAX_FILESYSTEMS); }
    let measured = measure(named.iter().map(|(mount, _)| mount.point.clone()).collect());
    let (mut rows, mut unmeasured) = (Vec::new(), Vec::new());
    for ((mount, aliases), result) in named.iter().zip(measured.into_iter().chain(std::iter::repeat(None))) {
        let mount_point = shown(&mount.point).unwrap_or_default();
        let Some((space, flagged)) = result else { partial = true; unmeasured.push(mount_point); continue };
        let read_only = mount.read_only || flagged;
        let also: Vec<&str> = aliases.iter().take(4).filter_map(|other| shown(&other.point)).collect();
        rows.push(json!({"mountPoint": mount_point, "alsoMountedAt": also, "device": device_label(&mount.source),
            "type": mount.kind, "total": space.total, "used": space.used, "available": space.available,
            "reserved": space.reserved, "usedPercent": used_percent(&space), "readOnly": read_only,
            "level": level(&space, read_only)}));
    }
    json!({"filesystems": rows, "partial": partial, "unmeasured": unmeasured,
           "thresholds": {"lowPercent": LOW_PERCENT, "lowBytes": LOW_BYTES, "criticalPercent": CRITICAL_PERCENT,
                          "criticalBytes": CRITICAL_BYTES, "bytesFromSize": ABSOLUTE_FROM}})
}

pub(super) fn space_usage() -> Reply<Value> {
    const MAX: u64 = 4 << 20;
    let mut text = String::new();
    File::open("/proc/self/mountinfo").ok().and_then(|file| file.take(MAX + 1).read_to_string(&mut text).ok())
        .filter(|_| text.len() as u64 <= MAX).ok_or(NO_SPACE)?;
    let (mounts, malformed) = parse_mounts(&text);
    Ok(space_report(mounts, malformed, |points| measure_all(points, Duration::from_secs(3))))
}

// ---- diagnostic tools ----------------------------------------------------------

/// A tool to point to; nothing here is ever started by the helper.
struct Tool {
    id: &'static str, name: &'static str, purpose: &'static str, program: &'static str, flatpak: &'static str,
    /// "none", "asks" (the tool asks the host for authorization itself) or "required".
    admin: &'static str, terminal: bool,
    /// Whether it is useful without naming a device, with these arguments.
    alone: bool, args: &'static [&'static str],
    /// Arguments for one drive; "{device}" stands for a name from disk-health.
    device_args: &'static [&'static str],
}

const TOOLS: [Tool; 7] = [
    Tool { id: "gnome-disks", name: "디스크 (GNOME Disks)", purpose: "health", program: "gnome-disks", flatpak: "",
           admin: "asks", terminal: false, alone: true, args: &[], device_args: &["--block-device", "/dev/{device}"] },
    Tool { id: "gsmartcontrol", name: "GSmartControl", purpose: "health", program: "gsmartcontrol", flatpak: "",
           admin: "asks", terminal: false, alone: true, args: &[], device_args: &[] },
    Tool { id: "smartctl", name: "smartctl (smartmontools)", purpose: "health", program: "smartctl", flatpak: "",
           admin: "required", terminal: true, alone: false, args: &[], device_args: &["--all", "/dev/{device}"] },
    Tool { id: "nvme", name: "nvme-cli", purpose: "health", program: "nvme", flatpak: "",
           admin: "required", terminal: true, alone: false, args: &[], device_args: &["smart-log", "/dev/{device}"] },
    Tool { id: "kdiskmark", name: "KDiskMark", purpose: "benchmark", program: "kdiskmark", flatpak: "io.github.jonmagon.kdiskmark",
           admin: "asks", terminal: false, alone: true, args: &[], device_args: &[] },
    Tool { id: "partitionmanager", name: "KDE 파티션 관리자", purpose: "partition", program: "partitionmanager", flatpak: "",
           admin: "asks", terminal: false, alone: true, args: &[], device_args: &["/dev/{device}"] },
    Tool { id: "gparted", name: "GParted", purpose: "partition", program: "gparted", flatpak: "",
           admin: "asks", terminal: false, alone: true, args: &[], device_args: &["/dev/{device}"] },
];

/// The words that start a tool, or None when it is not installed.
fn locate(tool: &Tool) -> Option<Vec<String>> {
    // Administration tools often live outside a user's PATH.
    const ADMIN_PATH: &str = "/usr/local/sbin:/usr/sbin:/sbin";
    let program = which(tool.program).or_else(|| which_in(Some(OsStr::new(ADMIN_PATH)), tool.program));
    if let Some(path) = program.as_deref().and_then(Path::to_str) { return Some(vec![path.to_owned()]); }
    if tool.flatpak.is_empty() { return None; }
    let flatpak = which("flatpak")?.to_str()?.to_owned();
    let exported = home().map(|home| home.join(".local/share/flatpak")).into_iter().chain([PathBuf::from("/var/lib/flatpak")])
        .any(|root| root.join("exports/bin").join(tool.flatpak).is_file());
    exported.then(|| vec![flatpak, "run".to_owned(), tool.flatpak.to_owned()])
}

fn tool_rows(locate: impl Fn(&Tool) -> Option<Vec<String>>) -> Value {
    let rows: Vec<Value> = TOOLS.iter().map(|tool| {
        let launcher = locate(tool);
        let command = |args: &[&str]| launcher.as_ref()
            .map(|start| start.iter().cloned().chain(args.iter().map(|arg| (*arg).to_owned())).collect::<Vec<String>>());
        let alone = if tool.alone { command(tool.args) } else { None };
        let device = if tool.device_args.is_empty() { None } else { command(tool.device_args) };
        json!({"id": tool.id, "name": tool.name, "purpose": tool.purpose, "installed": launcher.is_some(),
               "admin": tool.admin, "terminal": tool.terminal, "command": alone, "deviceCommand": device})
    }).collect();
    json!({"tools": rows})
}

pub(super) fn tools() -> Value { tool_rows(locate) }

#[cfg(test)]
#[path = "disk_health_tests.rs"]
mod tests;
