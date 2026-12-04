// SPDX-License-Identifier: MIT
//! A bounded logind idle inhibitor. Not a compositor screen-blanking inhibitor.
use futures_util::StreamExt;
use serde_json::json;
use std::{io::{self,Read},time::Duration};
use zbus::{Connection,Proxy,MatchRule,MessageStream,message::Type,zvariant::OwnedFd};
const SERVICE:&str="org.freedesktop.login1";
const PATH:&str="/org/freedesktop/login1";
const INTERFACE:&str="org.freedesktop.login1.Manager";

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
pub(crate) async fn acquire(conn:&Connection)->zbus::Result<(OwnedFd,String)>{
    let name=owner(conn).await?;
    let proxy=Proxy::new(conn,name.as_str(),PATH,INTERFACE).await?;
    // The only method and flags are fixed. Never inhibit sleep or shutdown.
    let fd:OwnedFd=proxy.call("Inhibit",&("idle","Marshmallow","Temporary user-requested idle inhibition","block")).await?;
    if owner(conn).await?!=name{return Err(zbus::Error::Failure("logind changed".into()));}
    Ok((fd,name))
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
            // Subscribe before acquiring the lease so an owner loss between
            // acquisition and waiting cannot go unnoticed.
            let changes=watch_owner(&conn).await?;
            let (fd,name)=acquire(&conn).await?;
            Ok::<_,zbus::Error>((conn,fd,name,changes))
        });
        let result=tokio::select!{
            _=&mut cancel=>return Ok(0),
            result=acquisition=>result
        };
        let Ok(Ok((_conn,fd,name,changes)))=result else{
            emit(&json!({"version":1,"kind":"idle-inhibit","state":"unavailable"}))?;
            return Ok(1);
        };
        emit(&json!({"version":1,"kind":"idle-inhibit","state":"active","minutes":limit.as_secs()/60}))?;
        let reason=wait_lease(limit,cancel,changes,&name).await;
        drop(fd);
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
