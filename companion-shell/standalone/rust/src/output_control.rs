// SPDX-License-Identifier: MIT
//! `--outputctl`: experimental output scale/rotation adapters.
//!
//! Replaces `standalone/outputctl.py` with the same command line, JSON replies,
//! exit codes and safety rules. Query and preview run in any standalone session.
//! Apply runs only in a generated managed session, under a private lock, with a
//! bounded confirmation and a verified rollback. Other backends require one
//! enabled output; the Marshmallow compositor edits one chosen output among
//! several, may also select one of the modes that output advertises, and may
//! place it beside another output (left, right, above or below, edge-aligned).
//! No enable/disable, mirroring, primary-output choice, arbitrary compositor
//! commands or config edits.
//!
//! `--restore` (Marshmallow compositor, never in safe mode) re-applies
//! settings the user already confirmed for the same monitor: the same checked
//! transaction, but kept unless `REVERT` arrives within the 15 seconds.
use crate::auto_lock::{boottime, managed_ready};
use serde::de::{self, Deserialize, Deserializer, MapAccess, SeqAccess, Visitor};
use serde_json::{json, Map, Number, Value};
use std::{
    collections::BTreeSet,
    env, fmt,
    fs::{File, OpenOptions},
    io::{self, Write},
    os::unix::{
        fs::{MetadataExt, OpenOptionsExt},
        io::{AsRawFd, RawFd},
    },
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc,
    },
    thread,
    time::Duration,
};

pub(crate) const BACKENDS: [&str; 6] = ["kwin", "wayfire", "labwc", "hyprland", "niri", "marshmallow"];
pub(crate) const ROTATIONS: [&str; 4] = ["normal", "90", "180", "270"];
const COMMAND_LIMIT: Duration = Duration::from_secs(5);
const VERIFY_PAUSE: Duration = Duration::from_millis(200);
const CONFIRM_SECONDS: f64 = 15.0;
const FAILED: &str = "Output control failed; check the current state and use your recovery TTY if needed: ";
const USAGE: &str = "usage: marshmallow-daemon --outputctl [-h] [--output OUTPUT] [--scale SCALE] \
[--rotation {normal,90,180,270}] [--mode WIDTHxHEIGHT@REFRESH] [--place {left,right,above,below}:OUTPUT] \
[--apply] [--gui-confirm] [--restore] [--expected-state EXPECTED_STATE] [--preview]";
/// Bounds what an EDID string or a mode list may add to a preview.
const TEXT_LIMIT: usize = 128;
const MODE_LIMIT: usize = 256;
/// The Marshmallow compositor accepts output positions within this bound.
const LAYOUT_LIMIT: i64 = 65536;

/// One enabled output as the compositor reports it.
#[derive(Clone, Debug, PartialEq)]
pub(crate) struct Output {
    pub name: String,
    pub scale: f64,
    pub rotation: &'static str,
    /// KWin writes by numeric ID, not connector name.
    pub id: Option<i64>,
    /// Hyprland rewrites the whole monitor rule: keep its mode and position.
    /// wlr-randr backends report the current mode as `WxH@R`, where `R` is
    /// the refresh rate exactly as wlr-randr printed it.
    pub mode: Option<String>,
    /// `XxY` in the compositor's logical layout. Kept for Hyprland and, of the
    /// wlr-randr backends, only for the Marshmallow compositor, which places
    /// outputs; Wayfire and labwc may lay outputs out on their own.
    pub position: Option<String>,
    /// wlr-randr backends: monitor identity, when the compositor reports it.
    pub make: Option<String>,
    pub model: Option<String>,
    /// wlr-randr backends: the EDID serial, when the monitor reports one.
    pub serial: Option<String>,
    /// wlr-randr backends: every advertised mode, in the compositor's order.
    /// Empty unless exactly one advertised mode is current.
    pub modes: Vec<String>,
}

impl Output {
    pub(crate) fn to_json(&self) -> Value {
        let mut map = Map::new();
        map.insert("name".into(), Value::String(self.name.clone()));
        map.insert("scale".into(), Number::from_f64(self.scale).map_or(Value::Null, Value::Number));
        map.insert("rotation".into(), Value::String(self.rotation.into()));
        if let Some(id) = self.id {
            map.insert("id".into(), Value::from(id));
        }
        if let Some(mode) = &self.mode {
            map.insert("mode".into(), Value::String(mode.clone()));
        }
        if let Some(position) = &self.position {
            map.insert("position".into(), Value::String(position.clone()));
        }
        if let Some(make) = &self.make {
            map.insert("make".into(), Value::String(make.clone()));
        }
        if let Some(model) = &self.model {
            map.insert("model".into(), Value::String(model.clone()));
        }
        if let Some(serial) = &self.serial {
            map.insert("serial".into(), Value::String(serial.clone()));
        }
        if !self.modes.is_empty() {
            map.insert("modes".into(), Value::Array(self.modes.iter().cloned().map(Value::String).collect()));
        }
        Value::Object(map)
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) enum Fail {
    Value(String),
    /// A different or unavailable Niri observation invalidates the write lease.
    Conflict(String),
    /// SIGTERM, SIGHUP or SIGINT during a transaction.
    Interrupted,
}

impl fmt::Display for Fail {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Value(message) | Self::Conflict(message) => formatter.write_str(message),
            Self::Interrupted => formatter.write_str("interrupted"),
        }
    }
}

pub(crate) type Outcome<T> = Result<T, Fail>;

pub(crate) fn bad(message: impl Into<String>) -> Fail {
    Fail::Value(message.into())
}

fn conflict(message: &str) -> Fail {
    Fail::Conflict(message.into())
}

fn rotation(value: &str) -> Option<&'static str> {
    ROTATIONS.iter().copied().find(|candidate| *candidate == value)
}

pub(crate) fn valid_name(name: &str) -> bool {
    let bytes = name.as_bytes();
    (1..=128).contains(&bytes.len())
        && bytes[0].is_ascii_alphanumeric()
        && bytes[1..].iter().all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'_' | b'.' | b'-'))
}

pub(crate) fn valid_scale(scale: f64) -> bool {
    (0.5..=4.0).contains(&scale)
}

pub(crate) fn row(name: &str, scale: Option<f64>, rotation_name: Option<&str>) -> Outcome<Output> {
    let rotation_value = rotation_name.and_then(rotation);
    match (scale, rotation_value) {
        (Some(scale), Some(rotation)) if valid_name(name) && valid_scale(scale) => Ok(Output {
            name: name.into(),
            scale,
            rotation,
            id: None,
            mode: None,
            position: None,
            make: None,
            model: None,
            serial: None,
            modes: Vec::new(),
        }),
        _ => Err(bad("unsupported output name, scale or rotation")),
    }
}

// ---- JSON that refuses duplicate object keys --------------------------------

struct Strict(Value);

impl<'de> Deserialize<'de> for Strict {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        deserializer.deserialize_any(StrictVisitor).map(Strict)
    }
}

struct StrictVisitor;

impl<'de> Visitor<'de> for StrictVisitor {
    type Value = Value;

    fn expecting(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str("JSON without duplicate object keys")
    }
    fn visit_bool<E>(self, value: bool) -> Result<Value, E> {
        Ok(Value::Bool(value))
    }
    fn visit_i64<E>(self, value: i64) -> Result<Value, E> {
        Ok(Value::from(value))
    }
    fn visit_u64<E>(self, value: u64) -> Result<Value, E> {
        Ok(Value::from(value))
    }
    fn visit_f64<E: de::Error>(self, value: f64) -> Result<Value, E> {
        Number::from_f64(value).map(Value::Number).ok_or_else(|| E::custom("non-finite number"))
    }
    fn visit_str<E>(self, value: &str) -> Result<Value, E> {
        Ok(Value::String(value.into()))
    }
    fn visit_string<E>(self, value: String) -> Result<Value, E> {
        Ok(Value::String(value))
    }
    fn visit_unit<E>(self) -> Result<Value, E> {
        Ok(Value::Null)
    }
    fn visit_none<E>(self) -> Result<Value, E> {
        Ok(Value::Null)
    }
    fn visit_seq<A: SeqAccess<'de>>(self, mut sequence: A) -> Result<Value, A::Error> {
        let mut items = Vec::new();
        while let Some(Strict(item)) = sequence.next_element()? {
            items.push(item);
        }
        Ok(Value::Array(items))
    }
    fn visit_map<A: MapAccess<'de>>(self, mut access: A) -> Result<Value, A::Error> {
        let mut map = Map::new();
        while let Some(key) = access.next_key::<String>()? {
            let Strict(value) = access.next_value()?;
            if map.insert(key, value).is_some() {
                return Err(de::Error::custom("duplicate output JSON field"));
            }
        }
        Ok(Value::Object(map))
    }
}

pub(crate) fn strict_json(raw: &str) -> Outcome<Value> {
    serde_json::from_str::<Strict>(raw)
        .map(|Strict(value)| value)
        .map_err(|error| bad(format!("invalid output JSON: {error}")))
}

/// A JSON integer (never a boolean or a float), as Python's `type(v) is int`.
fn json_int(value: Option<&Value>) -> Option<i128> {
    let number = value?.as_number()?;
    number.as_i64().map(i128::from).or_else(|| number.as_u64().map(i128::from))
}

/// A JSON integer or float (never a boolean).
fn json_number(value: Option<&Value>) -> Option<f64> {
    value?.as_number()?.as_f64()
}

fn required<'a>(item: &'a Map<String, Value>, key: &str) -> Outcome<&'a Value> {
    item.get(key).ok_or_else(|| bad(format!("missing output field {key}")))
}

// ---- parsing ------------------------------------------------------------------

/// Disabled heads still own their names. Validate before filtering the active
/// subset: a duplicated name cannot identify a unique command.
fn observe_output_name<'a>(name: Option<&'a Value>, seen: &mut BTreeSet<String>) -> Outcome<&'a str> {
    match name.and_then(Value::as_str) {
        Some(name) if !name.is_empty() && seen.insert(name.into()) => Ok(name),
        _ => Err(bad("ambiguous output name")),
    }
}

/// EDID text for display only: printable, bounded, never a control or
/// bidirectional formatting character. Anything else is simply not shown.
fn display_text(value: &str) -> Option<String> {
    let value = value.trim();
    let hidden = |c: char| c.is_control() || matches!(c, '\u{061c}' | '\u{200e}' | '\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}');
    (!value.is_empty() && value != "(null)" && value.chars().count() <= TEXT_LIMIT && !value.chars().any(hidden))
        .then(|| value.to_owned())
}

