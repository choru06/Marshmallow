// SPDX-License-Identifier: MIT
//! One system-bus connection, event-driven device state and typed radio controls.
//! No network scan, secret retrieval, arbitrary method calls or privilege elevation; Bluetooth
//! discovery and pairing live in bt_pairing.rs and only start on an explicit request.
//! Wi-Fi joins pass a secret to NetworkManager once (wifi_join.rs). Hotspot
//! helpers handle their own passphrases separately. Saved VPN profiles can
//! be listed and switched without reading their secrets.
use futures_util::StreamExt;
use serde_json::{json, Value};
use std::{collections::{BTreeMap, HashMap}, fs, io::{self, BufRead, BufReader}, path::Path, time::{Duration, Instant}};
use tokio::sync::mpsc;
use zbus::{Connection, MatchRule, Message, MessageStream, Proxy, message::Type,
           zvariant::{OwnedObjectPath, OwnedValue}};

const NM: &str = "org.freedesktop.NetworkManager";
const NM_PATH: &str = "/org/freedesktop/NetworkManager";
const BLUEZ: &str = "org.bluez";
const POWER: &str = "org.freedesktop.UPower";
const POWER_PATH: &str = "/org/freedesktop/UPower";
const BUS: &str = "org.freedesktop.DBus";
const PPD: &str = "org.freedesktop.UPower.PowerProfiles";
const PPD_PATH: &str = "/org/freedesktop/UPower/PowerProfiles";
const SERVICES: [&str; 4] = [NM, BLUEZ, POWER, PPD];
const POWER_CAPABILITIES: &str = "power-capabilities";
const SESSION_STATUS: &str = "session-services";
const DIAGNOSTIC_SERVICES: [&str; 2] = [POWER_CAPABILITIES, SESSION_STATUS];
#[path = "service_reads.rs"]
mod service_reads;
use service_reads::ServiceReads;
#[path = "service_actions.rs"]
mod service_actions;
use service_actions::ServiceActions;
#[path = "device_status.rs"]
mod device_status;
pub use device_status::run as run_status;
#[path = "storage.rs"]
mod storage;
#[path = "printer_control.rs"]
mod printer_control;
#[path = "disk_health.rs"]
mod disk_health;
#[path = "shell_helpers.rs"]
mod shell_helpers;
pub use shell_helpers::run as run_helper;
#[path = "session_actions.rs"]
mod session_actions;
#[path = "snap_zones.rs"]
mod snap_zones;
#[path = "cam16.rs"]
mod cam16;
#[path = "file_preview.rs"]
mod file_preview;
#[path = "file_search.rs"]
mod file_search;
#[path = "file_backup.rs"]
mod file_backup;
#[path = "recent_files.rs"]
mod recent_files;
#[path = "favorite_folders.rs"]
mod favorite_folders;
#[path = "app_icons.rs"]
mod app_icons;
#[path = "wifi_hotspot.rs"]
mod wifi_hotspot;
#[path = "wifi_nearby.rs"]
mod wifi_nearby;
#[path = "system_updates.rs"]
mod system_updates;
#[path = "system_update_details.rs"]
mod system_update_details;
#[path = "vpn_helpers.rs"]
mod vpn_helpers;
#[path = "wifi_portal.rs"]
mod wifi_portal;
#[path = "wired.rs"]
mod wired;
#[path = "wired_settings.rs"]
mod wired_settings;
#[path = "wired_proxy.rs"]
mod wired_proxy;
#[path = "locale_time.rs"]
mod locale_time;
#[path = "power_thermal.rs"]
mod power_thermal;
#[path = "hotspot.rs"]
mod hotspot;
#[path = "desktop_apps.rs"]
mod desktop_apps;
#[path = "printers.rs"]
mod printers;
#[path = "flatpak.rs"]
mod flatpak;
#[path = "default_apps.rs"]
mod default_apps;
#[path = "session_diagnostics.rs"]
mod session_diagnostics;
#[path = "accounts.rs"]
mod accounts;
#[path = "keyring.rs"]
mod keyring;
#[path = "app_permissions.rs"]
mod app_permissions;
#[path = "media_privacy.rs"]
mod media_privacy;
#[path = "hangul_input.rs"]
mod hangul_input;
const LOGIN: &str = "org.freedesktop.login1";
const LOGIN_PATH: &str = "/org/freedesktop/login1";
const LOGIN_MANAGER: &str = "org.freedesktop.login1.Manager";
const LOGIN_SESSION: &str = "org.freedesktop.login1.Session";
const SESSION_SERVICES: [(&str, &str); 4] = [
    ("notifications", "org.freedesktop.Notifications"),
    ("statusNotifierWatcher", "org.kde.StatusNotifierWatcher"),
    ("impanel", "org.kde.impanel"),
    ("fcitx5", "org.fcitx.Fcitx5"),
];
const DEADLINE: Duration = Duration::from_secs(4);

#[path = "wifi_join.rs"]
mod wifi_join;
#[path = "vpn.rs"]
mod vpn;

const BACKLIGHT: &str = "backlight";
const ACTION_SERVICES: [&str; 4] = [NM, BLUEZ, PPD, BACKLIGHT];
const BACKLIGHT_ROOT: &str = "/sys/class/backlight";

// Linux reports guest time inside user/nice; only the first eight counters
// contribute to the total. Treat counter resets and wraps as a fresh baseline.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct CpuSample { total: u64, idle: u64, counters: [u64; 8], count: usize }

fn parse_cpu(input: &str) -> Option<CpuSample> {
    let mut fields = input.lines().next()?.split_whitespace();
    if fields.next()? != "cpu" { return None; }
    let mut total = 0u64;
    let mut idle = 0u64;
    let mut counters = [0; 8];
    let mut count = 0;
    for (index, counter) in counters.iter_mut().enumerate() {
        let value = match fields.next() {
            Some(field) => field.parse::<u64>().ok()?,
            None if index >= 4 => break,
            None => return None,
        };
        total = total.checked_add(value)?;
        if index == 3 || index == 4 { idle = idle.checked_add(value)?; }
        *counter = value;
        count += 1;
    }
    Some(CpuSample { total, idle, counters, count })
}

fn cpu_percent(previous: CpuSample, current: CpuSample) -> Option<u64> {
    // Even when the sum grows, individual counters may reset (hotplug/iowait).
    if previous.count != current.count || previous.counters.iter().zip(current.counters.iter()).any(|(old, new)| new < old) {
        return None;
    }
    let total = current.total.checked_sub(previous.total)?;
    let idle = current.idle.checked_sub(previous.idle)?;
    if total == 0 || idle > total { return None; }
    Some((((total - idle) as u128 * 100) / total as u128) as u64)
}

fn parse_memory(input: &str) -> Option<(u64, u64, u64)> {
    let (mut total, mut available) = (None, None);
    for line in input.lines() {
        let Some((name, rest)) = line.split_once(':') else { continue; };
        if name != "MemTotal" && name != "MemAvailable" { continue; }
        let mut fields = rest.split_whitespace();
        let value = fields.next()?.parse::<u64>().ok()?;
        if fields.next()? != "kB" || fields.next().is_some() { return None; }
        let target = if name == "MemTotal" { &mut total } else { &mut available };
        if target.replace(value).is_some() { return None; }
    }
    let total = total?;
    let available = available?;
    if total == 0 || available > total { return None; }
    let used = total - available;
    Some((used / 1024, total / 1024, ((used as u128 * 100) / total as u128) as u64))
}

// Linux /proc/uptime includes time suspended, unlike CLOCK_MONOTONIC.
const METRICS_INTERVAL: Duration = Duration::from_secs(5);
const METRICS_MAX_GAP: f64 = 7.5;

fn parse_uptime(input: &str) -> Option<f64> {
    let seconds = input.split_whitespace().next()?.parse::<f64>().ok()?;
    (seconds.is_finite() && seconds >= 0.0).then_some(seconds)
}

// Advance the baseline even when a discontinuity invalidates this interval.
// A failed counter or clock read clears it; RAM remains independent.
fn observe_cpu(previous: &mut Option<(CpuSample, f64)>, current: Option<CpuSample>, now: Option<f64>) -> Option<u64> {
    let next = current.zip(now);
    let old = std::mem::replace(previous, next);
    let ((old_cpu, old_at), (new_cpu, new_at)) = old.zip(next)?;
    let elapsed = new_at - old_at;
    if !(elapsed > 0.0 && elapsed <= METRICS_MAX_GAP) { return None; }
    cpu_percent(old_cpu, new_cpu)
}

fn system_metrics(previous: &mut Option<(CpuSample, f64)>) -> Value {
    let current = (|| {
        let mut line = String::new();
        BufReader::new(fs::File::open("/proc/stat").ok()?).read_line(&mut line).ok()?;
        parse_cpu(&line)
    })();
    let now = fs::read_to_string("/proc/uptime").ok().and_then(|s| parse_uptime(&s));
    let cpu = observe_cpu(previous, current, now);
    let memory = fs::read_to_string("/proc/meminfo").ok().and_then(|s| parse_memory(&s));
    json!({"cpuPercent":cpu, "memPercent":memory.map(|m|m.2),
           "memUsedMb":memory.map(|m|m.0), "memTotalMb":memory.map(|m|m.1)})
}

#[derive(Debug)]
struct Backlight { name: String, max: u32, current: u32 }

fn brightness_percent(current: u32, max: u32) -> Option<u32> {
    if max == 0 { return None; }
    Some(((u64::from(current.min(max)) * 100 + u64::from(max) / 2) / u64::from(max)) as u32)
}
fn brightness_raw(percent: u32, max: u32) -> u32 {
    let raw = ((u64::from(percent.min(100)) * u64::from(max) + 50) / 100) as u32;
    // Rounding must not turn a non-zero request into 0 (panel off) on coarse
    // backlights such as max_brightness=10.
    if percent > 0 && max > 0 { raw.max(1) } else { raw }
}
fn read_backlight(root: &Path) -> Option<Backlight> {
    let mut candidates = Vec::new();
    for entry in fs::read_dir(root).ok()?.flatten() {
        let Some(name) = entry.file_name().to_str().map(str::to_owned) else { continue; };
        if name.is_empty() || !name.bytes().all(|b| b.is_ascii_alphanumeric() || b"_.:-".contains(&b)) { continue; }
        let path = entry.path();
        let read = |name: &str| fs::read_to_string(path.join(name)).ok()?.trim().parse::<u32>().ok();
        let (Some(max), Some(current)) = (read("max_brightness"), read("brightness")) else { continue; };
        if max == 0 { continue; }
        let kind = fs::read_to_string(path.join("type")).unwrap_or_default();
        let rank = match kind.trim() { "firmware" => 0, "platform" => 1, "raw" => 2, _ => 3 };
        candidates.push((rank, name, max, current));
    }
    candidates.sort_unstable();
    candidates.into_iter().next().map(|(_, name, max, current)| Backlight { name, max, current })
}
fn backlight_value_at(root: &Path, control: bool) -> Value {
    let device = read_backlight(root);
    json!({"brightness":device.as_ref().and_then(|d|brightness_percent(d.current,d.max)),
           "brightnessControl":control && device.is_some()})
}
fn backlight_value(control: bool) -> Value {
    backlight_value_at(Path::new(BACKLIGHT_ROOT), control)
}
async fn probe_backlight(root: &Path, control: impl std::future::Future<Output = bool>) -> Value {
    // On desktops without a usable backlight, do not touch the system bus.
    if read_backlight(root).is_none() {
        return json!({"brightness":null,"brightnessControl":false});
    }
    let control = control.await;
    // A device or its brightness may have changed while awaiting logind.
    backlight_value_at(root, control)
}
async fn backlight_action(conn: &Connection, req: &RadioRequest, invalidated: &std::cell::Cell<bool>) -> (Option<Value>, &'static str) {
    let result = tokio::time::timeout_at(tokio::time::Instant::from_std(req.expires), async {
        let owner = unique_owner(conn, LOGIN).await.map_err(|_| "unavailable")?.ok_or("unavailable")?;
        if invalidated.get() { return Err("unavailable"); }
        let device = read_backlight(Path::new(BACKLIGHT_ROOT)).ok_or("target-unavailable")?;
        let raw = brightness_raw(req.level.ok_or("invalid-action")?, device.max);
        if device.current != raw {
            let proxy = Proxy::new(conn, owner.as_str(), "/org/freedesktop/login1/session/self", "org.freedesktop.login1.Session").await.map_err(|_| "unavailable")?;
            if req.expires <= Instant::now() { return Err("expired"); }
            if invalidated.get() { return Err("unavailable"); }
            let result: zbus::Result<()> = proxy.call("SetBrightness", &("backlight", device.name.as_str(), raw)).await;
            if result.is_err() { return Err("rejected"); }
        }
        if unique_owner(conn, LOGIN).await.map_err(|_| "unavailable")?.as_deref() != Some(owner.as_str()) { return Err("unavailable"); }
        let updated = read_backlight(Path::new(BACKLIGHT_ROOT)).ok_or("unconfirmed")?;
        if updated.name != device.name || updated.max != device.max || updated.current != raw { return Err("unconfirmed"); }
        Ok(())
    }).await;
    let error = match result { Ok(Ok(())) => "", Ok(Err(e)) => e, Err(_) => "unconfirmed" };
    (Some(backlight_value(!matches!(error, "unavailable" | "expired"))), error)
}

fn label(service: &str) -> &str {
    match service { NM => "network", BLUEZ => "bluetooth", POWER => "power", PPD => "power-profiles", BACKLIGHT => "backlight", _ => "unknown" }
}

pub(crate) async fn unique_owner(conn: &Connection, service: &str) -> zbus::Result<Option<String>> {
    let proxy = Proxy::new(conn, BUS, "/org/freedesktop/DBus", BUS).await?;
    // GetNameOwner itself reports absence. A preceding NameHasOwner adds
    // a round trip for every live service and creates an ownership race.
    let owner: String = match proxy.call("GetNameOwner", &(service,)).await {
        Ok(owner) => owner,
        Err(zbus::Error::MethodError(name, _, _))
            if name.as_str() == "org.freedesktop.DBus.Error.NameHasNoOwner" => return Ok(None),
        Err(error) => return Err(error),
    };
    // Never address a well-known activatable name after an ownership race.
    if !owner.starts_with(':') {return Err(zbus::Error::Failure("expected unique bus owner".into()));}
    Ok(Some(owner))
}

fn wifi_state(hardware: bool, states: &[u32]) -> &'static str {
    if !hardware { "blocked" }
    else if states.contains(&100) { "connected" }
    else if states.iter().any(|state| (40..=90).contains(state)) { "connecting" }
    else { "disconnected" }
}

fn connectivity(value: Option<u32>) -> &'static str {
    match value { Some(4) => "full", Some(2) => "portal", Some(3) => "limited", Some(1) => "none", _ => "unknown" }
}

const NETWORK_DEVICE_READS: usize = 8;

async fn network(conn: &Connection, owner: &str) -> zbus::Result<Value> {
    network_with_limit(conn, owner, NETWORK_DEVICE_READS).await
}

async fn network_with_limit(conn: &Connection, owner: &str, limit: usize) -> zbus::Result<Value> {
    let nm = Proxy::new(conn, owner, NM_PATH, NM).await?;
    let enabled: bool = nm.get_property("WirelessEnabled").await?;
    let hardware: bool = nm.get_property("WirelessHardwareEnabled").await?;
    let devices: Vec<OwnedObjectPath> = nm.call("GetDevices", &()).await?;
    let mut present = false;
    let mut name = String::new();
    let mut states = Vec::new();
    // Read only a bounded window of independent device observations.
    // buffered (not buffer_unordered) preserves GetDevices ordering and
    // therefore the existing first-connected Wi-Fi selection.
    let reads = futures_util::stream::iter(devices.iter().take(128).map(|path| async move {
        let device = Proxy::new(conn, owner, path.as_str(), "org.freedesktop.NetworkManager.Device").await?;
        if device.get_property::<u32>("DeviceType").await? != 2 {
            return Ok::<_, zbus::Error>(None);
        }
        let state: u32 = device.get_property("State").await?;
        Ok(Some((device, state)))
    })).buffered(limit);
    futures_util::pin_mut!(reads);
    while let Some(result) = reads.next().await {
        let Some((device, state)) = result? else { continue; };
        present = true;
        states.push(state);
        if state == 100 && name.is_empty() {
            let active: OwnedObjectPath = device.get_property("ActiveConnection").await?;
            if active.as_str() != "/" {
                let connection = Proxy::new(conn, owner, active.as_str(), "org.freedesktop.NetworkManager.Connection.Active").await?;
                name = connection.get_property::<String>("Id").await?;
            }
        }
    }
    let state = wifi_state(hardware, &states);
    let connection = if state == "connected" { nm.get_property::<u32>("Connectivity").await.ok() } else { None };
    Ok(json!({"wifi": if present {json!({"enabled":enabled && hardware,"name":name,"blocked":!hardware,"state":state,"connectivity":connectivity(connection)})} else {Value::Null},"radioControl":present,"connectionControl":present,"joinControl":present,"hiddenJoinControl":present,"radioSetting":enabled}))
}

type Properties = HashMap<String, OwnedValue>;

