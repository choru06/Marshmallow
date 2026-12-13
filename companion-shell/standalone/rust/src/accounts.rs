// SPDX-License-Identifier: MIT
//! `--helper accounts`: the people who can sign in here, read from
//! AccountsService, with their running sessions from logind.
//! `--helper account-tools`: which host tools change a password or manage
//! users. Nothing here changes a password or creates, deletes, demotes or
//! switches a user: that stays with the host's own tools, AccountsService and
//! polkit, which ask for authentication themselves.
use super::{shell_helpers::{hidden, on_bus, refusal, which, Refusal, Reply}, unique_owner, BUS, LOGIN, LOGIN_MANAGER, LOGIN_PATH, LOGIN_SESSION};
use serde_json::{json, Value};
use std::{collections::{HashMap, HashSet}, fs, time::Duration};
use tokio::time::timeout;
use zbus::{Connection, Proxy, zvariant::{OwnedObjectPath, OwnedValue}};

const ACCOUNTS: &str = "org.freedesktop.Accounts";
const ACCOUNTS_PATH: &str = "/org/freedesktop/Accounts";
const USER: &str = "org.freedesktop.Accounts.User";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
const MAX_USERS: usize = 256;
const MAX_SESSIONS: usize = 256;
const NO_ACCOUNTS: Refusal = refusal("accounts-unavailable", "계정 서비스(AccountsService)가 실행 중이 아닙니다.");
const UNCONFIRMED: Refusal = refusal("accounts-unconfirmed", "계정 목록을 확인하지 못했습니다. 다시 확인하세요.");

type Fields = HashMap<String, OwnedValue>;

#[derive(Clone, Debug, PartialEq)]
struct User { uid: u64, name: String, real_name: String, icon: Option<String>, admin: bool, locked: bool, system: bool }

/// Properties of exactly the expected type.
fn text(fields: &Fields, key: &str) -> Option<String> { fields.get(key)?.downcast_ref::<&str>().ok().map(str::to_owned) }
fn flag(fields: &Fields, key: &str) -> Option<bool> { fields.get(key)?.downcast_ref::<bool>().ok() }

/// A login name exactly as the host reports it; never rewritten.
fn login_name(name: &str) -> bool {
    (1..=256).contains(&name.chars().count()) && !name.contains('/') && !name.chars().any(|c| hidden(c) || c.is_whitespace())
}

/// Display text only: invisible and control characters become spaces.
fn display(text: &str, most: usize) -> String {
    let text: String = text.chars().map(|c| if hidden(c) { ' ' } else { c }).collect();
    text.trim().chars().take(most).collect()
}

/// An absolute picture path without empty, `.` or `..` parts; whether it is a file is checked apart.
fn icon_path(path: &str) -> bool {
    path.len() <= 4096 && path.starts_with('/') && !path.chars().any(hidden)
        && !path[1..].split('/').any(|part| matches!(part, "" | "." | ".."))
}

/// One AccountsService record; None if any field is absent or mistyped.
fn parse_user(fields: &Fields) -> Option<User> {
    let name = text(fields, "UserName").filter(|name| login_name(name))?;
    // 0 is a standard user and 1 an administrator; anything else is not guessed.
    let admin = match fields.get("AccountType")?.downcast_ref::<i32>().ok()? { 0 => false, 1 => true, _ => return None };
    let icon = text(fields, "IconFile")?;
    Some(User {
        uid: fields.get("Uid")?.downcast_ref::<u64>().ok()?,
        real_name: display(&text(fields, "RealName")?, 128),
        icon: Some(icon).filter(|icon| icon_path(icon)),
        admin,
        locked: flag(fields, "Locked")?,
        system: flag(fields, "SystemAccount")?,
        name,
    })
}

/// Sessions per uid that logind still runs for a person: user classes, not closing.
fn count_sessions(sessions: &[(u32, String, String)]) -> HashMap<u64, usize> {
    let mut counts = HashMap::new();
    for (uid, class, state) in sessions {
        let person = class == "user" || class.starts_with("user-");
        if person && matches!(state.as_str(), "online" | "active") { *counts.entry(u64::from(*uid)).or_insert(0) += 1; }
    }
    counts
}

/// The reply; None if two records claim one name or uid.
fn listing(mut users: Vec<User>, current: u64, sessions: Option<&HashMap<u64, usize>>) -> Option<Value> {
    users.retain(|user| !user.system);
    users.sort_by(|a, b| a.name.cmp(&b.name));
    let (mut names, mut uids) = (HashSet::new(), HashSet::new());
    if !users.iter().all(|user| names.insert(user.name.as_str()) && uids.insert(user.uid)) { return None; }
    let admins = users.iter().filter(|user| user.admin).count();
    let usable = users.iter().filter(|user| user.admin && !user.locked).count();
    let rows: Vec<Value> = users.iter().map(|user| json!({
        "uid": user.uid, "name": user.name, "realName": user.real_name, "icon": user.icon,
        "admin": user.admin, "locked": user.locked, "current": user.uid == current,
        // Removing, demoting or locking this one would leave no administrator who can sign in.
        "lastAdmin": user.admin && (admins == 1 || (!user.locked && usable == 1)),
        // Unknown (null) is not zero: the shell must then assume a session may be running.
        "sessions": sessions.map(|counts| counts.get(&user.uid).copied().unwrap_or(0)),
    })).collect();
    let current_name = users.iter().find(|user| user.uid == current).map(|user| user.name.as_str());
    Some(json!({"users": rows, "currentUser": current_name, "adminCount": admins, "sessionsKnown": sessions.is_some()}))
}