/// `WxH@R` and whether it is current, from a wlr-randr mode line such as
/// `1920x1080 px, 60.000000 Hz (preferred, current)`.
fn wlr_mode(line: &str) -> Option<(String, bool)> {
    let (size, rest) = line.split_once(" px, ")?;
    let (rate, flags) = rest.split_once(" Hz")?;
    let (width, height) = size.split_once('x')?;
    let digits = |text: &str| !text.is_empty() && text.len() <= 5 && text.bytes().all(|byte| byte.is_ascii_digit());
    if !digits(width) || !digits(height) {
        return None;
    }
    let (width, height) = (width.parse::<u32>().ok()?, height.parse::<u32>().ok()?);
    let (whole, fraction) = rate.split_once('.').map_or((rate, None), |(whole, fraction)| (whole, Some(fraction)));
    let fraction_ok = fraction.map_or(true, |fraction| !fraction.is_empty() && fraction.len() <= 6 && fraction.bytes().all(|byte| byte.is_ascii_digit()));
    if !digits(whole) || !fraction_ok || !(1..=65535).contains(&width) || !(1..=65535).contains(&height) {
        return None;
    }
    if !rate.parse::<f64>().is_ok_and(|rate| rate > 0.0 && rate < 1000.0) {
        return None;
    }
    let flags = flags.trim();
    let current = if flags.is_empty() {
        false
    } else {
        let inner = flags.strip_prefix('(')?.strip_suffix(')')?;
        inner.split(',').any(|flag| flag.trim() == "current")
    };
    Some((format!("{width}x{height}@{rate}"), current))
}

/// `XxY` from wlr-randr's `X,Y`, within the compositor's accepted range.
fn wlr_position(text: &str) -> Option<String> {
    let (x, y) = text.split_once(',')?;
    let (x, y) = (layout_coordinate(x)?, layout_coordinate(y)?);
    Some(format!("{x}x{y}"))
}

fn layout_coordinate(text: &str) -> Option<i64> {
    let digits = text.strip_prefix('-').unwrap_or(text);
    if digits.is_empty() || digits.len() > 6 || !digits.bytes().all(|byte| byte.is_ascii_digit()) {
        return None;
    }
    text.parse::<i64>().ok().filter(|value| value.abs() <= LAYOUT_LIMIT)
}

/// `(x, y)` of an `XxY` position.
pub(crate) fn parse_position(text: &str) -> Option<(i64, i64)> {
    let (x, y) = text.split_once('x')?;
    Some((layout_coordinate(x)?, layout_coordinate(y)?))
}

pub(crate) fn parse_wlr(text: &str) -> Outcome<Vec<Output>> {
    #[derive(Default)]
    struct Head {
        name: String,
        enabled: Option<bool>,
        scale: Option<Option<f64>>,
        rotation: Option<String>,
        make: Option<Option<String>>,
        model: Option<Option<String>>,
        serial: Option<Option<String>>,
        position: Option<Option<String>>,
        in_modes: bool,
        modes: Vec<(String, bool)>,
        malformed_mode: bool,
    }
    fn finish(head: Option<Head>, result: &mut Vec<Output>) -> Outcome<()> {
        let Some(head) = head else { return Ok(()) };
        match head.enabled {
            None => Err(bad("missing enabled state")),
            Some(false) => Ok(()),
            Some(true) => {
                let mut output = row(&head.name, head.scale.flatten(), head.rotation.as_deref())?;
                output.make = head.make.flatten();
                output.model = head.model.flatten();
                output.serial = head.serial.flatten();
                output.position = head.position.flatten();
                // Offer modes only from a list that names one current mode:
                // a rollback must be able to return to it exactly.
                let mut modes: Vec<String> = Vec::new();
                for (mode, _) in &head.modes {
                    if !modes.contains(mode) {
                        modes.push(mode.clone());
                    }
                }
                let current: BTreeSet<&str> = head.modes.iter().filter(|(_, current)| *current).map(|(mode, _)| mode.as_str()).collect();
                if !head.malformed_mode && current.len() == 1 && modes.len() <= MODE_LIMIT {
                    output.mode = current.into_iter().next().map(str::to_owned);
                    output.modes = modes;
                }
                result.push(output);
                Ok(())
            }
        }
    }
    fn once<T>(slot: &mut Option<T>, value: T) -> Outcome<()> {
        if slot.is_some() {
            return Err(bad("duplicate wlr output field"));
        }
        *slot = Some(value);
        Ok(())
    }
    let mut result = Vec::new();
    let mut names = BTreeSet::new();
    let mut current: Option<Head> = None;
    for line in text.lines() {
        if line.chars().next().is_some_and(|first| !first.is_whitespace()) {
            finish(current.take(), &mut result)?;
            let name = line.split_whitespace().next().unwrap_or_default();
            if name.is_empty() || !names.insert(name.to_owned()) {
                return Err(bad("ambiguous output name"));
            }
            current = Some(Head { name: name.into(), ..Head::default() });
        } else if let Some(head) = current.as_mut() {
            let value = line.trim();
            if head.in_modes && !value.contains(':') {
                match wlr_mode(value) {
                    Some(mode) => head.modes.push(mode),
                    None => head.malformed_mode = true,
                }
                continue;
            }
            head.in_modes = false;
            if let Some(enabled) = value.strip_prefix("Enabled: ") {
                let enabled = match enabled {
                    "yes" => true,
                    "no" => false,
                    _ => return Err(bad("invalid output state")),
                };
                once(&mut head.enabled, enabled)?;
            } else if let Some(scale) = value.strip_prefix("Scale: ") {
                let scale = scale.trim().parse::<f64>().map_err(|_| bad("invalid output scale"))?;
                once(&mut head.scale, Some(scale))?;
            } else if let Some(transform) = value.strip_prefix("Transform: ") {
                once(&mut head.rotation, transform.to_owned())?;
            } else if let Some(position) = value.strip_prefix("Position:") {
                // A position that cannot be read only withholds placement.
                once(&mut head.position, wlr_position(position.trim()))?;
            } else if let Some(make) = value.strip_prefix("Make:") {
                once(&mut head.make, display_text(make))?;
            } else if let Some(model) = value.strip_prefix("Model:") {
                once(&mut head.model, display_text(model))?;
            } else if let Some(serial) = value.strip_prefix("Serial:") {
                once(&mut head.serial, display_text(serial))?;
            } else if value == "Modes:" {
                if !head.modes.is_empty() || head.malformed_mode {
                    return Err(bad("duplicate wlr output field"));
                }
                head.in_modes = true;
            }
        }
    }
    finish(current, &mut result)?;
    Ok(result)
}

fn output_records<'a>(backend: &str, data: &'a Value) -> Outcome<Vec<&'a Map<String, Value>>> {
    let shape = || bad("invalid output response shape");
    let records: Vec<&Value> = match (backend, data) {
        ("kwin", Value::Object(map)) => match map.get("outputs") {
            Some(Value::Array(items)) => items.iter().collect(),
            _ => return Err(shape()),
        },
        ("niri", Value::Object(map)) => {
            for (name, item) in map {
                if item.get("name").and_then(Value::as_str) != Some(name.as_str()) {
                    return Err(bad("ambiguous Niri output identity"));
                }
            }
            map.values().collect()
        }
        ("hyprland", Value::Array(items)) => items.iter().collect(),
        _ => return Err(shape()),
    };
    let records: Vec<&Map<String, Value>> = records
        .into_iter()
        .map(|item| item.as_object().ok_or_else(|| bad("invalid output record")))
        .collect::<Outcome<_>>()?;
    let (mut names, mut ids) = (BTreeSet::new(), BTreeSet::new());
    for item in &records {
        observe_output_name(item.get("name"), &mut names)?;
        if backend == "kwin" {
            match json_int(item.get("id")) {
                Some(id) if (0..=i128::from(i32::MAX)).contains(&id) && ids.insert(id) => {}
                _ => return Err(bad("ambiguous or invalid KWin output ID")),
            }
        }
    }
    Ok(records)
}

fn name_of(item: &Map<String, Value>) -> &str {
    item.get("name").and_then(Value::as_str).unwrap_or_default()
}

fn kwin_rows(records: &[&Map<String, Value>]) -> Outcome<Vec<Output>> {
    let mut rows = Vec::new();
    for item in records {
        let connected = item.get("connected").and_then(Value::as_bool);
        let enabled = item.get("enabled").and_then(Value::as_bool);
        let (Some(connected), enabled) = (connected, enabled) else {
            return Err(bad("cannot establish KWin output state"));
        };
        if connected && enabled.is_none() {
            return Err(bad("cannot establish KWin output state"));
        }
        if !connected || enabled != Some(true) {
            continue;
        }
        let id = json_int(item.get("id")).and_then(|id| i64::try_from(id).ok());
        let rotation = json_int(Some(required(item, "rotation")?)).ok_or_else(|| bad("invalid KWin rotation"))?;
        let rotation = match rotation {
            1 => Some("normal"),
            2 => Some("90"),
            4 => Some("180"),
            8 => Some("270"),
            _ => None,
        };
        let mut output = row(name_of(item), json_number(Some(required(item, "scale")?)), rotation)?;
        output.id = id;
        rows.push(output);
    }
    Ok(rows)
}

fn niri_rows(records: &[&Map<String, Value>]) -> Outcome<Vec<Output>> {
    let mut rows = Vec::new();
    for item in records {
        let mode = required(item, "current_mode")?;
        if mode.is_null() {
            continue;
        }
        if !json_int(Some(mode)).is_some_and(|mode| mode >= 0) {
            return Err(bad("invalid Niri current mode"));
        }
        let logical = required(item, "logical")?.as_object().ok_or_else(|| bad("missing Niri logical state"))?;
        let rotation = match required(logical, "transform")?.as_str() {
            Some("Normal") => Some("normal"),
            Some(value @ ("90" | "180" | "270")) => rotation(value),
            _ => None,
        };
        rows.push(row(name_of(item), json_number(Some(required(logical, "scale")?)), rotation)?);
    }
    Ok(rows)
}

/// `WxH@R` from `WxH@RHz`, if the advertised mode matches the current one.
fn hyprland_mode(mode: &str, size: (i128, i128), refresh: f64) -> Option<String> {
    let body = mode.strip_suffix("Hz")?;
    let (dimensions, rate) = body.split_once('@')?;
    let (width, height) = dimensions.split_once('x')?;
    let digits = |text: &str| !text.is_empty() && text.bytes().all(|byte| byte.is_ascii_digit());
    let (whole, fraction) = rate.split_once('.').map_or((rate, None), |(whole, fraction)| (whole, Some(fraction)));
    if !digits(width) || !digits(height) || !digits(whole) || fraction.is_some_and(|fraction| !digits(fraction)) {
        return None;
    }
    let width = width.parse::<i128>().ok()?;
    let height = height.parse::<i128>().ok()?;
    let rate = rate.parse::<f64>().ok()?;
    ([(width, height), (height, width)].contains(&size) && (rate - refresh).abs() < 0.03).then(|| body.to_owned())
}

