// SPDX-License-Identifier: MIT
//! One system-bus connection, event-driven read-only device state.
//! No network scan, pairing, secret retrieval or privileged operations.
use futures_util::StreamExt;
use serde_json::{json, Value};
use std::{collections::{BTreeMap, HashMap}, io, time::Duration};
use zbus::{Connection, MatchRule, Message, MessageStream, Proxy, message::Type,
           zvariant::{OwnedObjectPath, OwnedValue}};

const NM: &str = "org.freedesktop.NetworkManager";
const NM_PATH: &str = "/org/freedesktop/NetworkManager";
const BLUEZ: &str = "org.bluez";
const POWER: &str = "org.freedesktop.UPower";
const POWER_PATH: &str = "/org/freedesktop/UPower";
const BUS: &str = "org.freedesktop.DBus";
const SERVICES: [&str; 3] = [NM, BLUEZ, POWER];
const DEADLINE: Duration = Duration::from_secs(4);

fn label(service: &str) -> &str {
    match service { NM => "network", BLUEZ => "bluetooth", POWER => "power", _ => "unknown" }
}

async fn owned(conn: &Connection, service: &str) -> zbus::Result<bool> {
    let proxy = Proxy::new(conn, BUS, "/org/freedesktop/DBus", BUS).await?;
    proxy.call("NameHasOwner", &(service,)).await
}

async fn network(conn: &Connection) -> zbus::Result<Value> {
    let nm = Proxy::new(conn, NM, NM_PATH, NM).await?;
    let enabled: bool = nm.get_property("WirelessEnabled").await?;
    let hardware: bool = nm.get_property("WirelessHardwareEnabled").await?;
    let devices: Vec<OwnedObjectPath> = nm.call("GetDevices", &()).await?;
    let mut present = false;
    let mut name = String::new();
    for path in devices.iter().take(128) {
        let device = Proxy::new(conn, NM, path.as_str(), "org.freedesktop.NetworkManager.Device").await?;
        if device.get_property::<u32>("DeviceType").await? != 2 { continue; }
        present = true;
        let state: u32 = device.get_property("State").await?;
        if state == 100 && name.is_empty() {
            let active: OwnedObjectPath = device.get_property("ActiveConnection").await?;
            if active.as_str() != "/" {
                let connection = Proxy::new(conn, NM, active.as_str(), "org.freedesktop.NetworkManager.Connection.Active").await?;
                name = connection.get_property::<String>("Id").await?;
            }
        }
    }
    Ok(json!({"wifi": if present {json!({"enabled":enabled && hardware,"name":name,"blocked":!hardware})} else {Value::Null}}))
}

type Properties = HashMap<String, OwnedValue>;

fn boolean(props: &Properties, key: &str) -> Option<bool> {
    props.get(key).and_then(|v| bool::try_from(v).ok())
}

fn string<'a>(props: &'a Properties, key: &str) -> Option<&'a str> {
    props.get(key).and_then(|v| <&str>::try_from(v).ok())
}

fn valid_mac(value: &str) -> bool {
    value.len() == 17 && value.split(':').count() == 6 &&
        value.split(':').all(|part| part.len() == 2 && part.bytes().all(|b| b.is_ascii_hexdigit()))
}

async fn bluetooth(conn: &Connection) -> zbus::Result<Value> {
    let proxy = Proxy::new(conn, BLUEZ, "/", "org.freedesktop.DBus.ObjectManager").await?;
    let objects: zbus::fdo::ManagedObjects = proxy.call("GetManagedObjects", &()).await?;
    let mut adapters = 0;
    let mut powered = false;
    let mut paired = BTreeMap::new();
    for interfaces in objects.values() {
        for (interface, properties) in interfaces {
            match interface.as_str() {
                "org.bluez.Adapter1" => {
                    adapters += 1;
                    powered |= boolean(properties, "Powered").unwrap_or(false);
                }
                "org.bluez.Device1" if boolean(properties,"Paired") == Some(true) => {
                    let Some(address) = string(properties,"Address").filter(|s| valid_mac(s)) else {continue};
                    let address = address.to_ascii_uppercase();
                    let name = string(properties,"Alias").filter(|s| !s.is_empty()).unwrap_or(&address);
                    paired.insert(address.clone(), json!({"address":address,"name":name,
                        "connected":boolean(properties,"Connected").unwrap_or(false)}));
                }
                _ => (),
            }
        }
    }
    Ok(json!({"bluetooth":if adapters == 0 {Value::Null} else {json!({"enabled":powered})},
              "btDevices":paired.into_values().collect::<Vec<_>>()}))
}

async fn power(conn: &Connection) -> zbus::Result<Value> {
    let up = Proxy::new(conn, POWER, POWER_PATH, POWER).await?;
    let path: OwnedObjectPath = up.call("GetDisplayDevice",&()).await?;
    let dev = Proxy::new(conn, POWER, path.as_str(), "org.freedesktop.UPower.Device").await?;
    let on_battery: bool = up.get_property("OnBattery").await?;
    let present: bool = dev.get_property("IsPresent").await?;
    let kind: u32 = dev.get_property("Type").await?;
    let percentage: f64 = dev.get_property("Percentage").await?;
    let battery = if present && kind == 2 && percentage.is_finite() && (0.0..=100.0).contains(&percentage) {
        json!({"present":true,"plugged":!on_battery,"percent":percentage.round() as u32})
    } else { Value::Null };
    Ok(json!({"battery":battery}))
}

