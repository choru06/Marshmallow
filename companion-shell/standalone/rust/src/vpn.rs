// SPDX-License-Identifier: MIT
//! Saved NetworkManager VPN and WireGuard profiles: list them, activate one and
//! deactivate one. Profiles are never created, edited, imported or deleted
//! here. Only GetSettings is read (never GetSecrets); a profile that needs a
//! password or one-time code is left to the session's NetworkManager secret
//! agent, and fails plainly when there is none.
use super::{profile_active_on, string, Settings, ACTIVE_CONNECTION, NM, NM_PATH, SETTINGS, SETTINGS_PATH};
use futures_util::StreamExt;
use serde_json::{json, Value};
use std::time::{Duration, Instant};
use zbus::{message::Type, zvariant::{OwnedObjectPath, OwnedValue, Value as Variant}, Connection, MatchRule, MessageStream, Proxy};

const PROFILE: &str = "org.freedesktop.NetworkManager.Settings.Connection";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
const PLUGIN_PREFIX: &str = "org.freedesktop.NetworkManager.";
/// A VPN list that cannot be read in this time is left out of the record;
/// it never delays or fails the Wi-Fi observation it rides along with.
pub(super) const READ_LIMIT: Duration = Duration::from_secs(2);
const READS: usize = 8;
const MAX_PROFILES: usize = 512;
const MAX_ACTIVE: usize = 128;
pub(super) const MAX_ROWS: usize = 64;
/// VPN plugins often need several round trips to a remote server.
pub(super) const CONNECT_TIMEOUT: Duration = Duration::from_secs(40);
pub(super) const DISCONNECT_TIMEOUT: Duration = Duration::from_secs(15);
/// Part of the request lifetime kept back for the confirming state read.
pub(super) const REFRESH_RESERVE: Duration = Duration::from_secs(5);
const POLL: Duration = Duration::from_millis(250);

/// A profile is addressed by its UUID, never by its (editable, non-unique) name.
pub(super) fn valid_uuid(value: &str) -> bool {
    value.len() == 36 && value.bytes().enumerate().all(|(at, b)|
        if matches!(at, 8 | 13 | 18 | 23) { b == b'-' } else { b.is_ascii_hexdigit() })
}

/// The plugin behind a profile, as a short lower-case word ("openvpn",
/// "wireguard", "vpnc", …). The shell turns it into a display label.
pub(super) fn kind(data: &Settings) -> Option<String> {
    let connection = data.get("connection")?;
    match string(connection, "type")? {
        "wireguard" => Some("wireguard".into()),
        "vpn" => {
            let service = data.get("vpn").and_then(|group| string(group, "service-type")).unwrap_or("");
            let short = service.strip_prefix(PLUGIN_PREFIX).unwrap_or(service);
            let short = short.rsplit('.').next().unwrap_or("");
            let plain = !short.is_empty() && short.len() <= 64
                && short.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-' || b == b'_');
            Some(if plain { short.to_owned() } else { "other".into() })
        }
        _ => None,
    }
}

/// NMActiveConnectionState as the shell sees it.
pub(super) fn state_name(state: Option<u32>) -> &'static str {
    match state { Some(1) => "activating", Some(2) => "active", Some(3) => "deactivating", _ => "inactive" }
}

/// NMActiveConnectionStateReason of an activation that ended.
pub(super) fn failure(reason: Option<u32>) -> &'static str {
    match reason {
        Some(9) => "no-secrets",
        Some(10) => "login-failed",
        Some(6) => "vpn-timeout",
        Some(4 | 7 | 8) => "service-failed",
        Some(12) => "dependency-failed",
        _ => "vpn-failed",
    }
}

fn hides_text(c: char) -> bool {
    c.is_control() || matches!(c as u32, 0x202a..=0x202e | 0x2066..=0x2069)
}

// Read directly, never from a proxy cache that may predate a state change.
async fn get(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> Result<OwnedValue, &'static str> {
    let proxy = Proxy::new(conn, owner, path, PROPERTIES).await.map_err(|_| "unavailable")?;
    proxy.call("Get", &(interface, name)).await.map_err(|_| "unavailable")
}

fn object_path(value: &OwnedValue) -> Option<OwnedObjectPath> {
    match &**value {
        Variant::ObjectPath(path) => OwnedObjectPath::try_from(path.as_str()).ok(),
        _ => None,
    }
}

