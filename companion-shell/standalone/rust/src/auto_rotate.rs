// SPDX-License-Identifier: MIT
//! `--auto-rotate`: turn the built-in panel with the device.
//!
//! Reads the accelerometer orientation from iio-sensor-proxy
//! (`net.hadess.SensorProxy` on the system bus) and applies it with the same
//! per-compositor output commands as `--outputctl`. The shell keeps this
//! process running and writes `lock` or `unlock` lines to it. It starts
//! locked; while locked it only reports whether there is an accelerometer
//! and leaves the sensor unclaimed, so the screen keeps the rotation it had.
//!
//! It rotates only the built-in panel (eDP, LVDS or DSI), only while that
//! panel is the one enabled output, only in a generated managed session, and
//! never while another output transaction holds the output lock. Flat on a
//! table the sensor reports `undefined`, which keeps the current rotation.
use crate::output_control::{
    apply_commands, open_output_lock, plan, verify, Fail, Host, Live, Output, Session, BACKENDS,
};
use futures_util::StreamExt;
use serde_json::{json, Value};
use std::{
    future,
    io::{self, BufRead},
    path::Path,
    thread,
    time::Duration,
};
use tokio::time::{self, Instant};
use zbus::{message::Type, zvariant::OwnedValue, Connection, MatchRule, MessageStream, Proxy};

const SENSOR: &str = "net.hadess.SensorProxy";
const SENSOR_PATH: &str = "/net/hadess/SensorProxy";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
const DBUS: &str = "org.freedesktop.DBus";
const QUERY_LIMIT: Duration = Duration::from_secs(5);
/// The sensor already filters its readings; this only absorbs the quick
/// back-and-forth while a device is being turned.
const SETTLE: Duration = Duration::from_millis(400);
/// A manual output change holds the output lock for up to its 15-second
/// confirmation, so a busy lock is retried a few times.
const RETRY: Duration = Duration::from_secs(2);
const BUSY_RETRIES: u8 = 10;

/// iio-sensor-proxy orientation to the output rotation that keeps content
/// upright (wl_output transforms turn content counter-clockwise).
pub(crate) fn rotation_for(orientation: &str) -> Option<&'static str> {
    match orientation {
        "normal" => Some("normal"),
        "left-up" => Some("90"),
        "bottom-up" => Some("180"),
        "right-up" => Some("270"),
        _ => None,
    }
}

/// Connector names of a laptop or tablet's own panel.
pub(crate) fn is_builtin_panel(name: &str) -> bool {
    ["eDP", "LVDS", "DSI"].iter().any(|prefix| {
        name.get(..prefix.len()).is_some_and(|head| head.eq_ignore_ascii_case(prefix))
            && matches!(name.as_bytes().get(prefix.len()), None | Some(b'-'))
    })
}