fn hyprland_rows(records: &[&Map<String, Value>]) -> Outcome<Vec<Output>> {
    let mut rows = Vec::new();
    for item in records {
        let disabled = match item.get("disabled") {
            None => false,
            Some(Value::Bool(value)) => *value,
            Some(_) => return Err(bad("cannot establish Hyprland output state")),
        };
        if disabled {
            continue;
        }
        // Never rewrite a mirror or unknown mode. Monitor rules can carry
        // additional properties: only generated profiles may apply.
        let mirror = match item.get("mirrorOf") {
            None | Some(Value::Null) => false,
            Some(Value::String(value)) => !value.is_empty() && value != "none",
            Some(_) => true,
        };
        if mirror || item.get("dpmsStatus") == Some(&Value::Bool(false)) {
            return Err(bad("mirrored or powered-off output unsupported"));
        }
        let small = |key: &str| -> Outcome<Option<i128>> {
            Ok(json_int(Some(required(item, key)?)).filter(|value| value.abs() <= 65535))
        };
        let (width, height, x, y) = (small("width")?, small("height")?, small("x")?, small("y")?);
        let refresh = json_number(Some(required(item, "refreshRate")?));
        let (Some(width), Some(height), Some(x), Some(y), Some(refresh)) = (width, height, x, y, refresh) else {
            return Err(bad("invalid Hyprland mode"));
        };
        if width.min(height) <= 0 || !(refresh > 0.0 && refresh < 1000.0) {
            return Err(bad("invalid Hyprland mode"));
        }
        // Some versions expose transformed dimensions. Resolve the current
        // mode against the compositor's advertised modes.
        let advertised: Vec<String> = match item.get("availableModes") {
            None => Vec::new(),
            Some(Value::Array(modes)) => modes
                .iter()
                .map(|mode| mode.as_str().map(str::to_owned).ok_or_else(|| bad("invalid Hyprland mode list")))
                .collect::<Outcome<_>>()?,
            Some(Value::Object(modes)) => modes.keys().cloned().collect(),
            Some(Value::String(_)) => Vec::new(),
            Some(_) => return Err(bad("invalid Hyprland mode list")),
        };
        let matches: BTreeSet<String> = advertised
            .iter()
            .filter_map(|mode| hyprland_mode(mode, (width, height), refresh))
            .collect();
        if matches.len() != 1 {
            return Err(bad("cannot uniquely resolve current Hyprland mode"));
        }
        let transform = json_int(Some(required(item, "transform")?)).ok_or_else(|| bad("invalid Hyprland transform"))?;
        let rotation = usize::try_from(transform).ok().and_then(|index| ROTATIONS.get(index).copied());
        let mut output = row(name_of(item), json_number(Some(required(item, "scale")?)), rotation)?;
        output.mode = matches.into_iter().next();
        output.position = Some(format!("{x}x{y}"));
        rows.push(output);
    }
    Ok(rows)
}

pub(crate) fn parse_outputs(backend: &str, raw: &str) -> Outcome<Vec<Output>> {
    let rows = if matches!(backend, "wayfire" | "labwc" | "marshmallow") {
        let mut rows = parse_wlr(raw)?;
        if !multi_output(backend) {
            // Never compared or written there: see `Output::position`.
            for row in &mut rows {
                row.position = None;
            }
        }
        rows
    } else {
        let data = strict_json(raw)?;
        let records = output_records(backend, &data)?;
        match backend {
            "kwin" => kwin_rows(&records)?,
            "niri" => niri_rows(&records)?,
            "hyprland" => hyprland_rows(&records)?,
            _ => return Err(bad("unsupported backend")),
        }
    };
    let names: BTreeSet<&str> = rows.iter().map(|output| output.name.as_str()).collect();
    if names.len() != rows.len() {
        return Err(bad("duplicate output names"));
    }
    Ok(rows)
}

pub(crate) fn query_command(backend: &str) -> Vec<String> {
    let command: &[&str] = match backend {
        "kwin" => &["kscreen-doctor", "-j"],
        "niri" => &["niri", "msg", "-j", "outputs"],
        "hyprland" => &["hyprctl", "-j", "monitors"],
        _ => &["wlr-randr"],
    };
    command.iter().map(|part| (*part).to_owned()).collect()
}

// ---- planning -----------------------------------------------------------------

/// Python's `format(value, ".6g")`.
pub(crate) fn format_g6(value: f64) -> String {
    if value == 0.0 {
        return "0".into();
    }
    let scientific = format!("{value:.5e}");
    let exponent: i32 = scientific.rsplit_once('e').and_then(|(_, exponent)| exponent.parse().ok()).unwrap_or(0);
    let strip = |text: String| {
        if text.contains('.') {
            text.trim_end_matches('0').trim_end_matches('.').to_owned()
        } else {
            text
        }
    };
    if (-4..6).contains(&exponent) {
        strip(format!("{value:.prec$}", prec = (5 - exponent) as usize))
    } else {
        let (mantissa, _) = scientific.split_once('e').unwrap_or((&scientific, ""));
        let sign = if exponent < 0 { '-' } else { '+' };
        format!("{}e{sign}{:02}", strip(mantissa.to_owned()), exponent.abs())
    }
}

fn texts(parts: &[&str]) -> Vec<String> {
    parts.iter().map(|part| (*part).to_owned()).collect()
}

fn valid_mode(mode: &str) -> bool {
    let Some((size, rate)) = mode.split_once('@') else { return false };
    let Some((width, height)) = size.split_once('x') else { return false };
    let digits = |text: &str| !text.is_empty() && text.bytes().all(|byte| byte.is_ascii_digit());
    let (whole, fraction) = rate.split_once('.').map_or((rate, None), |(whole, fraction)| (whole, Some(fraction)));
    digits(width) && digits(height) && digits(whole) && fraction.map_or(true, digits)
}

fn valid_position(position: &str) -> bool {
    let signed = |text: &str| {
        let digits = text.strip_prefix('-').unwrap_or(text);
        !digits.is_empty() && digits.bytes().all(|byte| byte.is_ascii_digit())
    };
    position.split_once('x').is_some_and(|(x, y)| signed(x) && signed(y))
}

/// Backends whose single atomic configuration names one output and keeps every
/// other head as the compositor last reported it: one output among several may
/// be edited, and a mode the output advertises may be selected. Only the
/// Marshmallow compositor is verified for this; Wayfire and labwc keep the
/// one-output rule until they are.
pub(crate) fn multi_output(backend: &str) -> bool {
    backend == "marshmallow"
}

// ---- arrangement (Marshmallow compositor) --------------------------------------

/// Where the chosen output goes relative to another output.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Side {
    Left,
    Right,
    Above,
    Below,
}

impl Side {
    pub(crate) const ALL: [Side; 4] = [Side::Left, Side::Right, Side::Above, Side::Below];

    pub(crate) fn name(self) -> &'static str {
        match self {
            Self::Left => "left",
            Self::Right => "right",
            Self::Above => "above",
            Self::Below => "below",
        }
    }

    pub(crate) fn parse(text: &str) -> Option<Self> {
        Self::ALL.into_iter().find(|side| side.name() == text)
    }
}

/// Put the chosen output on `side` of the output named `anchor`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Place<'a> {
    pub side: Side,
    pub anchor: &'a str,
}

impl Place<'_> {
    pub(crate) fn text(&self) -> String {
        format!("{}:{}", self.side.name(), self.anchor)
    }
}

/// `x, y, width, height` of one output in the compositor's logical layout.
pub(crate) type Rect = (i64, i64, i64, i64);

/// The output's logical rectangle: its current mode divided by its scale,
/// width and height swapped when rotated by 90 or 270 degrees, rounded as the
/// compositor's layout rounds. `None` without a readable mode and position.
pub(crate) fn logical_rect(state: &Output) -> Option<Rect> {
    let (x, y) = parse_position(state.position.as_deref()?)?;
    let mode = state.mode.as_deref().filter(|mode| valid_mode(mode))?;
    let (width, height) = mode.split_once('@')?.0.split_once('x')?;
    let (width, height) = (width.parse::<u32>().ok()?, height.parse::<u32>().ok()?);
    if width == 0 || height == 0 || width > 65535 || height > 65535 || !valid_scale(state.scale) {
        return None;
    }
    let (width, height) = if matches!(state.rotation, "90" | "270") { (height, width) } else { (width, height) };
    let logical = |pixels: u32| ((f64::from(pixels) / state.scale).round() as i64).max(1);
    Some((x, y, logical(width), logical(height)))
}

/// Why a layout cannot be applied: an overlap, a negative or out-of-range
/// position, or a screen that touches no other (outputs must form one
/// contiguous desktop). `None` for an acceptable layout.
pub(crate) fn layout_problem(rects: &[Rect]) -> Option<&'static str> {
    if rects.iter().any(|&(x, y, width, height)| x < 0 || y < 0 || x > LAYOUT_LIMIT || y > LAYOUT_LIMIT || width < 1 || height < 1) {
        return Some("output positions must be non-negative and within the layout limit");
    }
    let span = |start: i64, length: i64, other: i64, other_length: i64| (start + length).min(other + other_length) - start.max(other);
    for (index, a) in rects.iter().enumerate() {
        for b in &rects[index + 1..] {
            if span(a.0, a.2, b.0, b.2) > 0 && span(a.1, a.3, b.1, b.3) > 0 {
                return Some("outputs would overlap");
            }
        }
    }
    // Two outputs touch when they share an edge of positive length.
    let touch = |a: &Rect, b: &Rect| {
        ((a.0 + a.2 == b.0 || b.0 + b.2 == a.0) && span(a.1, a.3, b.1, b.3) > 0)
            || ((a.1 + a.3 == b.1 || b.1 + b.3 == a.1) && span(a.0, a.2, b.0, b.2) > 0)
    };
    let mut reached = vec![false; rects.len()];
    let mut queue = Vec::new();
    if !rects.is_empty() {
        reached[0] = true;
        queue.push(0);
    }
    while let Some(index) = queue.pop() {
        for (other, seen) in reached.iter_mut().enumerate() {
            if !*seen && touch(&rects[index], &rects[other]) {
                *seen = true;
                queue.push(other);
            }
        }
    }
    reached.iter().any(|seen| !seen).then_some("every output must touch the rest of the layout")
}