#[derive(Debug, Clone, PartialEq)]
pub(super) struct Profile {
    pub(super) path: OwnedObjectPath,
    pub(super) uuid: String,
    pub(super) name: String,
    pub(super) kind: String,
}

fn profile(path: OwnedObjectPath, data: &Settings) -> Option<Profile> {
    let kind = kind(data)?;
    let connection = data.get("connection")?;
    let uuid = string(connection, "uuid").filter(|uuid| valid_uuid(uuid))?.to_ascii_lowercase();
    let name = string(connection, "id")
        .filter(|name| !name.is_empty() && name.chars().count() <= 256 && !name.chars().any(hides_text))?.to_owned();
    Some(Profile { path, uuid, name, kind })
}

/// Every saved VPN/WireGuard profile. Any failed read fails the whole list:
/// a partial list could hide the profile that is connected.
async fn profiles(conn: &Connection, owner: &str, limit: usize) -> Result<Vec<Profile>, &'static str> {
    let settings = Proxy::new(conn, owner, SETTINGS_PATH, SETTINGS).await.map_err(|_| "unavailable")?;
    let paths: Vec<OwnedObjectPath> = settings.call("ListConnections", &()).await.map_err(|_| "unavailable")?;
    if paths.len() > MAX_PROFILES { return Err("unavailable"); }
    let reads = futures_util::stream::iter(paths.into_iter().map(|path| async move {
        let proxy = Proxy::new(conn, owner, path.as_str(), PROFILE).await.map_err(|_| "unavailable")?;
        // GetSettings excludes secrets; never use GetSecrets here.
        let data: Settings = proxy.call("GetSettings", &()).await.map_err(|_| "unavailable")?;
        Ok::<_, &'static str>(profile(path, &data))
    })).buffered(limit.max(1));
    futures_util::pin_mut!(reads);
    let mut found = Vec::new();
    while let Some(result) = reads.next().await {
        if let Some(profile) = result? { found.push(profile); }
    }
    Ok(found)
}

/// (profile path, active object, NMActiveConnectionState) for every active
/// connection still answering. One that vanishes mid-read has just ended.
async fn active(conn: &Connection, owner: &str, limit: usize) -> Result<Vec<(OwnedObjectPath, OwnedObjectPath, u32)>, &'static str> {
    // A new proxy each time, so its property cache starts from this read.
    let nm = Proxy::new(conn, owner, NM_PATH, NM).await.map_err(|_| "unavailable")?;
    let paths: Vec<OwnedObjectPath> = nm.get_property("ActiveConnections").await.map_err(|_| "unavailable")?;
    let reads = futures_util::stream::iter(paths.into_iter().take(MAX_ACTIVE).map(|active| async move {
        let connection = get(conn, owner, active.as_str(), ACTIVE_CONNECTION, "Connection").await.ok()?;
        let connection = object_path(&connection)?;
        let state = get(conn, owner, active.as_str(), ACTIVE_CONNECTION, "State").await.ok()?;
        Some((connection, active, u32::try_from(state).ok()?))
    })).buffered(limit.max(1));
    futures_util::pin_mut!(reads);
    let mut found = Vec::new();
    while let Some(result) = reads.next().await {
        if let Some(row) = result { found.push(row); }
    }
    Ok(found)
}

/// One row per saved profile, ordered by name, at most MAX_ROWS.
pub(super) async fn list_with_limit(conn: &Connection, owner: &str, limit: usize) -> Result<Vec<Value>, &'static str> {
    let profiles = profiles(conn, owner, limit).await?;
    if profiles.is_empty() { return Ok(Vec::new()); }
    let active = active(conn, owner, limit).await?;
    let mut rows: Vec<(String, Profile, &'static str)> = profiles.into_iter().map(|profile| {
        // Several active objects for one profile: report the most advanced one.
        let state = active.iter().filter(|(path, _, _)| *path == profile.path)
            .map(|(_, _, state)| *state).filter(|state| (1..=3).contains(state))
            .max_by_key(|state| match state { 2 => 3, 1 => 2, _ => 1 });
        (caseless::default_case_fold_str(&profile.name), profile, state_name(state))
    }).collect();
    rows.sort_by(|a, b| (&a.0, &a.1.uuid).cmp(&(&b.0, &b.1.uuid)));
    Ok(rows.into_iter().take(MAX_ROWS).map(|(_, profile, state)|
        json!({"uuid": profile.uuid, "name": profile.name, "kind": profile.kind, "state": state})).collect())
}

