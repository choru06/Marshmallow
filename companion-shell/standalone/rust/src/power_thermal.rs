// SPDX-License-Identifier: MIT
//! `--helper power-sensors` and `--helper power-sample [--seconds N]`: battery,
//! temperature and RAPL readings for comparing one workload under different
//! settings. Read only: no power profile, sensor or limit is changed (profile
//! changes stay with the shell's PowerPolicy.js), and frame time belongs to the
//! compositor. Every reading says whether it is a value, a real zero, a missing
//! sensor, an unreadable one (no permission, an I/O error, a malformed or
//! implausible value) or unknown (UPower's 0 for "no estimate").
use super::{shell_helpers::{hidden, on_bus, refusal, Refusal, Reply}, unique_owner, Properties, POWER, POWER_PATH};
use crate::auto_lock::boottime;
use serde_json::{json, Value};
use std::{fs::{self, File}, io::{self, Read}, ops::RangeInclusive, path::{Path, PathBuf}, thread, time::{Duration, Instant}};
use zbus::{Connection, Proxy, zvariant::{OwnedObjectPath, OwnedValue}};

const SYS: &str = "/sys";
const DEVICE: &str = "org.freedesktop.UPower.Device";
/// Entries read from one sysfs class folder, and temperatures from one hwmon chip.
const MAX_ENTRIES: usize = 64;
const MAX_TEMPERATURES: usize = 32;
const DEFAULT_SECONDS: u32 = 5;
const WATTS: RangeInclusive<f64> = 0.0..=1000.0;
const WATT_HOURS: RangeInclusive<f64> = 0.0..=1000.0;
const CELSIUS: RangeInclusive<f64> = -40.0..=150.0;
/// UPower's own bound for a usable estimate (one week), as in services.rs.
const ESTIMATE: RangeInclusive<f64> = 1.0..=604_800.0;
/// A RAPL counter never holds more than this many joules.
const JOULES: RangeInclusive<f64> = 0.0..=1.0e12;

const SECONDS: Refusal = refusal("power-sample-seconds", "측정 시간은 1~60초로 지정하세요.");
const INTERRUPTED: Refusal = refusal("power-sample-interrupted", "측정 중 절전되어 결과를 버렸습니다. 다시 측정하세요.");

// ---- one value ------------------------------------------------------------------

/// A file's contents, or why it could not be read.
#[derive(Clone, Debug, PartialEq)]
enum Raw { Text(String), Absent, Denied, Failed }

fn raw(result: io::Result<String>) -> Raw {
    match result {
        Ok(text) => Raw::Text(text),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Raw::Absent,
        Err(error) if error.kind() == io::ErrorKind::PermissionDenied => Raw::Denied,
        // ENODATA, EIO, non-UTF-8 and the like: the sensor exists but did not answer.
        Err(_) => Raw::Failed,
    }
}

fn read_raw(path: &Path) -> Raw {
    raw(File::open(path).and_then(|file| {
        let mut text = String::new();
        file.take(4096).read_to_string(&mut text).map(|_| text)
    }))
}

#[derive(Clone, Debug, PartialEq)]
enum Reading { Value(f64), Zero, Absent, Unreadable(&'static str), Unknown(&'static str) }

impl Reading {
    /// The number of a value or a real zero.
    fn number(&self) -> Option<f64> {
        match self { Reading::Value(value) => Some(*value), Reading::Zero => Some(0.0), _ => None }
    }
}

/// A zero is a measured zero; anything outside `range` is not believed.
fn classify(value: f64, range: &RangeInclusive<f64>) -> Reading {
    if value == 0.0 { Reading::Zero }
    else if value.is_finite() && range.contains(&value) { Reading::Value(value) }
    else { Reading::Unreadable("range") }
}

/// The integer in a sysfs file, or the reading that says why there is none.
fn integer(raw: &Raw) -> Result<i64, Reading> {
    match raw {
        Raw::Text(text) => text.trim().parse().map_err(|_| Reading::Unreadable("format")),
        Raw::Absent => Err(Reading::Absent),
        Raw::Denied => Err(Reading::Unreadable("permission")),
        Raw::Failed => Err(Reading::Unreadable("io")),
    }
}

fn scaled(raw: &Raw, scale: f64, range: &RangeInclusive<f64>) -> Reading {
    integer(raw).map_or_else(|reading| reading, |value| classify(value as f64 * scale, range))
}