/// `target` (already carrying any requested scale, rotation or mode) placed
/// on `place.side` of `place.anchor`, edge-aligned: beside it top-aligned,
/// above or below it left-aligned. The whole layout is then shifted so that
/// it starts at 0,0, which may move other outputs too; nothing else about any
/// output changes. Returns the target and `others` with their new positions.
pub(crate) fn arrange(target: &Output, others: &[Output], place: Place<'_>) -> Outcome<(Output, Vec<Output>)> {
    let anchor = others
        .iter()
        .find(|other| other.name == place.anchor)
        .ok_or_else(|| bad("place the output beside another active output"))?;
    let unknown = || bad("arrangement needs the mode and position of every active output");
    let (ax, ay, aw, ah) = logical_rect(anchor).ok_or_else(unknown)?;
    let (_, _, width, height) = logical_rect(target).ok_or_else(unknown)?;
    let rects: Vec<Rect> = others.iter().map(logical_rect).collect::<Option<_>>().ok_or_else(unknown)?;
    let (x, y) = match place.side {
        Side::Left => (ax - width, ay),
        Side::Right => (ax + aw, ay),
        Side::Above => (ax, ay - height),
        Side::Below => (ax, ay + ah),
    };
    let left = rects.iter().map(|rect| rect.0).chain([x]).min().unwrap_or(0);
    let top = rects.iter().map(|rect| rect.1).chain([y]).min().unwrap_or(0);
    let mut layout = vec![(x - left, y - top, width, height)];
    layout.extend(rects.iter().map(|&(x, y, width, height)| (x - left, y - top, width, height)));
    if let Some(problem) = layout_problem(&layout) {
        return Err(bad(problem));
    }
    let at = |state: &Output, rect: &Rect| Output { position: Some(format!("{}x{}", rect.0, rect.1)), ..state.clone() };
    let moved = others.iter().zip(&layout[1..]).map(|(other, rect)| at(other, rect)).collect();
    Ok((at(target, &layout[0]), moved))
}

/// The chosen output after `change`, and every other output after any
/// placement the change asks for.
pub(crate) fn change_layout(backend: &str, original: &Output, others: &[Output], change: &Change<'_>) -> Outcome<(Output, Vec<Output>)> {
    let target = target_state(original, change)?;
    match change.place {
        None => Ok((target, others.to_vec())),
        Some(_) if !multi_output(backend) => Err(bad("unsupported output placement")),
        Some(place) => arrange(&target, others, place),
    }
}

/// The single write taking the chosen output from `from` to `to` and each
/// output of `from_others` to the position in `to_others`. Positions are
/// named only where they change, so a change without placement keeps
/// exactly the command [`plan_change`] makes.
pub(crate) fn change_commands(
    backend: &str,
    from: &Output,
    to: &Output,
    from_others: &[Output],
    to_others: &[Output],
    hypr_format: &str,
) -> Outcome<Vec<Vec<String>>> {
    let mut moves: Vec<(&str, &str)> = Vec::new();
    if to.position != from.position {
        moves.push((to.name.as_str(), to.position.as_deref().unwrap_or_default()));
    }
    if from_others.len() != to_others.len() {
        return Err(bad("unsupported output placement"));
    }
    for (before, after) in from_others.iter().zip(to_others) {
        if before.name != after.name {
            return Err(bad("unsupported output placement"));
        }
        if before.position != after.position {
            moves.push((after.name.as_str(), after.position.as_deref().unwrap_or_default()));
        }
    }
    if !moves.is_empty() && !multi_output(backend) {
        return Err(bad("unsupported output placement"));
    }
    let mode = to.mode.as_deref().filter(|mode| Some(*mode) != from.mode.as_deref());
    let mut commands = plan_change(backend, from, to.scale, to.rotation, mode, hypr_format)?;
    let command = &mut commands[0];
    for (name, position) in moves {
        let (x, y) = parse_position(position).filter(|_| valid_name(name)).ok_or_else(|| bad("invalid output position"))?;
        if name != to.name {
            command.extend(["--output".to_owned(), name.to_owned()]);
        }
        command.extend(["--pos".to_owned(), format!("{x},{y}")]);
    }
    Ok(commands)
}

pub(crate) fn plan(backend: &str, state: &Output, scale: f64, rotation_name: &str, hypr_format: &str) -> Outcome<Vec<Vec<String>>> {
    plan_change(backend, state, scale, rotation_name, None, hypr_format)
}

/// Commands that take `state` to the requested settings. `mode` changes the
/// output's mode only where it differs from the current one, and only to a
/// mode the output advertised.
pub(crate) fn plan_change(
    backend: &str,
    state: &Output,
    scale: f64,
    rotation_name: &str,
    mode: Option<&str>,
    hypr_format: &str,
) -> Outcome<Vec<Vec<String>>> {
    let name = state.name.as_str();
    let Some(rotation_value) = rotation(rotation_name) else {
        return Err(bad("invalid requested settings"));
    };
    if !valid_name(name) || !valid_scale(scale) {
        return Err(bad("invalid requested settings"));
    }
    let mode = mode.filter(|mode| Some(*mode) != state.mode.as_deref());
    if let Some(mode) = mode {
        if !multi_output(backend) || !valid_mode(mode) || !state.modes.iter().any(|offered| offered == mode) {
            return Err(bad("unsupported output mode"));
        }
    }
    let number = format_g6(scale);
    match backend {
        "kwin" => {
            let id = state.id.filter(|id| *id >= 0).ok_or_else(|| bad("invalid output id"))?;
            let argument = match rotation_value {
                "normal" => "normal",
                "90" => "left",
                "180" => "inverted",
                _ => "right",
            };
            Ok(vec![vec![
                "kscreen-doctor".into(),
                format!("output.{id}.scale.{number}"),
                format!("output.{id}.rotation.{argument}"),
            ]])
        }
        "wayfire" | "labwc" | "marshmallow" => {
            let mut command = texts(&["wlr-randr", "--output", name]);
            if let Some(mode) = mode {
                command.extend(["--mode".to_owned(), format!("{mode}Hz")]);
            }
            command.extend(texts(&["--scale", &number, "--transform", rotation_value]));
            Ok(vec![command])
        }
        "niri" => Ok(vec![
            texts(&["niri", "msg", "output", name, "scale", &number]),
            texts(&["niri", "msg", "output", name, "transform", rotation_value]),
        ]),
        "hyprland" => {
            let (mode, position) = (state.mode.as_deref().unwrap_or_default(), state.position.as_deref().unwrap_or_default());
            if !valid_mode(mode) || !valid_position(position) {
                return Err(bad("invalid current mode/position"));
            }
            let transform = ROTATIONS.iter().position(|candidate| *candidate == rotation_value).unwrap_or(0);
            match hypr_format {
                "conf" => Ok(vec![vec![
                    "hyprctl".into(),
                    "keyword".into(),
                    "monitor".into(),
                    format!("{name},{mode},{position},{number},transform,{transform}"),
                ]]),
                // Only validated name, mode, position and numeric fields; no
                // arbitrary Lua from the caller.
                "lua" => Ok(vec![vec![
                    "hyprctl".into(),
                    "eval".into(),
                    format!(
                        "hl.monitor({{ output = \"{name}\", mode = \"{mode}\", position = \"{position}\", scale = {number}, transform = {transform} }})"
                    ),
                ]]),
                _ => Err(bad("Hyprland profile format must be lua or conf")),
            }
        }
        _ => Err(bad("unsupported backend")),
    }
}

// ---- transactions -------------------------------------------------------------

/// Everything that reaches outside the process: replaced in tests.
pub(crate) trait Host {
    fn outputs(&mut self, backend: &str) -> Outcome<Vec<Output>>;
    /// Run one external command; its stdout on success.
    fn run(&mut self, argv: &[String]) -> Outcome<String>;
    /// Wait between verification reads.
    fn pause(&mut self);
    /// The managed session's control endpoint, if the supervisor answers.
    fn managed(&mut self) -> Option<PathBuf>;
    /// A termination signal arrived during the transaction.
    fn interrupted(&self) -> bool {
        false
    }
}

fn forward(host: &dyn Host) -> Outcome<()> {
    if host.interrupted() {
        Err(Fail::Interrupted)
    } else {
        Ok(())
    }
}

pub(crate) fn apply_commands(host: &mut dyn Host, commands: &[Vec<String>]) -> Outcome<()> {
    for command in commands {
        let reply = host.run(command)?;
        if command.first().is_some_and(|program| program == "hyprctl") && reply.trim() != "ok" {
            return Err(bad("Hyprland did not acknowledge output configuration"));
        }
    }
    Ok(())
}

const SINGLE: &str = "apply requires exactly one active output, with the requested name";

/// Active outputs, compared without regard to the order they were reported in.
pub(crate) fn same_outputs(left: &[Output], right: &[Output]) -> bool {
    let sorted = |list: &[Output]| {
        let mut list: Vec<Output> = list.to_vec();
        list.sort_by(|a, b| a.name.cmp(&b.name));
        list
    };
    left.len() == right.len() && sorted(left) == sorted(right)
}

/// The named output, with every other active output exactly as `others`.
/// Backends without [`multi_output`] always compare: there `others` is empty,
/// so exactly one active output may exist. A multi-output backend skips the
/// comparison when `strict` is false: after the write was verified, a hotplug
/// or an external change to another head must not block keeping or restoring
/// the chosen output, and each wlr configuration re-reads every other head.
pub(crate) fn scoped_output(host: &mut dyn Host, backend: &str, name: &str, others: &[Output], strict: bool) -> Outcome<Output> {
    observe(host, backend, name, others, strict).map(|(target, _)| target)
}

/// [`scoped_output`] together with every other active output of the same
/// observation.
fn observe(host: &mut dyn Host, backend: &str, name: &str, others: &[Output], strict: bool) -> Outcome<(Output, Vec<Output>)> {
    let mut states = host.outputs(backend)?;
    let strict = strict || !multi_output(backend);
    let Some(index) = states.iter().position(|state| state.name == name) else {
        return Err(bad(if others.is_empty() { SINGLE } else { "requested output is no longer active" }));
    };
    let target = states.remove(index);
    if strict && !same_outputs(&states, others) {
        return Err(bad(if others.is_empty() { SINGLE } else { "other active outputs changed" }));
    }
    Ok((target, states))
}

pub(crate) fn single_output(host: &mut dyn Host, backend: &str, name: &str) -> Outcome<Output> {
    scoped_output(host, backend, name, &[], true)
}

