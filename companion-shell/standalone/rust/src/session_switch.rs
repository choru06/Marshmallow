// SPDX-License-Identifier: MIT
//! Switching user (`--helper`): `session switch-user --check` says whether the
//! display manager can show its login screen beside this session;
//! `session switch-user --confirm` locks this session with the locker, and
//! `session switch-user-locked SHELL --confirm` uses the shell's own confirmed
//! lock, before the display manager is asked once for its login screen.
//! Whoever signs in next does so there, through the display manager and PAM.
//! Nothing here activates, ends or locks another session or picks whose
//! session comes next, and nothing is started just to look.
use super::super::{shell_helpers::{on_bus, refusal, Refusal, Reply}, unique_owner};
use crate::{auto_lock::{local_session, timed, Context}, session_lifecycle::boolean};
use serde_json::{json, Value};
use std::{env, time::Duration};
use zbus::{Connection, Proxy, zvariant::OwnedObjectPath};

/// GDM: a new login screen from its local display factory, as GNOME's own user menu asks.
const GDM: &str = "org.gnome.DisplayManager";
const GDM_FACTORY_PATH: &str = "/org/gnome/DisplayManager/LocalDisplayFactory";
const GDM_FACTORY: &str = "org.gnome.DisplayManager.LocalDisplayFactory";
const GDM_METHOD: &str = "CreateTransientDisplay";
/// LightDM and SDDM: the seat this session runs on shows its greeter.
const DM: &str = "org.freedesktop.DisplayManager";
const DM_SEAT: &str = "org.freedesktop.DisplayManager.Seat";
const SEAT_PREFIX: &str = "/org/freedesktop/DisplayManager/Seat";
const INTROSPECTABLE: &str = "org.freedesktop.DBus.Introspectable";
const MAX_INTROSPECTION: usize = 65_536;
const REQUEST_LIMIT: Duration = Duration::from_secs(10);

const UNKNOWN: Refusal = refusal("switch-user-unchecked", "사용자 전환 경로를 확인하지 못했습니다.");
const UNAVAILABLE: Refusal = refusal("switch-user-unavailable", "현재 로컬 세션을 확인하지 못해 사용자를 전환하지 않았습니다.");
const UNSUPPORTED: Refusal = refusal("switch-user-unsupported", "이 시스템의 로그인 관리자에서 사용자 전환 경로를 찾지 못해 잠그거나 전환하지 않았습니다.");
pub(super) const LOCK_UNCONFIRMED: Refusal = refusal("switch-user-lock-unconfirmed", "화면 잠금을 확인하지 못해 사용자를 전환하지 않았습니다.");
const LOCK_LOST: Refusal = refusal("switch-user-lock-unconfirmed", "전환 직전에 화면 잠금을 확인하지 못해 전환하지 않았습니다. 잠금은 유지될 수 있습니다.");
const CHANGED: Refusal = refusal("switch-user-changed", "잠그는 동안 세션이나 로그인 관리자가 바뀌어 전환하지 않았습니다. 화면은 잠긴 채로 남습니다.");
const FAILED: Refusal = refusal("switch-user-failed", "로그인 관리자가 로그인 화면 전환을 거절했습니다. 화면은 잠긴 채로 남습니다.");
const UNCONFIRMED: Refusal = refusal("switch-user-unconfirmed", "로그인 화면 전환 요청을 확인하지 못했습니다. 화면은 잠긴 채로 남습니다.");

/// The one official way found to the login screen, with the owner that answered.
#[derive(Clone, Debug, PartialEq, Eq)]
enum Route { Gdm { owner: String }, Seat { owner: String, seat: String } }

impl Route {
    fn name(&self) -> &'static str { match self { Route::Gdm { .. } => "gdm", Route::Seat { .. } => "display-manager" } }
}

/// A seat object of org.freedesktop.DisplayManager, such as `…/Seat0`.
fn seat_path(path: &str) -> bool {
    path.strip_prefix(SEAT_PREFIX).is_some_and(|number| (1..=10).contains(&number.len()) && number.bytes().all(|byte| byte.is_ascii_digit()))
}