fn round(value: f64, places: i32) -> f64 {
    let factor = 10f64.powi(places);
    (value * factor).round() / factor
}

fn reading_json(reading: &Reading, unit: &str, source: &str, places: i32) -> Value {
    match reading {
        Reading::Value(value) => json!({"state": "ok", "value": round(*value, places), "unit": unit, "source": source}),
        Reading::Zero => json!({"state": "zero", "value": 0, "unit": unit, "source": source}),
        Reading::Absent => json!({"state": "absent", "source": source}),
        Reading::Unreadable(reason) => json!({"state": "unreadable", "reason": reason, "source": source}),
        Reading::Unknown(reason) => json!({"state": "unknown", "reason": reason, "source": source}),
    }
}

/// A short single-line name; None for anything that could hide or reorder text.
fn text(raw: &str) -> Option<String> {
    let trimmed = raw.trim();
    (!trimmed.is_empty() && trimmed.chars().count() <= 64 && !trimmed.chars().any(hidden)).then(|| trimmed.to_owned())
}

fn file_text(path: &Path) -> Option<String> {
    match read_raw(path) { Raw::Text(raw) => text(&raw), _ => None }
}

// ---- sysfs folders --------------------------------------------------------------

fn entry_name(name: &str) -> bool {
    !name.is_empty() && name.len() <= 64 && name.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-' | b':' | b'.'))
}

/// `thermal_zone12` for the prefix `thermal_zone`.
fn numbered(name: &str, prefix: &str) -> bool {
    name.strip_prefix(prefix).is_some_and(|rest| !rest.is_empty() && rest.bytes().all(|b| b.is_ascii_digit()))
}

/// The digit runs of a name, so that zone2 sorts before zone10.
fn numbers(name: &str) -> Vec<u64> {
    name.split(|c: char| !c.is_ascii_digit()).filter(|run| !run.is_empty())
        .map(|run| run.parse().unwrap_or(u64::MAX)).collect()
}

/// The entries of `folder` that `keep` accepts, in natural order.
fn entries(folder: &Path, keep: impl Fn(&str) -> bool, limit: usize) -> Vec<(String, PathBuf)> {
    let Ok(listing) = fs::read_dir(folder) else { return Vec::new() };
    let mut found: Vec<(String, PathBuf)> = listing.filter_map(|entry| {
        let entry = entry.ok()?;
        let name = entry.file_name().into_string().ok()?;
        (entry_name(&name) && keep(&name)).then(|| (name, entry.path()))
    }).collect();
    found.sort_by_cached_key(|(name, _)| (numbers(name), name.clone()));
    found.truncate(limit);
    found
}

// ---- power supplies -------------------------------------------------------------

/// One of the machine's own batteries in /sys/class/power_supply.
#[derive(Clone, Debug, PartialEq)]
struct Supply { name: String, status: Option<&'static str>, power: Reading, method: &'static str }

fn status(raw: &Raw) -> Option<&'static str> {
    let Raw::Text(raw) = raw else { return None };
    Some(match raw.trim() {
        "Charging" => "charging",
        "Discharging" => "discharging",
        "Not charging" => "not-charging",
        "Full" => "full",
        "Unknown" => "unknown",
        _ => return None,
    })
}

/// `power_now` in µW, or `current_now` (µA) × `voltage_now` (µV). Some drivers
/// sign the current or the power by direction; the size is what is reported.
fn supply_power(power_now: &Raw, current_now: &Raw, voltage_now: &Raw) -> (Reading, &'static str) {
    let direct = integer(power_now).map(|microwatts| classify(microwatts.unsigned_abs() as f64 / 1e6, &WATTS));
    let direct = match direct {
        Ok(reading) => return (reading, "power_now"),
        Err(reading) => reading,
    };
    let product = match (integer(current_now), integer(voltage_now)) {
        (Ok(current), Ok(voltage)) => return (classify(current.unsigned_abs() as f64 * voltage.unsigned_abs() as f64 / 1e12, &WATTS), "current_now*voltage_now"),
        (Err(reading), _) | (_, Err(reading)) => reading,
    };
    // Report why power_now failed unless the battery simply has no such file.
    if direct == Reading::Absent { (product, "current_now*voltage_now") } else { (direct, "power_now") }
}