fn check_identity(backend: &str, original: &Output, state: &Output) -> Outcome<()> {
    if state.name != original.name || (backend == "kwin" && state.id != original.id) {
        return Err(bad("output identity changed; manual recovery required"));
    }
    // A different monitor on the same connector reports another make, model,
    // serial or mode list. Its settings were never observed, so never write them.
    if state.make != original.make || state.model != original.model || state.serial != original.serial || state.modes != original.modes {
        return Err(bad("output identity changed; manual recovery required"));
    }
    if backend == "hyprland" && (state.mode != original.mode || state.position != original.position) {
        return Err(bad("mode/position changed; manual recovery required"));
    }
    Ok(())
}

/// One requested change of one output.
#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) struct Change<'a> {
    pub scale: f64,
    pub rotation: &'a str,
    /// A mode the output advertised; `None` keeps the current mode.
    pub mode: Option<&'a str>,
    /// Marshmallow compositor only: where to put the output; `None` keeps
    /// every position.
    pub place: Option<Place<'a>>,
}

/// The state `original` reaches once `change` is applied.
fn target_state(original: &Output, change: &Change<'_>) -> Outcome<Output> {
    let rotation = rotation(change.rotation).ok_or_else(|| bad("invalid requested settings"))?;
    let mode = change.mode.map(str::to_owned).or_else(|| original.mode.clone());
    Ok(Output { scale: change.scale, rotation, mode, ..original.clone() })
}

fn matches_target(state: &Output, target: &Output) -> bool {
    (state.scale - target.scale).abs() < 0.015
        && state.rotation == target.rotation
        && state.mode == target.mode
        && state.position == target.position
}

pub(crate) fn verify(host: &mut dyn Host, backend: &str, original: &Output, scale: f64, rotation_name: &str) -> Outcome<Output> {
    let target = target_state(original, &Change { scale, rotation: rotation_name, mode: None, place: None })?;
    verify_scoped(host, backend, original, &[], &target, true, &[])
}

/// Wait for the chosen output to reach `target`, and for each `restored`
/// output that is still attached to be exactly as given.
fn verify_scoped(
    host: &mut dyn Host,
    backend: &str,
    original: &Output,
    others: &[Output],
    target: &Output,
    strict: bool,
    restored: &[Output],
) -> Outcome<Output> {
    for _ in 0..4 {
        let (state, rest) = observe(host, backend, &original.name, others, strict)?;
        check_identity(backend, original, &state)?;
        let back = restored
            .iter()
            .all(|before| rest.iter().find(|now| now.name == before.name).map_or(true, |now| now == before));
        if matches_target(&state, target) && back {
            return Ok(state);
        }
        host.pause();
    }
    Err(bad("output change not confirmed"))
}

pub(crate) type Confirm<'a> = dyn FnMut() -> Outcome<bool> + 'a;

#[cfg(test)]
pub(crate) fn transact(
    host: &mut dyn Host,
    backend: &str,
    original: &Output,
    scale: f64,
    rotation_name: &str,
    hypr_format: &str,
    confirm: &mut Confirm<'_>,
) -> Outcome<bool> {
    transact_change(host, backend, original, &[], &Change { scale, rotation: rotation_name, mode: None, place: None }, hypr_format, confirm)
}

/// Change one output while `others` stay as observed. Without a placement
/// only the chosen output is ever named in a command and a rollback restores
/// exactly its attributes. A placement may also move other outputs, by
/// position only, in the same write; a rollback puts back each of them that
/// is still exactly where the change put it.
pub(crate) fn transact_change(
    host: &mut dyn Host,
    backend: &str,
    original: &Output,
    others: &[Output],
    change: &Change<'_>,
    hypr_format: &str,
    confirm: &mut Confirm<'_>,
) -> Outcome<bool> {
    if !multi_output(backend) && !others.is_empty() {
        return Err(bad(SINGLE));
    }
    if backend == "niri" {
        if change.mode.is_some() || change.place.is_some() {
            return Err(bad(if change.mode.is_some() { "unsupported output mode" } else { "unsupported output placement" }));
        }
        return transact_niri(host, original, change.scale, change.rotation, confirm);
    }
    let name = original.name.clone();
    let (target, placed) = change_layout(backend, original, others, change)?;
    let commands = change_commands(backend, original, &target, others, &placed, hypr_format)?;
    if change.scale == original.scale && target.rotation == original.rotation && target.mode == original.mode
        && target.position == original.position && placed == others
    {
        verify_scoped(host, backend, original, others, &target, true, &[])?;
        return Ok(true);
    }
    if matches!(backend, "wayfire" | "labwc" | "marshmallow") {
        let mut dry_run = texts(&["wlr-randr", "--dryrun"]);
        dry_run.extend(commands[0][1..].iter().cloned());
        host.run(&dry_run)?;
        // A dry run is a separate round trip, not a reservation. Refuse a
        // changed topology or setting before claiming any write/rollback.
        if scoped_output(host, backend, &name, others, true)? != *original {
            return Err(bad("output changed after dry run; run again with current state"));
        }
    }
    let mut changed = true;
    let mut applied: Option<Output> = None;
    let result = (|| -> Outcome<bool> {
        forward(host)?;
        apply_commands(host, &commands)?;
        // The command names the chosen output, and others only to move them:
        // any other head that changed otherwise fails verification and
        // restores the chosen output.
        let state = verify_scoped(host, backend, original, &placed, &target, true, &[])?;
        applied = Some(state.clone());
        if confirm()? {
            // The output may have changed while the confirmation was visible.
            // Initial application may settle asynchronously; confirmation is
            // different. Never wait for a changed state to match old consent,
            // and never reacquire an observed retirement during rollback.
            let current = scoped_output(host, backend, &name, &placed, false);
            if matches!(current, Err(Fail::Interrupted)) {
                return Err(Fail::Interrupted);
            }
            changed = false;
            return match current {
                Ok(current) if current == state => Ok(true),
                Ok(_) => Err(bad("output changed during confirmation; manual recovery required")),
                Err(_) => Err(bad("output observation unavailable during confirmation; manual recovery required")),
            };
        }
        Ok(false)
    })();
    if changed {
        // Do not target a newly attached output or overwrite an observed
        // external change while the confirmation was pending.
        let (current, rest) = observe(host, backend, &name, &placed, false)?;
        check_identity(backend, original, &current)?;
        let external = || bad("output changed externally; automatic rollback skipped; manual recovery required");
        // Outputs the placement moved: put back each one still exactly where
        // it was put. One that was unplugged is skipped; one that changed in
        // any other way was changed by someone else and is not overwritten.
        let (mut moved_from, mut moved_to) = (Vec::new(), Vec::new());
        for (before, after) in others.iter().zip(&placed).filter(|(before, after)| before.position != after.position) {
            match rest.iter().find(|now| now.name == after.name) {
                None => {}
                Some(now) if now == before => {}
                Some(now) if now == after => {
                    moved_from.push(after.clone());
                    moved_to.push(before.clone());
                }
                Some(_) => return Err(external()),
            }
        }
        if current != *original || !moved_from.is_empty() {
            let safe = current == *original
                || match &applied {
                    // After verification, only undo the exact observed state.
                    Some(applied) => current == *applied,
                    // An interrupted single command may have taken effect.
                    None => matches_target(&current, &target),
                };
            if !safe {
                return Err(external());
            }
            let restore = change_commands(backend, &target, original, &moved_from, &moved_to, hypr_format)?;
            apply_commands(host, &restore)?;
            verify_scoped(host, backend, original, others, original, false, &moved_to)?;
        }
    }
    result
}

