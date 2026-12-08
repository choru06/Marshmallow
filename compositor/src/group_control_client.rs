// SPDX-License-Identifier: GPL-3.0-or-later
//! One request on the current Wayland connection. Never opens another display.
use std::ffi::OsString;
use wayland_client::{Connection,Dispatch,QueueHandle,Proxy,protocol::wl_registry::{self,WlRegistry}};
mod protocol {
    use wayland_client;
    pub mod __interfaces {
        wayland_scanner::generate_interfaces!("../protocols/marshmallow-group-control-v1.xml");
    }
    use self::__interfaces::*;
    wayland_scanner::generate_client_code!("../protocols/marshmallow-group-control-v1.xml");
}
use protocol::marshmallow_group_control_v1::{Event,MarshmallowGroupControlV1 as Manager};

#[derive(Debug,Clone,PartialEq,Eq)]
pub enum Request {
    Inspect(String),
    Execute { operation:String, profile:String, workspace:u32, target:String, revision:String, epoch:String },
}
pub fn parse(args:&[OsString])->Result<Request,String> {
    let parts=args.iter().map(|a|a.to_str().ok_or("non-UTF8 group control argument"))
        .collect::<Result<Vec<_>,_>>()?;
    let profile=|s:&str|->Result<String,String>{
        if s=="-" { Ok(String::new()) }
        else if crate::group_session::valid_profile_name(s) { Ok(s.to_owned()) }
        else { Err("invalid profile".into()) }
    };
    match parts.as_slice() {
        ["inspect",p]=>Ok(Request::Inspect(profile(p)?)),
        [op,p,w,target,revision,epoch] if matches!(*op,"save"|"launch"|"restore"|"auto-start"|"auto-poll"|"auto-cancel")=>{
            let workspace=w.parse::<u32>().ok().filter(|w|(1..=9).contains(w)).ok_or("invalid workspace")?;
            if target.len()>16||revision.len()>16||epoch.len()!=16||!epoch.bytes().all(|b|b.is_ascii_hexdigit()) { return Err("oversized marker".into()); }
            Ok(Request::Execute{operation:(*op).into(),profile:profile(p)?,workspace,target:(*target).into(),revision:(*revision).into(),epoch:(*epoch).into()})
        },
        _=>Err("invalid group control request".into()),
    }
}
#[derive(Default)]
struct Client {
    manager:Option<Manager>,
    reply:Option<String>,
}
impl Dispatch<WlRegistry,()> for Client {
    fn event(state:&mut Self,registry:&WlRegistry,event:wl_registry::Event,_:&(),_:&Connection,qh:&QueueHandle<Self>) {
        if let wl_registry::Event::Global{name,interface,version}=event {
            if interface==Manager::interface().name && version>=1 && state.manager.is_none() {
                state.manager=Some(registry.bind(name,1,qh,()));
            }
        }
    }
}
impl Dispatch<Manager,()> for Client {
    fn event(state:&mut Self,_:&Manager,event:Event,_:&(),_:&Connection,_:&QueueHandle<Self>) {
        if let Event::Reply{json}=event {
            if json.len()<=16384 && state.reply.is_none() { state.reply=Some(json); }
        }
    }
}
fn exchange(request:Request)->Option<String> {
    // Do not silently connect to wayland-0 or a host compositor.
    std::env::var_os("WAYLAND_DISPLAY").filter(|s|!s.is_empty())?;
    if std::env::var_os("WAYLAND_SOCKET").is_some() { return None; }
    let connection=Connection::connect_to_env().ok()?;
    let mut queue=connection.new_event_queue();
    let qh=queue.handle();
    connection.display().get_registry(&qh,());
    let mut client=Client::default();
    queue.roundtrip(&mut client).ok()?;
    let manager=client.manager.clone()?;
    match request {
        Request::Inspect(profile)=>manager.inspect(profile),
        Request::Execute{operation,profile,workspace,target,revision,epoch}=>manager.execute(operation,profile,workspace,target,revision,epoch),
    }
    queue.roundtrip(&mut client).ok()?;
    manager.destroy();
    let _=connection.flush();
    client.reply
}
pub fn run(request:Request)->String {
    exchange(request).unwrap_or_else(||"{\"ok\":false,\"error\":\"control-unavailable\"}".into())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn cli_only_accepts_fixed_operations_and_workspace() {
        let p=|args:&[&str]|parse(&args.iter().map(OsString::from).collect::<Vec<_>>());
        assert_eq!(p(&["inspect","-"]),Ok(Request::Inspect(String::new())));
        assert!(p(&["inspect","../escape"]).is_err());
        assert!(p(&["spawn","dev","1","","missing","fedcba9876543210"]).is_err());
        assert!(p(&["restore","dev","10","","missing","fedcba9876543210"]).is_err());
        assert!(p(&["restore","dev","3","","0123456789abcdef","fedcba9876543210"]).is_ok());
        for op in ["auto-start","auto-poll","auto-cancel"] {
            assert!(p(&[op,"dev","3","0011223344556677","0123456789abcdef","fedcba9876543210"]).is_ok());
        }
    }
}
