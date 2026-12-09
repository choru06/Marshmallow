// SPDX-License-Identifier: GPL-3.0-or-later
//! One request on the current Wayland connection. Never opens another display.
use std::{ffi::OsString,time::{Duration,Instant}};
use smithay::reexports::rustix::{event::{poll,PollFd,PollFlags,Timespec},io::Errno};
use wayland_client::{Connection,Dispatch,EventQueue,QueueHandle,Proxy,
    protocol::{wl_callback::{self,WlCallback},wl_registry::{self,WlRegistry}}};

const EXCHANGE_TIMEOUT:Duration=Duration::from_secs(5);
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
    Overview { workspace:u32, page:u32 },
    Search { query:String, workspace:u32, filter:String, page:u32 },
    Catalog { query:String, kind:String, page:u32 },
    Navigate { operation:String, source:u32, destination:u32, target:String, epoch:String },
    Relocate { operation:String, active:u32, origin:u32, destination:u32, target:String, epoch:String },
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
        ["catalog",query,kind,p]=>{
            let page=p.parse::<u32>().ok().filter(|p|*p<=65535).ok_or("invalid page")?;
            if !crate::window_search::valid_query(query)||!crate::desktop_catalog::valid_kind(kind) { return Err("invalid catalog search".into()); }
            Ok(Request::Catalog{query:(*query).into(),kind:(*kind).into(),page})
        },
        ["search",query,w,filter,p]=>{
            let workspace=w.parse::<u32>().ok().filter(|w|*w<=9).ok_or("invalid workspace")?;
            let page=p.parse::<u32>().ok().filter(|p|*p<=65535).ok_or("invalid page")?;
            if !crate::window_search::valid_query(query)||!crate::window_search::valid_filter(filter) {
                return Err("invalid search".into());
            }
            Ok(Request::Search{query:(*query).into(),workspace,filter:(*filter).into(),page})
        },
        ["overview",w,p]=>{
            let workspace=w.parse::<u32>().ok().filter(|w|*w<=9).ok_or("invalid workspace")?;
            let page=p.parse::<u32>().ok().filter(|p|*p<=65535).ok_or("invalid page")?;
            Ok(Request::Overview{workspace,page})
        },
        ["relocate",op,active,origin,dest,target,epoch] if matches!(*op,"window"|"group")=>{
            let number=|s:&str|s.parse::<u32>().ok().filter(|w|(1..=9).contains(w)).ok_or("invalid workspace");
            let marker=|s:&str|s.len()==16&&s.bytes().all(|b|b.is_ascii_hexdigit());
            let origin=number(origin)?;
            let destination=number(dest)?;
            if origin==destination||!marker(target)||!marker(epoch) { return Err("invalid relocation".into()); }
            Ok(Request::Relocate{operation:(*op).into(),active:number(active)?,origin,destination,target:(*target).into(),epoch:(*epoch).into()})
        },
        ["navigate",op,source,dest,target,epoch] if matches!(*op,"workspace"|"window"|"group")=>{
            let number=|s:&str|s.parse::<u32>().ok().filter(|w|(1..=9).contains(w)).ok_or("invalid workspace");
            let marker=|s:&str|s.len()==16&&s.bytes().all(|b|b.is_ascii_hexdigit());
            if !marker(epoch)||(*op=="workspace"&&!target.is_empty())||(*op!="workspace"&&!marker(target)) {
                return Err("invalid overview marker".into());
            }
            Ok(Request::Navigate{operation:(*op).into(),source:number(source)?,destination:number(dest)?,target:(*target).into(),epoch:(*epoch).into()})
        },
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
    completed_sync:u8,
}
impl Dispatch<WlRegistry,()> for Client {
    fn event(state:&mut Self,registry:&WlRegistry,event:wl_registry::Event,_:&(),_:&Connection,qh:&QueueHandle<Self>) {
        if let wl_registry::Event::Global{name,interface,version}=event {
            if interface==Manager::interface().name && version>=1 && state.manager.is_none() {
                state.manager=Some(registry.bind(name,version.min(5),qh,()));
            }
        }
    }
}
impl Dispatch<Manager,()> for Client {
    fn event(state:&mut Self,_:&Manager,event:Event,_:&(),_:&Connection,_:&QueueHandle<Self>) {
        let Event::Reply{json}=event;
        if json.len()<=16384 && state.reply.is_none() { state.reply=Some(json); }
    }
}
impl Dispatch<WlCallback,u8> for Client {
    fn event(state:&mut Self,_:&WlCallback,event:wl_callback::Event,stage:&u8,_:&Connection,_:&QueueHandle<Self>) {
        if let wl_callback::Event::Done{..}=event {
            state.completed_sync=state.completed_sync.max(*stage);
        }
    }
}