fn boolean(props: &Properties, key: &str) -> Option<bool> {
    props.get(key).and_then(|v| bool::try_from(v).ok())
}

fn string<'a>(props: &'a Properties, key: &str) -> Option<&'a str> {
    props.get(key).and_then(|v| <&str>::try_from(v).ok())
}

pub(crate) fn valid_mac(value: &str) -> bool {
    value.len() == 17 && value.split(':').count() == 6 &&
        value.split(':').all(|part| part.len() == 2 && part.bytes().all(|b| b.is_ascii_hexdigit()))
}

// BlueZ's device-level Battery1 Percentage is a byte; absent/invalid is
// unknown. Component batteries (left/right/case) are not a device aggregate.
fn bluetooth_battery(properties: Option<&Properties>, connected: bool) -> Option<u8> {
    if !connected { return None; }
    properties?.get("Percentage").and_then(|v| u8::try_from(v).ok()).filter(|value| *value <= 100)
}

async fn bluetooth(conn: &Connection, owner: &str) -> zbus::Result<Value> {
    let proxy = Proxy::new(conn, owner, "/", "org.freedesktop.DBus.ObjectManager").await?;
    let objects: zbus::fdo::ManagedObjects = proxy.call("GetManagedObjects", &()).await?;
    let mut adapters = 0;
    let mut powered = false;
    let mut agent_manager = false;
    let mut paired = BTreeMap::new();
    for interfaces in objects.values() {
        for (interface, properties) in interfaces {
            match interface.as_str() {
                "org.bluez.Adapter1" => {
                    adapters += 1;
                    powered |= boolean(properties, "Powered").unwrap_or(false);
                }
                "org.bluez.AgentManager1" => agent_manager = true,
                "org.bluez.Device1" if boolean(properties,"Paired") == Some(true) => {
                    let Some(address) = string(properties,"Address").filter(|s| valid_mac(s)) else {continue};
                    let address = address.to_ascii_uppercase();
                    let name = string(properties,"Alias").filter(|s| !s.is_empty()).unwrap_or(&address);
                    let connected = boolean(properties,"Connected").unwrap_or(false);
                    let mut row = json!({"address":address,"name":name,"connected":connected});
                    // Optional metadata belongs to this exact Device1 object.
                    // An address shared by two adapters is ambiguous: omit it.
                    if !paired.contains_key(&address) {
                        let kind = crate::bt_pairing::device_kind(string(properties, "Icon"));
                        if kind != "other" { row["kind"] = json!(kind); }
                        let battery = interfaces.iter().find(|(i,_)| i.as_str() == "org.bluez.Battery1").map(|(_,p)| p);
                        if let Some(percent) = bluetooth_battery(battery, connected) {
                            row["batteryPercent"] = json!(percent);
                        }
                    }
                    paired.insert(address, row);
                }
                _ => (),
            }
        }
    }
    Ok(json!({"bluetooth":if adapters == 0 {Value::Null} else {json!({"enabled":powered})},
              "btDevices":paired.into_values().collect::<Vec<_>>(),"radioControl":adapters==1,"connectionControl":adapters>0,
              // Discovery and pairing (bt_pairing.rs) need one adapter and an agent manager.
              "pairingControl":adapters==1 && agent_manager}))
}

// UPower Device.State: only publish a state consistent with the observed
// system power source. Zero/negative time means unknown; estimates are optional.
fn battery_details(plugged: bool, state: u32, seconds: Option<i64>) -> Option<(&'static str, Option<i64>)> {
    let label = match (plugged, state) {
        (true, 1) => "charging",
        (false, 2) => "discharging",
        (false, 3) => "empty",
        (true, 4) => "full",
        (true, 5) => "pending-charge",
        (false, 6) => "pending-discharge",
        _ => return None,
    };
    let estimate = if state == 1 || state == 2 {
        seconds.filter(|value| (1..=604_800).contains(value))
    } else { None };
    Some((label, estimate))
}

async fn power(conn: &Connection, owner: &str) -> zbus::Result<Value> {
    let up = Proxy::new(conn, owner, POWER_PATH, POWER).await?;
    let path: OwnedObjectPath = up.call("GetDisplayDevice",&()).await?;
    let dev = Proxy::new(conn, owner, path.as_str(), "org.freedesktop.UPower.Device").await?;
    let on_battery: bool = up.get_property("OnBattery").await?;
    let present: bool = dev.get_property("IsPresent").await?;
    let kind: u32 = dev.get_property("Type").await?;
    let percentage: f64 = dev.get_property("Percentage").await?;
    let battery = if present && kind == 2 && percentage.is_finite() && (0.0..=100.0).contains(&percentage) {
        let plugged = !on_battery;
        let mut value = json!({"present":true,"plugged":plugged,"percent":percentage.round() as u32});
        // Optional telemetry must not invalidate the required percentage. Keep
        // its own short deadline inside the existing service read deadline.
        if let Ok(Some((state, seconds))) = tokio::time::timeout(Duration::from_millis(500), async {
            let state: u32 = dev.get_property("State").await.ok()?;
            let seconds: Option<i64> = match (plugged, state) {
                (true, 1) => dev.get_property("TimeToFull").await.ok(),
                (false, 2) => dev.get_property("TimeToEmpty").await.ok(),
                _ => None,
            };
            battery_details(plugged, state, seconds)
        }).await {
            value["state"] = json!(state);
            if let Some(seconds) = seconds { value["remainingSeconds"] = json!(seconds); }
        }
        value
    } else { Value::Null };
    Ok(json!({"battery":battery}))
}

fn valid_power_profile(value:&str)->bool{
    ["power-saver","balanced","performance"].contains(&value)
}
async fn power_profiles(conn:&Connection,owner:&str)->zbus::Result<Value>{
    let proxy=Proxy::new(conn,owner,PPD_PATH,PPD).await?;
    let active:String=proxy.get_property("ActiveProfile").await?;
    let profiles:Vec<Properties>=proxy.get_property("Profiles").await?;
    let mut supported:Vec<String>=profiles.iter().filter_map(|p|string(p,"Profile"))
        .filter(|name|valid_power_profile(name)).map(str::to_owned).collect();
    supported.sort();supported.dedup();
    if !supported.contains(&active){return Err(zbus::Error::Failure("invalid power profile".into()));}
    Ok(json!({"powerProfile":active,"powerProfiles":supported,"profileControl":true}))
}

// logind returns "challenge" when authorization may be requested interactively.
fn capability(value: Option<&str>) -> bool {
    // The action path deliberately disallows interactive authorization.
    value == Some("yes")
}

// These two replies describe an otherwise available action. An explanation
// may be offered, but never add it to the list of executable actions.
fn inhibited(value: Option<&str>) -> bool {
    matches!(value, Some("inhibited" | "inhibitor-blocked"))
}

fn add_session_blocked(value: &mut Value, reboot: Option<&str>, power_off: Option<&str>) {
    let blocked: Vec<_> = [("reboot", reboot), ("poweroff", power_off)].into_iter()
        .filter_map(|(action, reply)| inhibited(reply).then_some(action)).collect();
    if !blocked.is_empty() { value["sessionBlocked"] = json!(blocked); }
}

fn normalized_capabilities(verified: bool, suspend: Option<&str>, reboot: Option<&str>, power_off: Option<&str>) -> Value {
    let mut result = json!({"powerCapabilities":{
        "sessionVerified":verified,
        "available":verified && (suspend.is_some() || reboot.is_some() || power_off.is_some()),
        "suspend":verified && capability(suspend),
        "reboot":verified && capability(reboot),
        "powerOff":verified && capability(power_off)
    }});
    if verified { add_session_blocked(&mut result["powerCapabilities"], reboot, power_off); }
    result
}

async fn logind_bool(conn: &Connection, owner: &str, path: &str, interface: &str, property: &str) -> zbus::Result<bool> {
    // Read the property directly, never from a potentially stale proxy cache.
    let proxy = Proxy::new(conn, owner, path, "org.freedesktop.DBus.Properties").await?;
    let value: OwnedValue = proxy.call("Get", &(interface, property)).await?;
    bool::try_from(value).map_err(Into::into)
}

async fn active_local_session(conn: &Connection, owner: &str) -> zbus::Result<Option<OwnedObjectPath>> {
    let manager = Proxy::new(conn, owner, LOGIN_PATH, LOGIN_MANAGER).await?;
    let path: OwnedObjectPath = manager.call("GetSessionByPID", &(std::process::id(),)).await?;
    let Some(id) = path.as_str().strip_prefix("/org/freedesktop/login1/session/") else {return Ok(None);};
    if id.is_empty() || !id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_') || matches!(id, "self" | "auto") {
        return Ok(None);
    }
    let (active, remote, sleeping, shutdown) = tokio::join!(
        logind_bool(conn, owner, path.as_str(), LOGIN_SESSION, "Active"),
        logind_bool(conn, owner, path.as_str(), LOGIN_SESSION, "Remote"),
        logind_bool(conn, owner, LOGIN_PATH, LOGIN_MANAGER, "PreparingForSleep"),
        logind_bool(conn, owner, LOGIN_PATH, LOGIN_MANAGER, "PreparingForShutdown")
    );
    Ok(if active? && !remote? && !sleeping? && !shutdown? { Some(path) } else { None })
}

async fn power_capabilities(conn: &Connection) -> Value {
    let result = tokio::time::timeout(DEADLINE, async {
        let owner = unique_owner(conn, LOGIN).await?.ok_or_else(|| zbus::Error::Failure("logind unavailable".into()))?;
        let Some(session) = active_local_session(conn, &owner).await? else {return Ok::<_, zbus::Error>(None);};
        let proxy = Proxy::new(conn, owner.as_str(), LOGIN_PATH, LOGIN_MANAGER).await?;
        let (suspend, reboot, power_off): (zbus::Result<String>, zbus::Result<String>, zbus::Result<String>) = tokio::join!(
            proxy.call("CanSuspend", &()), proxy.call("CanReboot", &()), proxy.call("CanPowerOff", &()));
        // Permissions are observations, never authority to perform a write.
        if active_local_session(conn, &owner).await?.as_ref() != Some(&session)
            || unique_owner(conn, LOGIN).await?.as_deref() != Some(owner.as_str()) {
            return Ok(None);
        }
        Ok(Some((suspend, reboot, power_off)))
    }).await;
    match result {
        Ok(Ok(Some((s, r, p)))) => normalized_capabilities(true, s.as_deref().ok(), r.as_deref().ok(), p.as_deref().ok()),
        _ => normalized_capabilities(false, None, None, None),
    }
}

fn relevant_logind(message: &Message) -> bool {
    let header = message.header();
    let interface = header.interface().map(|i| i.as_str()).unwrap_or("");
    let member = header.member().map(|m| m.as_str()).unwrap_or("");
    if interface == LOGIN_MANAGER && header.path().map(|p| p.as_str()) == Some(LOGIN_PATH) {
        return matches!(member, "SessionNew" | "SessionRemoved" | "PrepareForSleep" | "PrepareForShutdown");
    }
    if interface != "org.freedesktop.DBus.Properties" || member != "PropertiesChanged" { return false; }
    let Ok((interface, changed, invalidated)) = message.body().deserialize::<(String, Properties, Vec<String>)>() else {return false;};
    let fields: &[&str] = match interface.as_str() {
        LOGIN_SESSION => &["Active", "Remote"],
        LOGIN_MANAGER => &["PreparingForSleep", "PreparingForShutdown"],
        _ => &[],
    };
    fields.iter().any(|field| changed.contains_key(*field) || invalidated.iter().any(|s| s == *field))
}

async fn session_service_status(conn: &Connection) -> zbus::Result<serde_json::Map<String, Value>> {
    let proxy = Proxy::new(conn, BUS, "/org/freedesktop/DBus", BUS).await?;
    // One coherent snapshot instead of four sequential ownership requests.
    // Never publish other bus names, and do not activate any service.
    let names: zbus::Result<Vec<String>> = proxy.call("ListNames", &()).await;
    if let Ok(names) = names {
        return Ok(SESSION_SERVICES.into_iter().map(|(key, name)| {
            let state = if names.iter().any(|owned| owned == name) { "owned" } else { "unowned" };
            (key.into(), json!(state))
        }).collect());
    }
    // A restricted bus may refuse ListNames while allowing specific queries.
    let mut services = serde_json::Map::new();
    for (key, name) in SESSION_SERVICES {
        let owned: zbus::Result<bool> = proxy.call("NameHasOwner", &(name,)).await;
        services.insert(key.into(), json!(match owned { Ok(true) => "owned", Ok(false) => "unowned", Err(_) => "unavailable" }));
    }
    Ok(services)
}

async fn session_services() -> Value {
    let result = tokio::time::timeout(DEADLINE, async {
        let conn = Connection::session().await?;
        session_service_status(&conn).await
    }).await;
    let (available, services) = match result {
        Ok(Ok(services)) => (true, services),
        _ => (false, SESSION_SERVICES.into_iter().map(|(key,_)| (key.into(), json!("unavailable"))).collect()),
    };
    json!({"sessionServices":{"available":available,"services":services}})
}

async fn read_diagnostic(conn: &Connection, service: &str, metrics: Value) -> Value {
    if service == POWER_CAPABILITIES {
        power_capabilities(conn).await
    } else {
        let mut session = session_services().await;
        // Preserve the nested metrics field for older shell versions.
        session["sessionServices"]["systemMetrics"] = metrics;
        session
    }
}

fn diagnostic_record(service: &str, value: Value) -> Value {
    json!({"version":1,"kind":"device","service":service,"ok":true,"value":value})
}

#[derive(Debug)]
enum Reading { Absent, Failed, Ready(Value) }

async fn read_service(conn: &Connection, service: &str) -> Reading {
    let read = tokio::time::timeout(DEADLINE, async {
        let Some(owner) = unique_owner(conn,service).await? else {return Ok::<_, zbus::Error>(Reading::Absent);};
        let value = match service {
            NM => {
                let mut value = network(conn,&owner).await?;
                vpn::attach(conn,&owner,&mut value).await;
                value
            }
            BLUEZ => bluetooth(conn,&owner).await?,
            POWER => power(conn,&owner).await?,
            PPD => power_profiles(conn,&owner).await?,
            _ => return Ok(Reading::Failed),
        };
        // The original service may have disappeared while answering queries.
        if unique_owner(conn,service).await?.as_deref() != Some(owner.as_str()) {
            return Ok(Reading::Failed);
        }
        Ok(Reading::Ready(value))
    }).await;
    match read {Ok(Ok(v))=>v, _=>Reading::Failed}
}

#[derive(Default)]
struct Recovery {
    failures: u32,
    next: Option<tokio::time::Instant>,
}
impl Recovery {
    fn observe(&mut self, result: Reading, now: tokio::time::Instant) -> Option<Value> {
        match result {
            Reading::Ready(value) => {self.failures=0;self.next=None;Some(value)}
            Reading::Absent => {self.failures=0;self.next=None;None}
            Reading::Failed => {
                let seconds=(2u64 << self.failures.min(4)).min(30);
                self.failures=self.failures.saturating_add(1);
                self.next=Some(now+Duration::from_secs(seconds));None
            }
        }
    }
}

fn record(service: &str, value: Option<Value>) -> Value {
    json!({"version":1,"kind":"device","service":label(service),"ok":value.is_some(),"value":value,"parallelActions":true})
}

// Typed device requests; paths and methods are resolved from current service state.
// Not Clone: a join request owns a passphrase that must exist only once.
#[derive(Debug)]
pub struct RadioRequest {
    id: u64,
    service: &'static str,
    enabled: bool,
    target: Option<String>,
    expires: Instant,
    level: Option<u32>,
    join: Option<wifi_join::JoinTarget>,
    // A saved VPN/WireGuard profile, addressed by UUID in `target`.
    vpn: bool,
}

// The shell may submit one request per independent service before the
// worker is scheduled. Keep the ingress bounded without dropping that burst.
pub fn radio_channel() -> (mpsc::Sender<RadioRequest>, mpsc::Receiver<RadioRequest>) {
    mpsc::channel(ACTION_SERVICES.len())
}