#[derive(Clone, Debug, PartialEq)]
pub(crate) enum Step {
    Rotate(Output),
    Keep,
    Skip(&'static str),
}

pub(crate) fn decide(outputs: &[Output], rotation: &str) -> Step {
    let [panel] = outputs else { return Step::Skip("several-outputs") };
    if !is_builtin_panel(&panel.name) {
        Step::Skip("external-output")
    } else if panel.rotation == rotation {
        Step::Keep
    } else {
        Step::Rotate(panel.clone())
    }
}

#[derive(Clone, Debug, PartialEq)]
pub(crate) enum Attempt {
    Rotated(String),
    Unchanged,
    Skipped(&'static str),
    /// Another output transaction holds the lock.
    Busy,
    /// The change was not confirmed; the previous rotation was requested back.
    Failed,
}

/// One rotation attempt. `lock` takes the managed session's output lock.
pub(crate) fn attempt<G>(
    host: &mut dyn Host,
    session: &Session,
    rotation: &str,
    lock: impl FnOnce(&Path) -> io::Result<G>,
) -> Attempt {
    let backend = session.backend.as_str();
    if !session.standalone || !session.wayland || !BACKENDS.contains(&backend) {
        return Attempt::Skipped("unsupported-session");
    }
    let hypr_format = session.hypr_format.as_str();
    if backend == "hyprland" && !matches!(hypr_format, "conf" | "lua") {
        return Attempt::Skipped("unsupported-session");
    }
    let Some(endpoint) = host.managed() else { return Attempt::Skipped("unmanaged") };
    let Ok(_lock) = lock(&endpoint) else { return Attempt::Busy };
    let Ok(outputs) = host.outputs(backend) else { return Attempt::Failed };
    let panel = match decide(&outputs, rotation) {
        Step::Rotate(panel) => panel,
        Step::Keep => return Attempt::Unchanged,
        Step::Skip(reason) => return Attempt::Skipped(reason),
    };
    if host.managed().as_deref() != Some(endpoint.as_path()) {
        return Attempt::Skipped("unmanaged");
    }
    let Ok(commands) = plan(backend, &panel, panel.scale, rotation, hypr_format) else {
        return Attempt::Failed;
    };
    let applied = apply_commands(host, &commands)
        .and_then(|()| verify(host, backend, &panel, panel.scale, rotation));
    match applied {
        Ok(_) => Attempt::Rotated(panel.name),
        Err(_) => {
            // Best effort: ask for the rotation the panel had before.
            if let Ok(restore) = plan(backend, &panel, panel.scale, panel.rotation, hypr_format) {
                let _: Result<(), Fail> = apply_commands(host, &restore);
            }
            Attempt::Failed
        }
    }
}

pub(crate) fn record(attempt: &Attempt, rotation: &str) -> Option<Value> {
    let value = match attempt {
        Attempt::Rotated(output) => json!({"state": "rotated", "output": output, "rotation": rotation}),
        Attempt::Unchanged | Attempt::Busy => return None,
        Attempt::Skipped(reason) => json!({"state": "skipped", "reason": reason}),
        Attempt::Failed => json!({"state": "failed", "rotation": rotation}),
    };
    Some(state(value))
}

fn state(mut value: Value) -> Value {
    value["version"] = json!(1);
    value["kind"] = json!("auto-rotate");
    value
}

/// One line from the shell: `lock` keeps the current rotation and releases
/// the sensor, `unlock` follows the device again.
pub(crate) fn command(line: &str) -> Option<bool> {
    match line.trim_end_matches(['\r', '\n']) {
        "lock" => Some(true),
        "unlock" => Some(false),
        _ => None,
    }
}

/// What the shell is told about the sensor. The accelerometer is claimed
/// (and so powered) only while this is `watching`.
pub(crate) fn sensor_state(has_accelerometer: bool, locked: bool) -> &'static str {
    match (has_accelerometer, locked) {
        (false, _) => "unavailable",
        (true, true) => "locked",
        (true, false) => "watching",
    }
}

async fn property(conn: &Connection, name: &str) -> zbus::Result<OwnedValue> {
    // Read the property directly, never from a potentially stale proxy cache.
    let proxy = Proxy::new(conn, SENSOR, SENSOR_PATH, PROPERTIES).await?;
    proxy.call("Get", &(SENSOR, name)).await
}

/// Reading the property also starts the D-Bus activated service.
async fn has_accelerometer(conn: &Connection) -> bool {
    let read = async { bool::try_from(property(conn, "HasAccelerometer").await?).map_err(zbus::Error::from) };
    matches!(time::timeout(QUERY_LIMIT, read).await, Ok(Ok(true)))
}

async fn sensor_call(conn: &Connection, method: &str) -> bool {
    let call = async {
        let sensor = Proxy::new(conn, SENSOR, SENSOR_PATH, SENSOR).await?;
        let reply: () = sensor.call(method, &()).await?;
        Ok::<_, zbus::Error>(reply)
    };
    matches!(time::timeout(QUERY_LIMIT, call).await, Ok(Ok(())))
}

async fn orientation(conn: &Connection) -> Option<&'static str> {
    let value = time::timeout(QUERY_LIMIT, property(conn, "AccelerometerOrientation")).await.ok()?.ok()?;
    rotation_for(&String::try_from(value).ok()?)
}

fn rules() -> zbus::Result<(MatchRule<'static>, MatchRule<'static>)> {
    let owners = MatchRule::builder().msg_type(Type::Signal).sender(DBUS)?.interface(DBUS)?
        .member("NameOwnerChanged")?.arg(0, SENSOR)?.build();
    let changes = MatchRule::builder().msg_type(Type::Signal).sender(SENSOR)?.path(SENSOR_PATH)?
        .interface(PROPERTIES)?.member("PropertiesChanged")?.build();
    Ok((owners, changes))
}

