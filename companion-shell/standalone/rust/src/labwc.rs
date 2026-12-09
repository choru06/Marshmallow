// SPDX-License-Identifier: MIT
//! Labwc wlr-foreign-toplevel-management, a native Wayland client.
use crate::{invalid, WindowBackend, wayland_outputs::{self,OutputState}};
use serde_json::{json,Value};
use std::{collections::{BTreeMap,BTreeSet},io::{self,BufRead,BufReader,Read},sync::{Arc,Mutex,atomic::{AtomicU64,Ordering}}};
use wayland_client::{Connection,Dispatch,EventQueue,Proxy,QueueHandle,protocol::{wl_registry,wl_output,wl_seat}};
use wayland_protocols_wlr::foreign_toplevel::v1::client::{
    zwlr_foreign_toplevel_handle_v1 as handle,zwlr_foreign_toplevel_manager_v1 as manager
};

fn transport(error:impl std::fmt::Display)->io::Error{io::Error::other(error.to_string())}
fn unavailable()->io::Error{io::Error::new(io::ErrorKind::PermissionDenied,"foreign toplevel manager unavailable")}
#[derive(Clone,Default)]
struct Data{app:String,title:String,outputs:BTreeSet<u32>,active:bool,minimized:bool,maximized:bool,fullscreen:bool}
#[derive(Clone)]
struct Entry{proxy:handle::ZwlrForeignToplevelHandleV1,serial:u64,pending:Data,current:Option<Data>}
#[derive(Default)]
struct Shared{connection:Option<Connection>,windows:BTreeMap<u32,Entry>,outputs:BTreeMap<u32,String>,seats:Vec<wl_seat::WlSeat>,manager_version:u32,displays:Option<Vec<Value>>}
struct State{
    manager:Option<(u32,manager::ZwlrForeignToplevelManagerV1)>,
    windows:BTreeMap<u32,Entry>,
    outputs:BTreeMap<u32,(wl_output::WlOutput,OutputState)>,
    seats:BTreeMap<u32,wl_seat::WlSeat>,
    serial:Arc<AtomicU64>
}
impl State{fn new(serial:Arc<AtomicU64>)->Self{Self{manager:None,windows:BTreeMap::new(),outputs:BTreeMap::new(),seats:BTreeMap::new(),serial}}}
impl Dispatch<wl_registry::WlRegistry,()> for State{
    fn event(s:&mut Self,r:&wl_registry::WlRegistry,e:wl_registry::Event,_:&(),_:&Connection,q:&QueueHandle<Self>){
        match e{
            wl_registry::Event::Global{name,interface,version}=>match interface.as_str(){
                "zwlr_foreign_toplevel_manager_v1" if s.manager.is_none()&&version>=1=>{
                    s.manager=Some((name,r.bind::<manager::ZwlrForeignToplevelManagerV1,_,_>(name,version.min(3),q,())));
                }
                "wl_output" if version>=4=>{s.outputs.insert(name,(r.bind::<wl_output::WlOutput,_,_>(name,4,q,name),OutputState::default()));}
                "wl_seat" if version>=1=>{s.seats.insert(name,r.bind::<wl_seat::WlSeat,_,_>(name,version.min(7),q,()));}
                _=>()
            },
            wl_registry::Event::GlobalRemove{name}=>{
                if s.manager.as_ref().is_some_and(|(id,_)|*id==name){s.manager=None;s.windows.clear();}
                if let Some((output,_))=s.outputs.remove(&name){output.release();}
                if let Some(seat)=s.seats.remove(&name){if seat.version()>=5{seat.release();}}
            }
            _=>()
        }
    }
}
impl Dispatch<wl_output::WlOutput,u32> for State{
    fn event(s:&mut Self,_:&wl_output::WlOutput,e:wl_output::Event,name:&u32,_:&Connection,_:&QueueHandle<Self>){
        if let Some((_,v))=s.outputs.get_mut(name){v.event(e);}
    }
}
impl Dispatch<wl_seat::WlSeat,()> for State{
    fn event(_:&mut Self,_:&wl_seat::WlSeat,_:wl_seat::Event,_:&(),_:&Connection,_:&QueueHandle<Self>){}
}
impl Dispatch<manager::ZwlrForeignToplevelManagerV1,()> for State{
    fn event(s:&mut Self,_:&manager::ZwlrForeignToplevelManagerV1,e:manager::Event,_:&(),_:&Connection,_:&QueueHandle<Self>){
        match e{
            manager::Event::Toplevel{toplevel}=>{
                let id=toplevel.id().protocol_id();
                let serial=s.serial.fetch_add(1,Ordering::Relaxed);
                s.windows.insert(id,Entry{proxy:toplevel,serial,pending:Data::default(),current:None});
            }
            manager::Event::Finished=>{s.manager=None;s.windows.clear();}
            _=>()
        }
    }
    wayland_client::event_created_child!(State,manager::ZwlrForeignToplevelManagerV1,[0=>(handle::ZwlrForeignToplevelHandleV1,())]);
}
impl Dispatch<handle::ZwlrForeignToplevelHandleV1,()> for State{
    fn event(s:&mut Self,p:&handle::ZwlrForeignToplevelHandleV1,e:handle::Event,_:&(),_:&Connection,_:&QueueHandle<Self>){
        let id=p.id().protocol_id();
        if matches!(e,handle::Event::Closed){s.windows.remove(&id);p.destroy();return;}
        let Some(w)=s.windows.get_mut(&id)else{return;};
        match e{
            handle::Event::Title{title}=>w.pending.title=title.chars().filter(|c|!c.is_control()).take(512).collect(),
            handle::Event::AppId{app_id}=>w.pending.app=app_id.chars().filter(|c|!c.is_control()).take(256).collect(),
            handle::Event::State{state}=>{
                let (active,minimized,maximized,fullscreen)=window_state(&state);
                w.pending.active=active;w.pending.minimized=minimized;w.pending.maximized=maximized;w.pending.fullscreen=fullscreen;
            }
            handle::Event::OutputEnter{output}=>{w.pending.outputs.insert(output.id().protocol_id());}
            handle::Event::OutputLeave{output}=>{w.pending.outputs.remove(&output.id().protocol_id());}
            handle::Event::Done=>w.current=Some(w.pending.clone()),
            _=>()
        }
    }
}
fn window_state(state:&[u8])->(bool,bool,bool,bool){
    let(mut active,mut minimized,mut maximized,mut fullscreen)=(false,false,false,false);
    for bytes in state.chunks_exact(4){match u32::from_ne_bytes(bytes.try_into().unwrap()){0=>maximized=true,1=>minimized=true,2=>active=true,3=>fullscreen=true,_=>()}}
    (active,minimized,maximized,fullscreen)
}
pub struct LabwcBackend{shared:Arc<Mutex<Shared>>,serial:Arc<AtomicU64>}
impl LabwcBackend{pub fn new()->Self{Self{shared:Arc::new(Mutex::new(Shared::default())),serial:Arc::new(AtomicU64::new(1))}}}
struct Feed{queue:EventQueue<State>,state:State,connection:Connection,shared:Arc<Mutex<Shared>>,_registry:wl_registry::WlRegistry}
impl Feed{
    fn update(&self)->io::Result<()>{
        if self.state.manager.is_none(){return Err(unavailable());}
        let mut shared=self.shared.lock().map_err(|_|invalid())?;
        shared.connection=Some(self.connection.clone());
        shared.windows=self.state.windows.clone();
        shared.outputs=self.state.outputs.values().filter_map(|(output,data)|data.name().map(|name|(output.id().protocol_id(),name.to_owned()))).collect();
        shared.displays=wayland_outputs::details(self.state.outputs.values().map(|(_,data)|data));
        shared.seats=self.state.seats.values().cloned().collect();
        shared.manager_version=self.state.manager.as_ref().map(|(_,p)|p.version()).unwrap_or(0);
        Ok(())
    }
}
impl Drop for Feed{fn drop(&mut self){if let Ok(mut s)=self.shared.lock(){*s=Shared::default();}}}
impl Read for Feed{
    fn read(&mut self,b:&mut[u8])->io::Result<usize>{
        if b.is_empty(){return Ok(0);}
        loop{let count=self.queue.blocking_dispatch(&mut self.state).map_err(transport)?;self.update()?;if count>0{b[0]=b'\n';return Ok(1);}}
    }
}
fn parse_id(id:&str)->Option<u64>{
    id.strip_prefix("labwc:").filter(|s|!s.is_empty()&&s.bytes().all(|b|b.is_ascii_digit())).and_then(|s|s.parse().ok()).filter(|n|*n>0)
}
impl WindowBackend for LabwcBackend{
    fn name(&self)->&'static str{"labwc"}
    fn subscribe(&self)->io::Result<Box<dyn BufRead>>{
        let connection=Connection::connect_to_env().map_err(transport)?;
        let mut queue=connection.new_event_queue::<State>();let registry=connection.display().get_registry(&queue.handle(),());
        let mut state=State::new(self.serial.clone());
        queue.roundtrip(&mut state).map_err(transport)?;
        if state.manager.is_none(){return Err(unavailable());}
        queue.roundtrip(&mut state).map_err(transport)?;
        let feed=Feed{queue,state,connection,shared:self.shared.clone(),_registry:registry};feed.update()?;Ok(Box::new(BufReader::new(feed)))
    }
    fn next_change(&self,r:&mut dyn BufRead)->io::Result<()>{r.read_exact(&mut[0u8;1])}
    fn snapshot(&self)->io::Result<Value>{
        let s=self.shared.lock().map_err(|_|invalid())?;
        if s.connection.is_none(){return Err(unavailable());}
        let active=s.windows.values().filter(|w|w.current.as_ref().is_some_and(|d|d.active)).map(|w|w.serial).min();
        let rows:Vec<_>=s.windows.values().filter_map(|w|{
            let d=w.current.as_ref()?;
            let app=d.app.strip_suffix(".desktop").unwrap_or(&d.app).to_owned();
            let outputs:BTreeSet<_>=d.outputs.iter().filter_map(|id|s.outputs.get(id)).collect();
            // No fabricated single-output assignment for a multi-output window.
            let output=if outputs.len()==1{outputs.iter().next().copied()}else{None};
            Some(json!({"id":format!("labwc:{}",w.serial),"appId":app,"title":d.title,"output":output,"workspace":null,"active":active==Some(w.serial),"minimized":d.minimized,"minimizable":true,"maximized":d.maximized,"fullscreen":d.fullscreen}))
        }).collect();
        let mut caps=vec!["window-list","active-window","output-list","window-close","window-minimize","window-maximize"];
        if s.manager_version>=2{caps.push("window-fullscreen");}
        if s.seats.len()==1{caps.push("window-focus");}
        let outputs:BTreeSet<_>=s.outputs.values().collect();
        let mut result=json!({"version":1,"backend":"labwc","ok":true,"appIdExact":true,"windows":rows,"outputs":outputs,"capabilities":caps});
        if let Some(displays)=&s.displays {
            result["displays"]=json!(displays);
            result["capabilities"].as_array_mut().unwrap().push(json!("display-details"));
        }
        Ok(result)
    }
    fn validate_action(&self,verb:&str,id:&str,workspace:Option<i64>)->io::Result<()>{
        if workspace.is_none()&&["activate","close","minimize","restore","maximize","unmaximize","fullscreen","unfullscreen"].contains(&verb)&&parse_id(id).is_some(){Ok(())}else{Err(invalid())}
    }
    fn dispatch(&self,verb:&str,id:&str,workspace:Option<i64>)->io::Result<()>{
        self.validate_action(verb,id,workspace)?;
        let serial=parse_id(id).ok_or_else(invalid)?;
        let s=self.shared.lock().map_err(|_|invalid())?;
        let entry=s.windows.values().find(|w|w.serial==serial&&w.current.is_some()&&w.proxy.is_alive()).ok_or_else(invalid)?;
        match verb{
            "activate" if s.seats.len()==1=>entry.proxy.activate(&s.seats[0]),
            "close"=>entry.proxy.close(),
            "minimize"=>entry.proxy.set_minimized(),
            "restore"=>entry.proxy.unset_minimized(),
            "maximize"=>entry.proxy.set_maximized(),
            "unmaximize"=>entry.proxy.unset_maximized(),
            "fullscreen" if entry.proxy.version()>=2=>entry.proxy.set_fullscreen(None),
            "unfullscreen" if entry.proxy.version()>=2=>entry.proxy.unset_fullscreen(),
            _=>return Err(invalid())
        }
        s.connection.as_ref().ok_or_else(invalid)?.flush().map_err(transport)
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn state_flags_are_distinct(){
        assert_eq!(window_state(&1u32.to_ne_bytes()),(false,true,false,false));
        assert_eq!(window_state(&2u32.to_ne_bytes()),(true,false,false,false));
        assert_eq!(window_state(&0u32.to_ne_bytes()),(false,false,true,false));
        assert_eq!(window_state(&3u32.to_ne_bytes()),(false,false,false,true));
        assert_eq!(window_state(&[]),(false,false,false,false));
    }
    #[test]fn typed_ids_and_disconnected_actions(){
        let b=LabwcBackend::new();
        assert_eq!(parse_id("labwc:18446744073709551615"),Some(u64::MAX));
        assert!(parse_id("labwc:0").is_none());
        assert!(parse_id("labwc:1;exec").is_none());
        assert!(b.validate_action("close","labwc:1",None).is_ok());
        assert!(b.dispatch("close","labwc:1",None).is_err());
        assert!(b.validate_action("activate","wayfire:1",None).is_err());
        assert!(b.snapshot().is_err());
    }
}