impl RadioRequest {
    pub fn parse(v: &Value) -> Option<Self> {
        if v["version"] != 1 || v["kind"] != "device-action" || v.as_object()?.len()!=5 {return None;}
        let id=v["requestId"].as_u64().filter(|n|(1..=2_147_483_647).contains(n))?;
        if v["verb"] == "brightness" {
            let level = v["setting"].as_u64().filter(|n| *n <= 100)? as u32;
            return Some(Self{id,service:BACKLIGHT,enabled:true,target:None,expires:Instant::now()+Duration::from_secs(8),level:Some(level),join:None,vpn:false});
        }
        if v["verb"] == "wifi-join-secure" || v["verb"] == "wifi-join-hidden" {
            let join = if v["verb"] == "wifi-join-secure" { wifi_join::JoinTarget::parse(&v["setting"])? }
                else { wifi_join::JoinTarget::parse_hidden(&v["setting"])? };
            return Some(Self{id,service:NM,enabled:true,target:Some(join.name.clone()),
                expires:Instant::now()+wifi_join::JOIN_TIMEOUT,level:None,join:Some(join),vpn:false});
        }
        if v["verb"] == "vpn-connect" || v["verb"] == "vpn-disconnect" {
            let uuid = v["setting"].as_str().filter(|uuid| vpn::valid_uuid(uuid))?.to_ascii_lowercase();
            let enabled = v["verb"] == "vpn-connect";
            let limit = if enabled { vpn::CONNECT_TIMEOUT } else { vpn::DISCONNECT_TIMEOUT };
            return Some(Self{id,service:NM,enabled,target:Some(uuid),
                expires:Instant::now()+limit+vpn::REFRESH_RESERVE,level:None,join:None,vpn:true});
        }
        let setting=v["setting"].as_str()?;
        let (service,enabled,target)=match v["verb"].as_str()?{
            "wifi"|"bluetooth" => (if v["verb"]=="wifi"{NM}else{BLUEZ},match setting{"on"=>true,"off"=>false,_=>return None},None),
            "wifi-connect" if valid_profile_name(setting)=>(NM,true,Some(setting.to_owned())),
            "power-profile" if valid_power_profile(setting)=>(PPD,true,Some(setting.to_owned())),
            "bt-connect"|"bt-disconnect" if valid_mac(setting)=>(BLUEZ,v["verb"]=="bt-connect",Some(setting.to_ascii_uppercase())),
            _=>return None
        };
        let timeout=if target.is_some(){25}else{8};
        Some(Self{id,service,enabled,target,expires:Instant::now()+Duration::from_secs(timeout),level:None,join:None,vpn:false})
    }
    pub fn reply(&self, ok: bool, error: &str, value: Option<&Value>) -> Value {
        let mut reply = json!({"version":1,"kind":"device-action","requestId":self.id,
               "service":label(self.service),"ok":ok,"error":error,"value":value});
        if ok && self.service == NM && self.join.is_none() && !self.vpn {
            if let Some(name) = &self.target {
                reply["confirmedProfile"] = json!(name);
            }
        }
        reply
    }
}

pub fn invalid_radio(v:&Value)->Value{
    json!({"version":1,"kind":"device-action","requestId":v["requestId"].as_u64(),
           "service":match v["verb"].as_str(){Some("wifi"|"wifi-connect"|"wifi-join-secure"|"wifi-join-hidden"|"vpn-connect"|"vpn-disconnect")=>"network",Some("bluetooth"|"bt-connect"|"bt-disconnect")=>"bluetooth",Some("power-profile")=>"power-profiles",Some("brightness")=>"backlight",_=>"unknown"},
           "ok":false,"error":"invalid-action","value":null})
}

fn matches_radio(service:&str,value:&Value,enabled:bool)->bool{
    let key=if service==NM{"wifi"}else{"bluetooth"};
    value["radioControl"]==true && value[key]["enabled"].as_bool()==Some(enabled)
        && (service!=NM || value["radioSetting"].as_bool()==Some(enabled))
        && !(enabled && value[key]["blocked"].as_bool()==Some(true))
}

fn valid_profile_name(name:&str)->bool{
    !name.is_empty()&&name.chars().count()<=256&&!name.chars().any(char::is_control)
}
const SETTINGS:&str="org.freedesktop.NetworkManager.Settings";
const SETTINGS_PATH:&str="/org/freedesktop/NetworkManager/Settings";
type Settings=HashMap<String,Properties>;

async fn saved_wifi_path(conn:&Connection,owner:&str,name:&str)->Result<OwnedObjectPath,&'static str>{
    let proxy=Proxy::new(conn,owner,SETTINGS_PATH,SETTINGS).await.map_err(|_|"unavailable")?;
    let paths:Vec<OwnedObjectPath>=proxy.call("ListConnections",&()).await.map_err(|_|"unavailable")?;
    if paths.len()>512{return Err("unavailable");}
    // Keep the existing 512-profile cap and error/duplicate precedence.
    // At most eight independent read-only calls are in flight; buffered
    // yields in path order and drops outstanding reads when lookup ends.
    let reads = futures_util::stream::iter(paths).map(|path| async move {
        let data: Settings = {
            let profile = Proxy::new(conn, owner, path.as_str(),
                "org.freedesktop.NetworkManager.Settings.Connection").await.map_err(|_| "unavailable")?;
            // GetSettings excludes secrets; never use GetSecrets or export settings.
            profile.call("GetSettings", &()).await.map_err(|_| "unavailable")?
        };
        Ok::<_, &'static str>((path, data))
    }).buffered(8);
    futures_util::pin_mut!(reads);
    let mut found=None;
    while let Some(result) = reads.next().await {
        let (path, data) = result?;
        if let Some(props)=data.get("connection"){
            if string(props,"type")==Some("802-11-wireless")&&string(props,"id")==Some(name){
                if found.is_some(){return Err("ambiguous-target");}
                found=Some(path);
            }
        }
    }
    found.ok_or("target-unavailable")
}

async fn profile_active(conn:&Connection,owner:&str,path:&OwnedObjectPath)->Result<bool,&'static str>{
    profile_active_on(conn, owner, path, None).await
}

async fn profile_active_on(conn:&Connection,owner:&str,path:&OwnedObjectPath,expected:Option<&OwnedObjectPath>)->Result<bool,&'static str>{
    let nm=Proxy::new(conn,owner,NM_PATH,NM).await.map_err(|_|"unavailable")?;
    let active:Vec<OwnedObjectPath>=nm.get_property("ActiveConnections").await.map_err(|_|"unavailable")?;
    for active_path in active.iter().take(128){
        if expected.is_some_and(|p| p != active_path) { continue; }
        let p=Proxy::new(conn,owner,active_path.as_str(),"org.freedesktop.NetworkManager.Connection.Active").await.map_err(|_|"unavailable")?;
        let connection:OwnedObjectPath=p.get_property("Connection").await.map_err(|_|"unavailable")?;
        let state:u32=p.get_property("State").await.map_err(|_|"unavailable")?;
        if &connection==path&&state==2{return Ok(true);}
    }
    Ok(false)
}

async fn wifi_connect(conn:&Connection,req:&RadioRequest,owner:&str,target:&str)->Result<OwnedObjectPath,&'static str>{
    let current=network(conn,owner).await.map_err(|_|"unavailable")?;
    if current["wifi"]["enabled"]!=true{return Err("blocked");}
    let path=saved_wifi_path(conn,owner,target).await?;
    if profile_active(conn,owner,&path).await?{return Ok(path);}
    let nm=Proxy::new(conn,owner,NM_PATH,NM).await.map_err(|_|"unavailable")?;
    let any=OwnedObjectPath::try_from("/").map_err(|_|"unavailable")?;
    if req.expires<=Instant::now(){return Err("expired");}
    let active:OwnedObjectPath=nm.call("ActivateConnection",&(&path,&any,&any)).await.map_err(|_|"rejected")?;
    // Subscribe to the returned object on the original unique owner, then
    // read its state. Activation may have finished before subscription.
    let changes = saved_activation_changes(conn, owner, &active).await;
    wait_saved_activation(conn, owner, &path, &active, changes, req.expires).await?;
    Ok(path)
}

const ACTIVE_CONNECTION: &str = "org.freedesktop.NetworkManager.Connection.Active";
const SAVED_ACTIVATION_POLL: Duration = Duration::from_millis(250);

async fn saved_activation_changes(conn: &Connection, owner: &str, active: &OwnedObjectPath) -> Option<MessageStream> {
    let rule = MatchRule::builder().msg_type(Type::Signal).sender(owner).ok()?
        .path(active.as_str()).ok()?.interface(ACTIVE_CONNECTION).ok()?
        .member("StateChanged").ok()?.build();
    // A signal is an optional latency hint. Unsupported or slow registration
    // must not consume the entire activation deadline.
    tokio::time::timeout(Duration::from_millis(100),
        MessageStream::for_match_rule(rule, conn, Some(16))).await.ok()?.ok()
}

async fn wait_saved_activation(conn: &Connection, owner: &str, path: &OwnedObjectPath,
                               active: &OwnedObjectPath, mut changes: Option<MessageStream>,
                               deadline: Instant) -> Result<(), &'static str> {
    let properties = Proxy::new(conn, owner, active.as_str(), "org.freedesktop.DBus.Properties")
        .await.map_err(|_| "unconfirmed")?;
    loop {
        if deadline <= Instant::now() { return Err("unconfirmed"); }
        // StateChanged is not authority and may not be accompanied by
        // PropertiesChanged. Explicit Get never reads a stale proxy cache.
        let state: OwnedValue = properties.call("Get", &(ACTIVE_CONNECTION, "State"))
            .await.map_err(|_| "unconfirmed")?;
        let state = u32::try_from(state).map_err(|_| "unconfirmed")?;
        if state == 2 {
            return if profile_active_on(conn, owner, path, Some(active)).await? { Ok(()) } else { Err("unconfirmed") };
        }
        if state >= 3 || deadline <= Instant::now() { return Err("unconfirmed"); }
        let pause = SAVED_ACTIVATION_POLL.min(deadline.saturating_duration_since(Instant::now()));
        let next_poll = Instant::now() + pause;
        if let Some(stream) = changes.as_mut() {
            // At most one early read for a terminal hint over the lifetime
            // of this activation. Ignore malformed and nonterminal events.
            // A spoofed/stale hint never turns into success or a read storm.
            let hint = tokio::time::timeout(pause, async {
                for _ in 0..16 {
                    match stream.next().await {
                        Some(Ok(message)) => {
                            if let Ok((state, _reason)) = message.body().deserialize::<(u32, u32)>() {
                                if state >= 2 { return true; }
                            }
                        }
                        _ => return false,
                    }
                }
                false
            }).await;
            if let Ok(terminal) = hint {
                changes = None;
                if !terminal { tokio::time::sleep(next_poll.saturating_duration_since(Instant::now())).await; }
            }
        } else {
            tokio::time::sleep(pause).await;
        }
    }
}

async fn bt_connect(conn:&Connection,req:&RadioRequest,owner:&str,target:&str)->Result<(),&'static str>{
    let proxy=Proxy::new(conn,owner,"/","org.freedesktop.DBus.ObjectManager").await.map_err(|_|"unavailable")?;
    let objects:zbus::fdo::ManagedObjects=proxy.call("GetManagedObjects",&()).await.map_err(|_|"unavailable")?;
    let matches:Vec<_>=objects.iter().filter_map(|(path,interfaces)|{
        let props=interfaces.iter().find(|(i,_)|i.as_str()=="org.bluez.Device1")?.1;
        if boolean(props,"Paired")==Some(true)&&string(props,"Address").is_some_and(|a|a.eq_ignore_ascii_case(target)){Some(path)}else{None}
    }).collect();
    if matches.len()!=1{return Err(if matches.is_empty(){"target-unavailable"}else{"ambiguous-target"});}
    let p=Proxy::new(conn,owner,matches[0].as_str(),"org.bluez.Device1").await.map_err(|_|"unavailable")?;
    let connected:bool=p.get_property("Connected").await.map_err(|_|"unavailable")?;
    if connected==req.enabled{return Ok(());}
    if req.expires<=Instant::now(){return Err("expired");}
    let _:()=p.call(if req.enabled{"Connect"}else{"Disconnect"},&()).await.map_err(|_|"rejected")?;
    Ok(())
}

fn matches_request(req:&RadioRequest,value:&Value)->bool{
    match req.target.as_deref(){
        None=>matches_radio(req.service,value,req.enabled),
        Some(uuid) if req.vpn=>vpn::confirmed(value,uuid,req.enabled),
        Some(name) if req.service==NM=>value["wifi"]["enabled"]==true&&value["wifi"]["name"]==name,
        Some(name) if req.service==PPD=>value["powerProfile"]==name,
        Some(address)=>value["btDevices"].as_array().is_some_and(|rows|rows.iter().any(|row|row["address"]==address&&row["connected"].as_bool()==Some(req.enabled)))
    }
}

async fn set_radio(conn:&Connection,req:&RadioRequest,owner:&str)->Result<(),&'static str>{
    if req.expires<=Instant::now(){return Err("expired");}
    if let Some(target)=req.target.as_deref(){
        return match req.service{
            BLUEZ=>bt_connect(conn,req,owner,target).await,
            PPD=>{
                let value=power_profiles(conn,owner).await.map_err(|_|"unavailable")?;
                if !value["powerProfiles"].as_array().is_some_and(|rows|rows.iter().any(|p|p==target)){return Err("target-unavailable");}
                if value["powerProfile"]==target{return Ok(());}
                let proxy=Proxy::new(conn,owner,PPD_PATH,PPD).await.map_err(|_|"unavailable")?;
                if req.expires<=Instant::now(){return Err("expired");}
                proxy.set_property("ActiveProfile",target).await.map_err(|_|"rejected")
            }
            _=>Err("invalid-action")
        };
    }
    if req.service==NM{
        let current=network(conn,owner).await.map_err(|_|"unavailable")?;
        if current["radioControl"]!=true{return Err("unavailable");}
        if req.enabled && current["wifi"]["blocked"]==true{return Err("blocked");}
        if matches_radio(NM,&current,req.enabled){return Ok(());}
        let proxy=Proxy::new(conn,owner,NM_PATH,NM).await.map_err(|_|"unavailable")?;
        if req.expires<=Instant::now(){return Err("expired");}
        proxy.set_property("WirelessEnabled",req.enabled).await.map_err(|_|"rejected")?;
    }else{
        let proxy=Proxy::new(conn,owner,"/","org.freedesktop.DBus.ObjectManager").await.map_err(|_|"unavailable")?;
        let objects:zbus::fdo::ManagedObjects=proxy.call("GetManagedObjects",&()).await.map_err(|_|"unavailable")?;
        let adapters:Vec<_>=objects.iter().filter(|(_,interfaces)|interfaces.keys().any(|i|i.as_str()=="org.bluez.Adapter1")).collect();
        if adapters.len()!=1{return Err("ambiguous-adapter");}
        let path=adapters[0].0;
        let adapter=Proxy::new(conn,owner,path.as_str(),"org.bluez.Adapter1").await.map_err(|_|"unavailable")?;
        let powered:bool=adapter.get_property("Powered").await.map_err(|_|"unavailable")?;
        if powered==req.enabled{return Ok(());}
        if req.expires<=Instant::now(){return Err("expired");}
        adapter.set_property("Powered",req.enabled).await.map_err(|_|"rejected")?;
    }
    Ok(())
}

#[cfg(test)]
async fn radio_action(conn:&Connection,req:&RadioRequest)->(Option<Value>,&'static str){
    radio_action_guarded(conn,req,&std::cell::Cell::new(false)).await
}
async fn radio_action_guarded(conn:&Connection,req:&RadioRequest,invalidated:&std::cell::Cell<bool>)->(Option<Value>,&'static str){
    if req.expires<=Instant::now(){return (None,"expired");}
    let result=tokio::time::timeout_at(tokio::time::Instant::from_std(req.expires),async{
        let owner=unique_owner(conn,req.service).await.map_err(|_|"unavailable")?.ok_or("unavailable")?;
        if invalidated.get(){return Err("unavailable");}
        let write = match (req.service, req.target.as_deref()) {
            (NM, Some(uuid)) if req.vpn => {
                // Keep time for the confirming read below.
                let deadline = req.expires.checked_sub(vpn::REFRESH_RESERVE).unwrap_or_else(Instant::now);
                let done = if req.enabled { vpn::connect(conn,&owner,uuid,deadline).await }
                    else { vpn::disconnect(conn,&owner,uuid,deadline).await };
                done.map(|()| None)
            }
            (NM, Some(name)) => wifi_connect(conn,req,&owner,name).await.map(Some),
            _ => set_radio(conn,req,&owner).await.map(|()| None),
        };
        // Refresh even when Set is rejected: a partial change is possible.
        let mut value=None;
        let mut confirmed = false;
        for attempt in 0..4{
            if unique_owner(conn,req.service).await.map_err(|_|"unavailable")?.as_deref()!=Some(owner.as_str()){
                return Err("unavailable");
            }
            value=match req.service{NM=>network(conn,&owner).await.ok(),PPD=>power_profiles(conn,&owner).await.ok(),_=>bluetooth(conn,&owner).await.ok()};
            if req.vpn { if let Some(v)=value.as_mut() { vpn::attach(conn,&owner,v).await; } }
            confirmed = match (&write, &value) {
                (Ok(Some(path)), Some(v)) => v["wifi"]["enabled"] == true && v["wifi"]["state"] == "connected"
                    && profile_active(conn,&owner,path).await?,
                (Ok(None), Some(v)) => matches_request(req,v),
                _ => false,
            };
            if write.is_err() || confirmed || attempt==3{break;}
            tokio::time::sleep(Duration::from_millis(150)).await;
        }
        // Every network reply replaces the shell's record: keep the VPN rows.
        if req.service==NM && !req.vpn { if let Some(v)=value.as_mut() { vpn::attach(conn,&owner,v).await; } }
        if unique_owner(conn,req.service).await.map_err(|_|"unavailable")?.as_deref()!=Some(owner.as_str()){
            return Err("unavailable");
        }
        let error=match write{
            Err(e)=>e,
            Ok(_) if confirmed=>"",
            Ok(_)=>"unconfirmed"
        };
        Ok((value,error))
    }).await;
    match result {Ok(Ok(v))=>v,Ok(Err(e))=>(None,e),Err(_)=>(None,"unconfirmed")}
}