/// Whether the bus could start `name` on demand.
pub(super) async fn activatable(conn: &Connection, name: &str) -> zbus::Result<bool> {
    let bus = Proxy::new(conn, BUS, "/org/freedesktop/DBus", BUS).await?;
    let names: Vec<String> = bus.call("ListActivatableNames", &()).await?;
    Ok(names.iter().any(|listed| listed == name))
}

// Plain calls, never cached properties: each reply is a fresh observation.
async fn properties(conn: &Connection, owner: &str, path: &str) -> zbus::Result<Fields> {
    Proxy::new(conn, owner, path, PROPERTIES).await?.call("GetAll", &(USER,)).await
}

async fn users(conn: &Connection, owner: &str, current: u32) -> zbus::Result<Option<Vec<User>>> {
    let accounts = Proxy::new(conn, owner, ACCOUNTS_PATH, ACCOUNTS).await?;
    let paths: Vec<OwnedObjectPath> = accounts.call("ListCachedUsers", &()).await?;
    if paths.len() > MAX_USERS { return Ok(None); }
    let mut users = Vec::new();
    for path in &paths {
        let Some(user) = parse_user(&properties(conn, owner, path.as_str()).await?) else { return Ok(None) };
        users.push(user);
    }
    if !users.iter().any(|user| user.uid == u64::from(current)) {
        // The cache can miss the current user, e.g. before a first graphical login.
        if let Ok(path) = accounts.call::<_, _, OwnedObjectPath>("FindUserById", &(i64::from(current),)).await {
            let Some(user) = parse_user(&properties(conn, owner, path.as_str()).await?) else { return Ok(None) };
            users.push(user);
        }
    }
    for user in &mut users {
        user.icon = user.icon.take().filter(|path| fs::metadata(path).is_ok_and(|info| info.is_file()));
    }
    Ok(Some(users))
}

/// None when logind is absent or any session could not be read: never undercount.
async fn sessions(conn: &Connection) -> zbus::Result<Option<HashMap<u64, usize>>> {
    let Some(owner) = unique_owner(conn, LOGIN).await? else { return Ok(None) };
    let manager = Proxy::new(conn, owner.as_str(), LOGIN_PATH, LOGIN_MANAGER).await?;
    let listed: Vec<(String, u32, String, String, OwnedObjectPath)> = manager.call("ListSessions", &()).await?;
    if listed.len() > MAX_SESSIONS { return Ok(None); }
    let mut rows = Vec::new();
    for (_, uid, _, _, path) in &listed {
        let proxy = Proxy::new(conn, owner.as_str(), path.as_str(), PROPERTIES).await?;
        let class: OwnedValue = proxy.call("Get", &(LOGIN_SESSION, "Class")).await?;
        let state: OwnedValue = proxy.call("Get", &(LOGIN_SESSION, "State")).await?;
        let (Ok(class), Ok(state)) = (String::try_from(class), String::try_from(state)) else { return Ok(None) };
        rows.push((*uid, class, state));
    }
    Ok(Some(count_sessions(&rows)))
}

pub(super) fn accounts() -> Reply<Value> {
    // SAFETY: no arguments.
    let current = unsafe { libc::getuid() };
    on_bus(Duration::from_secs(12), async {
        let conn = Connection::system().await?;
        let Some(owner) = unique_owner(&conn, ACCOUNTS).await? else {
            // Never started just to look; the shell can say whether it could be.
            let activatable = activatable(&conn, ACCOUNTS).await.unwrap_or(false);
            return Ok(Err(Refusal { value: Some(json!({"activatable": activatable})), ..NO_ACCOUNTS }));
        };
        let (users, sessions) = tokio::join!(
            timeout(Duration::from_secs(8), users(&conn, &owner, current)),
            timeout(Duration::from_secs(4), sessions(&conn)));
        let sessions = sessions.ok().and_then(Result::ok).flatten();
        let users = users.ok().and_then(Result::ok).flatten();
        Ok(users.and_then(|users| listing(users, current.into(), sessions.as_ref())).ok_or(UNCONFIRMED))
    }).unwrap_or(Err(UNCONFIRMED))
}

// ---- host tools ----------------------------------------------------------------

/// A host program that changes accounts and authenticates on its own.
struct HostTool { id: &'static str, command: &'static [&'static str], tasks: &'static [&'static str], terminal: bool }

const HOST_TOOLS: [HostTool; 5] = [
    HostTool { id: "gnome", command: &["gnome-control-center", "user-accounts"], tasks: &["password", "users"], terminal: false },
    HostTool { id: "plasma", command: &["systemsettings", "kcm_users"], tasks: &["password", "users"], terminal: false },
    HostTool { id: "plasma-module", command: &["kcmshell6", "kcm_users"], tasks: &["password", "users"], terminal: false },
    HostTool { id: "lxqt", command: &["lxqt-admin-user"], tasks: &["users"], terminal: false },
    HostTool { id: "passwd", command: &["passwd"], tasks: &["password"], terminal: true },
];

/// What could be offered; nothing is run here.
fn host_tools(installed: impl Fn(&str) -> bool) -> Value {
    let rows: Vec<Value> = HOST_TOOLS.iter().map(|tool| json!({
        "id": tool.id, "command": tool.command, "tasks": tool.tasks, "terminal": tool.terminal, "available": installed(tool.command[0]),
    })).collect();
    json!({"tools": rows})
}

pub(super) fn account_tools() -> Value { host_tools(|name| which(name).is_some()) }

#[cfg(test)]
#[path = "accounts_tests.rs"]
mod tests;
