// SPDX-License-Identifier: MIT
//! `--helper wifi-connectivity`: NetworkManager's last connectivity result for
//! the connected Wi-Fi device, so that the shell can say that a public network
//! wants a sign-in. It reads existing state only: no new probe (see
//! `network-connectivity-check` for an explicit one), no portal address and
//! no browser.
use super::shell_helpers::{on_bus, refusal, Refusal, Reply};
use super::{unique_owner, NM, NM_PATH};
use serde_json::{json, Value};
use std::time::Duration;
use zbus::{Connection, Proxy, zvariant::OwnedObjectPath};

const DEVICE: &str = "org.freedesktop.NetworkManager.Device";
const ACTIVE: &str = "org.freedesktop.NetworkManager.Connection.Active";
const UNAVAILABLE: Refusal = refusal("wifi-connectivity-unavailable", "Wi-Fi 연결 상태를 확인하지 못했습니다. NetworkManager를 확인하세요.");

/// NMConnectivityState.
pub(super) fn name(state: u32) -> &'static str {
    match state { 1 => "none", 2 => "portal", 3 => "limited", 4 => "full", _ => "unknown" }
}

/// The better of the device's IPv4 and IPv6 results (NetworkManager 1.16+);
/// 0 (unknown) when neither is known.
pub(super) fn device_result(ip4: Option<u32>, ip6: Option<u32>) -> u32 {
    let known = |state: Option<u32>| state.filter(|state| (1..=4).contains(state)).unwrap_or(0);
    known(ip4).max(known(ip6))
}

/// `scope` says whether the result is the device's own ("device") or the
/// whole host's ("host"), which wired or VPN connections also affect.
pub(super) fn reply(wifi: Option<&str>, device: u32, host: Option<u32>) -> Value {
    if wifi.is_none() {
        return json!({"wifi": null, "connectivity": "unknown", "scope": null, "loginRequired": false});
    }
    let host = device_result(host, None);
    let (state, scope) = if device != 0 { (device, Some("device")) } else if host != 0 { (host, Some("host")) } else { (0, None) };
    json!({"wifi": wifi, "connectivity": name(state), "scope": scope, "loginRequired": state == 2})
}

async fn read(conn: &Connection, owner: &str) -> zbus::Result<Value> {
    let nm = Proxy::new(conn, owner, NM_PATH, NM).await?;
    let host: Option<u32> = nm.get_property("Connectivity").await.ok();
    let devices: Vec<OwnedObjectPath> = nm.call("GetDevices", &()).await?;
    for path in devices.iter().take(128) {
        let device = Proxy::new(conn, owner, path.as_str(), DEVICE).await?;
        if device.get_property::<u32>("DeviceType").await? != 2 || device.get_property::<u32>("State").await? != 100 { continue; }
        let active: OwnedObjectPath = device.get_property("ActiveConnection").await?;
        if active.as_str() == "/" { continue; }
        let activation = Proxy::new(conn, owner, active.as_str(), ACTIVE).await?;
        let id: String = activation.get_property("Id").await?;
        // Older NetworkManager releases have no per-device result.
        let ip4 = device.get_property::<u32>("Ip4Connectivity").await.ok();
        let ip6 = device.get_property::<u32>("Ip6Connectivity").await.ok();
        return Ok(reply(Some(&id), device_result(ip4, ip6), host));
    }
    Ok(reply(None, 0, host))
}

pub(super) fn check() -> Reply<Value> {
    on_bus(Duration::from_secs(6), async {
        let conn = Connection::system().await?;
        let Some(owner) = unique_owner(&conn, NM).await? else { return Ok(None) };
        read(&conn, &owner).await.map(Some)
    }).flatten().ok_or(UNAVAILABLE)
}

#[cfg(test)]
#[path = "wifi_portal_tests.rs"]
mod tests;
