// SPDX-License-Identifier: MIT
//! Ending the session (`--helper`): which apps hold off logind's shutdown or
//! sleep (`session-inhibitors ACTION`), logging out of the caller's own,
//! unmanaged session (`session logout --confirm`) and a restart or power-off
//! that is not requested while an app blocks it (`session reboot|poweroff
//! --check`). Only the two confirmed verbs change anything, and both leave
//! authorization to logind and polkit without interaction.
use super::super::{capability, inhibited, shell_helpers::{on_bus, refusal, Refusal, Reply}, LOGIN_MANAGER, LOGIN_PATH, LOGIN_SESSION};
use crate::{auto_lock::{local_session, timed, Context}, session_lifecycle::owner};
use serde_json::{json, Value};
use std::{env, fs, os::unix::fs::MetadataExt, path::PathBuf, time::Duration};
use zbus::{Connection, Proxy, zvariant::{OwnedObjectPath, OwnedValue}};

const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
/// What the daemon's own inhibitors call themselves (idle.rs, native_sleep_guard.rs).
const SHELL_WHO: &str = "Marshmallow";
/// Login users; anything else (root, system and dynamic accounts) is the system.
const FIRST_USER: u32 = 1000;
const LAST_USER: u32 = 60000;
const LIMIT: usize = 64;
const WHO_CHARS: usize = 80;
const WHY_CHARS: usize = 160;
const NAME_CHARS: usize = 16;

const UNKNOWN: Refusal = refusal("inhibitors-unavailable", "종료나 절전을 막는 앱을 확인하지 못했습니다.");
const UNCHECKED: Refusal = refusal("power-unchecked", "종료를 막는 앱을 확인하지 못해 요청하지 않았습니다.");
const NO_SESSION: Refusal = refusal("logout-unavailable", "현재 로그인 세션을 확인하지 못했습니다.");
const FOREIGN: Refusal = refusal("logout-unavailable", "다른 사용자의 세션은 종료하지 않습니다.");
const MISMATCH: Refusal = refusal("logout-unavailable", "현재 세션을 확실히 확인하지 못해 로그아웃하지 않았습니다.");
const NOT_USER: Refusal = refusal("logout-unavailable", "사용자 로그인 세션이 아니어서 종료하지 않았습니다.");
const CHANGED: Refusal = refusal("logout-changed", "확인하는 동안 로그인 세션이 바뀌었습니다. 다시 시도하세요.");
const UNCONFIRMED: Refusal = refusal("logout-unconfirmed", "로그아웃 요청을 확인하지 못했습니다. 잠시 후 다시 시도하세요.");

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Action { Logout, Reboot, PowerOff, Suspend }

impl Action {
    fn name(self) -> &'static str {
        match self { Action::Logout => "logout", Action::Reboot => "reboot", Action::PowerOff => "poweroff", Action::Suspend => "suspend" }
    }
    /// The logind lock that holds it off. Logout has none of its own: apps
    /// that guard a shutdown are the ones that lose work when the session ends.
    fn lock(self) -> &'static str { if self == Action::Suspend { "sleep" } else { "shutdown" } }
    /// Whether logind itself applies the inhibitors to this action.
    fn enforced(self) -> bool { self != Action::Logout }
    fn power_method(self) -> Option<&'static str> {
        match self { Action::Reboot => Some("Reboot"), Action::PowerOff => Some("PowerOff"), _ => None }
    }
}

/// One `ListInhibitors` row: what, who, why, mode, uid, pid.
type Listed = (String, String, String, String, u32, u32);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Holder { Me, System, OtherUser }

fn holder(uid: u32, me: u32) -> Holder {
    if uid == me { Holder::Me } else if (FIRST_USER..=LAST_USER).contains(&uid) { Holder::OtherUser } else { Holder::System }
}

/// What /proc says about a process, for display only.
#[derive(Debug, Default)]
struct Process { uid: Option<u32>, name: Option<String>, ours: bool }