#[derive(Clone, Copy, Debug, PartialEq)]
enum Field {
    Scale(f64),
    Rotation(&'static str),
}

impl Field {
    fn of(&self, state: &Output) -> Self {
        match self {
            Self::Scale(_) => Self::Scale(state.scale),
            Self::Rotation(_) => Self::Rotation(state.rotation),
        }
    }
    fn set(&self, state: &Output) -> Output {
        let mut next = state.clone();
        match *self {
            Self::Scale(scale) => next.scale = scale,
            Self::Rotation(rotation) => next.rotation = rotation,
        }
        next
    }
    fn reached(&self, state: &Output) -> bool {
        match *self {
            Self::Scale(scale) => (state.scale - scale).abs() < 0.015,
            Self::Rotation(rotation) => state.rotation == rotation,
        }
    }
}

fn observe_niri(host: &mut dyn Host, name: &str) -> Outcome<Output> {
    single_output(host, "niri", name)
        .map_err(|_| conflict("Niri output observation unavailable; manual recovery required"))
}

/// Confirm exactly one field changed, preserving the other observation.
fn verify_niri_step(host: &mut dyn Host, before: &Output, field: Field) -> Outcome<Output> {
    for _ in 0..4 {
        let state = observe_niri(host, &before.name)?;
        if state == *before {
            host.pause();
            continue;
        }
        if state != field.of(&state).set(before) || !field.reached(&state) {
            return Err(conflict("Niri output changed externally during command; manual recovery required"));
        }
        return Ok(state);
    }
    Err(bad("Niri output change not confirmed"))
}

fn niri_step_command(before: &Output, field: Field) -> Outcome<Vec<Vec<String>>> {
    let target = field.set(before);
    let mut commands = plan("niri", before, target.scale, target.rotation, "")?;
    Ok(vec![commands.remove(if matches!(field, Field::Scale(_)) { 0 } else { 1 })])
}

fn require_niri_state(host: &mut dyn Host, expected: &Output) -> Outcome<()> {
    if observe_niri(host, &expected.name)? != *expected {
        return Err(conflict("Niri output changed before command; manual recovery required"));
    }
    Ok(())
}

fn transact_niri(host: &mut dyn Host, original: &Output, scale: f64, rotation_name: &str, confirm: &mut Confirm<'_>) -> Outcome<bool> {
    // Validate both requested values before the first possible write.
    plan("niri", original, scale, rotation_name, "")?;
    let rotation_value = rotation(rotation_name).ok_or_else(|| bad("invalid requested settings"))?;
    // Niri's scale and transform are separate IPC operations. A successful
    // scale command is not permission to rotate a newly changed output.
    // Track the last verified state and, on an interrupted command, only the
    // exact attempted next state. Never claim an unattempted suffix.
    let mut owned = original.clone();
    let mut attempted: Option<Output> = None;
    let mut wrote = false;
    let mut kept = false;
    let result = (|| -> Outcome<bool> {
        for field in [Field::Scale(scale), Field::Rotation(rotation_value)] {
            if field.of(&owned) == field {
                continue;
            }
            require_niri_state(host, &owned)?;
            let command = niri_step_command(&owned, field)?;
            attempted = Some(field.set(&owned));
            wrote = true;
            forward(host)?;
            apply_commands(host, &command)?;
            owned = verify_niri_step(host, &owned, field)?;
            attempted = None;
        }
        if !wrote {
            require_niri_state(host, original)?;
            return Ok(true);
        }
        if confirm()? {
            require_niri_state(host, &owned)?;
            kept = true;
            return Ok(true);
        }
        Ok(false)
    })();
    // Do not reacquire an invalidated lease if an external state later
    // returns to a previously observed value.
    let conflicted = matches!(result, Err(Fail::Conflict(_)));
    if wrote && !kept && !conflicted {
        let mut current = observe_niri(host, &original.name)?;
        if current != *original {
            if current != owned && Some(&current) != attempted.as_ref() {
                return Err(bad("Niri output changed externally; automatic rollback skipped; manual recovery required"));
            }
            // Restore in reverse order, issuing only changed fields and
            // verifying each intermediate state before touching the next.
            for field in [Field::Rotation(original.rotation), Field::Scale(original.scale)] {
                if field.of(&current) == field {
                    continue;
                }
                require_niri_state(host, &current)?;
                apply_commands(host, &niri_step_command(&current, field)?)?;
                current = verify_niri_step(host, &current, field)?;
            }
            if current != *original {
                return Err(bad("Niri original output state not restored; manual recovery required"));
            }
        }
    }
    result
}

// ---- confirmation -------------------------------------------------------------

/// The clock and file descriptor operations of a confirmation: replaced in tests.
pub(crate) trait Wait {
    /// Seconds on a clock that keeps counting during suspend.
    fn clock(&mut self) -> f64;
    /// Whether `fd` is readable (data or EOF) within `timeout` seconds.
    fn ready(&mut self, fd: RawFd, timeout: f64) -> bool;
    fn read(&mut self, fd: RawFd, limit: usize) -> io::Result<Vec<u8>>;
}

/// A fixed deadline also bounds fragmented input and missing newlines.
pub(crate) fn read_confirmation(wait: &mut dyn Wait, fd: RawFd, timeout: f64, interrupted: &dyn Fn() -> bool) -> Outcome<bool> {
    let expires = wait.clock() + timeout;
    let mut data = Vec::new();
    while data.len() < 32 {
        let remaining = expires - wait.clock();
        if remaining <= 0.0 {
            return Ok(false);
        }
        // A relative poll timeout may stop advancing during suspend. Bound
        // each wait so resume without input also rechecks the deadline.
        let ready = wait.ready(fd, remaining.min(0.25));
        if interrupted() {
            return Err(Fail::Interrupted);
        }
        if !ready {
            continue;
        }
        // Readiness is not proof that we resumed before the deadline.
        if wait.clock() >= expires {
            return Ok(false);
        }
        let chunk = wait.read(fd, 32 - data.len()).map_err(|error| bad(error.to_string()))?;
        if wait.clock() >= expires || chunk.is_empty() {
            return Ok(false);
        }
        data.extend_from_slice(&chunk);
        if data.contains(&b'\n') {
            return Ok(data == b"KEEP\n" || data == b"KEEP\r\n");
        }
    }
    Ok(false)
}

fn event(out: &mut dyn Write, value: &Value) -> Outcome<()> {
    writeln!(out, "{value}").and_then(|()| out.flush()).map_err(|error| bad(error.to_string()))
}

#[cfg(test)]
pub(crate) fn confirm_gui(
    out: &mut dyn Write,
    wait: &mut dyn Wait,
    fd: RawFd,
    output: &str,
    rotation_name: &str,
    scale: f64,
    interrupted: &dyn Fn() -> bool,
) -> Outcome<bool> {
    confirm_gui_change(out, wait, fd, output, &Change { scale, rotation: rotation_name, mode: None, place: None }, interrupted)
}

/// The pending event names the requested mode and placement only when one
/// was requested.
pub(crate) fn confirm_gui_change(
    out: &mut dyn Write,
    wait: &mut dyn Wait,
    fd: RawFd,
    output: &str,
    change: &Change<'_>,
    interrupted: &dyn Fn() -> bool,
) -> Outcome<bool> {
    let mut pending = json!({"event": "pending", "seconds": 15, "output": output, "transform": change.rotation, "scale": change.scale});
    if let Some(mode) = change.mode {
        pending["mode"] = Value::String(mode.into());
    }
    if let Some(place) = change.place {
        pending["place"] = Value::String(place.text());
    }
    event(out, &pending)?;
    read_confirmation(wait, fd, CONFIRM_SECONDS, interrupted)
}

/// `--restore`: settings the user confirmed earlier for this monitor stay
/// unless `REVERT` arrives before the deadline. The deadline keeps them; a
/// closed pipe (the shell that offered "되돌리기" is gone) or any other line
/// than `KEEP` restores the previous settings, as the normal confirmation does.
pub(crate) fn read_restore_answer(wait: &mut dyn Wait, fd: RawFd, timeout: f64, interrupted: &dyn Fn() -> bool) -> Outcome<bool> {
    let expires = wait.clock() + timeout;
    let mut data = Vec::new();
    while data.len() < 32 {
        let remaining = expires - wait.clock();
        if remaining <= 0.0 {
            return Ok(true);
        }
        let ready = wait.ready(fd, remaining.min(0.25));
        if interrupted() {
            return Err(Fail::Interrupted);
        }
        if !ready {
            continue;
        }
        // Input that arrives after the deadline cannot undo the kept state.
        if wait.clock() >= expires {
            return Ok(true);
        }
        let chunk = wait.read(fd, 32 - data.len()).map_err(|error| bad(error.to_string()))?;
        if chunk.is_empty() {
            return Ok(false);
        }
        data.extend_from_slice(&chunk);
        if data.contains(&b'\n') {
            return Ok(data == b"KEEP\n" || data == b"KEEP\r\n");
        }
    }
    Ok(false)
}

/// The pending event of `--restore`: the shell shows a notice with
/// "되돌리기" instead of asking to keep.
pub(crate) fn confirm_gui_restore(
    out: &mut dyn Write,
    wait: &mut dyn Wait,
    fd: RawFd,
    output: &str,
    change: &Change<'_>,
    interrupted: &dyn Fn() -> bool,
) -> Outcome<bool> {
    let mut pending = json!({"event": "pending", "seconds": 15, "restore": true, "output": output, "transform": change.rotation, "scale": change.scale});
    if let Some(mode) = change.mode {
        pending["mode"] = Value::String(mode.into());
    }
    if let Some(place) = change.place {
        pending["place"] = Value::String(place.text());
    }
    event(out, &pending)?;
    read_restore_answer(wait, fd, CONFIRM_SECONDS, interrupted)
}

/// Bind a GUI gesture to the exact read-only state it displayed.
pub(crate) fn state_fingerprint(backend: &str, state: &Output) -> String {
    let payload = Value::Array(vec![Value::String(backend.into()), state.to_json()]).to_string();
    sha256_hex(payload.as_bytes())
}

/// Every active output feeds the token, so a concurrent change to any of
/// them is stale. One output keeps the single-output token.
pub(crate) fn states_fingerprint(backend: &str, states: &[Output]) -> String {
    if let [state] = states {
        return state_fingerprint(backend, state);
    }
    let mut sorted: Vec<&Output> = states.iter().collect();
    sorted.sort_by(|a, b| a.name.cmp(&b.name));
    let rows = sorted.into_iter().map(Output::to_json).collect();
    let payload = Value::Array(vec![Value::String(backend.into()), Value::Array(rows)]).to_string();
    sha256_hex(payload.as_bytes())
}

pub(crate) fn sha256_hex(data: &[u8]) -> String {
    const K: [u32; 64] = [
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    ];
    let mut hash: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    ];
    let mut message = data.to_vec();
    let bits = (data.len() as u64).wrapping_mul(8);
    message.push(0x80);
    while message.len() % 64 != 56 {
        message.push(0);
    }
    message.extend_from_slice(&bits.to_be_bytes());
    for block in message.chunks_exact(64) {
        let mut words = [0u32; 64];
        for (index, word) in block.chunks_exact(4).enumerate() {
            words[index] = u32::from_be_bytes([word[0], word[1], word[2], word[3]]);
        }
        for index in 16..64 {
            let s0 = words[index - 15].rotate_right(7) ^ words[index - 15].rotate_right(18) ^ (words[index - 15] >> 3);
            let s1 = words[index - 2].rotate_right(17) ^ words[index - 2].rotate_right(19) ^ (words[index - 2] >> 10);
            words[index] = words[index - 16].wrapping_add(s0).wrapping_add(words[index - 7]).wrapping_add(s1);
        }
        let [mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut h] = hash;
        for index in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let choice = (e & f) ^ (!e & g);
            let temp1 = h.wrapping_add(s1).wrapping_add(choice).wrapping_add(K[index]).wrapping_add(words[index]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let majority = (a & b) ^ (a & c) ^ (b & c);
            let temp2 = s0.wrapping_add(majority);
            h = g;
            g = f;
            f = e;
            e = d.wrapping_add(temp1);
            d = c;
            c = b;
            b = a;
            a = temp1.wrapping_add(temp2);
        }
        for (slot, value) in hash.iter_mut().zip([a, b, c, d, e, f, g, h]) {
            *slot = slot.wrapping_add(value);
        }
    }
    hash.iter().map(|word| format!("{word:08x}")).collect()
}

/// Open only an owned, private regular lock file, never a symlink.
pub(crate) fn open_output_lock(endpoint: &Path) -> io::Result<File> {
    let directory = endpoint.parent().ok_or_else(|| io::Error::other("invalid control endpoint"))?;
    let file = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .mode(0o600)
        .custom_flags(libc::O_NOFOLLOW | libc::O_CLOEXEC | libc::O_NONBLOCK)
        .open(directory.join("output.lock"))?;
    let metadata = file.metadata()?;
    // SAFETY: getuid has no preconditions.
    let uid = unsafe { libc::getuid() };
    if !metadata.is_file() || metadata.uid() != uid || metadata.nlink() != 1 || metadata.mode() & 0o077 != 0 {
        return Err(io::Error::other("invalid output lock file"));
    }
    // SAFETY: the descriptor is owned by `file` for the duration of the call.
    if unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(file)
}

// ---- command line -------------------------------------------------------------

