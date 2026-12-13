// SPDX-License-Identifier: MIT
//! `--helper system-updates`: what the operating system and its firmware
//! services already know about available updates, read only.
//!
//! PackageKit answers from its cached package lists: one new transaction runs
//! GetUpdates with a cache age that never asks for new metadata. Nothing here
//! calls RefreshCache, downloads, installs or removes a package. fwupd answers
//! from metadata it has already downloaded (GetDevices, then GetUpgrades for
//! updatable devices); its metadata is never refreshed here. A service that is
//! installed but idle may be started by D-Bus activation, as any client would.
//! The Marshmallow bundle has its own update path (docs/UPDATES.ko.md).
use super::{shell_helpers::{refusal, Refusal, Reply}, unique_owner, BUS};
use futures_util::StreamExt;
use serde_json::{json, Value};
use std::{collections::HashMap, time::Duration};
use tokio::time::{timeout, timeout_at, Instant};
use zbus::{message::Type, zvariant::{OwnedObjectPath, OwnedValue}, Connection, MatchRule, MessageStream, Proxy};

pub(super) const PACKAGEKIT: &str = "org.freedesktop.PackageKit";
pub(super) const PACKAGEKIT_PATH: &str = "/org/freedesktop/PackageKit";
pub(super) const TRANSACTION: &str = "org.freedesktop.PackageKit.Transaction";
pub(super) const FWUPD: &str = "org.freedesktop.fwupd";
pub(super) const FWUPD_PATH: &str = "/";
/// PkRoleEnum REFRESH_CACHE: only asked when it last ran, never started.
pub(super) const ROLE_REFRESH_CACHE: u32 = 13;
/// PkFilterEnum NONE as a filter bitfield.
pub(super) const FILTER_NONE: u64 = 1 << 1;
/// PkInfoEnum SECURITY. Newer PackageKit puts a severity in the upper 16 bits.
const INFO_SECURITY: u32 = 8;
/// PkExitEnum SUCCESS.
const EXIT_SUCCESS: u32 = 1;
/// A background, non-interactive read that accepts cached metadata of any age.
pub(super) const HINTS: [&str; 3] = ["background=true", "interactive=false", "cache-age=4294967295"];
/// FwupdDeviceFlags UPDATABLE and NEEDS_REBOOT.
const DEVICE_UPDATABLE: u64 = 1 << 1;
const DEVICE_NEEDS_REBOOT: u64 = 1 << 8;
/// FwupdUpdateState PENDING and NEEDS_REBOOT: applied at the next restart.
const STATE_PENDING: u32 = 1;
const STATE_NEEDS_REBOOT: u32 = 4;
const NOTHING_TO_DO: &str = "org.freedesktop.fwupd.NothingToDo";
/// Each service gets this long, side by side; the shell waits a little longer.
const LIMIT: Duration = Duration::from_secs(8);
const CONNECT_LIMIT: Duration = Duration::from_secs(4);
const CANCEL_LIMIT: Duration = Duration::from_secs(1);
const MAX_PACKAGES: usize = 100_000;
const MAX_DEVICES: usize = 128;
const DEVICE_READS: usize = 8;
const FAILED: Refusal = refusal("system-updates-failed", "업데이트 상태를 확인하지 못했습니다. 다시 시도하세요.");

type Fields = HashMap<String, OwnedValue>;

/// "ok" replies carry counts; anything else says why there are none.
pub(super) fn missing(state: &str) -> Value { json!({"state": state}) }

// ---- PackageKit ----------------------------------------------------------------

/// Distinct package IDs, and whether any report for one called it a security update.
#[derive(Debug, Default)]
pub(super) struct Tally { packages: HashMap<String, bool> }

impl Tally {
    pub(super) fn add(&mut self, info: u32, id: &str) {
        if id.is_empty() || id.len() > 1024 || id.chars().any(char::is_control) { return; }
        if self.packages.len() >= MAX_PACKAGES && !self.packages.contains_key(id) { return; }
        *self.packages.entry(id.to_owned()).or_default() |= security(info);
    }
    pub(super) fn count(&self) -> usize { self.packages.len() }
    pub(super) fn security(&self) -> usize { self.packages.values().filter(|security| **security).count() }
}