fn probe(pid: u32) -> Process {
    let folder = PathBuf::from(format!("/proc/{pid}"));
    let Ok(info) = fs::metadata(&folder) else { return Process::default() };
    let name = fs::read(folder.join("comm")).ok().map(|raw| String::from_utf8_lossy(&raw).into_owned());
    // The daemon's own helpers run this very executable.
    let ours = env::current_exe().ok().zip(fs::read_link(folder.join("exe")).ok()).is_some_and(|(mine, theirs)| mine == theirs);
    Process { uid: Some(info.uid()), name, ours }
}

fn uid() -> u32 {
    // SAFETY: getuid has no preconditions.
    unsafe { libc::getuid() }
}

/// Text another process chose: no control or direction characters, bounded.
fn label(raw: &str, max: usize) -> String {
    let hidden = |c: char| c.is_control() || matches!(c, '\u{200e}' | '\u{200f}' | '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}');
    raw.chars().filter(|&c| !hidden(c)).collect::<String>().trim().chars().take(max).collect()
}

fn holds(what: &str, lock: &str) -> bool { what.split(':').any(|item| item == lock) }

/// The mode's name and whether it blocks rather than delays.
fn kind(mode: &str) -> Option<(&'static str, bool)> {
    match mode { "block" => Some(("block", true)), "block-weak" => Some(("block-weak", true)), "delay" => Some(("delay", false)), _ => None }
}

/// Whether it counts as an app's, whether it blocks, and what is shown. Other
/// users' rows keep only the name an app gave and the mode; the daemon's own
/// rows (verified by executable) are shown but never counted.
fn entry(action: Action, (what, who, why, mode, uid, pid): &Listed, me: u32, probe: &impl Fn(u32) -> Process) -> Option<(bool, bool, Value)> {
    let holder = holder(*uid, me);
    if !holds(what, action.lock()) || (action == Action::Logout && holder != Holder::Me) { return None; }
    let (mode, blocking) = kind(mode)?;
    if holder == Holder::OtherUser {
        return Some((true, blocking, json!({"who": label(who, WHO_CHARS), "mode": mode, "holder": "other-user", "origin": "app"})));
    }
    let process = if *pid == 0 { Process::default() } else { probe(*pid) };
    // A pid can be reused; trust /proc only for a process of the same user.
    let trusted = process.uid == Some(*uid);
    let origin = if holder == Holder::Me && trusted && process.ours { "daemon" }
        else if holder == Holder::Me && who.as_str() == SHELL_WHO { "shell" } else { "app" };
    let app = process.name.filter(|_| trusted).map(|name| label(&name, NAME_CHARS)).filter(|name| !name.is_empty());
    Some((origin != "daemon", blocking, json!({
        "who": label(who, WHO_CHARS), "why": label(why, WHY_CHARS), "mode": mode,
        "holder": if holder == Holder::Me { "self" } else { "system" }, "origin": origin,
        "uid": uid, "pid": pid, "app": app,
    })))
}

/// Blocking rows first, otherwise in logind's order.
fn summary(action: Action, listed: &[Listed], me: u32, probe: impl Fn(u32) -> Process) -> Value {
    let mut rows: Vec<(bool, bool, Value)> = listed.iter().filter_map(|row| entry(action, row, me, &probe)).collect();
    rows.sort_by_key(|(_, blocking, _)| !blocking);
    let any = |want: bool| rows.iter().any(|(counted, blocking, _)| *counted && *blocking == want);
    let (blocked, delayed) = (any(true), any(false));
    let truncated = rows.len() > LIMIT;
    let inhibitors: Vec<Value> = rows.into_iter().take(LIMIT).map(|(_, _, row)| row).collect();
    json!({"action": action.name(), "enforced": action.enforced(), "blocked": blocked, "delayed": delayed,
           "inhibitors": inhibitors, "truncated": truncated})
}

/// Preview and final check share one policy. The capability may already say
/// "inhibited" even if the blocking row disappears before ListInhibitors.
fn power_summary(action: Action, listed: &[Listed], answer: Option<&str>, me: u32, probe: impl Fn(u32) -> Process) -> Option<Value> {
    if listed.iter().any(|(what, _, _, mode, ..)| holds(what, action.lock()) && kind(mode).is_none()) {
        return None; // An unfamiliar shutdown guard is not an empty list.
    }
    Some(with_power_capability(summary(action, listed, me, probe), answer))
}

