// SPDX-License-Identifier: MIT
//! `--auto-rotate`: turn the built-in panel with the device.
//!
//! Reads the accelerometer orientation from iio-sensor-proxy
//! (`net.hadess.SensorProxy` on the system bus) and applies it with the same
//! per-compositor output commands as `--outputctl`. The shell starts this
//! process while its rotation lock is off and stops it when the lock is on,
//! so the screen keeps whatever rotation it had when the lock was set.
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
    io::{self, Read},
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

async fn property(conn: &Connection, name: &str) -> zbus::Result<OwnedValue> {
    // Read the property directly, never from a potentially stale proxy cache.
    let proxy = Proxy::new(conn, SENSOR, SENSOR_PATH, PROPERTIES).await?;
    proxy.call("Get", &(SENSOR, name)).await
}

/// Claims the accelerometer. `false` when there is none.
async fn claim(conn: &Connection) -> zbus::Result<bool> {
    time::timeout(QUERY_LIMIT, async {
        if !bool::try_from(property(conn, "HasAccelerometer").await?)? {
            return Ok(false);
        }
        let sensor = Proxy::new(conn, SENSOR, SENSOR_PATH, SENSOR).await?;
        sensor.call::<_, _, ()>("ClaimAccelerometer", &()).await?;
        Ok(true)
    })
    .await
    .map_err(|_| zbus::Error::Failure("sensor service timed out".into()))?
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
    mut cancel: tokio::sync::oneshot::Receiver<()>,
) -> io::Result<u8> {
    // Subscribe before claiming so no change between them is lost. A
    // restarted sensor service forgets claims, so owner changes reclaim.
    let (owner_rule, change_rule) = rules().map_err(io::Error::other)?;
    let mut owners = MessageStream::for_match_rule(owner_rule, conn, Some(16)).await.map_err(io::Error::other)?;
    let mut changes = MessageStream::for_match_rule(change_rule, conn, Some(64)).await.map_err(io::Error::other)?;

    let mut claimed = false;
    let mut wanted: Option<&'static str> = None;
    let mut due: Option<Instant> = None;
    let mut retries = 0u8;
    let mut reclaim = true;
    loop {
        if reclaim {
            reclaim = false;
            claimed = claim(conn).await.unwrap_or(false);
            emit(&state(json!({"state": if claimed { "watching" } else { "unavailable" }})))?;
            // A fresh claim may report an orientation the device already had.
            wanted = None;
            retries = 0;
            due = claimed.then(Instant::now);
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
            _ = &mut cancel => return Ok(0),
            change = owners.next() => {
                if change.is_none() { return Ok(1) }
                reclaim = true;
            }
            change = changes.next() => {
                if change.is_none() { return Ok(1) }
                if !claimed {
                    // HasAccelerometer can turn true later, as on a detachable.
                    reclaim = true;
                    continue;
                }
                let now = orientation(conn).await;
                if now.is_some() && now != wanted {
                    wanted = now;
                    retries = 0;
                    due = Some(Instant::now() + SETTLE);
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
    let (stop, cancel) = tokio::sync::oneshot::channel();
    thread::spawn(move || {
        // EOF (the shell exits or sets the rotation lock) or any byte stops.
        let _ = io::stdin().read(&mut [0u8; 1]);
        let _ = stop.send(());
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
        watch(&conn, session, emit, cancel).await
    })
}

#[cfg(test)]
#[path = "auto_rotate_tests.rs"]
mod tests;