/// Add the saved VPN rows to a network record. A failed or slow read hides
/// the VPN controls (`vpnControl: false`) instead of failing Wi-Fi.
pub(super) async fn attach(conn: &Connection, owner: &str, value: &mut Value) {
    let rows = tokio::time::timeout(READ_LIMIT, list_with_limit(conn, owner, READS)).await;
    let Some(record) = value.as_object_mut() else { return; };
    match rows {
        Ok(Ok(rows)) => { record.insert("vpn".into(), Value::Array(rows)); record.insert("vpnControl".into(), json!(true)); }
        _ => { record.insert("vpn".into(), Value::Null); record.insert("vpnControl".into(), json!(false)); }
    }
}

/// The refreshed record shows the requested outcome for this profile.
pub(super) fn confirmed(value: &Value, uuid: &str, connect: bool) -> bool {
    value["vpnControl"] == true && value["vpn"].as_array().is_some_and(|rows| rows.iter().any(|row|
        row["uuid"] == uuid && row["state"] == if connect { "active" } else { "inactive" }))
}

/// The saved profile with this UUID, only if it is a VPN or WireGuard profile.
async fn find(conn: &Connection, owner: &str, uuid: &str) -> Result<Profile, &'static str> {
    let settings = Proxy::new(conn, owner, SETTINGS_PATH, SETTINGS).await.map_err(|_| "unavailable")?;
    let path: OwnedObjectPath = match settings.call("GetConnectionByUuid", &(uuid,)).await {
        Ok(path) => path,
        // NetworkManager answers an unknown UUID with Settings.InvalidConnection.
        Err(zbus::Error::MethodError(_, _, _)) => return Err("target-unavailable"),
        Err(_) => return Err("unavailable"),
    };
    let proxy = Proxy::new(conn, owner, path.as_str(), PROFILE).await.map_err(|_| "unavailable")?;
    let data: Settings = proxy.call("GetSettings", &()).await.map_err(|_| "unavailable")?;
    // Revalidate: the lookup is not proof of type or of the same identity.
    profile(path, &data).filter(|profile| profile.uuid == uuid).ok_or("target-unavailable")
}

/// The most advanced active object of this profile, if any.
async fn active_for(conn: &Connection, owner: &str, path: &OwnedObjectPath) -> Result<Option<(OwnedObjectPath, u32)>, &'static str> {
    Ok(active(conn, owner, READS).await?.into_iter().filter(|(profile, _, state)| profile == path && (1..=3).contains(state))
        .max_by_key(|(_, _, state)| match state { 2 => 3, 1 => 2, _ => 1 })
        .map(|(_, active, state)| (active, state)))
}

// A NetworkManager refusal, as opposed to a lost reply or transport failure.
fn refusal(error: &zbus::Error) -> &'static str {
    match error {
        zbus::Error::MethodError(_, _, _) => "rejected",
        _ => "unavailable",
    }
}

/// StateChanged of every active connection on the pinned owner. Subscribed
/// before activation, so a quick failure reason is not missed. Optional: a
/// missing stream only loses the reason, never the result.
async fn state_changes(conn: &Connection, owner: &str) -> Option<MessageStream> {
    let rule = MatchRule::builder().msg_type(Type::Signal).sender(owner).ok()?
        .interface(ACTIVE_CONNECTION).ok()?.member("StateChanged").ok()?.build();
    tokio::time::timeout(Duration::from_millis(500), MessageStream::for_match_rule(rule, conn, Some(64))).await.ok()?.ok()
}

/// A failure's reason may still be queued when the state read reports the end.
async fn queued_reason(changes: &mut Option<MessageStream>, active: &OwnedObjectPath) -> Option<u32> {
    let stream = changes.as_mut()?;
    tokio::time::timeout(Duration::from_millis(100), async {
        while let Some(Ok(message)) = stream.next().await {
            if message.header().path().map(|path| path.as_str()) != Some(active.as_str()) { continue; }
            if let Ok((state, why)) = message.body().deserialize::<(u32, u32)>() {
                if state >= 3 { return Some(why); }
            }
        }
        None
    }).await.ok().flatten()
}