// Refresh authorization without dropping rows or inventing a holder when
// logind starts reporting an inhibitor after the list was read.
fn with_power_capability(mut found: Value, answer: Option<&str>) -> Value {
    if inhibited(answer) { found["blocked"] = json!(true); }
    found["allowed"] = json!(capability(answer) && found["blocked"] == false);
    found
}

/// `--check`: nothing is requested while an app blocks it.
fn verdict(found: Value) -> Reply<Value> {
    if found["blocked"].as_bool() != Some(false) {
        return Err(Refusal { value: Some(found), ..refusal("power-inhibited",
            "작업 중인 앱이 종료를 막고 있어 요청하지 않았습니다. 앱에서 작업을 마치거나 닫은 뒤 다시 시도하세요.") });
    }
    Ok(found)
}

/// The caller's own session as logind reports it.
#[derive(Clone, Debug, PartialEq, Eq)]
struct Facts { id: String, uid: u32, class: String }

/// Only this user's own user session, and the one the session announced.
fn own_session(facts: &Facts, me: u32, announced: &str) -> Reply<()> {
    if facts.uid != me { return Err(FOREIGN); }
    let valid = !facts.id.is_empty() && facts.id.len() <= 64 && facts.id.bytes().all(|byte| byte.is_ascii_alphanumeric());
    if !valid || (!announced.is_empty() && announced != facts.id) { return Err(MISMATCH); }
    if facts.class != "user" { return Err(NOT_USER); }
    Ok(())
}

fn announced() -> String { env::var("XDG_SESSION_ID").unwrap_or_default() }

async fn list_inhibitors(conn: &Connection) -> zbus::Result<Vec<Listed>> {
    let name = owner(conn).await?;
    let manager = Proxy::new(conn, name.as_str(), LOGIN_PATH, LOGIN_MANAGER).await?;
    manager.call("ListInhibitors", &()).await
}

/// The active, local session of this process (GetSessionByPID) and its facts.
async fn own_target(conn: &Connection) -> zbus::Result<Option<(Context, Facts)>> {
    let Some(context) = local_session(conn).await? else { return Ok(None) };
    let manager = Proxy::new(conn, context.owner.as_str(), LOGIN_PATH, LOGIN_MANAGER).await?;
    let sessions: Vec<(String, u32, String, String, OwnedObjectPath)> = manager.call("ListSessions", &()).await?;
    let Some((id, uid, ..)) = sessions.into_iter().find(|(.., path)| path.as_str() == context.session) else { return Ok(None) };
    let properties = Proxy::new(conn, context.owner.as_str(), context.session.as_str(), PROPERTIES).await?;
    let class: OwnedValue = properties.call("Get", &(LOGIN_SESSION, "Class")).await?;
    let class = <&str>::try_from(&class).map(str::to_owned).map_err(|_| zbus::Error::Failure("invalid session class".into()))?;
    Ok(Some((context, Facts { id, uid, class })))
}

async fn terminable(conn: &Connection, me: u32) -> bool {
    timed(own_target(conn)).await.ok().flatten().is_some_and(|(_, facts)| own_session(&facts, me, &announced()).is_ok())
}

/// Pin the owner for both observations. Only a verified local session can have
/// an affirmative capability. List again on every invocation, never trust the UI.
async fn inspect_power(conn: &Connection, action: Action, method: &str) -> zbus::Result<Option<(Option<Context>, Value)>> {
    let name = owner(conn).await?;
    let context = timed(local_session(conn)).await.ok().flatten().filter(|c| c.owner == name);
    let answer = match &context {
        Some(current) => super::can(conn, current, method).await,
        None => None,
    };
    let manager = Proxy::new(conn, name.as_str(), LOGIN_PATH, LOGIN_MANAGER).await?;
    let rows: Vec<Listed> = timed(manager.call("ListInhibitors", &())).await?;
    Ok(power_summary(action, &rows, answer.as_deref(), uid(), probe).map(|found| (context, found)))
}