fn supply_source(supply: &Supply) -> String {
    format!("sysfs:power_supply/{}/{}", supply.name, supply.method)
}

/// The machine's batteries (peripherals are left out), and whether any other
/// supply (mains, USB, wireless) reports that it is online.
fn supplies(root: &Path) -> (Vec<Supply>, Option<bool>) {
    let (mut batteries, mut online) = (Vec::new(), None);
    for (name, folder) in entries(&root.join("class/power_supply"), |_| true, MAX_ENTRIES) {
        // A mouse's or headset's battery is in the device's own scope.
        if file_text(&folder.join("scope")).as_deref() == Some("Device") { continue; }
        if file_text(&folder.join("type")).as_deref() != Some("Battery") {
            match integer(&read_raw(&folder.join("online"))) {
                Ok(0) => online = Some(online.unwrap_or(false)),
                Ok(_) => online = Some(true),
                Err(_) => (),
            }
            continue;
        }
        let (power, method) = if integer(&read_raw(&folder.join("present"))) == Ok(0) {
            (Reading::Absent, "present")
        } else {
            supply_power(&read_raw(&folder.join("power_now")), &read_raw(&folder.join("current_now")), &read_raw(&folder.join("voltage_now")))
        };
        batteries.push(Supply { name, status: status(&read_raw(&folder.join("status"))), power, method });
    }
    (batteries, online)
}

// ---- temperatures ---------------------------------------------------------------

#[derive(Clone, Debug, PartialEq)]
struct Temperature { source: String, row: Value, reading: Reading }

fn thermal_zones(root: &Path) -> Vec<Temperature> {
    entries(&root.join("class/thermal"), |name| numbered(name, "thermal_zone"), MAX_ENTRIES).into_iter().map(|(name, folder)| {
        let row = json!({"zone": name, "type": file_text(&folder.join("type"))});
        Temperature { source: format!("sysfs:thermal/{name}/temp"), row, reading: scaled(&read_raw(&folder.join("temp")), 0.001, &CELSIUS) }
    }).collect()
}

/// `temp3` for `temp3_input`.
fn hwmon_sensor(file: &str) -> Option<&str> {
    file.strip_suffix("_input").filter(|sensor| numbered(sensor, "temp"))
}

fn hwmon(root: &Path) -> Vec<Temperature> {
    let mut found = Vec::new();
    for (chip, folder) in entries(&root.join("class/hwmon"), |name| numbered(name, "hwmon"), MAX_ENTRIES) {
        let name = file_text(&folder.join("name"));
        for (file, path) in entries(&folder, |file| hwmon_sensor(file).is_some(), MAX_TEMPERATURES) {
            let Some(sensor) = hwmon_sensor(&file) else { continue };
            let row = json!({"chip": chip, "name": name, "sensor": sensor, "label": file_text(&folder.join(format!("{sensor}_label")))});
            found.push(Temperature { source: format!("sysfs:hwmon/{chip}/{file}"), row, reading: scaled(&read_raw(&path), 0.001, &CELSIUS) });
        }
    }
    found
}

fn temperatures(root: &Path) -> Vec<Temperature> {
    let mut found = thermal_zones(root);
    found.extend(hwmon(root));
    found
}

// ---- RAPL -----------------------------------------------------------------------

/// One powercap zone's cumulative energy counter and its wrap range, in µJ.
#[derive(Clone, Debug, PartialEq)]
struct Rapl { zone: String, name: Option<String>, counter: Result<u64, Reading>, range: Result<u64, Reading> }

fn counter(raw: &Raw) -> Result<u64, Reading> {
    integer(raw).and_then(|value| u64::try_from(value).map_err(|_| Reading::Unreadable("range")))
}

/// intel-rapl:0, intel-rapl:0:1, intel-rapl-mmio:0; not the control type folder.
fn rapl_zone(name: &str) -> bool {
    name.starts_with("intel-rapl") && name.contains(':')
}

fn rapl(root: &Path) -> Vec<Rapl> {
    entries(&root.join("class/powercap"), rapl_zone, MAX_ENTRIES).into_iter().map(|(zone, folder)| Rapl {
        name: file_text(&folder.join("name")),
        counter: counter(&read_raw(&folder.join("energy_uj"))),
        range: counter(&read_raw(&folder.join("max_energy_range_uj"))),
        zone,
    }).collect()
}