// Both protocol stages share one monotonic budget. Never use a blocking
// roundtrip on a stalled peer, and never retry a dispatched mutation.
fn wait_sync(queue:&mut EventQueue<Client>,client:&mut Client,stage:u8,deadline:Instant)->Option<()> {
    loop {
        if Instant::now()>=deadline { return None; }
        queue.dispatch_pending(client).ok()?;
        if Instant::now()>=deadline { return None; }
        if client.completed_sync>=stage { return Some(()); }
        queue.flush().ok()?;
        let Some(reader)=queue.prepare_read() else { continue; };
        let remaining=deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() { return None; }
        let flags={
            let mut fds=[PollFd::from_borrowed_fd(reader.connection_fd(),PollFlags::IN)];
            let timeout=Timespec::try_from(remaining).ok()?;
            match poll(&mut fds,Some(&timeout)) {
                Ok(0)=>return None,
                Ok(_)=>fds[0].revents(),
                Err(Errno::INTR)=>continue,
                Err(_)=>return None,
            }
        };
        if flags.intersects(PollFlags::ERR|PollFlags::HUP|PollFlags::NVAL) { return None; }
        if flags.contains(PollFlags::IN) { reader.read().ok()?; }
    }
}

fn exchange(request:Request)->Option<String> {
    // Do not silently connect to wayland-0 or a host compositor.
    std::env::var_os("WAYLAND_DISPLAY").filter(|s|!s.is_empty())?;
    if std::env::var_os("WAYLAND_SOCKET").is_some() { return None; }
    let connection=Connection::connect_to_env().ok()?;
    exchange_connected(connection,request,EXCHANGE_TIMEOUT)
}

