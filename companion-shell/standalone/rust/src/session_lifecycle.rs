// SPDX-License-Identifier: MIT
//! Read-only logind lifecycle stream for the caller's own login session.
//! Signals invalidate snapshots; they are never authority to suspend.
//! logind's Lock/Unlock for this exact session are forwarded as requests for
//! the shell's own lock screen (loginctl lock-session / unlock-session).
use futures_util::StreamExt;
use serde_json::{json, Value};
use std::{collections::HashMap, io::{self, Read}, time::Duration};
use zbus::{Connection, MatchRule, Message, MessageStream, Proxy, message::Type,
           zvariant::{OwnedObjectPath, OwnedValue}};

const LOGIN: &str = "org.freedesktop.login1";
const MANAGER_PATH: &str = "/org/freedesktop/login1";
const MANAGER: &str = "org.freedesktop.login1.Manager";
const SESSION: &str = "org.freedesktop.login1.Session";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
const DBUS: &str = "org.freedesktop.DBus";
const DBUS_PATH: &str = "/org/freedesktop/DBus";
const QUERY_LIMIT: Duration = Duration::from_secs(3);

fn unavailable() -> Value {
    json!({"version":1,"kind":"session-lifecycle","available":false})
}

fn invalid() -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, "session identity or service changed")
}

pub(super) async fn owner(conn: &Connection) -> zbus::Result<String> {
    let bus = Proxy::new(conn, DBUS, DBUS_PATH, DBUS).await?;
    let owner: String = bus.call("GetNameOwner", &(LOGIN,)).await?;
    if !owner.starts_with(':') {
        return Err(zbus::Error::Failure("invalid logind owner".into()));
    }
    Ok(owner)
}

pub(super) async fn session_path(conn: &Connection, owner: &str) -> zbus::Result<OwnedObjectPath> {
    let manager = Proxy::new(conn, owner, MANAGER_PATH, MANAGER).await?;
    let path: OwnedObjectPath = manager.call("GetSessionByPID", &(std::process::id(),)).await?;
    if !path.as_str().strip_prefix("/org/freedesktop/login1/session/")
        .is_some_and(|id| !id.is_empty() && id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')) {
        return Err(zbus::Error::Failure("invalid logind session path".into()));
    }
    Ok(path)
}