// Join a scanned network, then report the refreshed state. Unlike
// radio_action, the join keeps its own deadline so that a failed profile is
// always deleted before the request expires.
#[cfg(test)]
async fn join_action(conn:&Connection,req:&RadioRequest)->(Option<Value>,&'static str){
    join_action_guarded(conn,req,&std::cell::Cell::new(false)).await
}
async fn join_action_guarded(conn:&Connection,req:&RadioRequest,invalidated:&std::cell::Cell<bool>)->(Option<Value>,&'static str){
    let Some(target)=req.join.as_ref() else {return (None,"invalid-action");};
    if req.expires<=Instant::now(){return (None,"expired");}
    let owner=match tokio::time::timeout(DEADLINE,unique_owner(conn,NM)).await{
        Ok(Ok(Some(owner)))=>owner,
        _=>return (None,"unavailable"),
    };
    if invalidated.get(){return (None,"unavailable");}
    let deadline=req.expires.checked_sub(wifi_join::CLEANUP_RESERVE).unwrap_or_else(Instant::now);
    let joined=wifi_join::join(conn,&owner,target,deadline).await;
    let refreshed=tokio::time::timeout(DEADLINE,async{
        let mut value=None;
        for attempt in 0..4{
            if unique_owner(conn,NM).await.ok().flatten().as_deref()!=Some(owner.as_str()){return Err("unavailable");}
            value=network(conn,&owner).await.ok();
            if joined.is_err()||value.as_ref().is_some_and(|v|matches_request(req,v))||attempt==3{break;}
            tokio::time::sleep(Duration::from_millis(150)).await;
        }
        Ok(value)
    }).await;
    let mut value=match refreshed{
        Ok(Ok(value))=>value,
        Ok(Err(e))=>return (None,if joined == Err("cleanup-failed") {"cleanup-failed"} else {e}),
        Err(_)=>None
    };
    if let Some(v)=value.as_mut() { vpn::attach(conn,&owner,v).await; }
    let error=match joined{
        Err(e)=>e,
        Ok(()) if value.as_ref().is_some_and(|v|matches_request(req,v))=>"",
        Ok(())=>"unconfirmed",
    };
    (value,error)
}

// Discovery adds many unpaired devices and unrelated profile interfaces.
// The control-center snapshot only includes paired Device1 objects, Adapter1,
// AgentManager1 and the optional device-level Battery1. Unknown/malformed
// observations remain conservative: never suppress a needed refresh.
fn bluetooth_structure(message: &Message, member: &str) -> bool {
    let relevant_interface = |name: &str| matches!(name,
        "org.bluez.Adapter1" | "org.bluez.AgentManager1" | "org.bluez.Device1" | "org.bluez.Battery1");
    match member {
        "InterfacesAdded" => {
            let Ok((_, interfaces)) = message.body().deserialize::<(OwnedObjectPath, HashMap<String, Properties>)>() else { return true; };
            interfaces.iter().any(|(name, props)| relevant_interface(name) &&
                (name != "org.bluez.Device1" || boolean(props, "Paired") != Some(false)))
        }
        "InterfacesRemoved" => {
            let Ok((_, interfaces)) = message.body().deserialize::<(OwnedObjectPath, Vec<String>)>() else { return true; };
            // A removed Device1 could have been paired. Without an authoritative
            // prior path index we deliberately keep that refresh.
            interfaces.iter().any(|name| relevant_interface(name))
        }
        _ => true,
    }
}

fn relevant(service: &str, message: &Message) -> bool {
    let header = message.header();
    let member = header.member().map(|m| m.as_str()).unwrap_or("");
    if ["InterfacesAdded","InterfacesRemoved"].contains(&member) && service == BLUEZ {
        return bluetooth_structure(message, member);
    }
    if ["InterfacesAdded","InterfacesRemoved","DeviceAdded","DeviceRemoved"].contains(&member) {
        return true;
    }
    // A saved profile was added, removed or changed: the VPN list may differ.
    if service == NM {
        let interface = header.interface().map(|i| i.as_str()).unwrap_or("");
        if (interface == SETTINGS && ["NewConnection","ConnectionRemoved"].contains(&member))
            || (interface == "org.freedesktop.NetworkManager.Settings.Connection" && ["Updated","Removed"].contains(&member)) {
            return true;
        }
    }
    if member != "PropertiesChanged" { return false; }
    let Ok((interface, changed, invalidated)) = message.body().deserialize::<(String, Properties, Vec<String>)>() else {return false;};
    let fields: &[&str] = match (service,interface.as_str()) {
        (NM,"org.freedesktop.NetworkManager") => &["WirelessEnabled","WirelessHardwareEnabled","ActiveConnections","Devices","Connectivity"],
        (NM,"org.freedesktop.NetworkManager.Device") => &["State","ActiveConnection"],
        (NM,"org.freedesktop.NetworkManager.Connection.Active") => &["Id","State"],
        (BLUEZ,"org.bluez.Adapter1") => &["Powered"],
        (BLUEZ,"org.bluez.Device1") => &["Alias","Address","Connected","Paired","Icon"],
        (BLUEZ,"org.bluez.Battery1") => &["Percentage"],
        (POWER,"org.freedesktop.UPower") => &["OnBattery"],
        (POWER,"org.freedesktop.UPower.Device") => &["IsPresent","Percentage","Type","State","TimeToEmpty","TimeToFull"],
        (PPD,PPD) => &["ActiveProfile","Profiles"],
        _ => &[],
    };
    fields.iter().any(|field| changed.contains_key(*field) || invalidated.iter().any(|s| s == *field))
}

async fn subscribe(conn: &Connection, service: &str) -> zbus::Result<MessageStream> {
    let rule = MatchRule::builder().msg_type(Type::Signal).sender(service)?.build();
    MessageStream::for_match_rule(rule,conn,Some(128)).await
}

// Match the exact five names at the bus, not every process acquiring and
// releasing a unique name. A noisy unrelated client cannot fill this queue.
async fn owner_stream(conn: &Connection, service: &str) -> zbus::Result<MessageStream> {
    let rule = MatchRule::builder().msg_type(Type::Signal).sender(BUS)?
        .interface(BUS)?.member("NameOwnerChanged")?.arg(0, service)?.build();
    MessageStream::for_match_rule(rule, conn, Some(128)).await
}

async fn owner_streams(conn: &Connection) -> zbus::Result<[MessageStream; 5]> {
    let (nm, bt, power, ppd, login) = tokio::try_join!(
        owner_stream(conn, NM), owner_stream(conn, BLUEZ), owner_stream(conn, POWER),
        owner_stream(conn, PPD), owner_stream(conn, LOGIN))?;
    Ok([nm, bt, power, ppd, login])
}

async fn next_owner(owners: &mut [MessageStream; 5]) -> Option<zbus::Result<Message>> {
    let [nm, bt, power, ppd, login] = owners;
    // Unlike select_all, preserve the old fail-closed behavior if ANY
    // subscription ends. The caller reconnects the observation session.
    tokio::select! {
        m = nm.next() => m,
        m = bt.next() => m,
        m = power.next() => m,
        m = ppd.next() => m,
        m = login.next() => m,
    }
}

async fn execute_action(conn: &Connection, req: RadioRequest, invalidated: std::rc::Rc<std::cell::Cell<bool>>) -> (RadioRequest, Option<Value>, &'static str) {
    // Queued commands retain their original deadline, even for backlight.
    let (value,error) = if invalidated.get() { (None,"unavailable") }
        else if req.expires <= Instant::now() { (None,"expired") }
        else if req.service == BACKLIGHT { backlight_action(conn,&req,&invalidated).await }
        else if req.join.is_some() { join_action_guarded(conn,&req,&invalidated).await }
        else { radio_action_guarded(conn,&req,&invalidated).await };
    (req,value,error)
}

async fn run_once(publish: fn(&Value) -> io::Result<()>,requests:&mut mpsc::Receiver<RadioRequest>) -> Option<()> {
    let conn = tokio::time::timeout(DEADLINE,Connection::system()).await.ok()?.ok()?;
    let mut nm = subscribe(&conn,NM).await.ok()?;
    let mut bt = subscribe(&conn,BLUEZ).await.ok()?;
    let mut up = subscribe(&conn,POWER).await.ok()?;
    let mut ppd = subscribe(&conn,PPD).await.ok()?;
    let mut login = subscribe(&conn,LOGIN).await.ok()?;
    let mut owners = owner_streams(&conn).await.ok()?;
    let mut actions = ServiceActions::new();
    let conn = &conn;
    let outcome: Option<()> = async {
    let mut last = BTreeMap::new();
    let mut recovery: BTreeMap<&'static str,Recovery> = SERVICES.into_iter().map(|s|(s,Recovery::default())).collect();
    let mut reads = ServiceReads::new(SERVICES);
    // Subscribe before starting reads. Publish each service as it completes
    // rather than waiting for the slowest service at startup.
    for service in SERVICES {
        reads.request(service, || read_service(&conn,service));
    }
    let mut backlight_timer = tokio::time::interval(Duration::from_secs(2));
    backlight_timer.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    let mut backlight_read = None;
    // Power permissions and session-bus service ownership have independent
    // lifetimes. A logind transition must not cancel a session-bus read.
    let mut power_timer = tokio::time::interval(Duration::from_secs(30));
    power_timer.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    let mut session_timer = tokio::time::interval(Duration::from_secs(30));
    session_timer.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    let mut diagnostic_reads = ServiceReads::new(DIAGNOSTIC_SERVICES);
    // Independent from potentially slow D-Bus diagnostics. Skip missed ticks
    // instead of collecting a burst of near-identical /proc samples.
    let mut metrics_timer = tokio::time::interval(METRICS_INTERVAL);
    metrics_timer.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    let mut previous_cpu = None;
    let mut latest_metrics = Value::Null;
    loop {
        let next = recovery.iter().filter(|(s,_)| !reads.pending(s) && !actions.active(s)).filter_map(|(_,r)|r.next).min();
        let deadline = next.unwrap_or_else(||tokio::time::Instant::now()+Duration::from_secs(3600));
        let (service,owner_changed) = tokio::select! {
            (service, reading, dirty) = reads.next() => {
                let value = recovery.get_mut(service)?.observe(reading,tokio::time::Instant::now());
                let v = record(service,value);
                if last.get(service) != Some(&v) { publish(&v).ok()?; last.insert(service,v); }
                if dirty { reads.request(service, || read_service(&conn,service)); }
                continue;
            }
            _ = backlight_timer.tick(), if backlight_read.is_none() && !actions.active(BACKLIGHT) => {
                // Like diagnostics, keep the read in flight without blocking
                // other device signals, metrics or incoming control requests.
                backlight_read = Some(Box::pin(probe_backlight(Path::new(BACKLIGHT_ROOT), async {
                    matches!(tokio::time::timeout(DEADLINE, unique_owner(conn, LOGIN)).await, Ok(Ok(Some(_))))
                })));
                continue;
            }
            value = async { backlight_read.as_mut().unwrap().await }, if backlight_read.is_some() => {
                backlight_read = None;
                let v = record(BACKLIGHT, Some(value));
                if last.get(BACKLIGHT) != Some(&v) { publish(&v).ok()?; last.insert(BACKLIGHT,v); }
                continue;
            }
            _ = metrics_timer.tick() => {
                latest_metrics = system_metrics(&mut previous_cpu);
                let record = diagnostic_record("system-metrics", json!({"systemMetrics":latest_metrics.clone()}));
                if last.get("system-metrics") != Some(&record) { publish(&record).ok()?; last.insert("system-metrics", record); }
                continue;
            }
            _ = power_timer.tick(), if !diagnostic_reads.pending(POWER_CAPABILITIES) => {
                diagnostic_reads.request(POWER_CAPABILITIES, || read_diagnostic(conn, POWER_CAPABILITIES, Value::Null));
                continue;
            }
            _ = session_timer.tick(), if !diagnostic_reads.pending(SESSION_STATUS) => {
                diagnostic_reads.request(SESSION_STATUS, || read_diagnostic(conn, SESSION_STATUS, latest_metrics.clone()));
                continue;
            }
            (service, value, _) = diagnostic_reads.next() => {
                let record = diagnostic_record(service, value);
                if last.get(service) != Some(&record) { publish(&record).ok()?; last.insert(service, record); }
                continue;
            }
            req = requests.recv() => {
                let req=req?;
                let service = req.service;
                if req.expires <= Instant::now() {
                    publish(&req.reply(false,"expired",None)).ok()?;
                    continue;
                }
                match actions.submit(service, req, |req,invalidated| execute_action(conn,req,invalidated)) {
                    Ok(()) => {
                        reads.cancel(service);
                        // Never publish a read started before a brightness write.
                        if service == BACKLIGHT { backlight_read = None; }
                    }
                    Err(req) => publish(&req.reply(false,"unavailable",None)).ok()?,
                }
                continue;
            }
            result = actions.next(), if !actions.is_empty() => {
                let (req,mut value,mut error) = result?;
                let service = req.service;
                let completed = actions.complete(service)?;
                if completed.invalidated {
                    value = None;
                    if error.is_empty() { error = "unconfirmed"; }
                }
                let v=record(service,value.clone());
                if last.get(service)!=Some(&v){publish(&v).ok()?;last.insert(service,v);}
                if let Some(state) = recovery.get_mut(service) {
                    let reading=match value.clone(){Some(v)=>Reading::Ready(v),None=>Reading::Failed};
                    state.observe(reading,tokio::time::Instant::now());
                }
                publish(&req.reply(error.is_empty(),error,value.as_ref())).ok()?;
                if let Some(queued) = completed.queued {
                    if let Err(req) = actions.submit(service,queued,|req,invalidated| execute_action(conn,req,invalidated)) {
                        publish(&req.reply(false,"unavailable",None)).ok()?;
                    }
                    if completed.dirty || error == "expired" { actions.mark_dirty(service); }
                } else if service == BACKLIGHT {
                    backlight_timer.reset_immediately();
                } else if completed.dirty || error == "expired" {
                    reads.request(service, || read_service(&conn,service));
                }
                continue;
            }
            m = nm.next() => { let m = m?.ok()?; if !relevant(NM,&m) {continue;} (NM,false) },
            m = bt.next() => { let m = m?.ok()?; if !relevant(BLUEZ,&m) {continue;} (BLUEZ,false) },
            m = up.next() => { let m = m?.ok()?; if !relevant(POWER,&m) {continue;} (POWER,false) },
            m = ppd.next() => { let m = m?.ok()?; if !relevant(PPD,&m) {continue;} (PPD,false) },
            m = login.next() => {
                let m = m?.ok()?;
                if relevant_logind(&m) {
                    diagnostic_reads.cancel(POWER_CAPABILITIES);
                    let v = diagnostic_record("power-capabilities", normalized_capabilities(false, None, None, None));
                    if last.get("power-capabilities") != Some(&v) { publish(&v).ok()?; last.insert("power-capabilities", v); }
                    power_timer.reset_immediately();
                }
                continue;
            }
            m = next_owner(&mut owners) => {
                let m = m?.ok()?;
                let Ok((name,_,_)) = m.body().deserialize::<(String,String,String)>() else {continue};
                if name == LOGIN {
                    // Cancel the previous owner's read and observe the replacement.
                    backlight_read = None;
                    backlight_timer.reset_immediately();
                    if actions.active(BACKLIGHT) {
                        if let Some(req) = actions.invalidate(BACKLIGHT) {
                            publish(&req.reply(false,"unavailable",None)).ok()?;
                        }
                        let v = record(BACKLIGHT,None);
                        if last.get(BACKLIGHT)!=Some(&v){publish(&v).ok()?;last.insert(BACKLIGHT,v);}
                    }
                    diagnostic_reads.cancel(POWER_CAPABILITIES);
                    let v = diagnostic_record("power-capabilities", normalized_capabilities(false, None, None, None));
                    if last.get("power-capabilities") != Some(&v) { publish(&v).ok()?; last.insert("power-capabilities", v); }
                    power_timer.reset_immediately();
                    continue;
                }
                let Some(service) = SERVICES.iter().find(|s| **s == name) else {continue};
                (*service,true)
            }
            _ = tokio::time::sleep_until(deadline), if next.is_some() => {
                let Some((service,_))=recovery.iter().filter(|(s,r)|!reads.pending(s) && !actions.active(s) && r.next.is_some_and(|t|t<=tokio::time::Instant::now())).min_by_key(|(_,r)|r.next) else {continue;};
                (*service,false)
            }
        };
        if owner_changed {
            if let Some(req) = actions.invalidate(service) {
                publish(&req.reply(false,"unavailable",None)).ok()?;
            }
            reads.cancel(service);
            // Invalidate the old owner before a potentially slow new read.
            let v=record(service,None);
            if last.get(service)!=Some(&v){publish(&v).ok()?;last.insert(service,v);}
            *recovery.get_mut(service)?=Recovery::default();
        }
        if !actions.mark_dirty(service) {
            reads.request(service, || read_service(&conn,service));
        }
    }
    }.await;
    // Lost observation session: reject queued mutations, but allow started
    // operations to finish bounded verification/cleanup before reconnect.
    if !actions.is_empty() {
        for service in SERVICES.into_iter().chain([BACKLIGHT]) {
            let _ = publish(&record(service,None));
        }
    }
    for service in ACTION_SERVICES {
        if let Some(req) = actions.invalidate(service) {
            let _ = publish(&req.reply(false,"unavailable",None));
        }
    }
    while !actions.is_empty() {
        let Some((req,_,error)) = actions.next().await else { break; };
        let _ = actions.complete(req.service);
        let _ = publish(&req.reply(false,if error.is_empty() {"unconfirmed"} else {error},None));
    }
    outcome
}