pub(super) fn security(info: u32) -> bool { info & 0xffff == INFO_SECURITY }

/// The service's unique name. An installed but idle service is started by
/// D-Bus activation; one that is neither running nor installed is None.
async fn service(conn: &Connection, name: &str) -> zbus::Result<Option<String>> {
    if let Some(owner) = unique_owner(conn, name).await? { return Ok(Some(owner)); }
    let bus = Proxy::new(conn, BUS, "/org/freedesktop/DBus", BUS).await?;
    let names: Vec<String> = bus.call("ListActivatableNames", &()).await?;
    if !names.iter().any(|known| known == name) { return Ok(None); }
    let _started: u32 = bus.call("StartServiceByName", &(name, 0u32)).await?;
    unique_owner(conn, name).await
}

/// Package signals of one GetUpdates transaction until it finishes; None if it failed.
async fn updates(conn: &Connection, owner: &str, transaction: &OwnedObjectPath) -> zbus::Result<Option<Tally>> {
    // Subscribe before asking, so no early signal is lost.
    let rule = MatchRule::builder().msg_type(Type::Signal).sender(owner)?.path(transaction.as_str())?
        .interface(TRANSACTION)?.build();
    let mut signals = MessageStream::for_match_rule(rule, conn, Some(256)).await?;
    let proxy = Proxy::new(conn, owner, transaction.as_str(), TRANSACTION).await?;
    // Older daemons may refuse a hint; the read itself is the same.
    let _ = proxy.call_method("SetHints", &(HINTS.to_vec(),)).await;
    let filter = (FILTER_NONE,);
    let mut call = std::pin::pin!(proxy.call_method("GetUpdates", &filter));
    let (mut called, mut tally) = (false, Tally::default());
    loop {
        tokio::select! {
            reply = &mut call, if !called => {
                let _reply = reply?;
                called = true;
            }
            message = signals.next() => {
                let Some(message) = message else { return Err(zbus::Error::Failure("PackageKit signals ended".into())) };
                let message = message?;
                let member = message.header().member().map(|member| member.as_str().to_owned());
                match member.as_deref() {
                    Some("Package") => {
                        if let Ok((info, id, _summary)) = message.body().deserialize::<(u32, String, String)>() { tally.add(info, &id); }
                    }
                    Some("Finished") => {
                        let (exit, _runtime) = message.body().deserialize::<(u32, u32)>()?;
                        return Ok((exit == EXIT_SUCCESS).then_some(tally));
                    }
                    _ => (),
                }
            }
        }
    }
}

/// Stops our own read when it ran out of time. Best effort.
async fn cancel(conn: &Connection, owner: &str, transaction: &OwnedObjectPath) {
    let stop = async {
        let proxy = Proxy::new(conn, owner, transaction.as_str(), TRANSACTION).await?;
        proxy.call_method("Cancel", &()).await
    };
    let _ = timeout(CANCEL_LIMIT, stop).await;
}

/// `{"state":"ok","count":N,"security":N,"refreshedAgo":seconds|null}`, or a reason.
pub(super) async fn packages(conn: &Connection, limit: Duration) -> Value {
    let deadline = Instant::now() + limit;
    let owner = match timeout_at(deadline, service(conn, PACKAGEKIT)).await {
        Ok(Ok(Some(owner))) => owner,
        Ok(Ok(None)) => return missing("absent"),
        Ok(Err(_)) => return missing("failed"),
        Err(_) => return missing("timeout"),
    };
    let start = async {
        let engine = Proxy::new(conn, owner.as_str(), PACKAGEKIT_PATH, PACKAGEKIT).await?;
        // Seconds since PackageKit last refreshed its lists; G_MAXUINT when unknown.
        let since: zbus::Result<u32> = engine.call("GetTimeSinceAction", &(ROLE_REFRESH_CACHE,)).await;
        let transaction: OwnedObjectPath = engine.call("CreateTransaction", &()).await?;
        zbus::Result::Ok((since.ok().filter(|seconds| *seconds != u32::MAX), transaction))
    };
    let (since, transaction) = match timeout_at(deadline, start).await {
        Ok(Ok(started)) => started,
        Ok(Err(_)) => return missing("failed"),
        Err(_) => return missing("timeout"),
    };
    match timeout_at(deadline, updates(conn, &owner, &transaction)).await {
        Ok(Ok(Some(tally))) => json!({"state": "ok", "count": tally.count(), "security": tally.security(), "refreshedAgo": since}),
        Ok(_) => missing("failed"),
        Err(_) => {
            cancel(conn, &owner, &transaction).await;
            missing("timeout")
        }
    }
}