/// `session-inhibitors ACTION`; for logout also how it would end the session.
pub(super) fn inhibitors(action: Action) -> Reply<Value> {
    if let Some(method) = action.power_method() {
        return on_bus(Duration::from_secs(9), async {
            let conn = Connection::system().await?;
            inspect_power(&conn, action, method).await
        }).flatten().map(|(_, found)| found).ok_or(UNKNOWN);
    }
    let me = uid();
    // A configured supervisor owns logout, ready or not.
    let supervised = !super::control().1.as_os_str().is_empty();
    let managed = action == Action::Logout && supervised && super::managed();
    let (rows, own) = on_bus(Duration::from_secs(9), async {
        let conn = Connection::system().await?;
        let rows = timed(list_inhibitors(&conn)).await?;
        let own = action == Action::Logout && !supervised && terminable(&conn, me).await;
        Ok((rows, own))
    }).ok_or(UNKNOWN)?;
    let mut found = summary(action, &rows, me, probe);
    if action == Action::Logout {
        let path = if managed { "managed" } else if own { "logind" } else { "none" };
        found["logoutPath"] = json!(path);
    }
    Ok(found)
}

/// `session reboot|poweroff --check`: use one connection, verify that logind
/// and the session have not changed, then request once, without interaction.
/// Inhibitors taken after ListInhibitors are still enforced by logind.
pub(super) fn checked_power(action: Action) -> Reply<Value> {
    let method = action.power_method().ok_or(super::NO_POWER)?;
    let mut attempted = false;
    let result = on_bus(Duration::from_secs(25), async {
        let conn = Connection::system().await?;
        let Some((context, found)) = inspect_power(&conn, action, method).await? else { return Ok(Err(UNCHECKED)); };
        let found = match verdict(found) {
            Ok(found) => found,
            Err(refused) => return Ok(Err(refused)),
        };
        let Some(current) = context else { return Ok(Err(super::NO_POWER)); };
        if found["allowed"] != true || timed(local_session(&conn)).await.ok().flatten().as_ref() != Some(&current) {
            return Ok(Err(super::NO_POWER));
        }
        let latest = super::can(&conn, &current, method).await;
        let found = match verdict(with_power_capability(found, latest.as_deref())) {
            Ok(found) if found["allowed"] == true => found,
            Ok(_) => return Ok(Err(super::NO_POWER)),
            Err(refused) => return Ok(Err(refused)),
        };
        attempted = true;
        Ok(super::request(&conn, &current, method).await.map(|()| found).map_err(|_| super::POWER_UNCONFIRMED))
    });
    // Even the outer deadline can expire while waiting for logind's reply.
    result.unwrap_or(Err(if attempted { super::POWER_UNCONFIRMED } else { UNCHECKED }))
}

/// `session logout --confirm`: the supervisor when one is configured,
/// otherwise logind ends this process's own session and nothing else.
pub(super) fn confirmed_logout() -> Reply<Value> {
    if !super::control().1.as_os_str().is_empty() { return super::logout(); }
    let me = uid();
    on_bus(Duration::from_secs(20), async {
        let conn = Connection::system().await?;
        let target = timed(own_target(&conn)).await?;
        let Some((context, facts)) = target.clone() else { return Ok(Err(NO_SESSION)) };
        if let Err(refused) = own_session(&facts, me, &announced()) { return Ok(Err(refused)); }
        // Once more just before, on the same logind owner and session object.
        if timed(own_target(&conn)).await? != target { return Ok(Err(CHANGED)); }
        let session = Proxy::new(&conn, context.owner.as_str(), context.session.as_str(), LOGIN_SESSION).await?;
        // Ending the session may end this process before the reply arrives.
        Ok(timed(session.call::<_, _, ()>("Terminate", &())).await.map(|()| Value::Null).map_err(|_| UNCONFIRMED))
    }).unwrap_or(Err(NO_SESSION))
}

#[cfg(test)]
#[path = "session_end_tests.rs"]
mod tests;
