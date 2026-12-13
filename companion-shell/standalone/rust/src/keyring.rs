// SPDX-License-Identifier: MIT
//! `--helper keyring-status` and `--helper keyring-lock ID --confirm`: whether
//! a Secret Service answers on the session bus, its collections and which of
//! them are locked. No item, attribute or secret is ever listed or read, and no
//! collection is created, deleted or unlocked here: unlocking stays with the
//! service's own prompt.
use super::{accounts::activatable, shell_helpers::{hidden, on_bus, refusal, Refusal, Reply}, unique_owner};
use serde_json::{json, Value};
use std::{collections::HashSet, time::Duration};
use tokio::time::timeout;
use zbus::{Connection, Proxy, zvariant::{OwnedObjectPath, OwnedValue}};

const SECRETS: &str = "org.freedesktop.secrets";
const SECRETS_PATH: &str = "/org/freedesktop/secrets";
const SERVICE: &str = "org.freedesktop.Secret.Service";
const COLLECTION: &str = "org.freedesktop.Secret.Collection";
const PROMPT: &str = "org.freedesktop.Secret.Prompt";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
const PREFIX: &str = "/org/freedesktop/secrets/collection/";
const MAX_COLLECTIONS: usize = 64;
const ABSENT: Refusal = refusal("keyring-unavailable", "키 저장소 서비스가 실행 중이 아닙니다.");
const UNCONFIRMED: Refusal = refusal("keyring-unconfirmed", "키 저장소 상태를 확인하지 못했습니다. 다시 확인하세요.");
const LOCK_UNCONFIRMED: Refusal = refusal("keyring-lock-unconfirmed", "잠금 결과를 확인하지 못했습니다. 다시 확인하세요.");

#[derive(Clone, Debug, PartialEq)]
struct Collection { id: String, label: String, locked: bool }

type Observed = (Vec<Collection>, Option<String>);