async fn read_service(conn: &Connection, service: &str) -> Option<Value> {
    tokio::time::timeout(DEADLINE, async {
        if !owned(conn,service).await.ok()? {return None;}
        match service {
            NM => network(conn).await.ok(),
            BLUEZ => bluetooth(conn).await.ok(),
            POWER => power(conn).await.ok(),
            _ => None
        }
    }).await.ok().flatten()
}

fn record(service: &str, value: Option<Value>) -> Value {
    json!({"version":1,"kind":"device","service":label(service),"ok":value.is_some(),"value":value})
}

fn relevant(service: &str, message: &Message) -> bool {
    let header = message.header();
    let member = header.member().map(|m| m.as_str()).unwrap_or("");
    if ["InterfacesAdded","InterfacesRemoved","DeviceAdded","DeviceRemoved"].contains(&member) {
        return true;
    }
    if member != "PropertiesChanged" { return false; }
    let Ok((interface, changed, invalidated)) = message.body().deserialize::<(String, Properties, Vec<String>)>() else {return false;};
    let fields: &[&str] = match (service,interface.as_str()) {
        (NM,"org.freedesktop.NetworkManager") => &["WirelessEnabled","WirelessHardwareEnabled","ActiveConnections","Devices"],
        (NM,"org.freedesktop.NetworkManager.Device") => &["State","ActiveConnection"],
        (NM,"org.freedesktop.NetworkManager.Connection.Active") => &["Id","State"],
        (BLUEZ,"org.bluez.Adapter1") => &["Powered"],
        (BLUEZ,"org.bluez.Device1") => &["Alias","Address","Connected","Paired"],
        (POWER,"org.freedesktop.UPower") => &["OnBattery"],
        (POWER,"org.freedesktop.UPower.Device") => &["IsPresent","Percentage","Type"],
        _ => &[],
    };
    fields.iter().any(|field| changed.contains_key(*field) || invalidated.iter().any(|s| s == *field))
}

async fn subscribe(conn: &Connection, service: &str) -> zbus::Result<MessageStream> {
    let rule = MatchRule::builder().msg_type(Type::Signal).sender(service)?.build();
    MessageStream::for_match_rule(rule,conn,Some(128)).await
}

async fn run_once(publish: fn(&Value) -> io::Result<()>) -> Option<()> {
    let conn = tokio::time::timeout(DEADLINE,Connection::system()).await.ok()?.ok()?;
    let mut nm = subscribe(&conn,NM).await.ok()?;
    let mut bt = subscribe(&conn,BLUEZ).await.ok()?;
    let mut up = subscribe(&conn,POWER).await.ok()?;
    let rule = MatchRule::builder().msg_type(Type::Signal).sender(BUS).ok()?.interface(BUS).ok()?.member("NameOwnerChanged").ok()?.build();
    let mut owners = MessageStream::for_match_rule(rule,&conn,Some(128)).await.ok()?;
    let mut last = BTreeMap::new();
    // Subscribe before initial reads, so changes during startup are not lost.
    let (network, bluetooth, battery) = tokio::join!(read_service(&conn,NM),read_service(&conn,BLUEZ),read_service(&conn,POWER));
    for (service,value) in [(NM,network),(BLUEZ,bluetooth),(POWER,battery)] {
        let v = record(service,value);
        publish(&v).ok()?;
        last.insert(service,v);
    }
    loop {
        let service = tokio::select! {
            m = nm.next() => { let m = m?.ok()?; if !relevant(NM,&m) {continue;} NM },
            m = bt.next() => { let m = m?.ok()?; if !relevant(BLUEZ,&m) {continue;} BLUEZ },
            m = up.next() => { let m = m?.ok()?; if !relevant(POWER,&m) {continue;} POWER },
            m = owners.next() => {
                let m = m?.ok()?;
                let Ok((name,_,_)) = m.body().deserialize::<(String,String,String)>() else {continue};
                let Some(service) = SERVICES.iter().find(|s| **s == name) else {continue};
                *service
            }
        };
        let v = record(service,read_service(&conn,service).await);
        if last.get(service) != Some(&v) {
            publish(&v).ok()?;
            last.insert(service,v);
        }
    }
}

pub fn run(publish: fn(&Value) -> io::Result<()>) {
    let Ok(runtime) = tokio::runtime::Builder::new_current_thread().enable_all().build() else {return};
    runtime.block_on(async {
        loop {
            let _ = run_once(publish).await;
            for service in SERVICES {
                if publish(&record(service,None)).is_err() {return;}
            }
            tokio::time::sleep(Duration::from_secs(5)).await;
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn validates_bluetooth_addresses_and_missing_service_records() {
        assert!(valid_mac("00:11:22:AA:bb:cc"));
        assert!(!valid_mac("00:11:22:33:44"));
        assert!(!valid_mac("--help"));
        assert_eq!(record(NM,None),json!({"version":1,"kind":"device","service":"network","ok":false,"value":null}));
        assert_eq!(record(BLUEZ,Some(json!({"bluetooth":null,"btDevices":[]})))["ok"],true);
    }
}