// ---- fwupd ---------------------------------------------------------------------

#[derive(Debug, PartialEq)]
pub(super) struct Device { pub(super) id: String, pub(super) updatable: bool, pub(super) reboot: bool }

pub(super) fn device(fields: &Fields) -> Option<Device> {
    let id = fields.get("DeviceId")?.downcast_ref::<&str>().ok()?;
    if id.is_empty() || id.len() > 256 || id.chars().any(char::is_control) { return None; }
    let flags = fields.get("Flags").and_then(|value| value.downcast_ref::<u64>().ok()).unwrap_or(0);
    let state = fields.get("UpdateState").and_then(|value| value.downcast_ref::<u32>().ok());
    Some(Device {
        id: id.to_owned(),
        updatable: flags & DEVICE_UPDATABLE != 0,
        reboot: flags & DEVICE_NEEDS_REBOOT != 0 || matches!(state, Some(STATE_PENDING | STATE_NEEDS_REBOOT)),
    })
}

/// `{"state":"ok","count":devices with an upgrade,"rebootPending":bool}`, or a reason.
pub(super) async fn firmware(conn: &Connection, limit: Duration) -> Value {
    let deadline = Instant::now() + limit;
    let owner = match timeout_at(deadline, service(conn, FWUPD)).await {
        Ok(Ok(Some(owner))) => owner,
        Ok(Ok(None)) => return missing("absent"),
        Ok(Err(_)) => return missing("failed"),
        Err(_) => return missing("timeout"),
    };
    let read = async {
        let daemon = Proxy::new(conn, owner.as_str(), FWUPD_PATH, FWUPD).await?;
        let listed: zbus::Result<Vec<Fields>> = daemon.call("GetDevices", &()).await;
        let listed = match listed {
            Ok(listed) => listed,
            // fwupd reports "no devices" as an error.
            Err(zbus::Error::MethodError(name, _, _)) if name.as_str() == NOTHING_TO_DO => Vec::new(),
            Err(error) => return Err(error),
        };
        let devices: Vec<Device> = listed.iter().take(MAX_DEVICES).filter_map(device).collect();
        let reboot = devices.iter().any(|device| device.reboot);
        let daemon = &daemon;
        // Releases newer than the installed version, from local metadata only.
        // fwupd answers NothingToDo or NotSupported when there are none.
        let reads = futures_util::stream::iter(devices.iter().filter(|device| device.updatable).map(|device| async move {
            let releases: zbus::Result<Vec<Fields>> = daemon.call("GetUpgrades", &(device.id.as_str(),)).await;
            releases.is_ok_and(|releases| !releases.is_empty())
        })).buffered(DEVICE_READS);
        futures_util::pin_mut!(reads);
        let mut count = 0usize;
        while let Some(found) = reads.next().await {
            if found { count += 1; }
        }
        zbus::Result::Ok(json!({"state": "ok", "count": count, "rebootPending": reboot}))
    };
    match timeout_at(deadline, read).await {
        Ok(Ok(value)) => value,
        Ok(Err(_)) => missing("failed"),
        Err(_) => missing("timeout"),
    }
}

// ---- the reply -----------------------------------------------------------------

pub(super) async fn read(conn: &Connection, limit: Duration) -> Value {
    let (packages, firmware) = tokio::join!(packages(conn, limit), firmware(conn, limit));
    json!({"packages": packages, "firmware": firmware})
}

pub(super) fn status() -> Reply<Value> {
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().map_err(|_| FAILED)?;
    Ok(runtime.block_on(async {
        let Some(conn) = timeout(CONNECT_LIMIT, Connection::system()).await.ok().and_then(Result::ok) else {
            return json!({"packages": missing("failed"), "firmware": missing("failed")});
        };
        read(&conn, LIMIT).await
    }))
}

#[cfg(test)]
#[path = "system_updates_tests.rs"]
mod tests;