pub fn run(publish: fn(&Value) -> io::Result<()>,mut requests:mpsc::Receiver<RadioRequest>) {
    let Ok(runtime) = tokio::runtime::Builder::new_current_thread().enable_all().build() else {return};
    runtime.block_on(async {
        loop {
            let _ = run_once(publish,&mut requests).await;
            for service in SERVICES {
                if publish(&record(service,None)).is_err() {return;}
            }
            if publish(&record(BACKLIGHT,None)).is_err() { return; }
            for service in ["power-capabilities", "session-services", "system-metrics"] {
                if publish(&json!({"version":1,"kind":"device","service":service,"ok":false,"value":null})).is_err() { return; }
            }
            let delay=tokio::time::sleep(Duration::from_secs(5));
            tokio::pin!(delay);
            loop{
                tokio::select!{
                    _=&mut delay=>break,
                    request=requests.recv()=>{
                        let Some(req)=request else{return;};
                        if publish(&req.reply(false,"unavailable",None)).is_err(){return;}
                    }
                }
            }
        }
    });
}

#[cfg(test)]
#[path = "wifi_join_tests.rs"]
mod wifi_join_tests;
#[cfg(test)]
#[path = "vpn_tests.rs"]
mod vpn_tests;

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use futures_util::FutureExt;

    #[test]
    fn ingress_accepts_one_request_per_service_without_worker_poll_and_is_bounded() {
        use tokio::sync::mpsc::error::TrySendError;
        let (tx, mut rx) = radio_channel();
        let request = |id, verb, setting: Value| RadioRequest::parse(&json!({
            "version":1, "kind":"device-action", "requestId":id,
            "verb":verb, "setting":setting
        })).unwrap();
        // Deliberately do not poll the receiver until all four requests have
        // arrived, as can happen when the stdin thread runs first.
        for (id, verb, setting) in [
            (1, "wifi", json!("on")),
            (2, "bluetooth", json!("off")),
            (3, "power-profile", json!("balanced")),
            (4, "brightness", json!(70)),
        ] {
            assert!(tx.try_send(request(id, verb, setting)).is_ok());
        }
        assert!(matches!(tx.try_send(request(5, "brightness", json!(80))),
                         Err(TrySendError::Full(_))));
        for (index, service) in ACTION_SERVICES.into_iter().enumerate() {
            let req = rx.try_recv().unwrap();
            assert_eq!(req.id, index as u64 + 1);
            assert_eq!(req.service, service);
        }
        assert!(matches!(rx.try_recv(), Err(mpsc::error::TryRecvError::Empty)));
        assert!(tx.try_send(request(6, "brightness", json!(80))).is_ok());
        assert_eq!(rx.try_recv().unwrap().id, 6);
    }

    #[tokio::test(flavor="current_thread")]
    async fn queued_expiry_and_invalidation_fail_before_bus_mutation() {
        let bus = PrivateBus::start();
        let client = bus.client().await;
        let request = || RadioRequest::parse(&json!({"version":1,"kind":"device-action","requestId":1,"verb":"brightness","setting":50})).unwrap();
        let mut expired = request();
        expired.expires = Instant::now() - Duration::from_secs(1);
        let (req,value,error) = execute_action(&client,expired,std::rc::Rc::new(std::cell::Cell::new(false))).await;
        assert_eq!(req.id,1);
        assert!(value.is_none());
        assert_eq!(error,"expired");
        let (_,value,error) = execute_action(&client,request(),std::rc::Rc::new(std::cell::Cell::new(true))).await;
        assert!(value.is_none());
        assert_eq!(error,"unavailable");
    }

    #[test]
    fn battery_estimates_require_matching_state_and_positive_bounded_seconds() {
        assert_eq!(battery_details(true, 1, Some(3601)), Some(("charging", Some(3601))));
        assert_eq!(battery_details(false, 2, Some(1)), Some(("discharging", Some(1))));
        assert_eq!(battery_details(false, 2, Some(604_800)), Some(("discharging", Some(604_800))));
        for seconds in [None, Some(0), Some(-1), Some(604_801), Some(i64::MAX)] {
            assert_eq!(battery_details(true, 1, seconds), Some(("charging", None)));
        }
        for (plugged, state, name) in [(true,4,"full"),(true,5,"pending-charge"),(false,3,"empty"),(false,6,"pending-discharge")] {
            assert_eq!(battery_details(plugged, state, Some(60)), Some((name,None)));
        }
        for (plugged,state) in [(true,2),(false,1),(false,4),(true,3),(false,5),(true,6),(true,0),(false,99)] {
            assert_eq!(battery_details(plugged,state,Some(60)),None);
        }
    }

    #[test]
    fn battery_estimate_signals_trigger_power_refresh_only() {
        for property in ["State", "TimeToEmpty", "TimeToFull", "Energy"] {
            for invalidated in [true,false] {
                let changed: Properties = if invalidated { HashMap::new() } else {
                    HashMap::from([(property.to_string(), OwnedValue::from(1i64))])
                };
                let invalid = if invalidated { vec![property.to_string()] } else { vec![] };
                let message = Message::signal("/org/freedesktop/UPower/devices/DisplayDevice",
                    "org.freedesktop.DBus.Properties", "PropertiesChanged").unwrap()
                    .build(&("org.freedesktop.UPower.Device",changed,invalid)).unwrap();
                assert_eq!(relevant(POWER,&message),property != "Energy");
                assert!(!relevant(NM,&message));
            }
        }
    }

    #[test]
    fn bluetooth_discovery_structure_ignores_only_proven_irrelevant_additions() {
        let path = OwnedObjectPath::try_from("/org/bluez/hci0/dev_00_11_22_33_44_55").unwrap();
        let added = |interfaces: HashMap<String, Properties>| {
            Message::signal("/", "org.freedesktop.DBus.ObjectManager", "InterfacesAdded").unwrap()
                .build(&(path.clone(), interfaces)).unwrap()
        };
        let device = |paired| HashMap::from([("org.bluez.Device1".into(),
            HashMap::from([("Paired".into(), OwnedValue::from(paired))]))]);
        assert!(!relevant(BLUEZ, &added(device(false))));
        assert!(relevant(BLUEZ, &added(device(true))));
        assert!(relevant(BLUEZ, &added(HashMap::from([("org.bluez.Device1".into(), HashMap::new())]))));
        let mut mixed = device(false);
        mixed.insert("org.bluez.Battery1".into(), HashMap::new());
        assert!(relevant(BLUEZ, &added(mixed)));
        for name in ["org.bluez.Adapter1", "org.bluez.AgentManager1"] {
            assert!(relevant(BLUEZ, &added(HashMap::from([(name.into(), HashMap::new())]))));
        }
        assert!(!relevant(BLUEZ, &added(HashMap::from([("org.bluez.MediaTransport1".into(), HashMap::new())]))));
        let removed = |name: &str| Message::signal("/", "org.freedesktop.DBus.ObjectManager", "InterfacesRemoved").unwrap()
            .build(&(path.clone(), vec![name.to_string()])).unwrap();
        assert!(relevant(BLUEZ, &removed("org.bluez.Device1")));
        assert!(relevant(BLUEZ, &removed("org.bluez.Battery1")));
        assert!(!relevant(BLUEZ, &removed("org.bluez.MediaTransport1")));
        let malformed = Message::signal("/", "org.freedesktop.DBus.ObjectManager", "InterfacesAdded").unwrap()
            .build(&()).unwrap();
        assert!(relevant(BLUEZ, &malformed));
        // Other services retain their previous structural signal policy.
        assert!(relevant(NM, &added(device(false))));
    }

    #[test]
    fn bluetooth_battery_reads_only_connected_valid_byte_percentages() {
        assert_eq!(bluetooth_battery(None, true), None);
        for percent in [0u8, 1, 75, 100, 101, 255] {
            let props = HashMap::from([("Percentage".into(), OwnedValue::from(percent))]);
            assert_eq!(bluetooth_battery(Some(&props), true), if percent <= 100 { Some(percent) } else { None });
            assert_eq!(bluetooth_battery(Some(&props), false), None);
        }
        let wrong_type = HashMap::from([("Percentage".into(), OwnedValue::from(60u32))]);
        assert_eq!(bluetooth_battery(Some(&wrong_type), true), None);
        assert_eq!(bluetooth_battery(Some(&HashMap::new()), true), None);
    }

    #[test]
    fn bluetooth_device_icon_changes_and_invalidations_refresh_kind() {
        for (property, expected) in [("Icon", true), ("Unrelated", false)] {
            for invalidated in [true, false] {
                let changed: Properties = if invalidated { HashMap::new() } else {
                    HashMap::from([(property.into(), text("input-keyboard"))])
                };
                let invalid = if invalidated { vec![property.to_string()] } else { vec![] };
                let message = Message::signal("/org/bluez/hci0/dev_00_11_22_33_44_55",
                    "org.freedesktop.DBus.Properties", "PropertiesChanged").unwrap()
                    .build(&("org.bluez.Device1", changed, invalid)).unwrap();
                assert_eq!(relevant(BLUEZ, &message), expected);
                assert!(!relevant(NM, &message));
            }
        }
    }

    #[test]
    fn bluetooth_battery_signals_include_changes_and_invalidations() {
        for (property, expected) in [("Percentage", true), ("Source", false)] {
            for invalidated in [true, false] {
                let changed: Properties = if invalidated { HashMap::new() } else {
                    HashMap::from([(property.into(), OwnedValue::from(75u8))])
                };
                let invalid = if invalidated { vec![property.to_string()] } else { vec![] };
                let message = Message::signal("/org/bluez/hci0/dev_00_11_22_33_44_55",
                    "org.freedesktop.DBus.Properties", "PropertiesChanged").unwrap()
                    .build(&("org.bluez.Battery1", changed, invalid)).unwrap();
                assert_eq!(relevant(BLUEZ, &message), expected);
                assert!(!relevant(NM, &message));
            }
        }
    }

    #[tokio::test(flavor="current_thread")]
    async fn backlight_probe_skips_logind_when_device_is_missing() {
        let root = std::env::temp_dir().join(format!("marshmallow-backlight-absent-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        let status = probe_backlight(&root, async {
            panic!("no logind lookup without a usable backlight");
        }).await;
        assert_eq!(status, json!({"brightness":null,"brightnessControl":false}));
        fs::create_dir_all(root.join("device")).unwrap();
        fs::write(root.join("device/max_brightness"), "0").unwrap();
        fs::write(root.join("device/brightness"), "0").unwrap();
        let status = probe_backlight(&root, async {
            panic!("no logind lookup for an invalid backlight");
        }).await;
        fs::remove_dir_all(&root).unwrap();
        assert_eq!(status, json!({"brightness":null,"brightnessControl":false}));
    }

    #[tokio::test(flavor="current_thread")]
    async fn backlight_probe_rechecks_device_after_logind_lookup() {
        let root = std::env::temp_dir().join(format!("marshmallow-backlight-refresh-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        let device = root.join("device");
        fs::create_dir_all(&device).unwrap();
        fs::write(device.join("max_brightness"), "200").unwrap();
        fs::write(device.join("brightness"), "50").unwrap();
        let status = probe_backlight(&root, async {
            fs::write(device.join("brightness"), "100").unwrap();
            true
        }).await;
        assert_eq!(status, json!({"brightness":50,"brightnessControl":true}));
        let status = probe_backlight(&root, async { false }).await;
        assert_eq!(status, json!({"brightness":50,"brightnessControl":false}));
        let status = probe_backlight(&root, async {
            fs::remove_dir_all(&device).unwrap();
            true
        }).await;
        fs::remove_dir_all(&root).unwrap();
        assert_eq!(status, json!({"brightness":null,"brightnessControl":false}));
    }

    #[test]
    fn backlight_math_and_missing_files() {
        assert_eq!(brightness_percent(50, 200), Some(25));
        assert_eq!(brightness_percent(500, 200), Some(100));
        assert_eq!(brightness_percent(1, 0), None);
        assert_eq!(brightness_raw(150, 200), 200);
        assert_eq!(brightness_raw(50, 255), 128);
        assert_eq!(brightness_raw(0, 10), 0, "an explicit zero still turns the panel off");
        // A coarse panel (max 10) must not go dark for a small non-zero request.
        assert_eq!(brightness_raw(1, 10), 1);
        assert_eq!(brightness_raw(4, 10), 1);
        assert_eq!(brightness_raw(1, 7), 1);
        assert_eq!(brightness_raw(1, 0), 0);
        let root = std::env::temp_dir().join(format!("marshmallow-backlight-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(root.join("device")).unwrap();
        assert!(read_backlight(&root).is_none());
        fs::write(root.join("device/max_brightness"), "0").unwrap();
        fs::write(root.join("device/brightness"), "1").unwrap();
        assert!(read_backlight(&root).is_none());
        fs::write(root.join("device/max_brightness"), "200").unwrap();
        assert_eq!(brightness_percent(read_backlight(&root).unwrap().current, 200), Some(1));
        fs::remove_dir_all(root).unwrap();
        assert!(RadioRequest::parse(&json!({"version":1,"kind":"device-action","requestId":1,"verb":"brightness","setting":100})).is_some());
        assert!(RadioRequest::parse(&json!({"version":1,"kind":"device-action","requestId":1,"verb":"brightness","setting":101})).is_none());
    }
    // Use a newly spawned private D-Bus server, not the user's session or
    // system bus. All writes target synthetic interfaces and memory only.
    pub(super) struct PrivateBus {
        child: std::process::Child,
        pub(super) address: String,
    }
    impl Drop for PrivateBus {
        fn drop(&mut self){let _=self.child.kill();let _=self.child.wait();}
    }
    impl PrivateBus {
        pub(super) fn start()->Self{
            use std::{io::{BufRead,BufReader},process::{Command,Stdio}};
            let child=Command::new("dbus-daemon")
                .args(["--session","--nofork","--nopidfile","--address=unix:tmpdir=/tmp","--print-address=1"])
                .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null())
                .spawn().expect("private dbus-daemon required");
            let mut bus=Self{child,address:String::new()};
            let stdout=bus.child.stdout.take().expect("private bus stdout");
            BufReader::new(stdout).read_line(&mut bus.address).expect("private bus address");
            bus.address=bus.address.trim().to_string();
            assert!(bus.address.starts_with("unix:"),"private bus did not start");
            bus
        }
        pub(super) async fn client(&self)->Connection{
            zbus::connection::Builder::address(self.address.as_str()).unwrap().build().await.unwrap()
        }
    }

    #[tokio::test(flavor = "current_thread")]
    #[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
    async fn private_bus_owner_filter_excludes_unrelated_name_churn() {
        let bus = PrivateBus::start();
        let client = bus.client().await;
        let server = bus.client().await;
        let mut exact = owner_streams(&client).await.unwrap();
        let rule = MatchRule::builder().msg_type(Type::Signal).sender(BUS).unwrap()
            .interface(BUS).unwrap().member("NameOwnerChanged").unwrap().build();
        let mut broad = MessageStream::for_match_rule(rule, &client, Some(128)).await.unwrap();
        // The old subscription receives every unrelated ownership signal.
        // Drain it per iteration to keep the fixture independent of backpressure.
        let start = std::time::Instant::now();
        let mut before = 0;
        for _ in 0..128 {
            let name = "org.marshmallow.Noise";
            server.request_name(name).await.unwrap();
            let msg = tokio::time::timeout(Duration::from_secs(1), broad.next()).await.unwrap().unwrap().unwrap();
            let (observed,_,_) = msg.body().deserialize::<(String,String,String)>().unwrap();
            assert_eq!(observed, name);
            before += 1;
            server.release_name(name).await.unwrap();
            let msg = tokio::time::timeout(Duration::from_secs(1), broad.next()).await.unwrap().unwrap().unwrap();
            let (observed,_,_) = msg.body().deserialize::<(String,String,String)>().unwrap();
            assert_eq!(observed, name);
            before += 1;
        }
        assert_eq!(before, 256);
        assert!(tokio::time::timeout(Duration::from_millis(50), next_owner(&mut exact)).await.is_err());
        println!("unrelated owner changes delivered: broad={before}, exact=0, fixture_ms={:.3}", start.elapsed().as_secs_f64()*1000.0);
        // All five monitored services must still report appearance/removal.
        for name in SERVICES.into_iter().chain([LOGIN]) {
            server.request_name(name).await.unwrap();
            let msg=tokio::time::timeout(Duration::from_secs(1), next_owner(&mut exact)).await.unwrap().unwrap().unwrap();
            let (observed,old,new)=msg.body().deserialize::<(String,String,String)>().unwrap();
            assert_eq!(observed,name);assert!(old.is_empty()&&!new.is_empty());
            server.release_name(name).await.unwrap();
            let msg=tokio::time::timeout(Duration::from_secs(1), next_owner(&mut exact)).await.unwrap().unwrap().unwrap();
            let (observed,old,new)=msg.body().deserialize::<(String,String,String)>().unwrap();
            assert_eq!(observed,name);assert!(!old.is_empty()&&new.is_empty());
        }
    }

    #[tokio::test(flavor = "current_thread")]
    #[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
    async fn private_bus_owner_and_session_snapshot_follow_live_names() {
        let bus = PrivateBus::start();
        let client = bus.client().await;
        let name = SESSION_SERVICES[0].1;
        assert_eq!(unique_owner(&client, name).await.unwrap(), None);
        let empty = session_service_status(&client).await.unwrap();
        assert_eq!(empty.len(), SESSION_SERVICES.len());
        assert!(empty.values().all(|value| value == "unowned"));
        let server = zbus::connection::Builder::address(bus.address.as_str()).unwrap()
            .name(name).unwrap().build().await.unwrap();
        let owner = unique_owner(&client, name).await.unwrap().unwrap();
        assert_eq!(owner.as_str(), server.unique_name().unwrap().as_str());
        let owned = session_service_status(&client).await.unwrap();
        assert_eq!(owned[SESSION_SERVICES[0].0], "owned");
        for (key, _) in SESSION_SERVICES.into_iter().skip(1) {
            assert_eq!(owned[key], "unowned");
        }
        server.release_name(name).await.unwrap();
        assert_eq!(unique_owner(&client, name).await.unwrap(), None);
        assert_eq!(session_service_status(&client).await.unwrap(), empty);
    }

    use std::sync::{Arc,atomic::{AtomicBool,AtomicUsize,Ordering}};
    #[derive(Clone)]
    struct FakeNetwork {
        enabled:Arc<AtomicBool>, hardware:Arc<AtomicBool>,
        rejected:Arc<AtomicBool>, writes:Arc<AtomicUsize>,
    }
    #[zbus::interface(name="org.freedesktop.NetworkManager")]
    impl FakeNetwork {
        #[zbus(property)]
        fn wireless_enabled(&self)->bool{self.enabled.load(Ordering::SeqCst)}
        #[zbus(property)]
        fn set_wireless_enabled(&self,value:bool)->zbus::Result<()>{
            self.writes.fetch_add(1,Ordering::SeqCst);
            if self.rejected.load(Ordering::SeqCst){
                return Err(zbus::Error::Failure("test rejection".into()));
            }
            self.enabled.store(value,Ordering::SeqCst);Ok(())
        }
        #[zbus(property)]
        fn wireless_hardware_enabled(&self)->bool{self.hardware.load(Ordering::SeqCst)}
        fn get_devices(&self)->Vec<OwnedObjectPath>{vec![OwnedObjectPath::try_from("/org/freedesktop/NetworkManager/Devices/1").unwrap()]}
    }

    struct ObservedNetwork {
        devices: Vec<OwnedObjectPath>,
    }
    #[zbus::interface(name="org.freedesktop.NetworkManager")]
    impl ObservedNetwork {
        #[zbus(property)] fn wireless_enabled(&self) -> bool { true }
        #[zbus(property)] fn wireless_hardware_enabled(&self) -> bool { true }
        #[zbus(property)] fn connectivity(&self) -> u32 { 4 }
        fn get_devices(&self) -> Vec<OwnedObjectPath> { self.devices.clone() }
    }

    struct ObservedDevice {
        kind: u32,
        connection: OwnedObjectPath,
        delay: Duration,
        concurrent: Arc<AtomicUsize>,
        peak: Arc<AtomicUsize>,
    }
    #[zbus::interface(name="org.freedesktop.NetworkManager.Device")]
    impl ObservedDevice {
        #[zbus(property)]
        async fn device_type(&self) -> u32 {
            struct InFlight<'a>(&'a AtomicUsize);
            impl Drop for InFlight<'_> {
                fn drop(&mut self) { self.0.fetch_sub(1, Ordering::SeqCst); }
            }
            let active = self.concurrent.fetch_add(1, Ordering::SeqCst) + 1;
            let _guard = InFlight(&self.concurrent);
            self.peak.fetch_max(active, Ordering::SeqCst);
            tokio::time::sleep(self.delay).await;
            self.kind
        }
        #[zbus(property)] fn state(&self) -> u32 { 100 }
        #[zbus(property)] fn active_connection(&self) -> OwnedObjectPath { self.connection.clone() }
    }
    struct ObservedActive(&'static str);
    #[zbus::interface(name="org.freedesktop.NetworkManager.Connection.Active")]
    impl ObservedActive {
        #[zbus(property)] fn id(&self) -> String { self.0.into() }
    }

    #[tokio::test(flavor="current_thread")]
    #[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
    async fn private_bus_network_devices_parallel_bounded_and_ordered() {
        let bus = PrivateBus::start();
        let concurrent = Arc::new(AtomicUsize::new(0));
        let peak = Arc::new(AtomicUsize::new(0));
        let devices: Vec<_> = (1..=12).map(|n| path(&format!("/org/freedesktop/NetworkManager/Devices/{n}"))).collect();
        let mut builder = zbus::connection::Builder::address(bus.address.as_str()).unwrap()
            .name(NM).unwrap().serve_at(NM_PATH, ObservedNetwork { devices: devices.clone() }).unwrap()
            .serve_at("/org/freedesktop/NetworkManager/ActiveConnection/1", ObservedActive("First WiFi")).unwrap()
            .serve_at("/org/freedesktop/NetworkManager/ActiveConnection/2", ObservedActive("Second WiFi")).unwrap();
        for (index, device) in devices.iter().enumerate() {
            let (kind, connection) = match index {
                0 => (2, "/org/freedesktop/NetworkManager/ActiveConnection/1"),
                1 => (2, "/org/freedesktop/NetworkManager/ActiveConnection/2"),
                _ => (1, "/"),
            };
            // The first Wi-Fi is deliberately slower than the second. The
            // selected name must still follow GetDevices order.
            builder = builder.serve_at(device.clone(), ObservedDevice {
                kind, connection: path(connection),
                delay: Duration::from_millis(if index == 0 { 80 } else { 35 }),
                concurrent: concurrent.clone(), peak: peak.clone(),
            }).unwrap();
        }
        let server = builder.build().await.unwrap();
        let client = bus.client().await;
        let owner = unique_owner(&client, NM).await.unwrap().unwrap();
        let start = Instant::now();
        let serial = tokio::time::timeout(DEADLINE, network_with_limit(&client, &owner, 1)).await.unwrap().unwrap();
        let serial_time = start.elapsed();
        assert_eq!(peak.swap(0, Ordering::SeqCst), 1);
        let start = Instant::now();
        let parallel = tokio::time::timeout(DEADLINE, network(&client, &owner)).await.unwrap().unwrap();
        let parallel_time = start.elapsed();
        let parallel_peak = peak.load(Ordering::SeqCst);
        assert!((2..=8).contains(&parallel_peak), "unexpected concurrent reads: {parallel_peak}");
        assert_eq!(parallel, serial);
        assert_eq!(parallel["wifi"], json!({"enabled":true,"name":"First WiFi","blocked":false,"state":"connected","connectivity":"full"}));
        eprintln!("12 devices: serial {serial_time:?}, bounded {parallel_time:?}, concurrent peak 1 -> {parallel_peak}");
        // A missing enumerated device is not silently treated as absent Wi-Fi.
        server.object_server().remove::<ObservedDevice, _>(devices.last().unwrap().as_str()).await.unwrap();
        assert!(tokio::time::timeout(DEADLINE, network(&client, &owner)).await.unwrap().is_err());
    }

    struct FakeWifiDevice;
    #[zbus::interface(name="org.freedesktop.NetworkManager.Device")]
    impl FakeWifiDevice {
        #[zbus(property)]fn device_type(&self)->u32{2}
        #[zbus(property)]fn state(&self)->u32{30}
    }
    #[tokio::test(flavor="current_thread")]
    #[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
    async fn private_bus_wifi_roundtrip_never_repeats_writes(){
        let bus=PrivateBus::start();
        let state=FakeNetwork{
            enabled:Arc::new(AtomicBool::new(true)),hardware:Arc::new(AtomicBool::new(true)),
            rejected:Arc::new(AtomicBool::new(false)),writes:Arc::new(AtomicUsize::new(0))
        };
        let server=zbus::connection::Builder::address(bus.address.as_str()).unwrap()
            .name(NM).unwrap().serve_at(NM_PATH,state.clone()).unwrap()
            .serve_at("/org/freedesktop/NetworkManager/Devices/1",FakeWifiDevice).unwrap()
            .build().await.unwrap();
        let client=bus.client().await;
        let request=|setting:&str|RadioRequest::parse(&json!({"version":1,"kind":"device-action","requestId":1,"verb":"wifi","setting":setting})).unwrap();
        let (value,error)=radio_action(&client,&request("off")).await;
        assert_eq!(error,"");assert_eq!(value.unwrap()["wifi"]["enabled"],false);
        assert_eq!(state.writes.load(Ordering::SeqCst),1);
        assert_eq!(radio_action(&client,&request("off")).await.1,"");
        assert_eq!(state.writes.load(Ordering::SeqCst),1,"already off must not write");
        assert_eq!(radio_action(&client,&request("on")).await.1,"");
        state.hardware.store(false,Ordering::SeqCst);
        assert_eq!(radio_action(&client,&request("on")).await.1,"blocked");
        assert_eq!(state.writes.load(Ordering::SeqCst),2,"rfkill must not retry");
        // Effective state is already false but software setting is still on.
        let (value,error)=radio_action(&client,&request("off")).await;
        assert_eq!(error,"");assert_eq!(value.unwrap()["radioSetting"],false);
        assert_eq!(state.writes.load(Ordering::SeqCst),3);
        state.hardware.store(true,Ordering::SeqCst);
        state.rejected.store(true,Ordering::SeqCst);
        let (value,error)=radio_action(&client,&request("on")).await;
        assert_eq!(error,"rejected");assert_eq!(value.unwrap()["wifi"]["enabled"],false);
        assert_eq!(state.writes.load(Ordering::SeqCst),4);
        let mut expired=request("on");
        expired.expires=Instant::now()-Duration::from_secs(1);
        assert_eq!(radio_action(&client,&expired).await.1,"expired");
        assert_eq!(state.writes.load(Ordering::SeqCst),4);
        drop(server);
    }

    #[derive(Clone)]
    struct FakeLogind {
        active: Arc<AtomicBool>,
        remote: Arc<AtomicBool>,
        sleeping: Arc<AtomicBool>,
        shutdown: Arc<AtomicBool>,
        change_during_read: Arc<AtomicBool>,
        calls: Arc<AtomicUsize>,
    }

    const TEST_SESSION: &str = "/org/freedesktop/login1/session/_32";

    #[zbus::interface(name="org.freedesktop.login1.Manager")]
    impl FakeLogind {
        #[zbus(name = "GetSessionByPID")]
        fn get_session_by_pid(&self, pid: u32) -> OwnedObjectPath {
            path(if pid == std::process::id() { TEST_SESSION } else { "/" })
        }
        #[zbus(property)]
        fn preparing_for_sleep(&self) -> bool { self.sleeping.load(Ordering::SeqCst) }
        #[zbus(property)]
        fn preparing_for_shutdown(&self) -> bool { self.shutdown.load(Ordering::SeqCst) }
        fn can_suspend(&self) -> String {
            self.calls.fetch_add(1, Ordering::SeqCst);
            "challenge".into()
        }
        fn can_reboot(&self) -> String {
            self.calls.fetch_add(1, Ordering::SeqCst);
            if self.change_during_read.load(Ordering::SeqCst) {
                self.active.store(false, Ordering::SeqCst);
            }
            "yes".into()
        }
        fn can_power_off(&self) -> String {
            self.calls.fetch_add(1, Ordering::SeqCst);
            "yes".into()
        }
    }

    struct FakeLoginSession(FakeLogind);
    #[zbus::interface(name="org.freedesktop.login1.Session")]
    impl FakeLoginSession {
        #[zbus(property)]
        fn active(&self) -> bool { self.0.active.load(Ordering::SeqCst) }
        #[zbus(property)]
        fn remote(&self) -> bool { self.0.remote.load(Ordering::SeqCst) }
    }

    #[tokio::test(flavor="current_thread")]
    #[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
    async fn private_bus_power_capabilities_require_live_local_session() {
        let bus = PrivateBus::start();
        let state = FakeLogind {
            active: Arc::new(AtomicBool::new(true)),
            remote: Arc::new(AtomicBool::new(false)),
            sleeping: Arc::new(AtomicBool::new(false)),
            shutdown: Arc::new(AtomicBool::new(false)),
            change_during_read: Arc::new(AtomicBool::new(false)),
            calls: Arc::new(AtomicUsize::new(0)),
        };
        let server = zbus::connection::Builder::address(bus.address.as_str()).unwrap()
            .name(LOGIN).unwrap()
            .serve_at(LOGIN_PATH, state.clone()).unwrap()
            .serve_at(TEST_SESSION, FakeLoginSession(state.clone())).unwrap()
            .build().await.unwrap();
        let client = bus.client().await;
        let allowed = normalized_capabilities(true, Some("challenge"), Some("yes"), Some("yes"));
        let denied = normalized_capabilities(false, None, None, None);
        assert_eq!(power_capabilities(&client).await, allowed);
        assert_eq!(state.calls.load(Ordering::SeqCst), 3);
        for (flag, value) in [(&state.active, false), (&state.remote, true),
                              (&state.sleeping, true), (&state.shutdown, true)] {
            flag.store(value, Ordering::SeqCst);
            assert_eq!(power_capabilities(&client).await, denied);
            assert_eq!(state.calls.load(Ordering::SeqCst), 3, "must not query Can* when session is ineligible");
            flag.store(!value, Ordering::SeqCst);
        }
        state.change_during_read.store(true, Ordering::SeqCst);
        assert_eq!(power_capabilities(&client).await, denied, "session loss during Can* invalidates the result");
        state.change_during_read.store(false, Ordering::SeqCst);
        state.active.store(true, Ordering::SeqCst);
        assert_eq!(power_capabilities(&client).await, allowed);
        server.release_name(LOGIN).await.unwrap();
        assert_eq!(power_capabilities(&client).await, denied);
    }

    #[test]
    fn logind_signals_refresh_only_relevant_diagnostics() {
        for member in ["PrepareForSleep", "PrepareForShutdown", "SessionNew", "SessionRemoved"] {
            let message = Message::signal(LOGIN_PATH, LOGIN_MANAGER, member).unwrap().build(&()).unwrap();
            assert!(relevant_logind(&message));
        }
        let message = Message::signal(LOGIN_PATH, LOGIN_MANAGER, "UserNew").unwrap().build(&()).unwrap();
        assert!(!relevant_logind(&message));
        for (interface, property, expected) in [(LOGIN_SESSION, "Active", true), (LOGIN_SESSION, "Remote", true),
            (LOGIN_SESSION, "IdleHint", false), (LOGIN_MANAGER, "PreparingForSleep", true),
            (LOGIN_MANAGER, "PreparingForShutdown", true), ("org.example.Other", "Active", false)] {
            for invalidated in [true, false] {
                let changed: Properties = if invalidated { HashMap::new() } else {
                    HashMap::from([(property.to_string(), OwnedValue::from(true))])
                };
                let invalid = if invalidated { vec![property.to_string()] } else { vec![] };
                let message = Message::signal(TEST_SESSION, "org.freedesktop.DBus.Properties", "PropertiesChanged")
                    .unwrap().build(&(interface, changed, invalid)).unwrap();
                assert_eq!(relevant_logind(&message), expected);
            }
        }
    }

    struct FakeIdle {
        peer:Arc<std::sync::Mutex<Option<std::os::unix::net::UnixStream>>>,
        calls:Arc<AtomicUsize>,
    }
    #[zbus::interface(name="org.freedesktop.login1.Manager")]
    impl FakeIdle {
        fn inhibit(&self,what:&str,who:&str,why:&str,mode:&str)->zbus::fdo::Result<zbus::zvariant::OwnedFd>{
            if what!="idle" || who!="Marshmallow" || why.is_empty() || mode!="block"{
                return Err(zbus::fdo::Error::InvalidArgs("unexpected inhibitor".into()));
            }
            let (lease,peer)=std::os::unix::net::UnixStream::pair().map_err(|e|zbus::fdo::Error::Failed(e.to_string()))?;
            peer.set_read_timeout(Some(Duration::from_secs(1))).unwrap();
            *self.peer.lock().unwrap()=Some(peer);
            self.calls.fetch_add(1,Ordering::SeqCst);
            Ok(zbus::zvariant::OwnedFd::from(std::os::fd::OwnedFd::from(lease)))
        }
    }
    #[tokio::test(flavor="current_thread")]
    #[ignore="requires a private dbus-daemon executable; explicitly run in CI"]
    async fn private_bus_idle_inhibit_releases_fd_on_expiry_and_cancel(){
        use std::io::Read;
        let bus=PrivateBus::start();
        let calls=Arc::new(AtomicUsize::new(0));
        let peer=Arc::new(std::sync::Mutex::new(None));
        let server=zbus::connection::Builder::address(bus.address.as_str()).unwrap()
            .name("org.freedesktop.login1").unwrap()
            .serve_at("/org/freedesktop/login1",FakeIdle{peer:peer.clone(),calls:calls.clone()}).unwrap()
            .build().await.unwrap();
        let conn=bus.client().await;
        for cancelled in [false,true]{
            let changes=crate::idle::watch_owner(&conn).await.unwrap();
            let (fd,name)=crate::idle::acquire(&conn).await.unwrap();
            let (tx,rx)=tokio::sync::oneshot::channel();
            let mut sender=Some(tx);
            if cancelled{sender.take().unwrap().send(()).unwrap();}
            let reason=crate::idle::wait_lease(Duration::from_millis(20),rx,changes,&name).await;
            assert_eq!(reason,if cancelled{"cancelled"}else{"expired"});
            drop(fd);
            let mut socket=peer.lock().unwrap().take().unwrap();
            // Let the async D-Bus sender drop its reply-side FD as well.
            tokio::time::sleep(Duration::from_millis(20)).await;
            assert_eq!(socket.read(&mut [0u8;1]).unwrap(),0);
        }
        let changes=crate::idle::watch_owner(&conn).await.unwrap();
        let (fd,name)=crate::idle::acquire(&conn).await.unwrap();
        let (_tx,rx)=tokio::sync::oneshot::channel();
        server.release_name("org.freedesktop.login1").await.unwrap();
        let reason=tokio::time::timeout(Duration::from_secs(2),
            crate::idle::wait_lease(Duration::from_secs(60),rx,changes,&name)).await.unwrap();
        assert_eq!(reason,"unavailable");
        drop(fd);
        let mut socket=peer.lock().unwrap().take().unwrap();
        tokio::time::sleep(Duration::from_millis(20)).await;
        assert_eq!(socket.read(&mut [0u8;1]).unwrap(),0);
        assert_eq!(calls.load(Ordering::SeqCst),3);
        drop(server);
    }

    pub(super) const FAKE_WIFI:&str="/org/freedesktop/NetworkManager/Devices/1";
    pub(super) const FAKE_PROFILE:&str="/org/freedesktop/NetworkManager/Settings/1";
    const FAKE_DUPLICATE:&str="/org/freedesktop/NetworkManager/Settings/2";
    const FAKE_ACTIVE:&str="/org/freedesktop/NetworkManager/ActiveConnection/1";
    const FIRST_WIFI: &str = "/org/freedesktop/NetworkManager/Devices/2";
    const FIRST_ACTIVE: &str = "/org/freedesktop/NetworkManager/ActiveConnection/2";
    pub(super) fn path(value:&str)->OwnedObjectPath{OwnedObjectPath::try_from(value).unwrap()}
    pub(super) fn text(value:&str)->OwnedValue{OwnedValue::try_from(zbus::zvariant::Value::from(value)).unwrap()}
    #[derive(Clone)]
    struct FakeActivation{active:Arc<AtomicBool>,writes:Arc<AtomicUsize>,multi_adapter:bool}
    #[zbus::interface(name="org.freedesktop.NetworkManager")]
    impl FakeActivation{
        #[zbus(property)]fn wireless_enabled(&self)->bool{true}
        #[zbus(property)]fn wireless_hardware_enabled(&self)->bool{true}
        fn get_devices(&self)->Vec<OwnedObjectPath>{
            if self.multi_adapter {vec![path(FIRST_WIFI),path(FAKE_WIFI)]} else {vec![path(FAKE_WIFI)]}
        }
        #[zbus(property)]fn active_connections(&self)->Vec<OwnedObjectPath>{
            let mut paths=Vec::new();
            if self.multi_adapter {paths.push(path(FIRST_ACTIVE));}
            if self.active.load(Ordering::SeqCst){paths.push(path(FAKE_ACTIVE));}
            paths
        }
        fn activate_connection(&self,connection:OwnedObjectPath,device:OwnedObjectPath,specific:OwnedObjectPath)->zbus::fdo::Result<OwnedObjectPath>{
            if connection.as_str()!=FAKE_PROFILE||device.as_str()!="/"||specific.as_str()!="/"{return Err(zbus::fdo::Error::InvalidArgs("wrong profile".into()));}
            self.writes.fetch_add(1,Ordering::SeqCst);self.active.store(true,Ordering::SeqCst);Ok(path(FAKE_ACTIVE))
        }
    }
    struct FakeSettings(Arc<AtomicBool>);
    #[zbus::interface(name="org.freedesktop.NetworkManager.Settings")]
    impl FakeSettings{
        fn list_connections(&self)->Vec<OwnedObjectPath>{
            let mut paths=vec![path(FAKE_PROFILE)];
            if self.0.load(Ordering::SeqCst){paths.push(path(FAKE_DUPLICATE));}paths
        }
    }
    struct FakeProfile;
    #[zbus::interface(name="org.freedesktop.NetworkManager.Settings.Connection")]
    impl FakeProfile{
        fn get_settings(&self)->Settings{
            HashMap::from([("connection".into(),HashMap::from([("id".into(),text("Saved WiFi")),("type".into(),text("802-11-wireless"))]))])
        }
    }
    struct FakeConnectedDevice(Arc<AtomicBool>);
    #[zbus::interface(name="org.freedesktop.NetworkManager.Device")]
    impl FakeConnectedDevice{
        #[zbus(property)]fn device_type(&self)->u32{2}
        #[zbus(property)]fn state(&self)->u32{if self.0.load(Ordering::SeqCst){100}else{30}}
        #[zbus(property)]fn active_connection(&self)->OwnedObjectPath{if self.0.load(Ordering::SeqCst){path(FAKE_ACTIVE)}else{path("/")}}
    }
    struct FakeActive(&'static str, &'static str);
    #[zbus::interface(name="org.freedesktop.NetworkManager.Connection.Active")]
    impl FakeActive{
        #[zbus(property)]fn connection(&self)->OwnedObjectPath{path(self.0)}
        #[zbus(property)]fn state(&self)->u32{2}
        #[zbus(property)]fn id(&self)->String{self.1.into()}
    }

    fn request(verb:&str,setting:&str)->RadioRequest{
        RadioRequest::parse(&json!({"version":1,"kind":"device-action","requestId":1,"verb":verb,"setting":setting})).unwrap()
    }
    #[tokio::test(flavor="current_thread")]
    #[ignore = "requires private dbus-daemon"]
    async fn private_bus_wifi_saved_profile_activation(){
        let bus=PrivateBus::start();
        let active=Arc::new(AtomicBool::new(false));
        let duplicate=Arc::new(AtomicBool::new(false));
        let writes=Arc::new(AtomicUsize::new(0));
        let _server=zbus::connection::Builder::address(bus.address.as_str()).unwrap().name(NM).unwrap()
            .serve_at(NM_PATH,FakeActivation{active:active.clone(),writes:writes.clone(),multi_adapter:true}).unwrap()
            .serve_at(SETTINGS_PATH,FakeSettings(duplicate.clone())).unwrap()
            .serve_at(FAKE_PROFILE,FakeProfile).unwrap().serve_at(FAKE_DUPLICATE,FakeProfile).unwrap()
            .serve_at(FAKE_WIFI,FakeConnectedDevice(active)).unwrap()
            .serve_at(FIRST_WIFI,ObservedDevice { kind:2, connection:path(FIRST_ACTIVE), delay:Duration::ZERO,
                concurrent:Arc::new(AtomicUsize::new(0)), peak:Arc::new(AtomicUsize::new(0)) }).unwrap()
            .serve_at(FIRST_ACTIVE,FakeActive(FAKE_DUPLICATE,"First WiFi")).unwrap()
            .serve_at(FAKE_ACTIVE,FakeActive(FAKE_PROFILE,"Saved WiFi")).unwrap().build().await.unwrap();
        let client=bus.client().await;
        assert_eq!(radio_action(&client,&request("wifi-connect","Not saved")).await.1,"target-unavailable");
        duplicate.store(true,Ordering::SeqCst);
        assert_eq!(radio_action(&client,&request("wifi-connect","Saved WiFi")).await.1,"ambiguous-target");
        assert_eq!(writes.load(Ordering::SeqCst),0);
        duplicate.store(false,Ordering::SeqCst);
        let (value,error)=radio_action(&client,&request("wifi-connect","Saved WiFi")).await;
        assert_eq!(error,"");
        let reply = request("wifi-connect","Saved WiFi").reply(true,error,value.as_ref());
        assert_eq!(reply["value"]["wifi"]["name"],"First WiFi");
        assert_eq!(reply["confirmedProfile"],"Saved WiFi");
        assert_eq!(radio_action(&client,&request("wifi-connect","Saved WiFi")).await.1,"");
        assert_eq!(writes.load(Ordering::SeqCst),1);
    }

    #[tokio::test(flavor="current_thread")]
    #[ignore = "requires private dbus-daemon"]
    async fn private_bus_wifi_saved_profile_rejects_wrong_activation_object() {
        let bus = PrivateBus::start();
        let _server = zbus::connection::Builder::address(bus.address.as_str()).unwrap().name(NM).unwrap()
            .serve_at(NM_PATH, FakeActivation { active:Arc::new(AtomicBool::new(true)),
                writes:Arc::new(AtomicUsize::new(0)), multi_adapter:true }).unwrap()
            .serve_at(FIRST_ACTIVE, FakeActive(FAKE_DUPLICATE,"Saved WiFi")).unwrap()
            .serve_at(FAKE_ACTIVE, FakeActive(FAKE_PROFILE,"Saved WiFi")).unwrap().build().await.unwrap();
        let client = bus.client().await;
        let owner = unique_owner(&client,NM).await.unwrap().unwrap();
        // Another active object uses the requested profile, but the object
        // returned by ActivateConnection points at a different settings path.
        assert_eq!(wait_saved_activation(&client,&owner,&path(FAKE_PROFILE),&path(FIRST_ACTIVE),
            None,Instant::now()+Duration::from_secs(2)).await,Err("unconfirmed"));
    }

    struct DelayedSavedActive {
        ready: Arc<AtomicBool>,
        observed: Arc<tokio::sync::Notify>,
        reads: Arc<AtomicUsize>,
    }
    #[zbus::interface(name="org.freedesktop.NetworkManager.Connection.Active")]
    impl DelayedSavedActive {
        #[zbus(property)] fn connection(&self) -> OwnedObjectPath { path(FAKE_PROFILE) }
        #[zbus(property)] fn state(&self) -> u32 {
            let state = if self.ready.load(Ordering::SeqCst) { 2 } else { 1 };
            self.reads.fetch_add(1, Ordering::SeqCst);
            self.observed.notify_one();
            state
        }
    }

    #[tokio::test(flavor="current_thread")]
    #[ignore = "requires private dbus-daemon"]
    async fn private_bus_saved_wifi_activation_signal_and_poll_fallback() {
        let bus = PrivateBus::start();
        let ready = Arc::new(AtomicBool::new(false));
        let reads = Arc::new(AtomicUsize::new(0));
        let observed = Arc::new(tokio::sync::Notify::new());
        let server = zbus::connection::Builder::address(bus.address.as_str()).unwrap().name(NM).unwrap()
            .serve_at(NM_PATH, FakeActivation { active: ready.clone(), writes: Arc::new(AtomicUsize::new(0)), multi_adapter:false }).unwrap()
            .serve_at(FAKE_ACTIVE, DelayedSavedActive { ready: ready.clone(), reads: reads.clone(), observed: observed.clone() }).unwrap()
            .build().await.unwrap();
        let client = bus.client().await;
        let owner = unique_owner(&client, NM).await.unwrap().unwrap();
        let profile = path(FAKE_PROFILE);
        let active = path(FAKE_ACTIVE);
        let mut samples = [Vec::new(), Vec::new()];
        for round in 0..5 {
            for mode in if round % 2 == 0 { [0,1] } else { [1,0] } {
                ready.store(false, Ordering::SeqCst);
                reads.store(0, Ordering::SeqCst);
                // Drain any notification from the preceding verification.
                while observed.notified().now_or_never().is_some() {}
                let changes = if mode == 1 {
                    Some(saved_activation_changes(&client, &owner, &active).await.expect("match"))
                } else { None };
                let started = Instant::now();
                let controller = async {
                    observed.notified().await;
                    tokio::time::sleep(Duration::from_millis(20)).await;
                    ready.store(true, Ordering::SeqCst);
                    if mode == 1 {
                        server.emit_signal(None::<zbus::names::BusName<'_>>, FAKE_ACTIVE,
                            ACTIVE_CONNECTION, "StateChanged", &(2u32,0u32)).await.unwrap();
                    }
                };
                let (result, _) = tokio::time::timeout(Duration::from_secs(2),
                    async { tokio::join!(wait_saved_activation(&client,&owner,&profile,&active,changes,
                        started+Duration::from_secs(2)), controller) }).await.unwrap();
                assert_eq!(result,Ok(()));
                let ms=started.elapsed().as_secs_f64()*1000.0;
                if round>0 { samples[mode].push(ms); }
                assert!(reads.load(Ordering::SeqCst)>=2);
            }
        }
        println!("saved activation poll_ms={:?}, signal_ms={:?}",samples[0],samples[1]);

        // A signal claiming success cannot authorize a still-inactive object.
        ready.store(false,Ordering::SeqCst);
        let changes=saved_activation_changes(&client,&owner,&active).await.unwrap();
        server.emit_signal(None::<zbus::names::BusName<'_>>,FAKE_ACTIVE,
            ACTIVE_CONNECTION,"StateChanged",&(2u32,0u32)).await.unwrap();
        assert_eq!(wait_saved_activation(&client,&owner,&profile,&active,Some(changes),
            Instant::now()+Duration::from_millis(60)).await,Err("unconfirmed"));

        // A missing signal still converges through the ordinary poll.
        let changes=saved_activation_changes(&client,&owner,&active).await.unwrap();
        let controller=async {
            tokio::time::sleep(Duration::from_millis(30)).await;
            ready.store(true,Ordering::SeqCst);
        };
        let (result,_) = tokio::join!(wait_saved_activation(&client,&owner,&profile,&active,
            Some(changes),Instant::now()+Duration::from_secs(2)),controller);
        assert_eq!(result,Ok(()));
    }

    // Separate D-Bus objects share a barrier: a serial GetSettings loop
    // cannot complete even its first call until the second read starts.
    struct ConcurrentProfile {
        gate: Arc<tokio::sync::Barrier>,
        name: &'static str,
    }
    #[zbus::interface(name="org.freedesktop.NetworkManager.Settings.Connection")]
    impl ConcurrentProfile {
        async fn get_settings(&self) -> Settings {
            self.gate.wait().await;
            HashMap::from([("connection".into(), HashMap::from([
                ("id".into(), text(self.name)),
                ("type".into(), text("802-11-wireless")),
            ]))])
        }
    }

    #[tokio::test(flavor="current_thread")]
    #[ignore = "requires private dbus-daemon"]
    async fn private_bus_saved_wifi_profile_reads_overlap() {
        let bus = PrivateBus::start();
        let gate = Arc::new(tokio::sync::Barrier::new(2));
        let _server = zbus::connection::Builder::address(bus.address.as_str()).unwrap()
            .name(NM).unwrap()
            .serve_at(SETTINGS_PATH, FakeSettings(Arc::new(AtomicBool::new(true)))).unwrap()
            .serve_at(FAKE_PROFILE, ConcurrentProfile { gate: gate.clone(), name: "Saved WiFi" }).unwrap()
            .serve_at(FAKE_DUPLICATE, ConcurrentProfile { gate, name: "Other WiFi" }).unwrap()
            .build().await.unwrap();
        let client = bus.client().await;
        let owner = unique_owner(&client, NM).await.unwrap().unwrap();
        let result = tokio::time::timeout(Duration::from_secs(3),
            saved_wifi_path(&client, &owner, "Saved WiFi")).await
            .expect("independent profile reads must overlap");
        assert_eq!(result.unwrap().as_str(), FAKE_PROFILE);
    }

    #[tokio::test(flavor="current_thread")]
    #[ignore = "requires private dbus-daemon"]
    async fn private_bus_saved_wifi_profile_missing_read_fails_closed() {
        let bus = PrivateBus::start();
        // The list advertises two paths, but the second object is missing.
        // A valid first match alone is not enough to authorize activation.
        let _server = zbus::connection::Builder::address(bus.address.as_str()).unwrap()
            .name(NM).unwrap()
            .serve_at(SETTINGS_PATH, FakeSettings(Arc::new(AtomicBool::new(true)))).unwrap()
            .serve_at(FAKE_PROFILE, FakeProfile).unwrap()
            .build().await.unwrap();
        let client = bus.client().await;
        let owner = unique_owner(&client, NM).await.unwrap().unwrap();
        let result = tokio::time::timeout(Duration::from_secs(3),
            saved_wifi_path(&client, &owner, "Saved WiFi")).await.unwrap();
        assert_eq!(result.unwrap_err(), "unavailable");
    }

    const FAKE_BT:&str="/org/bluez/hci0/dev_00_11_22_33_44_55";
    struct FakeAdapter;
    #[zbus::interface(name="org.bluez.Adapter1")]
    impl FakeAdapter{#[zbus(property)]fn powered(&self)->bool{true}}
    #[derive(Clone)]
    struct FakeBt{connected:Arc<AtomicBool>,paired:Arc<AtomicBool>,writes:Arc<AtomicUsize>}
    #[zbus::interface(name="org.bluez.Device1")]
    impl FakeBt{
        #[zbus(property)]fn paired(&self)->bool{self.paired.load(Ordering::SeqCst)}
        #[zbus(property)]fn connected(&self)->bool{self.connected.load(Ordering::SeqCst)}
        #[zbus(property)]fn address(&self)->String{"00:11:22:33:44:55".into()}
        #[zbus(property)]fn alias(&self)->String{"Fixture headset".into()}
        fn connect(&self){self.writes.fetch_add(1,Ordering::SeqCst);self.connected.store(true,Ordering::SeqCst);}
        fn disconnect(&self){self.writes.fetch_add(1,Ordering::SeqCst);self.connected.store(false,Ordering::SeqCst);}
    }
    struct FakeBluezManager(FakeBt);
    #[zbus::interface(name="org.freedesktop.DBus.ObjectManager")]
    impl FakeBluezManager{
        fn get_managed_objects(&self)->zbus::fdo::ManagedObjects{
            let mut result=zbus::fdo::ManagedObjects::new();
            result.insert(path("/org/bluez/hci0"),HashMap::from([("org.bluez.Adapter1".try_into().unwrap(),HashMap::from([("Powered".into(),OwnedValue::from(true))]))]));
            result.insert(path(FAKE_BT),HashMap::from([("org.bluez.Device1".try_into().unwrap(),HashMap::from([
                ("Address".into(),text("00:11:22:33:44:55")),("Alias".into(),text("Fixture headset")),
                ("Icon".into(),text("audio-headset")),
                ("Paired".into(),OwnedValue::from(self.0.paired.load(Ordering::SeqCst))),
                ("Connected".into(),OwnedValue::from(self.0.connected.load(Ordering::SeqCst)))
            ])), ("org.bluez.Battery1".try_into().unwrap(),HashMap::from([
                ("Percentage".into(), OwnedValue::from(64u8))
            ]))]));
            result
        }
    }
    #[tokio::test(flavor="current_thread")]
    #[ignore = "requires private dbus-daemon"]
    async fn private_bus_bluetooth_paired_device_only(){
        let bus=PrivateBus::start();
        let state=FakeBt{connected:Arc::new(AtomicBool::new(false)),paired:Arc::new(AtomicBool::new(false)),writes:Arc::new(AtomicUsize::new(0))};
        let _server=zbus::connection::Builder::address(bus.address.as_str()).unwrap().name(BLUEZ).unwrap()
            .serve_at("/",FakeBluezManager(state.clone())).unwrap()
            .serve_at("/org/bluez/hci0",FakeAdapter).unwrap().serve_at(FAKE_BT,state.clone()).unwrap().build().await.unwrap();
        let client=bus.client().await;
        let address="00:11:22:33:44:55";
        assert_eq!(radio_action(&client,&request("bt-connect",address)).await.1,"target-unavailable");
        assert_eq!(state.writes.load(Ordering::SeqCst),0);
        state.paired.store(true,Ordering::SeqCst);
        let (value,error)=radio_action(&client,&request("bt-connect",address)).await;
        assert_eq!(error,"");
        let value = value.unwrap();
        assert_eq!(value["btDevices"][0]["connected"],true);
        assert_eq!(value["btDevices"][0]["batteryPercent"],64);
        assert_eq!(value["btDevices"][0]["kind"],"audio");
        assert_eq!(value["pairingControl"],false,"no AgentManager1, no pairing UI");
        assert_eq!(radio_action(&client,&request("bt-connect",address)).await.1,"");
        let (value,error) = radio_action(&client,&request("bt-disconnect",address)).await;
        assert_eq!(error,"");
        let value = value.unwrap();
        assert!(value["btDevices"][0].get("batteryPercent").is_none());
        assert_eq!(value["btDevices"][0]["kind"],"audio");
        assert_eq!(state.writes.load(Ordering::SeqCst),2);
    }

    struct FakeProfiles{active:Arc<std::sync::Mutex<String>>,writes:Arc<AtomicUsize>}
    #[zbus::interface(name="org.freedesktop.UPower.PowerProfiles")]
    impl FakeProfiles{
        #[zbus(property)]fn active_profile(&self)->String{self.active.lock().unwrap().clone()}
        #[zbus(property)]fn set_active_profile(&self,value:String)->zbus::Result<()>{
            self.writes.fetch_add(1,Ordering::SeqCst);*self.active.lock().unwrap()=value;Ok(())
        }
        #[zbus(property)]fn profiles(&self)->Vec<Properties>{
            ["balanced","power-saver"].into_iter().map(|name|HashMap::from([("Profile".into(),text(name))])).collect()
        }
    }
    #[tokio::test(flavor="current_thread")]
    #[ignore = "requires private dbus-daemon"]
    async fn private_bus_power_profile_supported_values_only(){
        let bus=PrivateBus::start();
        let writes=Arc::new(AtomicUsize::new(0));
        let _server=zbus::connection::Builder::address(bus.address.as_str()).unwrap().name(PPD).unwrap()
            .serve_at(PPD_PATH,FakeProfiles{active:Arc::new(std::sync::Mutex::new("balanced".into())),writes:writes.clone()}).unwrap()
            .build().await.unwrap();
        let client=bus.client().await;
        assert_eq!(radio_action(&client,&request("power-profile","performance")).await.1,"target-unavailable");
        assert_eq!(writes.load(Ordering::SeqCst),0);
        let (value,error)=radio_action(&client,&request("power-profile","power-saver")).await;
        assert_eq!(error,"");assert_eq!(value.unwrap()["powerProfile"],"power-saver");
        assert_eq!(radio_action(&client,&request("power-profile","power-saver")).await.1,"");
        assert_eq!(writes.load(Ordering::SeqCst),1);
    }

    #[test]
    fn radio_protocol_only_accepts_absolute_allowlisted_actions(){
        let request=json!({"version":1,"kind":"device-action","requestId":1,"verb":"wifi","setting":"on"});
        let req=RadioRequest::parse(&request).unwrap();
        assert_eq!(req.service,NM);
        assert!(req.enabled);
        for (field,value) in [("verb",json!("shutdown")),("setting",json!("toggle")),("requestId",json!(0)),("version",json!(2))]{
            let mut malformed=request.clone();malformed[field]=value;
            assert!(RadioRequest::parse(&malformed).is_none());
        }
        let mut extra=request.clone();extra["path"]=json!("/other");
        assert!(RadioRequest::parse(&extra).is_none());
        assert!(RadioRequest::parse(&json!({"version":1,"kind":"device-action","requestId":1,"verb":"wifi-connect","setting":"Saved profile"})).is_some());
        assert!(RadioRequest::parse(&json!({"version":1,"kind":"device-action","requestId":1,"verb":"bt-connect","setting":"00:11:22:33:44:55"})).is_some());
        assert!(RadioRequest::parse(&json!({"version":1,"kind":"device-action","requestId":1,"verb":"bt-connect","setting":"--help"})).is_none());
        assert!(!matches_radio(NM,&json!({"wifi":{"enabled":true,"blocked":true}}),true));
        assert!(matches_radio(BLUEZ,&json!({"bluetooth":{"enabled":false},"radioControl":true}),false));
        assert!(!matches_radio(BLUEZ,&json!({"bluetooth":{"enabled":false},"radioControl":false}),false));
        assert!(!matches_radio(NM,&json!({"wifi":{"enabled":false,"blocked":true},"radioControl":true,"radioSetting":true}),false));
        assert!(matches_radio(NM,&json!({"wifi":{"enabled":false,"blocked":true},"radioControl":true,"radioSetting":false}),false));
        assert!(!matches_radio(BLUEZ,&json!({"bluetooth":null}),false));
    }
    #[test]
    fn cpu_samples_and_deltas_handle_invalid_and_wrapped_counters() {
        let first = parse_cpu("cpu 100 20 30 400 10 5 6 9 20 10\ncpu0 1 2 3 4").unwrap();
        let next = parse_cpu("cpu 120 20 40 460 20 5 6 9 999 999").unwrap();
        assert_eq!(cpu_percent(first, next), Some(30));
        assert_eq!(cpu_percent(first, first), None);
        assert_eq!(cpu_percent(next, first), None);
        let sample = |line| parse_cpu(line).unwrap();
        assert_eq!(cpu_percent(sample("cpu 2 0 0 8"), sample("cpu 1 0 0 19")), None);
        assert_eq!(cpu_percent(sample("cpu 18446744073709551615 0 0 0"), sample("cpu 1 0 0 0")), None);
        assert_eq!(cpu_percent(sample("cpu 0 0 0 0"), sample("cpu 18446744073709551615 0 0 0")), Some(100));
        let short = sample("cpu 1 2 3 4");
        assert_eq!((short.total, short.idle, short.count), (10, 4, 4));
        for invalid in ["", "cpu0 1 2 3 4", "cpu 1 2 3", "cpu 1 2 nope 4", "cpu 18446744073709551615 1 0 0"] {
            assert_eq!(parse_cpu(invalid), None);
        }
    }

    #[test]
    fn cpu_counter_resets_and_changed_shape_require_a_new_baseline() {
        let first = parse_cpu("cpu 100 20 30 400 10 5 6 9").unwrap();
        let reset = parse_cpu("cpu 90 20 80 450 10 5 6 9").unwrap();
        assert_eq!(cpu_percent(first, reset), None);
        let recovered = parse_cpu("cpu 100 20 80 490 10 5 6 9").unwrap();
        assert_eq!(cpu_percent(reset, recovered), Some(20));
        assert_eq!(cpu_percent(first, parse_cpu("cpu 120 20 30 450 5 5 6 9").unwrap()), None);
        assert_eq!(cpu_percent(first, parse_cpu("cpu 120 20 30 450").unwrap()), None);
    }

    #[test]
    fn uptime_and_cpu_sampling_gaps_require_a_new_baseline() {
        assert_eq!(parse_uptime("100.25 899.00"), Some(100.25));
        for invalid in ["", "NaN 0", "inf 0", "-1 0", "broken 0"] {
            assert_eq!(parse_uptime(invalid), None);
        }
        let first = parse_cpu("cpu 10 0 0 90").unwrap();
        let next = parse_cpu("cpu 60 0 0 140").unwrap();
        let third = parse_cpu("cpu 70 0 0 230").unwrap();
        for at in [99.0, 100.0, 107.51, 3600.0] {
            let mut previous = Some((first, 100.0));
            assert_eq!(observe_cpu(&mut previous, Some(next), Some(at)), None);
            assert_eq!(previous, Some((next, at)));
            assert_eq!(observe_cpu(&mut previous, Some(third), Some(at + 5.0)), Some(10));
        }
        for at in [101.0, 105.0, 107.5] {
            let mut previous = Some((first, 100.0));
            assert_eq!(observe_cpu(&mut previous, Some(next), Some(at)), Some(50));
        }
        let mut previous = Some((first, 100.0));
        assert_eq!(observe_cpu(&mut previous, Some(next), None), None);
        assert_eq!(previous, None);
        assert_eq!(observe_cpu(&mut previous, Some(next), Some(105.0)), None);
        assert_eq!(observe_cpu(&mut previous, None, Some(110.0)), None);
        assert_eq!(previous, None);
    }

    #[test]
    fn memory_parsing_requires_valid_total_available_and_units() {
        assert_eq!(parse_memory("MemTotal: 8192 kB\nMemFree: 1 kB\nMemAvailable: 2048 kB\n"), Some((6, 8, 75)));
        assert_eq!(parse_memory("MemAvailable: 8192 kB\nMemTotal: 8192 kB"), Some((0, 8, 0)));
        assert_eq!(parse_memory("MemTotal: 18446744073709551615 kB\nMemAvailable: 0 kB").unwrap().2, 100);
        for invalid in ["", "MemTotal: 100 kB", "MemAvailable: 10 kB", "MemTotal: 0 kB\nMemAvailable: 0 kB", "MemTotal: 1 kB\nMemAvailable: 2 kB", "MemTotal: 1 MB\nMemAvailable: 0 kB", "MemTotal: nope kB\nMemAvailable: 0 kB", "MemTotal: 1 kB\nMemTotal: 1 kB\nMemAvailable: 0 kB"] {
            assert_eq!(parse_memory(invalid), None);
        }
    }

    #[test]
    fn wifi_state_maps_boundaries_and_prioritizes_connected_devices() {
        for state in [0, 10, 20, 30, 39, 91, 99, 101, 110, 120, u32::MAX] {
            assert_eq!(wifi_state(true, &[state]), "disconnected");
            assert_eq!(wifi_state(false, &[state]), "blocked");
        }
        for state in 40..=90 { assert_eq!(wifi_state(true, &[state]), "connecting"); }
        assert_eq!(wifi_state(true, &[100]), "connected");
        assert_eq!(wifi_state(false, &[100]), "blocked");
        assert_eq!(wifi_state(true, &[]), "disconnected");
        assert_eq!(wifi_state(true, &[40, 100, 30]), "connected");
        assert_eq!(wifi_state(true, &[30, 90]), "connecting");
    }

    #[test]
    fn connectivity_and_capability_values_are_normalized_conservatively() {
        for (input, expected) in [(None,"unknown"),(Some(0),"unknown"),(Some(1),"none"),
            (Some(2),"portal"),(Some(3),"limited"),(Some(4),"full"),(Some(5),"unknown"),(Some(u32::MAX),"unknown")] {
            assert_eq!(connectivity(input), expected);
        }
        assert!(capability(Some("yes")));
        for value in [None, Some("challenge"), Some("no"), Some("na"), Some(""), Some("YES"), Some("unknown")] { assert!(!capability(value)); }
        assert_eq!(normalized_capabilities(false, Some("yes"), Some("yes"), Some("yes")), json!({"powerCapabilities":{"sessionVerified":false,"available":false,"suspend":false,"reboot":false,"powerOff":false}}));
        assert_eq!(normalized_capabilities(true, Some("challenge"), None, Some("no")), json!({"powerCapabilities":{"sessionVerified":true,"available":true,"suspend":false,"reboot":false,"powerOff":false}}));
        assert_eq!(normalized_capabilities(true, Some("na"), Some("yes"), Some("yes")), json!({"powerCapabilities":{"sessionVerified":true,"available":true,"suspend":false,"reboot":true,"powerOff":true}}));
    }

    #[test]
    fn blocked_session_actions_never_become_executable_or_extend_auth_challenges() {
        let result = normalized_capabilities(true, Some("inhibited"), Some("inhibited"), Some("inhibitor-blocked"));
        assert_eq!(result["powerCapabilities"], json!({
            "sessionVerified":true, "available":true, "suspend":false, "reboot":false, "powerOff":false,
            "sessionBlocked":["reboot", "poweroff"]
        }));
        let mixed = normalized_capabilities(true, None, Some("yes"), Some("inhibited"));
        assert_eq!(mixed["powerCapabilities"]["sessionBlocked"], json!(["poweroff"]));
        assert_eq!(mixed["powerCapabilities"]["reboot"], true);
        for result in [
            normalized_capabilities(false, None, Some("inhibited"), Some("inhibitor-blocked")),
            normalized_capabilities(true, None, Some("challenge-inhibitor-blocked"), Some("challenge")),
        ] {
            assert!(result["powerCapabilities"].get("sessionBlocked").is_none());
            assert_eq!(result["powerCapabilities"]["reboot"], false);
            assert_eq!(result["powerCapabilities"]["powerOff"], false);
        }
    }

    #[test]
    fn retry_only_transient_failures_and_reset_after_recovery() {
        let now=tokio::time::Instant::now();
        let mut state=Recovery::default();
        assert!(state.observe(Reading::Absent,now).is_none());
        assert_eq!(state.next,None);
        for expected in [2,4,8,16,30,30] {
            assert!(state.observe(Reading::Failed,now).is_none());
            assert_eq!(state.next,Some(now+Duration::from_secs(expected)));
        }
        assert_eq!(state.observe(Reading::Ready(json!({"wifi":null})),now),Some(json!({"wifi":null})));
        assert_eq!(state.next,None);
        assert_eq!(state.failures,0);
        state.observe(Reading::Failed,now);
        assert_eq!(state.next,Some(now+Duration::from_secs(2)));
        state.observe(Reading::Absent,now);
        assert_eq!(state.next,None);
    }
    #[test]
    fn validates_bluetooth_addresses_and_missing_service_records() {
        assert!(valid_mac("00:11:22:AA:bb:cc"));
        assert!(!valid_mac("00:11:22:33:44"));
        assert!(!valid_mac("--help"));
        assert_eq!(record(NM,None),json!({"version":1,"kind":"device","service":"network","ok":false,"value":null,"parallelActions":true}));
        assert_eq!(record(BLUEZ,Some(json!({"bluetooth":null,"btDevices":[]})))["ok"],true);
    }
}