async fn wait_active(conn: &Connection, owner: &str, profile: &OwnedObjectPath, active: &OwnedObjectPath,
                     mut changes: Option<MessageStream>, deadline: Instant) -> Result<(), &'static str> {
    let mut reason = None;
    loop {
        match get(conn, owner, active.as_str(), ACTIVE_CONNECTION, "State").await.ok().and_then(|v| u32::try_from(v).ok()) {
            Some(2) => return if profile_active_on(conn, owner, profile, Some(active)).await? { Ok(()) } else { Err("unconfirmed") },
            Some(0 | 1) => (),
            // Deactivating, deactivated, or the activation object is gone.
            _ => {
                let reason = if reason.is_some() { reason } else { queued_reason(&mut changes, active).await };
                return Err(failure(reason));
            }
        }
        let now = Instant::now();
        if now >= deadline { return Err("timeout"); }
        let pause = tokio::time::sleep(POLL.min(deadline - now));
        tokio::pin!(pause);
        loop {
            let Some(stream) = changes.as_mut() else { (&mut pause).await; break; };
            tokio::select! {
                message = stream.next() => match message {
                    Some(Ok(message)) => {
                        if message.header().path().map(|path| path.as_str()) != Some(active.as_str()) { continue; }
                        let Ok((state, why)) = message.body().deserialize::<(u32, u32)>() else { continue; };
                        if state == 4 { return Err(failure(Some(why))); }
                        if state >= 3 { reason = Some(why); }
                        if state >= 2 { break; }
                    }
                    _ => changes = None,
                },
                _ = &mut pause => break,
            }
        }
    }
}

/// Activate one saved profile. Ok only once NetworkManager reports it active.
/// A timeout leaves an activation in progress alone: a secret agent may be
/// waiting for the user, and the list shows it as connecting.
pub(super) async fn connect(conn: &Connection, owner: &str, uuid: &str, deadline: Instant) -> Result<(), &'static str> {
    let work = async {
        let profile = find(conn, owner, uuid).await?;
        let changes = state_changes(conn, owner).await;
        let active = match active_for(conn, owner, &profile.path).await? {
            Some((_, 2)) => return Ok(()),
            // Already on its way: wait for that attempt, never restart it.
            Some((active, 1)) => active,
            _ => {
                if Instant::now() >= deadline { return Err("expired"); }
                let nm = Proxy::new(conn, owner, NM_PATH, NM).await.map_err(|_| "unavailable")?;
                let any = OwnedObjectPath::try_from("/").map_err(|_| "unavailable")?;
                nm.call::<_, _, OwnedObjectPath>("ActivateConnection", &(&profile.path, &any, &any)).await
                    .map_err(|error| refusal(&error))?
            }
        };
        wait_active(conn, owner, &profile.path, &active, changes, deadline).await
    };
    // Each read may itself go unanswered; the deadline bounds all of them.
    tokio::time::timeout_at(deadline.into(), work).await.unwrap_or(Err("timeout"))
}

/// Deactivate one saved profile; Ok once no active object remains for it.
pub(super) async fn disconnect(conn: &Connection, owner: &str, uuid: &str, deadline: Instant) -> Result<(), &'static str> {
    let work = async {
        let profile = find(conn, owner, uuid).await?;
        let Some((active, _)) = active_for(conn, owner, &profile.path).await? else { return Ok(()); };
        if Instant::now() >= deadline { return Err("expired"); }
        let nm = Proxy::new(conn, owner, NM_PATH, NM).await.map_err(|_| "unavailable")?;
        match nm.call::<_, _, ()>("DeactivateConnection", &(&active,)).await {
            Ok(()) => (),
            // It ended on its own between the read and the call.
            Err(zbus::Error::MethodError(name, _, _))
                if name.as_str() == "org.freedesktop.NetworkManager.ConnectionNotActive" => (),
            Err(error) => return Err(refusal(&error)),
        }
        loop {
            match active_for(conn, owner, &profile.path).await? {
                None => return Ok(()),
                Some(_) if Instant::now() >= deadline => return Err("timeout"),
                Some(_) => tokio::time::sleep(POLL).await,
            }
        }
    };
    tokio::time::timeout_at(deadline.into(), work).await.unwrap_or(Err("timeout"))
}