fn exchange_connected(connection:Connection,request:Request,timeout:Duration)->Option<String> {
    let deadline=Instant::now().checked_add(timeout)?;
    let mut queue=connection.new_event_queue();
    let qh=queue.handle();
    let display=connection.display();
    let _registry=display.get_registry(&qh,());
    let _sync=display.sync(&qh,1u8);
    let mut client=Client::default();
    wait_sync(&mut queue,&mut client,1,deadline)?;
    let manager=client.manager.clone()?;
    if matches!(&request,Request::Overview{..}|Request::Navigate{..})&&manager.version()<2 { return None; }
    if matches!(&request,Request::Relocate{..})&&manager.version()<3 { return None; }
    if matches!(&request,Request::Search{..})&&manager.version()<4 { return None; }
    if matches!(&request,Request::Catalog{..})&&manager.version()<5 { return None; }
    if Instant::now()>=deadline { return None; }
    match request {
        Request::Inspect(profile)=>manager.inspect(profile),
        Request::Catalog{query,kind,page}=>manager.catalog(query,kind,page),
        Request::Search{query,workspace,filter,page}=>manager.search(query,workspace,filter,page),
        Request::Relocate{operation,active,origin,destination,target,epoch}=>manager.relocate(operation,active,origin,destination,target,epoch),
        Request::Overview{workspace,page}=>manager.overview(workspace,page),
        Request::Navigate{operation,source,destination,target,epoch}=>manager.navigate(operation,source,destination,target,epoch),
        Request::Execute{operation,profile,workspace,target,revision,epoch}=>manager.execute(operation,profile,workspace,target,revision,epoch),
    }
    let _sync=display.sync(&qh,2u8);
    wait_sync(&mut queue,&mut client,2,deadline)?;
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
        assert_eq!(p(&["overview","0","0"]),Ok(Request::Overview{workspace:0,page:0}));
        assert!(p(&["overview","10","0"]).is_err());
        assert!(p(&["search","블렌더","0","grouped","0"]).is_ok());
        assert!(p(&["search","x","10","all","0"]).is_err());
        assert!(p(&["search","x","0","unknown","0"]).is_err());
        assert!(p(&["catalog","blender","apps","0"]).is_ok());
        assert!(p(&["catalog","x","profiles","0"]).is_err());
        assert!(p(&["relocate","group","1","3","2","0123456789abcdef","0123456789abcdef"]).is_ok());
        assert!(p(&["relocate","window","1","3","3","0123456789abcdef","0123456789abcdef"]).is_err());
        assert!(p(&["navigate","window","1","2","bad","0123456789abcdef"]).is_err());
        assert!(p(&["navigate","workspace","1","2","","0123456789abcdef"]).is_ok());
        assert!(p(&["spawn","dev","1","","missing","fedcba9876543210"]).is_err());
        assert!(p(&["restore","dev","10","","missing","fedcba9876543210"]).is_err());
        assert!(p(&["restore","dev","3","","0123456789abcdef","fedcba9876543210"]).is_ok());
        for op in ["auto-start","auto-poll","auto-cancel"] {
            assert!(p(&[op,"dev","3","0011223344556677","0123456789abcdef","fedcba9876543210"]).is_ok());
        }
    }

    #[test]
    fn sync_deadline_releases_a_silent_connected_peer() {
        use std::os::unix::net::UnixStream;
        let (socket,_silent)=UnixStream::pair().unwrap();
        let connection=Connection::from_socket(socket).unwrap();
        let started=Instant::now();
        assert!(exchange_connected(connection,Request::Inspect(String::new()),Duration::from_millis(30)).is_none());
        assert!(started.elapsed()>=Duration::from_millis(30));
        assert!(started.elapsed()<Duration::from_secs(2));
    }

    #[test]
    fn sync_wait_observes_done_and_reuses_original_deadline() {
        use std::{io::{Read,Write},os::unix::net::UnixStream,sync::mpsc,thread};
        let (socket,mut peer)=UnixStream::pair().unwrap();
        let connection=Connection::from_socket(socket).unwrap();
        let (finish,hold)=mpsc::channel();
        // Minimal real Wayland sync exchange; keep the socket open while the
        // second callback deliberately receives no response.
        let server=thread::spawn(move || {
            let mut message=[0u8;12];
            peer.read_exact(&mut message).unwrap();
            assert_eq!(u32::from_ne_bytes(message[0..4].try_into().unwrap()),1);
            assert_eq!(u32::from_ne_bytes(message[4..8].try_into().unwrap()),12<<16);
            let callback=u32::from_ne_bytes(message[8..12].try_into().unwrap());
            for word in [callback,12<<16,1] {peer.write_all(&word.to_ne_bytes()).unwrap();}
            let _=hold.recv_timeout(Duration::from_secs(2));
        });
        let mut queue=connection.new_event_queue();
        let qh=queue.handle();
        let display=connection.display();
        let mut client=Client::default();
        let deadline=Instant::now()+Duration::from_millis(500);
        let _sync=display.sync(&qh,1u8);
        let first=wait_sync(&mut queue,&mut client,1,deadline);
        let _sync=display.sync(&qh,2u8);
        let second=wait_sync(&mut queue,&mut client,2,deadline);
        let _=finish.send(());
        server.join().unwrap();
        assert_eq!(first,Some(()));
        assert_eq!(second,None);
        assert_eq!(client.completed_sync,1);
    }

    #[test]
    fn disconnected_peer_fails_without_waiting_for_deadline() {
        use std::os::unix::net::UnixStream;
        let (socket,peer)=UnixStream::pair().unwrap();
        let connection=Connection::from_socket(socket).unwrap();
        drop(peer);
        assert!(exchange_connected(connection,Request::Inspect(String::new()),Duration::from_secs(1)).is_none());
    }
}