pub(super) async fn boolean(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> zbus::Result<bool> {
    // A direct Properties.Get bypasses the proxy's property cache.
    let proxy = Proxy::new(conn, owner, path, PROPERTIES).await?;
    let value: OwnedValue = proxy.call("Get", &(interface, name)).await?;
    bool::try_from(&value).map_err(|_| zbus::Error::Failure("invalid logind boolean".into()))
}

async fn snapshot(conn: &Connection, name: &str, path: &OwnedObjectPath) -> io::Result<Value> {
    let read = async {
        if owner(conn).await? != name || session_path(conn, name).await? != *path {
            return Err(zbus::Error::Failure("session changed".into()));
        }
        let (active, remote, sleeping, locked) = tokio::join!(
            boolean(conn, name, path.as_str(), SESSION, "Active"),
            boolean(conn, name, path.as_str(), SESSION, "Remote"),
            boolean(conn, name, MANAGER_PATH, MANAGER, "PreparingForSleep"),
            boolean(conn, name, path.as_str(), SESSION, "LockedHint")
        );
        if remote? || owner(conn).await? != name || session_path(conn, name).await? != *path {
            return Err(zbus::Error::Failure("session changed or remote".into()));
        }
        Ok(json!({"version":1,"kind":"session-lifecycle","available":true,
                  "active":active?,"preparingForSleep":sleeping?,"lockedHint":locked?}))
    };
    tokio::time::timeout(QUERY_LIMIT, read).await.map_err(io::Error::other)?
        .map_err(io::Error::other)
}

enum Change {
    Ignore,
    Refresh,
    Removed,
    Request(&'static str),
}

fn request(kind: &str) -> Value {
    json!({"version":1,"kind":"session-request","request":kind})
}

fn change(message: &Message, name: &str, target: &str) -> io::Result<Change> {
    let header = message.header();
    if header.sender().map(|s| s.as_str()) != Some(name) {
        return Ok(Change::Ignore);
    }
    let path = header.path().map(|p| p.as_str()).unwrap_or("");
    let interface = header.interface().map(|i| i.as_str()).unwrap_or("");
    let member = header.member().map(|m| m.as_str()).unwrap_or("");
    match (path, interface, member) {
        (MANAGER_PATH, MANAGER, "PrepareForSleep") => {
            message.body().deserialize::<(bool,)>().map_err(io::Error::other)?;
            Ok(Change::Refresh)
        }
        (MANAGER_PATH, MANAGER, "SessionRemoved") => {
            let (_, removed) = message.body().deserialize::<(String, OwnedObjectPath)>().map_err(io::Error::other)?;
            Ok(if removed.as_str() == target { Change::Removed } else { Change::Ignore })
        }
        // Signals without arguments on the pinned session object only.
        (path, SESSION, "Lock") if path == target => Ok(Change::Request("lock")),
        (path, SESSION, "Unlock") if path == target => Ok(Change::Request("unlock")),
        (path, PROPERTIES, "PropertiesChanged") if path == target => {
            let (interface, changed, invalidated) = message.body()
                .deserialize::<(String, HashMap<String, OwnedValue>, Vec<String>)>().map_err(io::Error::other)?;
            let relevant = ["Active", "Remote", "LockedHint"].iter()
                .any(|key| changed.contains_key(*key) || invalidated.iter().any(|item| item == *key));
            Ok(if interface == SESSION && relevant { Change::Refresh } else { Change::Ignore })
        }
        _ => Ok(Change::Ignore),
    }
}

async fn stream(conn: &Connection, mut emit: impl FnMut(&Value) -> io::Result<()>) -> io::Result<()> {
    // Subscribe to owner changes before resolving the service; subscribe to
    // its signals before reading the initial state. Queued changes cause a
    // fresh read rather than overwriting a newer snapshot with stale payloads.
    let setup = async {
        let owner_rule = MatchRule::builder().msg_type(Type::Signal)
            .sender(DBUS)?.interface(DBUS)?.member("NameOwnerChanged")?.arg(0, LOGIN)?.build();
        let owners = MessageStream::for_match_rule(owner_rule, conn, Some(16)).await?;
        let name = owner(conn).await?;
        let signal_rule = MatchRule::builder().msg_type(Type::Signal).sender(name.as_str())?.build();
        let signals = MessageStream::for_match_rule(signal_rule, conn, Some(64)).await?;
        let path = session_path(conn, &name).await?;
        Ok::<_, zbus::Error>((owners, name, signals, path))
    };
    let (mut owners, name, mut signals, path) = tokio::time::timeout(QUERY_LIMIT, setup)
        .await.map_err(io::Error::other)?.map_err(io::Error::other)?;
    let mut last = snapshot(conn, &name, &path).await?;
    emit(&last)?;
    loop {
        tokio::select! {
            biased;
            event = owners.next() => {
                let message = event.ok_or_else(invalid)?.map_err(io::Error::other)?;
                let (service, old, new) = message.body().deserialize::<(String, String, String)>().map_err(io::Error::other)?;
                if service == LOGIN && old == name && new != name {
                    return Err(invalid());
                }
            }
            event = signals.next() => {
                let message = event.ok_or_else(invalid)?.map_err(io::Error::other)?;
                match change(&message, &name, path.as_str())? {
                    Change::Ignore => continue,
                    Change::Removed => return Err(invalid()),
                    Change::Request(kind) => emit(&request(kind))?,
                    Change::Refresh => {
                        let current = snapshot(conn, &name, &path).await?;
                        if current != last {
                            emit(&current)?;
                            last = current;
                        }
                    }
                }
            }
        }
    }
}

async fn connect_stream(emit: fn(&Value) -> io::Result<()>) -> io::Result<()> {
    let conn = tokio::time::timeout(QUERY_LIMIT, Connection::system())
        .await.map_err(io::Error::other)?.map_err(io::Error::other)?;
    stream(&conn, emit).await
}

// Existing daemon's device worker: stdin belongs to the main action reader.
pub fn observe(emit: fn(&Value) -> io::Result<()>) -> io::Result<()> {
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build()?;
    let _ = runtime.block_on(connect_stream(emit));
    emit(&unavailable())
}

pub fn run(emit: fn(&Value) -> io::Result<()>) -> io::Result<u8> {
    if std::env::var("MARSHMALLOW_STANDALONE").ok().as_deref() != Some("1") {
        return Ok(2);
    }
    // Like the idle lease helper, EOF/one byte from the parent terminates the
    // stream. A failed read also terminates rather than leaking a child.
    let (send, cancel) = tokio::sync::oneshot::channel();
    std::thread::spawn(move || {
        let _ = io::stdin().read(&mut [0u8; 1]);
        let _ = send.send(());
    });
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build()?;
    runtime.block_on(async {
        let work = connect_stream(emit);
        tokio::select! {
            biased;
            _ = cancel => Ok(0),
            _ = work => {
                emit(&unavailable())?;
                Ok(1)
            }
        }
    })
}

#[cfg(test)]
#[path = "session_lifecycle_tests.rs"]
mod tests;