async fn watch(
    conn: &Connection,
    session: Session,
    emit: fn(&Value) -> io::Result<()>,
    mut commands: tokio::sync::mpsc::UnboundedReceiver<bool>,
) -> io::Result<u8> {
    // Subscribe before the first read so no change between them is lost. A
    // restarted sensor service forgets claims, so owner changes reclaim.
    let (owner_rule, change_rule) = rules().map_err(io::Error::other)?;
    let mut owners = MessageStream::for_match_rule(owner_rule, conn, Some(16)).await.map_err(io::Error::other)?;
    let mut changes = MessageStream::for_match_rule(change_rule, conn, Some(64)).await.map_err(io::Error::other)?;

    // Locked until the shell says otherwise: a stale or missing setting
    // never turns the screen.
    let mut locked = true;
    let mut claimed = false;
    let mut reported = "";
    let mut wanted: Option<&'static str> = None;
    let mut due: Option<Instant> = None;
    let mut retries = 0u8;
    let mut recheck = true;
    loop {
        if recheck {
            recheck = false;
            let has = has_accelerometer(conn).await;
            let claim = has && !locked;
            if claim && !claimed {
                claimed = sensor_call(conn, "ClaimAccelerometer").await;
                // Follow the orientation the device already has.
                wanted = None;
                retries = 0;
                due = claimed.then(Instant::now);
            } else if !claim && claimed {
                claimed = false;
                sensor_call(conn, "ReleaseAccelerometer").await;
            }
            if !claimed {
                due = None;
            }
            let state = if claim && !claimed { "unavailable" } else { sensor_state(has, locked) };
            if state != reported {
                reported = state;
                emit(&self::state(json!({"state": state})))?;
            }
        }
        let wait = due;
        let deadline = async move {
            match wait {
                Some(at) => time::sleep_until(at).await,
                None => future::pending().await,
            }
        };
        tokio::select! {
            biased;
            command = commands.recv() => {
                // EOF: the shell exited or no longer wants this helper.
                let Some(lock) = command else { return Ok(0) };
                if lock != locked {
                    locked = lock;
                    recheck = true;
                }
            }
            change = owners.next() => {
                if change.is_none() { return Ok(1) }
                // A new service owner holds no claim from us.
                claimed = false;
                recheck = true;
            }
            change = changes.next() => {
                if change.is_none() { return Ok(1) }
                // HasAccelerometer can change too, as on a detachable.
                recheck = true;
                if claimed {
                    let now = orientation(conn).await;
                    if now.is_some() && now != wanted {
                        wanted = now;
                        retries = 0;
                        due = Some(Instant::now() + SETTLE);
                    }
                }
            }
            () = deadline => {
                due = None;
                let Some(rotation) = orientation(conn).await else { continue };
                wanted = Some(rotation);
                let session = session.clone();
                let result = tokio::task::spawn_blocking(move || {
                    attempt(&mut Live, &session, rotation, |endpoint| open_output_lock(endpoint))
                }).await.unwrap_or(Attempt::Failed);
                if result == Attempt::Busy && retries < BUSY_RETRIES {
                    retries += 1;
                    due = Some(Instant::now() + RETRY);
                }
                if let Some(value) = record(&result, rotation) {
                    emit(&value)?;
                }
            }
        }
    }
}

pub fn run(args: &[String], emit: fn(&Value) -> io::Result<()>) -> io::Result<u8> {
    if !args.is_empty() {
        return Ok(2);
    }
    let session = Session::from_env();
    if !session.standalone {
        return Ok(2);
    }
    let (send, commands) = tokio::sync::mpsc::unbounded_channel();
    thread::spawn(move || {
        // EOF ends the helper; unknown lines are ignored.
        for line in io::stdin().lock().lines() {
            let Ok(line) = line else { break };
            if let Some(lock) = command(&line) {
                if send.send(lock).is_err() {
                    break;
                }
            }
        }
    });
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build()?;
    runtime.block_on(async {
        let conn = match time::timeout(QUERY_LIMIT, Connection::system()).await {
            Ok(Ok(conn)) => conn,
            _ => {
                emit(&state(json!({"state": "unavailable"})))?;
                return Ok(1);
            }
        };
        watch(&conn, session, emit, commands).await
    })
}

#[cfg(test)]
#[path = "auto_rotate_tests.rs"]
mod tests;
