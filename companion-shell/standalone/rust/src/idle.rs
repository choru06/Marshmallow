// SPDX-License-Identifier: MIT
//! A bounded logind idle inhibitor. Not a compositor screen-blanking inhibitor.
use futures_util::StreamExt;
use serde_json::json;
use std::{collections::HashMap, io::{self,Read},time::Duration};
use zbus::{Connection,Proxy,MatchRule,Message,MessageStream,message::Type,
    zvariant::{OwnedFd,OwnedObjectPath,OwnedValue}};
const SERVICE:&str="org.freedesktop.login1";
const PATH:&str="/org/freedesktop/login1";
const INTERFACE:&str="org.freedesktop.login1.Manager";
const SESSION: &str = "org.freedesktop.login1.Session";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
const RECHECK_INTERVAL: Duration = Duration::from_secs(15);

fn duration(value:&str)->Option<Duration>{
    match value {"15"=>Some(Duration::from_secs(900)),"30"=>Some(Duration::from_secs(1800)),
        "60"=>Some(Duration::from_secs(3600)),_=>None}
}
async fn owner(conn:&Connection)->zbus::Result<String>{
    let bus=Proxy::new(conn,"org.freedesktop.DBus","/org/freedesktop/DBus","org.freedesktop.DBus").await?;
    let name:String=bus.call("GetNameOwner",&(SERVICE,)).await?;
    if !name.starts_with(':'){return Err(zbus::Error::Failure("invalid logind owner".into()));}
    Ok(name)
}
async fn acquire_at(conn: &Connection, name: &str) -> zbus::Result<OwnedFd> {
    let proxy=Proxy::new(conn,name,PATH,INTERFACE).await?;
    // The only method and flags are fixed. Never inhibit sleep or shutdown.
    let fd:OwnedFd=proxy.call("Inhibit",&("idle","Marshmallow","Temporary user-requested idle inhibition","block")).await?;
    if owner(conn).await?!=name{return Err(zbus::Error::Failure("logind changed".into()));}
    Ok(fd)
}
// The unscoped primitive is retained only for the existing FD lifecycle tests.
#[cfg(test)]
pub(crate) async fn acquire(conn: &Connection) -> zbus::Result<(OwnedFd, String)> {
    let name = owner(conn).await?;
    let fd = acquire_at(conn, &name).await?;
    Ok((fd, name))
}
pub(crate) async fn watch_owner(conn:&Connection)->zbus::Result<MessageStream>{
    let rule=MatchRule::builder().msg_type(Type::Signal)
        .sender("org.freedesktop.DBus")?.interface("org.freedesktop.DBus")?
        .member("NameOwnerChanged")?.arg(0,SERVICE)?.build();
    MessageStream::for_match_rule(rule,conn,Some(16)).await
}
pub(crate) async fn wait_lease(duration:Duration,mut cancel:tokio::sync::oneshot::Receiver<()>,mut changes:MessageStream,name:&str)->&'static str{
    let deadline=tokio::time::sleep(duration);
    tokio::pin!(deadline);
    loop{
        tokio::select!{
            _=&mut cancel=>return "cancelled",
            _=&mut deadline=>return "expired",
            event=changes.next()=>{
                let Some(Ok(message))=event else{return "unavailable";};
                let Ok((service,old,new))=message.body().deserialize::<(String,String,String)>() else{return "unavailable";};
                if service==SERVICE && old==name && new!=name{return "unavailable";}
            }
        }
    }
}
async fn property_bool(conn: &Connection, name: &str, path: &str, interface: &str, key: &str) -> zbus::Result<bool> {
    // Bypass the proxy property cache: eligibility must reflect this read.
    let proxy = Proxy::new(conn, name, path, PROPERTIES).await?;
    let value: OwnedValue = proxy.call("Get", &(interface, key)).await?;
    bool::try_from(value).map_err(Into::into)
}

async fn active_session(conn: &Connection, name: &str) -> zbus::Result<Option<OwnedObjectPath>> {
    let manager = Proxy::new(conn, name, PATH, INTERFACE).await?;
    let path: OwnedObjectPath = manager.call("GetSessionByPID", &(std::process::id(),)).await?;
    let Some(id) = path.as_str().strip_prefix("/org/freedesktop/login1/session/") else { return Ok(None); };
    if id.is_empty() || matches!(id, "self" | "auto") ||
        !id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_') {
        return Ok(None);
    }
    let (active, remote, locked, sleeping, shutdown) = tokio::join!(
        property_bool(conn, name, path.as_str(), SESSION, "Active"),
        property_bool(conn, name, path.as_str(), SESSION, "Remote"),
        property_bool(conn, name, path.as_str(), SESSION, "LockedHint"),
        property_bool(conn, name, PATH, INTERFACE, "PreparingForSleep"),
        property_bool(conn, name, PATH, INTERFACE, "PreparingForShutdown")
    );
    Ok(if active? && !remote? && !locked? && !sleeping? && !shutdown? { Some(path) } else { None })
}

async fn scope_valid(conn: &Connection, name: &str, session: &OwnedObjectPath) -> zbus::Result<bool> {
    Ok(active_session(conn, name).await?.as_ref() == Some(session) && owner(conn).await? == name)
}