fn joules(counter: &Result<u64, Reading>) -> Reading {
    counter.clone().map_or_else(|reading| reading, |microjoules| classify(microjoules as f64 / 1e6, &JOULES))
}

/// Energy used between two reads of one counter, across at most one wrap.
fn rapl_delta(before: u64, after: u64, range: Option<u64>) -> Option<u64> {
    if after >= before { return Some(after - before); }
    let range = range.filter(|range| *range >= before)?;
    (range - before).checked_add(after)
}

// ---- UPower ---------------------------------------------------------------------

/// The UPower Device properties used here; Err says why one is missing.
#[derive(Clone, Debug, PartialEq)]
struct UpBattery {
    kind: Result<u32, Reading>, supply: Result<bool, Reading>, present: Result<bool, Reading>,
    native: Result<String, Reading>, state: Result<u32, Reading>, rate: Result<f64, Reading>,
    energy: Result<f64, Reading>, full: Result<f64, Reading>, empty: Result<i64, Reading>, filled: Result<i64, Reading>,
}

fn take<T: TryFrom<OwnedValue>>(fields: &mut Properties, key: &str) -> Result<T, Reading> {
    let value = fields.remove(key).ok_or(Reading::Absent)?;
    T::try_from(value).map_err(|_| Reading::Unreadable("format"))
}

impl UpBattery {
    fn read(mut fields: Properties) -> Self {
        UpBattery {
            kind: take(&mut fields, "Type"), supply: take(&mut fields, "PowerSupply"), present: take(&mut fields, "IsPresent"),
            native: take(&mut fields, "NativePath"), state: take(&mut fields, "State"), rate: take(&mut fields, "EnergyRate"),
            energy: take(&mut fields, "Energy"), full: take(&mut fields, "EnergyFull"),
            empty: take(&mut fields, "TimeToEmpty"), filled: take(&mut fields, "TimeToFull"),
        }
    }
}

fn upower_state(state: u32) -> &'static str {
    match state {
        1 => "charging", 2 => "discharging", 3 => "empty", 4 => "full",
        5 => "pending-charge", 6 => "pending-discharge", _ => "unknown",
    }
}

fn float_reading(field: &Result<f64, Reading>, range: &RangeInclusive<f64>) -> Reading {
    field.clone().map_or_else(|reading| reading, |value| classify(value, range))
}

/// UPower reports 0 seconds when it has no estimate.
fn estimate(field: &Result<i64, Reading>) -> Reading {
    match field {
        Ok(0) => Reading::Unknown("no-estimate"),
        Ok(seconds) => classify(*seconds as f64, &ESTIMATE),
        Err(reading) => reading.clone(),
    }
}

/// A row for one of the machine's own batteries; None for any other device.
fn upower_battery(battery: &UpBattery) -> Option<Value> {
    // Type 2 is a battery; PowerSupply tells the machine's own from a peripheral's.
    if battery.kind != Ok(2) || battery.supply != Ok(true) { return None; }
    // NativePath is usually BAT0, sometimes a whole sysfs path.
    let name = battery.native.as_deref().ok().and_then(|path| text(path.rsplit('/').next().unwrap_or(path)));
    let source = format!("upower:{}", name.as_deref().unwrap_or("battery"));
    let present = battery.present.as_ref().ok().copied();
    let [rate, energy, full, empty, filled] = if present == Some(false) {
        [Reading::Absent, Reading::Absent, Reading::Absent, Reading::Absent, Reading::Absent]
    } else {
        [float_reading(&battery.rate, &WATTS), float_reading(&battery.energy, &WATT_HOURS), float_reading(&battery.full, &WATT_HOURS),
         estimate(&battery.empty), estimate(&battery.filled)]
    };
    Some(json!({
        "name": name, "present": present, "state": battery.state.as_ref().ok().map(|state| upower_state(*state)),
        "energyRate": reading_json(&rate, "W", &format!("{source}/EnergyRate"), 3),
        "energy": reading_json(&energy, "Wh", &format!("{source}/Energy"), 3),
        "energyFull": reading_json(&full, "Wh", &format!("{source}/EnergyFull"), 3),
        "timeToEmpty": reading_json(&empty, "s", &format!("{source}/TimeToEmpty"), 0),
        "timeToFull": reading_json(&filled, "s", &format!("{source}/TimeToFull"), 0),
    }))
}