#[derive(Clone, Debug, Default, PartialEq)]
pub(crate) struct Args {
    pub output: Option<String>,
    pub scale: Option<f64>,
    pub rotation: Option<&'static str>,
    pub mode: Option<String>,
    /// `--place SIDE:OUTPUT`: put the chosen output beside another one.
    pub place: Option<(Side, String)>,
    pub apply: bool,
    pub gui_confirm: bool,
    /// Re-apply remembered, already confirmed settings (see
    /// [`read_restore_answer`]).
    pub restore: bool,
    pub expected_state: Option<String>,
    pub preview: bool,
    pub help: bool,
}

/// argparse's rules for this tool: `--name value` or `--name=value`, the last
/// repetition wins, and invalid combinations are usage errors (exit 2).
pub(crate) fn parse_args(argv: &[String]) -> Result<Args, String> {
    let mut args = Args::default();
    let mut index = 0;
    while index < argv.len() {
        let token = argv[index].as_str();
        index += 1;
        let (flag, inline) = token.split_once('=').map_or((token, None), |(flag, value)| (flag, Some(value.to_owned())));
        let mut value = |name: &str| -> Result<String, String> {
            if let Some(value) = inline.clone() {
                return Ok(value);
            }
            let next = argv.get(index).ok_or_else(|| format!("argument {name}: expected one argument"))?;
            index += 1;
            Ok(next.clone())
        };
        match flag {
            "-h" | "--help" => args.help = true,
            "--apply" | "--gui-confirm" | "--restore" | "--preview" if inline.is_some() => {
                return Err(format!("argument {flag}: ignored explicit argument '{}'", inline.as_deref().unwrap_or_default()));
            }
            "--apply" => args.apply = true,
            "--gui-confirm" => args.gui_confirm = true,
            "--restore" => args.restore = true,
            "--preview" => args.preview = true,
            "--output" => args.output = Some(value("--output")?),
            "--expected-state" => args.expected_state = Some(value("--expected-state")?),
            "--scale" => {
                let text = value("--scale")?;
                args.scale = Some(text.trim().parse::<f64>().map_err(|_| format!("argument --scale: invalid float value: '{text}'"))?);
            }
            "--mode" => {
                let text = value("--mode")?;
                if !valid_mode(&text) || text.len() > 32 {
                    return Err(format!("argument --mode: invalid mode value: '{text}'"));
                }
                args.mode = Some(text);
            }
            "--place" => {
                let text = value("--place")?;
                let place = text
                    .split_once(':')
                    .and_then(|(side, anchor)| Some((Side::parse(side)?, anchor)))
                    .filter(|(_, anchor)| valid_name(anchor));
                let Some((side, anchor)) = place else {
                    return Err(format!("argument --place: invalid placement: '{text}' (choose left, right, above or below, then ':' and an output)"));
                };
                args.place = Some((side, anchor.to_owned()));
            }
            "--rotation" => {
                let text = value("--rotation")?;
                args.rotation = Some(rotation(&text).ok_or_else(|| {
                    format!("argument --rotation: invalid choice: '{text}' (choose from 'normal', '90', '180', '270')")
                })?);
            }
            _ => return Err(format!("unrecognized arguments: {token}")),
        }
    }
    if args.help {
        return Ok(args);
    }
    if args.gui_confirm && !args.apply {
        return Err("--gui-confirm requires --apply".into());
    }
    if args.restore && !args.gui_confirm {
        return Err("--restore requires --gui-confirm".into());
    }
    if args.gui_confirm && args.expected_state.is_none() {
        return Err("--gui-confirm requires --expected-state from --preview".into());
    }
    if let Some(state) = &args.expected_state {
        let hex = state.len() == 64 && state.bytes().all(|byte| matches!(byte, b'0'..=b'9' | b'a'..=b'f'));
        if !args.apply || !hex {
            return Err("--expected-state requires --apply and a valid preview fingerprint".into());
        }
    }
    Ok(args)
}

/// The process environment this tool reads.
#[derive(Clone, Debug, Default)]
pub(crate) struct Session {
    pub standalone: bool,
    pub backend: String,
    pub wayland: bool,
    pub hypr_format: String,
    /// `MARSHMALLOW_SESSION_SAFE_MODE=1`: remembered settings stay unapplied.
    pub safe_mode: bool,
}

impl Session {
    pub(crate) fn from_env() -> Self {
        let get = |key: &str| env::var(key).unwrap_or_default();
        Self {
            standalone: get("MARSHMALLOW_STANDALONE") == "1",
            backend: get("MARSHMALLOW_COMPOSITOR"),
            wayland: !get("WAYLAND_DISPLAY").is_empty(),
            hypr_format: get("MARSHMALLOW_HYPRLAND_FORMAT"),
            safe_mode: get("MARSHMALLOW_SESSION_SAFE_MODE") == "1",
        }
    }
}

/// Process boundaries of one invocation: replaced in tests.
pub(crate) struct Io<'a> {
    pub out: &'a mut dyn Write,
    pub err: &'a mut dyn Write,
    pub wait: &'a mut dyn Wait,
    pub stdin: RawFd,
    pub stdin_tty: bool,
    /// Install (true) or restore (false) the transaction's signal handlers.
    pub signals: &'a mut dyn FnMut(bool),
    /// A termination signal arrived while the handlers were installed.
    pub interrupted: &'a dyn Fn() -> bool,
}

pub(crate) fn apply_reason(host: &mut dyn Host, session: &Session, states: &[Output]) -> String {
    if multi_output(&session.backend) {
        if states.is_empty() {
            return "변경할 수 있는 활성 화면이 없습니다.".into();
        }
    } else if states.len() != 1 {
        return "활성 화면이 하나일 때만 변경할 수 있습니다.".into();
    }
    if session.backend == "hyprland" && !matches!(session.hypr_format.as_str(), "conf" | "lua") {
        return "Hyprland 관리 프로필 형식을 확인할 수 없습니다.".into();
    }
    if host.managed().is_none() {
        return "Marshmallow 관리 세션에서만 변경할 수 있습니다.".into();
    }
    String::new()
}

fn print_json(out: &mut dyn Write, value: &Value, pretty: bool) -> Outcome<()> {
    let text = if pretty { serde_json::to_string_pretty(value) } else { serde_json::to_string(value) }
        .map_err(|error| bad(error.to_string()))?;
    writeln!(out, "{text}").and_then(|()| out.flush()).map_err(|error| bad(error.to_string()))
}

fn execute(args: &Args, session: &Session, host: &mut dyn Host, io: &mut Io<'_>) -> Outcome<()> {
    let backend = session.backend.as_str();
    if !session.standalone || !BACKENDS.contains(&backend) || !session.wayland {
        return Err(bad("run inside a standalone Wayland session"));
    }
    let states = host.outputs(backend)?;
    let Some(output) = &args.output else {
        if args.apply || args.scale.is_some() || args.rotation.is_some() || args.mode.is_some() || args.place.is_some() {
            return Err(bad("an output name is required"));
        }
        let reason = apply_reason(host, session, &states);
        // Placement needs two screens whose logical rectangles are known.
        let can_arrange = reason.is_empty() && multi_output(backend) && states.len() > 1 && states.iter().all(|state| logical_rect(state).is_some());
        let mut value = json!({
            "backend": backend,
            "outputs": states.iter().map(Output::to_json).collect::<Vec<_>>(),
            "canApply": reason.is_empty(),
            "canChangeMode": reason.is_empty() && multi_output(backend),
            "canArrange": can_arrange,
            "reason": reason,
        });
        if args.preview && reason.is_empty() {
            value["expectedState"] = Value::String(states_fingerprint(backend, &states));
        }
        let value = if args.preview { json!({"ok": true, "value": value}) } else { value };
        return print_json(io.out, &value, false);
    };
    let matches: Vec<&Output> = states.iter().filter(|state| &state.name == output).collect();
    if matches.len() != 1 || (args.scale.is_none() && args.rotation.is_none() && args.mode.is_none() && args.place.is_none()) {
        return Err(bad("select an existing output and scale, rotation, mode or placement"));
    }
    let original = matches[0].clone();
    let others: Vec<Output> = states.iter().filter(|state| &state.name != output).cloned().collect();
    let scale = args.scale.unwrap_or(original.scale);
    let rotation_name = args.rotation.unwrap_or(original.rotation);
    let mode = args.mode.as_deref();
    if args.scale.is_some() && !(valid_scale(scale) && (1.0..=3.0).contains(&scale)) {
        return Err(bad("experimental scale range is 1 to 3"));
    }
    // Only a mode this output advertised, on a backend that can select it.
    if mode.is_some_and(|mode| !multi_output(backend) || !original.modes.iter().any(|offered| offered == mode)) {
        return Err(bad("select a mode the output advertises"));
    }
    // Only beside another active output, on a backend that can place it.
    let place = args.place.as_ref().map(|(side, anchor)| Place { side: *side, anchor: anchor.as_str() });
    if let Some(place) = place {
        if !multi_output(backend) || place.anchor == output.as_str() || !others.iter().any(|other| other.name == place.anchor) {
            return Err(bad("place the output beside another active output on the Marshmallow compositor"));
        }
    }
    let change = Change { scale, rotation: rotation_name, mode, place };
    // An impossible layout is refused before any write.
    let (target, placed) = change_layout(backend, &original, &others, &change)?;
    let hypr_format = session.hypr_format.as_str();
    if !args.apply {
        let reason = apply_reason(host, session, &states);
        let commands = if backend == "hyprland" && !matches!(hypr_format, "lua" | "conf") {
            Vec::new()
        } else {
            change_commands(backend, &original, &target, &others, &placed, hypr_format)?
        };
        let mut value = json!({
            "backend": backend, "original": original.to_json(), "scale": scale, "rotation": rotation_name,
            "commands": commands, "canApply": reason.is_empty(), "reason": reason,
        });
        if let Some(mode) = mode {
            value["mode"] = Value::String(mode.into());
        }
        if let Some(place) = place {
            value["place"] = Value::String(place.text());
            let positions: Map<String, Value> = std::iter::once(&target)
                .chain(&placed)
                .filter_map(|state| Some((state.name.clone(), Value::String(state.position.clone()?))))
                .collect();
            value["positions"] = Value::Object(positions);
        }
        return print_json(io.out, &value, true);
    }
    if !multi_output(backend) && states.len() != 1 {
        return Err(bad(SINGLE));
    }
    if args.restore && !multi_output(backend) {
        return Err(bad("remembered display settings apply only on the Marshmallow compositor"));
    }
    if args.restore && session.safe_mode {
        return Err(bad("remembered display settings are not applied in safe mode"));
    }
    // A remembered size kept where the screen is now must still give a
    // valid layout; a placement was already checked by `arrange`.
    if args.restore && place.is_none() && !others.is_empty() {
        let rects: Option<Vec<Rect>> = std::iter::once(&target).chain(&placed).map(logical_rect).collect();
        let rects = rects.ok_or_else(|| bad("arrangement needs the mode and position of every active output"))?;
        if let Some(problem) = layout_problem(&rects) {
            return Err(bad(problem));
        }
    }
    if !args.gui_confirm && !io.stdin_tty {
        return Err(bad("interactive terminal required for safe confirmation"));
    }
    let endpoint = host.managed().ok_or_else(|| bad("apply is restricted to a generated managed session"))?;
    let _lock = open_output_lock(&endpoint).map_err(|error| bad(error.to_string()))?;
    // A competing tool may have changed any output since preview. Refuse
    // rather than overwrite an unrequested attribute.
    let observed = host.outputs(backend)?;
    if !multi_output(backend) && observed.len() != 1 {
        return Err(bad(SINGLE));
    }
    let stale = args.expected_state.as_ref().is_some_and(|expected| *expected != states_fingerprint(backend, &observed));
    let current_others: Vec<Output> = observed.iter().filter(|state| &state.name != output).cloned().collect();
    let current = observed.into_iter().find(|state| &state.name == output);
    if current.as_ref() != Some(&original) || !same_outputs(&current_others, &others) || stale {
        if args.gui_confirm {
            event(io.out, &json!({"event": "stale"}))?;
        }
        return Err(bad("output changed before transaction; run again with current state"));
    }
    if host.managed().as_deref() != Some(endpoint.as_path()) {
        return Err(bad("managed session changed before transaction"));
    }
    (io.signals)(true);
    let kept = {
        let interrupted = io.interrupted;
        let (stdin, gui, restore) = (io.stdin, args.gui_confirm, args.restore);
        let out = &mut *io.out;
        let wait = &mut *io.wait;
        let mut confirm = || -> Outcome<bool> {
            if restore {
                return confirm_gui_restore(out, wait, stdin, output, &change, interrupted);
            }
            if gui {
                return confirm_gui_change(out, wait, stdin, output, &change, interrupted);
            }
            // Discard pre-existing keystrokes; confirmation must follow the prompt.
            // SAFETY: tcflush only discards queued input on the given descriptor.
            unsafe { libc::tcflush(stdin, libc::TCIFLUSH) };
            writeln!(out, "Type KEEP and press Enter within 15 seconds to retain the change.")
                .and_then(|()| out.flush())
                .map_err(|error| bad(error.to_string()))?;
            read_confirmation(wait, stdin, CONFIRM_SECONDS, interrupted)
        };
        transact_change(host, backend, &original, &current_others, &change, hypr_format, &mut confirm)
    };
    (io.signals)(false);
    let kept = kept?;
    if args.gui_confirm {
        return event(io.out, &json!({"event": if kept { "kept" } else { "reverted" }}));
    }
    let message = if kept { "Kept new output configuration." } else { "Restored previous output configuration." };
    writeln!(io.out, "{message}").map_err(|error| bad(error.to_string()))
}