fn scope_changed(message: &Message, session: &str) -> bool {
    let header = message.header();
    let path = header.path().map(|p| p.as_str()).unwrap_or("");
    let interface = header.interface().map(|i| i.as_str()).unwrap_or("");
    let member = header.member().map(|m| m.as_str()).unwrap_or("");
    if path == PATH && interface == INTERFACE {
        return match member {
            // Any transition invalidates this user gesture; never reacquire.
            "PrepareForSleep" | "PrepareForShutdown" => true,
            "SessionRemoved" => message.body().deserialize::<(String, OwnedObjectPath)>()
                .map_or(true, |(_, removed)| removed.as_str() == session),
            _ => false,
        };
    }
    if path == session && interface == SESSION && member == "Lock" { return true; }
    if interface != PROPERTIES || member != "PropertiesChanged" || (path != session && path != PATH) {
        return false;
    }
    let Ok((changed_interface, changed, invalidated)) =
        message.body().deserialize::<(String, HashMap<String, OwnedValue>, Vec<String>)>() else { return true; };
    let keys: &[&str] = if path == session && changed_interface == SESSION { &["Active", "Remote", "LockedHint"] }
        else if path == PATH && changed_interface == INTERFACE { &["PreparingForSleep", "PreparingForShutdown"] }
        else { &[] };
    keys.iter().any(|key| changed.contains_key(*key) || invalidated.iter().any(|k| k == *key))
}

struct ScopedLease {
    fd: OwnedFd,
    name: String,
    session: OwnedObjectPath,
    changes: MessageStream,
    signals: MessageStream,
}

async fn scoped_acquire(conn: &Connection) -> zbus::Result<ScopedLease> {
    let changes = watch_owner(conn).await?;
    let name = owner(conn).await?;
    let session = active_session(conn, &name).await?
        .ok_or_else(|| zbus::Error::Failure("active local session required".into()))?;
    // Pin signal delivery to the same unique owner, before the inhibitor write.
    let rule = MatchRule::builder().msg_type(Type::Signal).sender(name.as_str())?.build();
    let signals = MessageStream::for_match_rule(rule, conn, Some(32)).await?;
    if !scope_valid(conn, &name, &session).await? {
        return Err(zbus::Error::Failure("session changed before inhibitor".into()));
    }
    let fd = acquire_at(conn, &name).await?;
    if !scope_valid(conn, &name, &session).await? {
        // Dropping the FD releases the raced acquisition without replay.
        return Err(zbus::Error::Failure("session changed during inhibitor".into()));
    }
    Ok(ScopedLease { fd, name, session, changes, signals })
}

async fn wait_scope(conn: &Connection, name: &str, session: &OwnedObjectPath,
                    mut signals: MessageStream, interval: Duration) -> &'static str {
    // Signals are the primary path. A bounded fallback detects missing signals,
    // session reassignment or an unresponsive service.
    let mut check = tokio::time::interval_at(tokio::time::Instant::now() + interval, interval);
    loop {
        tokio::select! {
            _ = check.tick() => {
                if !matches!(tokio::time::timeout(Duration::from_secs(2),
                    scope_valid(conn, name, session)).await, Ok(Ok(true))) {
                    return "unavailable";
                }
            }
            event = signals.next() => {
                let Some(Ok(message)) = event else { return "unavailable"; };
                if scope_changed(&message, session.as_str()) { return "unavailable"; }
            }
        }
    }
}

async fn hold_scoped(conn: &Connection, lease: ScopedLease, limit: Duration,
                     cancel: tokio::sync::oneshot::Receiver<()>, interval: Duration) -> &'static str {
    let ScopedLease { fd, name, session, changes, signals } = lease;
    let reason = tokio::select! {
        biased;
        reason = wait_lease(limit, cancel, changes, &name) => reason,
        reason = wait_scope(conn, &name, &session, signals, interval) => reason,
    };
    drop(fd);
    reason
}

pub fn run(value:&str,emit:fn(&serde_json::Value)->io::Result<()>)->io::Result<u8>{
    let Some(limit)=duration(value) else{return Ok(2);};
    if std::env::var("MARSHMALLOW_STANDALONE").ok().as_deref()!=Some("1"){return Ok(2);}
    let (send,mut cancel)=tokio::sync::oneshot::channel();
    std::thread::spawn(move||{
        // EOF (parent exits) or any byte (explicit cancel) releases the FD.
        let _=io::stdin().read(&mut [0u8;1]);
        let _=send.send(());
    });
    let runtime=tokio::runtime::Builder::new_current_thread().enable_all().build()?;
    runtime.block_on(async{
        let acquisition=tokio::time::timeout(Duration::from_secs(5),async{
            let conn=Connection::system().await?;
            let lease = scoped_acquire(&conn).await?;
            Ok::<_,zbus::Error>((conn,lease))
        });
        let result=tokio::select!{
            _=&mut cancel=>return Ok(0),
            result=acquisition=>result
        };
        let Ok(Ok((conn,lease)))=result else{
            emit(&json!({"version":1,"kind":"idle-inhibit","state":"unavailable"}))?;
            return Ok(1);
        };
        emit(&json!({"version":1,"kind":"idle-inhibit","state":"active","minutes":limit.as_secs()/60}))?;
        let reason=hold_scoped(&conn,lease,limit,cancel,RECHECK_INTERVAL).await;
        emit(&json!({"version":1,"kind":"idle-inhibit","state":reason}))?;
        Ok(if reason=="unavailable"{1}else{0})
    })
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn duration_is_fixed_and_bounded(){
        assert_eq!(duration("15"),Some(Duration::from_secs(900)));
        assert_eq!(duration("60"),Some(Duration::from_secs(3600)));
        for value in ["0","01","61","-1","30.5","--help","3600"]{assert!(duration(value).is_none());}
    }
}

#[cfg(test)]
#[path = "idle_scope_tests.rs"]
mod scope_tests;