/// UPower's view of the machine's batteries. UPower is not started just to look.
fn upower() -> Value {
    let read = on_bus(Duration::from_secs(4), async {
        let conn = Connection::system().await?;
        let Some(owner) = unique_owner(&conn, POWER).await? else { return Ok(None) };
        let up = Proxy::new(&conn, owner.as_str(), POWER_PATH, POWER).await?;
        let paths: Vec<OwnedObjectPath> = up.call("EnumerateDevices", &()).await?;
        let mut batteries = Vec::new();
        for path in paths.iter().take(MAX_ENTRIES) {
            let device = Proxy::new(&conn, owner.as_str(), path.as_str(), "org.freedesktop.DBus.Properties").await?;
            // A device that left between the two calls is skipped.
            let Ok(fields) = device.call::<_, _, Properties>("GetAll", &(DEVICE,)).await else { continue };
            batteries.extend(upower_battery(&UpBattery::read(fields)));
        }
        Ok(Some(batteries))
    });
    match read {
        None => json!({"state": "unreadable", "batteries": []}),
        Some(None) => json!({"state": "absent", "batteries": []}),
        Some(Some(batteries)) => json!({"state": "ok", "batteries": batteries}),
    }
}

// ---- power-sensors --------------------------------------------------------------

fn temperature_rows(found: Vec<Temperature>) -> Vec<Value> {
    found.into_iter().map(|temperature| {
        let mut row = temperature.row;
        row["temperature"] = reading_json(&temperature.reading, "°C", &temperature.source, 3);
        row
    }).collect()
}

fn sysfs_sensors(root: &Path) -> Value {
    let (batteries, online) = supplies(root);
    let batteries: Vec<Value> = batteries.iter().map(|supply| json!({
        "name": supply.name, "status": supply.status, "power": reading_json(&supply.power, "W", &supply_source(supply), 3),
    })).collect();
    let rapl: Vec<Value> = rapl(root).iter().map(|zone| {
        let source = format!("sysfs:powercap/{}", zone.zone);
        json!({"zone": zone.zone, "name": zone.name,
               "energy": reading_json(&joules(&zone.counter), "J", &format!("{source}/energy_uj"), 6),
               "maxEnergyRange": reading_json(&joules(&zone.range), "J", &format!("{source}/max_energy_range_uj"), 6)})
    }).collect();
    json!({"powerSupplies": batteries, "lineOnline": online, "thermalZones": temperature_rows(thermal_zones(root)),
           "hwmon": temperature_rows(hwmon(root)), "rapl": rapl})
}

pub(super) fn sensors() -> Value {
    let mut value = sysfs_sensors(Path::new(SYS));
    value["upower"] = upower();
    value
}

// ---- power-sample ---------------------------------------------------------------

/// Everything read at one moment, with the monotonic and boot-time clocks.
struct Snapshot { at: Duration, boot: Duration, batteries: Vec<Supply>, temperatures: Vec<Temperature>, rapl: Vec<Rapl> }

fn snapshot(root: &Path, (at, boot): (Duration, Duration)) -> Snapshot {
    Snapshot { at, boot, batteries: supplies(root).0, temperatures: temperatures(root), rapl: rapl(root) }
}

/// The mean of the discharging batteries' summed power, and how many reads it covers.
fn discharge(snapshots: &[Snapshot]) -> (Reading, usize) {
    let (mut total, mut counted, mut failure, mut seen) = (0.0, 0, None, false);
    for snapshot in snapshots {
        seen |= !snapshot.batteries.is_empty();
        let discharging: Vec<&Supply> = snapshot.batteries.iter().filter(|supply| supply.status == Some("discharging")).collect();
        if discharging.is_empty() { continue; }
        match discharging.iter().map(|supply| supply.power.number().ok_or(&supply.power)).sum::<Result<f64, &Reading>>() {
            Ok(watts) => { total += watts; counted += 1; }
            Err(reading) => { failure.get_or_insert_with(|| reading.clone()); }
        }
    }
    let reading = match (counted, failure) {
        (0, Some(reading)) => reading,
        (0, None) if seen => Reading::Unknown("not-discharging"),
        (0, None) => Reading::Absent,
        (counted, _) => classify(total / counted as f64, &WATTS),
    };
    (reading, counted)
}