/// Whether GDM's factory object really offers the transient login screen.
fn gdm_offers(xml: &str) -> bool {
    if xml.len() > MAX_INTROSPECTION { return false; }
    // Introspection data starts with a DOCTYPE that names, but never loads, its DTD.
    let mut options = roxmltree::ParsingOptions::default();
    options.allow_dtd = true;
    let Ok(document) = roxmltree::Document::parse_with_options(xml, options) else { return false };
    document.descendants().any(|node| node.has_tag_name("interface") && node.attribute("name") == Some(GDM_FACTORY)
        && node.children().any(|method| method.has_tag_name("method") && method.attribute("name") == Some(GDM_METHOD)))
}

/// What `--check` reports; every request checks again when chosen.
fn offer(local: bool, route: Option<&Route>, locker: bool) -> Value {
    json!({"available": local && route.is_some(), "manager": route.map(Route::name), "localSession": local, "locker": locker})
}

/// GDM if it runs, otherwise the seat named by the display manager for this session.
async fn find_route(conn: &Connection) -> zbus::Result<Option<Route>> {
    if let Some(owner) = unique_owner(conn, GDM).await? {
        let factory = Proxy::new(conn, owner.as_str(), GDM_FACTORY_PATH, INTROSPECTABLE).await?;
        let xml: String = factory.call("Introspect", &()).await?;
        return Ok(gdm_offers(&xml).then_some(Route::Gdm { owner }));
    }
    let Some(owner) = unique_owner(conn, DM).await? else { return Ok(None) };
    // Only the seat the display manager announced to this session; never another one guessed.
    let seat = env::var("XDG_SEAT_PATH").unwrap_or_default();
    if !seat_path(&seat) { return Ok(None); }
    let switchable = boolean(conn, &owner, &seat, DM_SEAT, "CanSwitch").await?;
    Ok(switchable.then_some(Route::Seat { owner, seat }))
}

/// This process's own active, local session and the route beside it.
async fn target(conn: &Connection) -> Reply<(Context, Route)> {
    let session = timed(local_session(conn)).await.ok().flatten().ok_or(UNAVAILABLE)?;
    let route = timed(find_route(conn)).await.ok().flatten().ok_or(UNSUPPORTED)?;
    Ok((session, route))
}

async fn ask(conn: &Connection, route: &Route) -> zbus::Result<()> {
    match route {
        Route::Gdm { owner } => {
            let factory = Proxy::new(conn, owner.as_str(), GDM_FACTORY_PATH, GDM_FACTORY).await?;
            // The reply names the new display, which is not used.
            factory.call::<_, _, OwnedObjectPath>(GDM_METHOD, &()).await.map(|_| ())
        }
        Route::Seat { owner, seat } => {
            let seat = Proxy::new(conn, owner.as_str(), seat.as_str(), DM_SEAT).await?;
            seat.call::<_, _, ()>("SwitchToGreeter", &()).await
        }
    }
}

/// `session switch-user --check`.
pub(super) fn check(locker: bool) -> Reply<Value> {
    on_bus(Duration::from_secs(9), async {
        let conn = Connection::system().await?;
        let local = timed(local_session(&conn)).await.ok().flatten().is_some();
        let route = timed(find_route(&conn)).await.ok().flatten();
        Ok(offer(local, route.as_ref(), locker))
    }).ok_or(UNKNOWN)
}

/// Lock first, then ask the display manager once. Nothing is locked while no
/// route is found, and every refusal after the lock leaves the lock in place.
pub(super) fn switch(lock: impl FnOnce() -> Reply<()>, mut locked: impl FnMut() -> bool) -> Reply<Value> {
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().map_err(|_| UNAVAILABLE)?;
    // As in session_actions.rs: the connection is dropped inside the runtime's context.
    let _entered = runtime.enter();
    let conn = runtime.block_on(timed(Connection::system())).map_err(|_| UNAVAILABLE)?;
    let before = runtime.block_on(target(&conn))?;
    lock()?;
    if !locked() { return Err(LOCK_LOST); }
    // Once more after the lock: the same logind session and display manager owner.
    if runtime.block_on(target(&conn)).ok().as_ref() != Some(&before) { return Err(CHANGED); }
    if !locked() { return Err(LOCK_LOST); }
    let route = &before.1;
    match runtime.block_on(tokio::time::timeout(REQUEST_LIMIT, ask(&conn, route))) {
        Ok(Ok(())) => Ok(json!({"requested": true, "manager": route.name(), "locked": true})),
        Ok(Err(_)) => Err(FAILED),
        Err(_) => Err(UNCONFIRMED),
    }
}

#[cfg(test)]
#[path = "session_switch_tests.rs"]
mod tests;