/// Exit status and output of one invocation, as the Python tool produced them.
pub(crate) fn main_with(argv: &[String], session: &Session, host: &mut dyn Host, io: &mut Io<'_>) -> u8 {
    let args = match parse_args(argv) {
        Ok(args) => args,
        Err(message) => {
            let _ = writeln!(io.err, "{USAGE}\nmarshmallow-daemon --outputctl: error: {message}");
            return 2;
        }
    };
    if args.help {
        let _ = writeln!(io.out, "{USAGE}\n\nExperimental output scaling/rotation/mode adapters.");
        return 0;
    }
    match execute(&args, session, host, io) {
        Ok(()) => 0,
        Err(error) => {
            let _ = writeln!(io.err, "{FAILED}{error}");
            1
        }
    }
}

// ---- the live process ---------------------------------------------------------

static INTERRUPTED: AtomicBool = AtomicBool::new(false);

extern "C" fn on_signal(_: libc::c_int) {
    INTERRUPTED.store(true, Ordering::SeqCst);
}

const SIGNALS: [libc::c_int; 3] = [libc::SIGTERM, libc::SIGHUP, libc::SIGINT];

/// During a transaction the first termination signal aborts it and starts the
/// rollback; later signals cannot interrupt that rollback.
struct Signals {
    previous: Vec<(libc::c_int, libc::sigaction)>,
}

impl Signals {
    fn toggle(&mut self, active: bool) {
        if active {
            INTERRUPTED.store(false, Ordering::SeqCst);
            for signal in SIGNALS {
                // SAFETY: zeroed sigaction is valid; the handler only stores an atomic.
                unsafe {
                    let mut action: libc::sigaction = std::mem::zeroed();
                    action.sa_sigaction = on_signal as extern "C" fn(libc::c_int) as libc::sighandler_t;
                    libc::sigemptyset(&mut action.sa_mask);
                    let mut old: libc::sigaction = std::mem::zeroed();
                    if libc::sigaction(signal, &action, &mut old) == 0 {
                        self.previous.push((signal, old));
                    }
                }
            }
        } else {
            for (signal, old) in self.previous.drain(..) {
                // SAFETY: restores the action saved by the matching sigaction call.
                unsafe { libc::sigaction(signal, &old, std::ptr::null_mut()) };
            }
        }
    }
}

fn run_command(argv: &[String]) -> Outcome<String> {
    let program = argv.first().ok_or_else(|| bad("empty command"))?;
    let child = Command::new(program)
        .args(&argv[1..])
        .env("LC_ALL", "C")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|error| bad(format!("{program}: {error}")))?;
    let pid = child.id();
    let (sender, receiver) = mpsc::channel();
    thread::spawn(move || {
        let _ = sender.send(child.wait_with_output());
    });
    match receiver.recv_timeout(COMMAND_LIMIT) {
        Ok(Ok(output)) if output.status.success() => Ok(String::from_utf8_lossy(&output.stdout).into_owned()),
        Ok(Ok(output)) => Err(bad(format!("{program} exited with {}", output.status))),
        Ok(Err(error)) => Err(bad(format!("{program}: {error}"))),
        Err(_) => {
            // SAFETY: the waiting thread has not reaped the child yet.
            unsafe { libc::kill(pid as libc::pid_t, libc::SIGKILL) };
            let _ = receiver.recv();
            Err(bad(format!("{program} timed out")))
        }
    }
}

pub(crate) struct Live;

impl Host for Live {
    fn outputs(&mut self, backend: &str) -> Outcome<Vec<Output>> {
        parse_outputs(backend, &self.run(&query_command(backend))?)
    }
    fn run(&mut self, argv: &[String]) -> Outcome<String> {
        run_command(argv)
    }
    fn pause(&mut self) {
        thread::sleep(VERIFY_PAUSE);
    }
    fn managed(&mut self) -> Option<PathBuf> {
        let runtime = PathBuf::from(env::var_os("XDG_RUNTIME_DIR").unwrap_or_default());
        let endpoint = PathBuf::from(env::var_os("MARSHMALLOW_SESSION_CONTROL").unwrap_or_default());
        managed_ready(&runtime, &endpoint).then_some(endpoint)
    }
    fn interrupted(&self) -> bool {
        INTERRUPTED.load(Ordering::SeqCst)
    }
}

struct Descriptors;

impl Wait for Descriptors {
    fn clock(&mut self) -> f64 {
        boottime().as_secs_f64()
    }
    fn ready(&mut self, fd: RawFd, timeout: f64) -> bool {
        let mut poll = libc::pollfd { fd, events: libc::POLLIN, revents: 0 };
        let millis = (timeout * 1000.0).ceil().clamp(0.0, 250.0) as libc::c_int;
        // SAFETY: one valid pollfd for the duration of the call.
        let result = unsafe { libc::poll(&mut poll, 1, millis) };
        result > 0 && poll.revents & (libc::POLLIN | libc::POLLHUP | libc::POLLERR) != 0
    }
    fn read(&mut self, fd: RawFd, limit: usize) -> io::Result<Vec<u8>> {
        let mut buffer = vec![0u8; limit];
        loop {
            // SAFETY: `buffer` is writable for `limit` bytes.
            let count = unsafe { libc::read(fd, buffer.as_mut_ptr().cast(), limit) };
            if count >= 0 {
                buffer.truncate(count as usize);
                return Ok(buffer);
            }
            let error = io::Error::last_os_error();
            if error.kind() != io::ErrorKind::Interrupted {
                return Err(error);
            }
        }
    }
}

/// Destroying the QML Process may SIGKILL its immediate child. Keep the
/// transaction alive to observe pipe EOF and finish restoring the output.
/// Must run before any thread exists.
fn detach_for_gui(argv: &[String]) -> Option<u8> {
    if !argv.iter().any(|arg| arg == "--gui-confirm") {
        return None;
    }
    detach()
}

/// The caller waits and returns the worker's exit code; the worker gets None.
/// Must run before any thread exists.
pub fn detach() -> Option<u8> {
    // SAFETY: called first in a single-threaded process.
    let worker = unsafe { libc::fork() };
    if worker > 0 {
        let mut status = 0;
        // SAFETY: waits for the child created above.
        while unsafe { libc::waitpid(worker, &mut status, 0) } < 0 {
            if io::Error::last_os_error().kind() != io::ErrorKind::Interrupted {
                return Some(1);
            }
        }
        return Some(if libc::WIFEXITED(status) {
            libc::WEXITSTATUS(status) as u8
        } else {
            // Python's sys.exit(-signal) wraps to 256 - signal.
            (256 - libc::WTERMSIG(status)) as u8
        });
    }
    if worker == 0 {
        // SAFETY: the child leaves the QML process group.
        unsafe { libc::setsid() };
    }
    None
}

pub fn run(argv: &[String]) -> io::Result<u8> {
    if let Some(code) = detach_for_gui(argv) {
        return Ok(code);
    }
    let stdin = io::stdin();
    let stdin_fd = stdin.as_raw_fd();
    // SAFETY: isatty only inspects the descriptor.
    let stdin_tty = unsafe { libc::isatty(stdin_fd) } == 1;
    let (mut out, mut err) = (io::stdout(), io::stderr());
    let mut signals = Signals { previous: Vec::new() };
    let mut toggle = |active: bool| signals.toggle(active);
    let mut io = Io {
        out: &mut out,
        err: &mut err,
        wait: &mut Descriptors,
        stdin: stdin_fd,
        stdin_tty,
        signals: &mut toggle,
        interrupted: &|| INTERRUPTED.load(Ordering::SeqCst),
    };
    Ok(main_with(argv, &Session::from_env(), &mut Live, &mut io))
}

#[cfg(test)]
#[path = "output_control_tests.rs"]
mod tests;