/// Mean power of one zone over the whole sample.
fn rapl_power(zone: &str, snapshots: &[Snapshot], elapsed: Duration) -> Reading {
    let mut used = 0u64;
    let mut previous: Option<u64> = None;
    for snapshot in snapshots {
        let Some(found) = snapshot.rapl.iter().find(|item| item.zone == zone) else { return Reading::Absent };
        let now = match &found.counter { Ok(now) => *now, Err(reading) => return reading.clone() };
        if let Some(before) = previous {
            let Some(delta) = rapl_delta(before, now, found.range.as_ref().ok().copied()) else { return Reading::Unreadable("wrapped") };
            used = used.saturating_add(delta);
        }
        previous = Some(now);
    }
    // µJ per µs is watts.
    classify(used as f64 / elapsed.as_micros().max(1) as f64, &WATTS)
}

/// The highest temperature seen by any sensor, and where.
fn hottest(snapshots: &[Snapshot]) -> (Reading, String) {
    let mut best: Option<(f64, &str)> = None;
    let mut failure: Option<(&Reading, &str)> = None;
    for temperature in snapshots.iter().flat_map(|snapshot| &snapshot.temperatures) {
        match temperature.reading.number() {
            Some(value) if best.map_or(true, |(top, _)| value > top) => best = Some((value, temperature.source.as_str())),
            Some(_) => (),
            None => { failure.get_or_insert((&temperature.reading, temperature.source.as_str())); }
        }
    }
    match (best, failure) {
        (Some((value, source)), _) => (classify(value, &CELSIUS), source.to_owned()),
        (None, Some((reading, source))) => (reading.clone(), source.to_owned()),
        (None, None) => (Reading::Absent, "sysfs:thermal,hwmon".to_owned()),
    }
}

fn summarize(seconds: u32, snapshots: &[Snapshot]) -> Reply<Value> {
    let (Some(first), Some(last)) = (snapshots.first(), snapshots.last()) else { return Err(SECONDS) };
    let elapsed = last.at.saturating_sub(first.at);
    // Monotonic time stops in suspend and boot time does not.
    if last.boot.saturating_sub(first.boot).saturating_sub(elapsed) > Duration::from_secs(1) { return Err(INTERRUPTED); }
    let (battery, discharging) = discharge(snapshots);
    let rapl: Vec<Value> = first.rapl.iter().map(|zone| json!({
        "zone": zone.zone, "name": zone.name,
        "averagePower": reading_json(&rapl_power(&zone.zone, snapshots, elapsed), "W", &format!("sysfs:powercap/{}/energy_uj", zone.zone), 3),
    })).collect();
    let (hottest, source) = hottest(snapshots);
    Ok(json!({
        "seconds": seconds, "elapsedSeconds": round(elapsed.as_secs_f64(), 3), "samples": snapshots.len(),
        "batteryDischarge": reading_json(&battery, "W", "sysfs:power_supply", 3), "dischargingSamples": discharging,
        "rapl": rapl, "maxTemperature": reading_json(&hottest, "°C", &source, 3),
    }))
}

/// One read now and one after each further second; `tick` waits for the step
/// and returns both clocks.
fn sample_tree(root: &Path, seconds: u32, mut tick: impl FnMut(u32) -> (Duration, Duration)) -> Reply<Value> {
    let snapshots: Vec<Snapshot> = (0..=seconds).map(|step| snapshot(root, tick(step))).collect();
    summarize(seconds, &snapshots)
}

/// 1 to 60, in plain digits.
fn sample_seconds(text: &str) -> Option<u32> {
    if !(1..=2).contains(&text.len()) || !text.bytes().all(|b| b.is_ascii_digit()) { return None; }
    text.parse().ok().filter(|seconds| (1..=60).contains(seconds))
}

pub(super) fn sample(seconds: Option<&str>) -> Reply<Value> {
    let seconds = match seconds { None => DEFAULT_SECONDS, Some(text) => sample_seconds(text).ok_or(SECONDS)? };
    let start = Instant::now();
    sample_tree(Path::new(SYS), seconds, |step| {
        let target = Duration::from_secs(step.into());
        let since = start.elapsed();
        if target > since { thread::sleep(target - since); }
        (start.elapsed(), boottime())
    })
}

#[cfg(test)]
#[path = "power_thermal_tests.rs"]
mod tests;
