// SPDX-License-Identifier: MIT
//! `--helper accounts`: the people who can sign in here, read from
//! AccountsService, with their running sessions from logind.
//! `--helper account-tools`: which host tools change a password or manage
//! users. `--helper account-password-open --confirm` opens the first windowed
//! one for the caller's own password, and `--helper account-admin USER
//! grant|revoke --confirm` asks AccountsService, through polkit, to change
//! one person's administrator rights. The daemon never takes, reads or passes
//! on a password (argument, stdin or environment), never changes another
//! person's password and never creates, deletes or switches a user: the host's
//! tools, PAM, AccountsService and polkit ask for authentication themselves.
use super::{shell_helpers::{hidden, on_bus, refusal, runtime_lock, which, Refusal, Reply}, unique_owner, BUS, LOGIN, LOGIN_MANAGER, LOGIN_PATH, LOGIN_SESSION};
use crate::capture::hand_off;
use serde_json::{json, Value};
use std::{collections::{HashMap, HashSet}, fs, path::PathBuf, time::Duration};
use tokio::time::{sleep, timeout};
use zbus::{Connection, Proxy, proxy::MethodFlags, zvariant::{OwnedObjectPath, OwnedValue}};

const ACCOUNTS: &str = "org.freedesktop.Accounts";
const ACCOUNTS_PATH: &str = "/org/freedesktop/Accounts";
const USER: &str = "org.freedesktop.Accounts.User";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
const MAX_USERS: usize = 256;
const MAX_SESSIONS: usize = 256;
const NO_ACCOUNTS: Refusal = refusal("accounts-unavailable", "계정 서비스(AccountsService)가 실행 중이 아닙니다.");
const UNCONFIRMED: Refusal = refusal("accounts-unconfirmed", "계정 목록을 확인하지 못했습니다. 다시 확인하세요.");
/// Login users, as session_end.rs counts them; root, system and dynamic accounts are never a target.
const FIRST_USER: u64 = 1000;
const LAST_USER: u64 = 60000;
/// Long enough for a person to authenticate in the session's polkit agent.
const PROMPT: Duration = Duration::from_secs(120);
const READ: Duration = Duration::from_secs(8);
const ADMIN_LIMIT: Duration = Duration::from_secs(150);
/// One administrator change at a time from this user.
const ADMIN_LOCK: &str = "marshmallow-account-admin.lock";
const ADMIN_CHOICE: Refusal = refusal("account-admin-invalid", "관리자 권한은 grant(부여) 또는 revoke(회수)로만 바꿉니다.");
const ADMIN_NAME: Refusal = refusal("account-admin-invalid", "사용자 이름이 올바르지 않습니다.");
const ADMIN_BUSY: Refusal = refusal("account-admin-busy", "다른 관리자 권한 변경이 진행 중이거나 확인하지 못했습니다. 잠시 후 다시 시도하세요.");
const UNKNOWN_USER: Refusal = refusal("account-unknown", "이 사용자를 찾지 못했습니다. 계정 목록을 새로 고치세요.");
const NOT_PERSON: Refusal = refusal("account-admin-system", "루트와 시스템 계정의 권한은 여기서 바꾸지 않습니다.");
const LAST_ADMIN: Refusal = refusal("last-admin", "로그인할 수 있는 마지막 관리자의 권한은 회수하지 않습니다. 다른 관리자를 먼저 지정하세요.");
const ADMIN_DENIED: Refusal = refusal("account-admin-denied", "인증이 거절되었거나 취소되어 관리자 권한을 바꾸지 않았습니다.");
const ADMIN_FAILED: Refusal = refusal("account-admin-failed", "계정 서비스가 관리자 권한 변경을 거절했습니다.");
const ADMIN_UNCONFIRMED: Refusal = refusal("account-admin-unconfirmed", "관리자 권한 변경을 확인하지 못했습니다. 계정 목록을 새로 고치세요.");
const NO_PASSWORD_TOOL: Refusal = refusal("password-tool-unavailable", "암호를 바꿀 계정 설정 도구가 없습니다. 직접 연 터미널에서 passwd를 실행하세요.");
const PASSWORD_TOOL_FAILED: Refusal = refusal("password-tool-open-failed", "계정 설정 도구를 열지 못했습니다. 배포판 설정에서 직접 여세요.");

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

/// No two records claim one name or uid.
fn unique(users: &[User]) -> bool {
    let (mut names, mut uids) = (HashSet::new(), HashSet::new());
    users.iter().all(|user| names.insert(user.name.as_str()) && uids.insert(user.uid))
}