/// One object path segment: ASCII letters, digits and underscores.
fn valid_id(id: &str) -> bool { (1..=255).contains(&id.len()) && id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_') }

fn collection_id(path: &str) -> Option<&str> { path.strip_prefix(PREFIX).filter(|id| valid_id(id)) }

/// Display text only; an empty or invisible label shows the id.
fn label(text: &str, id: &str) -> String {
    let text: String = text.chars().map(|c| if hidden(c) { ' ' } else { c }).collect();
    let text: String = text.trim().chars().take(128).collect();
    if text.is_empty() { id.to_owned() } else { text }
}

/// "locked" or "unlocked" follow the default collection; "no-default" when
/// no collection is the default one. "absent" comes from `absent`.
fn status(collections: &[Collection], default: Option<&str>) -> Value {
    let chosen = default.and_then(|id| collections.iter().find(|row| row.id == id));
    let state = match chosen { Some(row) if row.locked => "locked", Some(_) => "unlocked", None => "no-default" };
    let rows: Vec<Value> = collections.iter().map(|row| json!({
        "id": row.id, "label": row.label, "locked": row.locked, "default": chosen.is_some_and(|chosen| chosen.id == row.id),
    })).collect();
    json!({"state": state, "default": chosen.map(|row| row.id.as_str()), "collections": rows})
}

fn absent(activatable: bool) -> Value {
    json!({"state": "absent", "default": null, "collections": [], "activatable": activatable})
}

// Plain calls, never cached properties: each reply is a fresh observation.
async fn get(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> zbus::Result<OwnedValue> {
    Proxy::new(conn, owner, path, PROPERTIES).await?.call("Get", &(interface, name)).await
}

/// Every collection's label and lock state and the default alias; None for anything unexpected.
async fn read(conn: &Connection, owner: &str) -> zbus::Result<Option<Observed>> {
    let Ok(paths) = Vec::<OwnedObjectPath>::try_from(get(conn, owner, SECRETS_PATH, SERVICE, "Collections").await?) else { return Ok(None) };
    if paths.len() > MAX_COLLECTIONS { return Ok(None); }
    let (mut collections, mut seen) = (Vec::new(), HashSet::new());
    for path in &paths {
        let Some(id) = collection_id(path.as_str()).filter(|id| seen.insert(*id)) else { return Ok(None) };
        let text = String::try_from(get(conn, owner, path.as_str(), COLLECTION, "Label").await?);
        let locked = bool::try_from(get(conn, owner, path.as_str(), COLLECTION, "Locked").await?);
        let (Ok(text), Ok(locked)) = (text, locked) else { return Ok(None) };
        collections.push(Collection { label: label(&text, id), id: id.to_owned(), locked });
    }
    let service = Proxy::new(conn, owner, SECRETS_PATH, SERVICE).await?;
    let alias: OwnedObjectPath = service.call("ReadAlias", &("default",)).await?;
    let default = match alias.as_str() {
        "/" => None,
        path => match collection_id(path) { Some(id) => Some(id.to_owned()), None => return Ok(None) },
    };
    collections.sort_by(|a, b| a.id.cmp(&b.id));
    Ok(Some((collections, default)))
}

async fn observe(conn: &Connection, owner: &str) -> Option<Observed> {
    timeout(Duration::from_secs(4), read(conn, owner)).await.ok()?.ok()?
}

pub(super) fn keyring_status() -> Reply<Value> {
    on_bus(Duration::from_secs(8), async {
        let conn = Connection::session().await?;
        let Some(owner) = unique_owner(&conn, SECRETS).await? else {
            // Never started just to look: a new service may create a keyring or ask for a password.
            return Ok(Some(absent(activatable(&conn, SECRETS).await.unwrap_or(false))));
        };
        Ok(observe(&conn, &owner).await.map(|(collections, default)| status(&collections, default.as_deref())))
    }).flatten().ok_or(UNCONFIRMED)
}

/// Lock one collection the user saw; the result is read back, never assumed.
async fn lock_collection(conn: &Connection, owner: &str, id: &str) -> Reply<Value> {
    let (before, default) = observe(conn, owner).await.ok_or(UNCONFIRMED)?;
    let target = before.iter().find(|row| row.id == id)
        .ok_or(refusal("keyring-changed", "키 저장소 목록이 바뀌었습니다. 다시 확인하세요."))?;
    if target.locked { return Ok(status(&before, default.as_deref())); }
    let path = OwnedObjectPath::try_from(format!("{PREFIX}{id}")).map_err(|_| UNCONFIRMED)?;
    let request = async {
        let service = Proxy::new(conn, owner, SECRETS_PATH, SERVICE).await?;
        service.call::<_, _, (Vec<OwnedObjectPath>, OwnedObjectPath)>("Lock", &(vec![path],)).await
    };
    let answered = timeout(Duration::from_secs(8), request).await.ok().and_then(Result::ok);
    if let Some((_, prompt)) = answered.as_ref().filter(|(_, prompt)| prompt.as_str() != "/") {
        // A lock that needs the service's prompt is not carried out from here.
        let dismiss = async { Proxy::new(conn, owner, prompt.as_str(), PROMPT).await?.call::<_, _, ()>("Dismiss", &()).await };
        let _ = timeout(Duration::from_secs(2), dismiss).await;
        return Err(refusal("keyring-lock-prompt", "키 저장소가 잠그기 전에 확인을 요구합니다. 키 저장소 앱에서 잠그세요."));
    }
    let after = observe(conn, owner).await;
    // A restarted service is a different one: its answer says nothing about this request.
    let now = timeout(Duration::from_secs(4), unique_owner(conn, SECRETS)).await.ok().and_then(Result::ok).flatten();
    let Some((after, default)) = after.filter(|_| now.as_deref() == Some(owner)) else { return Err(LOCK_UNCONFIRMED) };
    let value = status(&after, default.as_deref());
    if after.iter().any(|row| row.id == id && row.locked) { return Ok(value); }
    // The service accepted the request but the collection still reads as open.
    let failed = if answered.is_some() { LOCK_UNCONFIRMED }
        else { refusal("keyring-lock-failed", "키 저장소를 잠그지 못했습니다. 키 저장소 앱에서 확인하세요.") };
    Err(Refusal { value: Some(value), ..failed })
}

pub(super) fn keyring_lock(id: &str) -> Reply<Value> {
    if !valid_id(id) { return Err(refusal("keyring-collection", "지원하지 않는 키 저장소 항목입니다.")); }
    on_bus(Duration::from_secs(25), async {
        let conn = Connection::session().await?;
        let Some(owner) = unique_owner(&conn, SECRETS).await? else { return Ok(Err(ABSENT)) };
        Ok(lock_collection(&conn, &owner, id).await)
    }).unwrap_or(Err(UNCONFIRMED))
}

#[cfg(test)]
#[path = "keyring_tests.rs"]
mod tests;