/// Removing, demoting or locking this one would leave no administrator who can
/// sign in. System accounts never count as a spare.
fn last_admin(users: &[User], uid: u64) -> bool {
    let people = || users.iter().filter(|user| !user.system);
    let admins = people().filter(|user| user.admin).count();
    let usable = people().filter(|user| user.admin && !user.locked).count();
    people().any(|user| user.uid == uid && user.admin && (admins == 1 || (!user.locked && usable == 1)))
}

/// The reply; None if two records claim one name or uid.
fn listing(mut users: Vec<User>, current: u64, sessions: Option<&HashMap<u64, usize>>) -> Option<Value> {
    users.retain(|user| !user.system);
    users.sort_by(|a, b| a.name.cmp(&b.name));
    if !unique(&users) { return None; }
    let admins = users.iter().filter(|user| user.admin).count();
    let rows: Vec<Value> = users.iter().map(|user| json!({
        "uid": user.uid, "name": user.name, "realName": user.real_name, "icon": user.icon,
        "admin": user.admin, "locked": user.locked, "current": user.uid == current,
        "lastAdmin": last_admin(&users, user.uid),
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

/// The first windowed host tool that changes one's own password, as a fixed
/// argument list. The terminal `passwd` is never started on the user's behalf.
fn password_tool(installed: impl Fn(&str) -> Option<PathBuf>) -> Option<(&'static str, Vec<String>)> {
    HOST_TOOLS.iter().filter(|tool| !tool.terminal && tool.tasks.contains(&"password")).find_map(|tool| {
        let path = installed(tool.command[0]).filter(|path| path.is_absolute())?;
        let argv = std::iter::once(path.to_string_lossy().into_owned()).chain(tool.command[1..].iter().map(|arg| (*arg).to_owned()));
        Some((tool.id, argv.collect()))
    })
}

/// `account-password-open --confirm`: the tool asks for the old and new password
/// itself, through PAM; nothing is passed to it and nothing comes back.
pub(super) fn password_open() -> Reply<Value> {
    let Some((id, argv)) = password_tool(which) else {
        let terminal = which("passwd").is_some();
        return Err(Refusal { value: Some(json!({"terminal": terminal, "command": ["passwd"]})), ..NO_PASSWORD_TOOL });
    };
    hand_off(&argv).map_err(|_| PASSWORD_TOOL_FAILED)?;
    // Only the tool and PAM know whether a password was changed.
    Ok(json!({"requested": true, "tool": id, "outcome": "unverified"}))
}

// ---- administrator rights ------------------------------------------------------

/// The fresh record of the target in place of any listed one; None when the
/// list and the record disagree about who has its name or uid.
fn with_target(mut users: Vec<User>, target: &User) -> Option<Vec<User>> {
    if users.iter().any(|user| (user.uid == target.uid) != (user.name == target.name)) { return None; }
    users.retain(|user| user.uid != target.uid);
    users.push(target.clone());
    unique(&users).then_some(users)
}

/// Whether the change must be requested (false: already so), decided on the
/// accounts read just before it.
fn admin_change(users: &[User], target: &User, admin: bool) -> Reply<bool> {
    if target.system || !(FIRST_USER..=LAST_USER).contains(&target.uid) { return Err(NOT_PERSON); }
    if target.admin == admin { return Ok(false); }
    // The caller's own rights are no exception.
    if !admin && last_admin(users, target.uid) { return Err(LAST_ADMIN); }
    Ok(true)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Written { Done, Denied, Failed, Unknown }

/// polkit's refusal, the user's cancel included, as opposed to a failed write.
fn denied_name(name: &str) -> bool {
    matches!(name, "org.freedesktop.Accounts.Error.PermissionDenied" | "org.freedesktop.DBus.Error.AccessDenied"
        | "org.freedesktop.DBus.Error.InteractiveAuthorizationRequired")
}

/// A timed-out call is unknown: the prompt may still be open.
fn outcome<T, E>(result: Result<zbus::Result<T>, E>) -> Written {
    match result {
        Ok(Ok(_)) => Written::Done,
        Ok(Err(zbus::Error::MethodError(name, _, _))) if denied_name(name.as_str()) => Written::Denied,
        Ok(Err(_)) => Written::Failed,
        Err(_) => Written::Unknown,
    }
}

fn admin_value(user: &User, changed: bool) -> Value {
    // Group membership applies to sessions started after the change.
    json!({"name": user.name, "uid": user.uid, "admin": user.admin, "changed": changed})
}

/// A change counts only when the record read back shows it.
fn admin_result(written: Written, after: Option<&User>, admin: bool) -> Reply<Value> {
    match (written, after) {
        (Written::Done | Written::Unknown, Some(user)) if user.admin == admin => Ok(admin_value(user, true)),
        (written, after) => {
            let failure = match written { Written::Denied => ADMIN_DENIED, Written::Failed => ADMIN_FAILED, _ => ADMIN_UNCONFIRMED };
            Err(Refusal { value: after.map(|user| admin_value(user, false)), ..failure })
        }
    }
}

/// One account by its exact name; Ok(None) when AccountsService knows no such user.
async fn lookup(conn: &Connection, owner: &str, name: &str) -> zbus::Result<Option<(OwnedObjectPath, Option<User>)>> {
    let accounts = Proxy::new(conn, owner, ACCOUNTS_PATH, ACCOUNTS).await?;
    let path: OwnedObjectPath = match accounts.call("FindUserByName", &(name,)).await {
        Ok(path) => path,
        // AccountsService answers an unknown name with an error of its own.
        Err(zbus::Error::MethodError(..)) => return Ok(None),
        Err(error) => return Err(error),
    };
    let user = parse_user(&properties(conn, owner, path.as_str()).await?);
    Ok(Some((path, user)))
}

async fn target(conn: &Connection, owner: &str, name: &str) -> Reply<(OwnedObjectPath, User)> {
    match timeout(READ, lookup(conn, owner, name)).await {
        Ok(Ok(Some((path, Some(user))))) if user.name == name => Ok((path, user)),
        Ok(Ok(None)) => Err(UNKNOWN_USER),
        _ => Err(ADMIN_UNCONFIRMED),
    }
}

async fn change_admin(conn: &Connection, owner: &str, name: &str, admin: bool, current: u32) -> Reply<Value> {
    // Everything is read again here: never decide on the list the shell showed.
    let (path, before) = target(conn, owner, name).await?;
    let listed = match timeout(READ, users(conn, owner, current)).await {
        Ok(Ok(Some(users))) => users,
        _ => return Err(ADMIN_UNCONFIRMED),
    };
    let everyone = with_target(listed, &before).ok_or(ADMIN_UNCONFIRMED)?;
    if !admin_change(&everyone, &before, admin)? { return Ok(admin_value(&before, false)); }
    let user = Proxy::new(conn, owner, path.as_str(), USER).await.map_err(|_| ADMIN_UNCONFIRMED)?;
    // AccountsService checks polkit for every account type change; the flag lets its agent ask.
    // 0 is a standard user and 1 an administrator. The argument outlives the call future, which borrows it.
    let kind = (i32::from(admin),);
    let call = user.call_with_flags::<_, _, ()>("SetAccountType", MethodFlags::AllowInteractiveAuth.into(), &kind);
    let written = outcome(timeout(PROMPT, call).await);
    let attempts = if matches!(written, Written::Done | Written::Unknown) { 6 } else { 1 };
    let mut after = None;
    for attempt in 0..attempts {
        if attempt > 0 { sleep(Duration::from_millis(500)).await; }
        // The same object, so a record that changed hands is not mistaken for the target.
        after = target(conn, owner, name).await.ok().filter(|(again, user)| *again == path && user.uid == before.uid).map(|(_, user)| user);
        if after.as_ref().is_some_and(|user| user.admin == admin) { break; }
    }
    admin_result(written, after.as_ref(), admin)
}

/// `account-admin USER grant|revoke --confirm`.
pub(super) fn account_admin(name: &str, change: &str) -> Reply<Value> {
    let admin = match change { "grant" => true, "revoke" => false, _ => return Err(ADMIN_CHOICE) };
    if !login_name(name) { return Err(ADMIN_NAME); }
    let _lock = runtime_lock(ADMIN_LOCK).ok_or(ADMIN_BUSY)?;
    // SAFETY: no arguments.
    let current = unsafe { libc::getuid() };
    on_bus(ADMIN_LIMIT, async {
        let conn = Connection::system().await?;
        // Never started just to change something.
        let Some(owner) = unique_owner(&conn, ACCOUNTS).await? else { return Ok(Err(NO_ACCOUNTS)) };
        Ok(change_admin(&conn, &owner, name, admin, current).await)
    }).unwrap_or(Err(ADMIN_UNCONFIRMED))
}

#[cfg(test)]
#[path = "accounts_tests.rs"]
mod tests;
