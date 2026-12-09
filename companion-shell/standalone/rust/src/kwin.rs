// SPDX-License-Identifier: MIT
//! KWin Wayland shell protocol; the compositor must advertise the restricted global.
use crate::{invalid, WindowBackend, wayland_outputs::{self,OutputState}};
use serde_json::{json,Value};
use std::{collections::BTreeMap,io::{self,BufRead,BufReader,Read},sync::{Arc,Mutex}};
use wayland_client::{Connection,Dispatch,EventQueue,Proxy,QueueHandle,protocol::{wl_registry,wl_output}};
use wayland_protocols_plasma::plasma_window_management::client::{
    org_kde_plasma_window as window,org_kde_plasma_window_management as manager
};
const ACTIVE:u32=0x1;
const MINIMIZED:u32=0x2;
const MAXIMIZED:u32=0x4;
const FULLSCREEN:u32=0x8;
const MINIMIZABLE:u32=0x200;
const MAXIMIZABLE:u32=0x400;
const FULLSCREENABLE:u32=0x800;
const CLOSEABLE:u32=0x100;
const DEMANDS_ATTENTION:u32=0x80;
const SKIP_TASKBAR:u32=0x1000;
const SKIP_SWITCHER:u32=0x40000;
fn transport(error:impl std::fmt::Display)->io::Error{io::Error::other(error.to_string())}
fn denied()->io::Error{io::Error::new(io::ErrorKind::PermissionDenied,"KWin window management global not advertised")}
fn uuid_valid(uuid:&str)->bool {
    let uuid=uuid.strip_prefix('{').and_then(|s|s.strip_suffix('}')).unwrap_or(uuid);
    uuid.len()==36 && uuid.bytes().enumerate().all(|(i,b)|if [8,13,18,23].contains(&i){b==b'-'}else{b.is_ascii_hexdigit()})
}
#[derive(Clone)]
struct Entry{
    proxy:window::OrgKdePlasmaWindow,
    app:String,title:String,flags:u32,ready:bool,geometry:Option<(i32,i32,u32,u32)>
}
impl Entry{
    fn visible(&self)->bool{self.ready && self.flags&(SKIP_TASKBAR|SKIP_SWITCHER)==0}
    fn row(&self,id:&str,active:bool)->Value{
        let app=self.app.strip_suffix(".desktop").unwrap_or(&self.app).to_owned();
        let geometry=self.geometry.map(|(x,y,w,h)|json!({"x":x,"y":y,"width":w,"height":h}));
        json!({"id":format!("kwin:{id}"),"appId":app,"title":self.title,"output":null,
            "workspace":null,"active":active,"geometry":geometry,"closeable":self.flags&CLOSEABLE!=0,"urgent":!active&&self.flags&DEMANDS_ATTENTION!=0,"minimized":self.flags&MINIMIZED!=0,"minimizable":self.flags&MINIMIZABLE!=0,"maximized":self.flags&MAXIMIZED!=0,"fullscreen":self.flags&FULLSCREEN!=0,"maximizable":self.flags&MAXIMIZABLE!=0,"fullscreenable":self.flags&FULLSCREENABLE!=0})
    }
}
#[derive(Default)]
struct Shared{connection:Option<Connection>,entries:BTreeMap<String,Entry>,outputs:Vec<String>,displays:Option<Vec<Value>>}
#[derive(Default)]
struct State{manager:Option<(u32,manager::OrgKdePlasmaWindowManagement)>,entries:BTreeMap<String,Entry>,outputs:BTreeMap<u32,(wl_output::WlOutput,OutputState)>}
impl Dispatch<wl_registry::WlRegistry,()> for State{
    fn event(state:&mut Self,registry:&wl_registry::WlRegistry,event:wl_registry::Event,_:&(),_:&Connection,qh:&QueueHandle<Self>){
        match event{
            wl_registry::Event::Global{name,interface,version}
                if interface=="org_kde_plasma_window_management" && version>=13 && state.manager.is_none()=>{
                let proxy=registry.bind::<manager::OrgKdePlasmaWindowManagement,_,_>(name,version.min(18),qh,());
                state.manager=Some((name,proxy));
            }
            wl_registry::Event::Global{name,interface,version} if interface=="wl_output" && version>=4=>{
                state.outputs.insert(name,(registry.bind::<wl_output::WlOutput,_,_>(name,4,qh,name),OutputState::default()));
            }
            wl_registry::Event::GlobalRemove{name}=>{
                if state.manager.as_ref().is_some_and(|(id,_)|*id==name){state.manager=None;state.entries.clear();}
                if let Some((output,_))=state.outputs.remove(&name){output.release();}
            }
            _=>()
        }
    }
}
impl Dispatch<wl_output::WlOutput,u32> for State{
    fn event(state:&mut Self,_:&wl_output::WlOutput,event:wl_output::Event,name:&u32,_:&Connection,_:&QueueHandle<Self>){
        if let Some((_,value))=state.outputs.get_mut(name){value.event(event);}
    }
}
impl Dispatch<manager::OrgKdePlasmaWindowManagement,()> for State{
    fn event(state:&mut Self,proxy:&manager::OrgKdePlasmaWindowManagement,event:manager::Event,_:&(),_:&Connection,qh:&QueueHandle<Self>){
        if let manager::Event::WindowWithUuid{uuid,..}=event{
            if !uuid_valid(&uuid)||state.entries.contains_key(&uuid){return;}
            let win=proxy.get_window_by_uuid(uuid.clone(),qh,uuid.clone());
            state.entries.insert(uuid,Entry{proxy:win,app:String::new(),title:String::new(),flags:0,ready:false,geometry:None});
        }
    }
}
impl Dispatch<window::OrgKdePlasmaWindow,String> for State{
    fn event(state:&mut Self,proxy:&window::OrgKdePlasmaWindow,event:window::Event,id:&String,_:&Connection,_:&QueueHandle<Self>){
        if matches!(event,window::Event::Unmapped){
            state.entries.remove(id);proxy.destroy();return;
        }
        let Some(entry)=state.entries.get_mut(id) else{return;};
        match event{
            window::Event::AppIdChanged{app_id}=>entry.app=app_id.chars().filter(|c|!c.is_control()).take(256).collect(),
            window::Event::TitleChanged{title}=>entry.title=title.chars().filter(|c|!c.is_control()).take(512).collect(),
            window::Event::StateChanged{flags}=>entry.flags=flags,
            window::Event::InitialState=>entry.ready=true,
            window::Event::Geometry{x,y,width,height}=>entry.geometry=Some((x,y,width,height)),
            _=>()
        }
    }
}
pub struct KwinBackend{shared:Arc<Mutex<Shared>>}
impl KwinBackend{pub fn new()->Self{Self{shared:Arc::new(Mutex::new(Shared::default()))}}}
struct Feed{queue:EventQueue<State>,state:State,connection:Connection,shared:Arc<Mutex<Shared>>,_registry:wl_registry::WlRegistry}
impl Feed{
    fn update(&self)->io::Result<()>{
        if self.state.manager.is_none(){return Err(denied());}
        let mut shared=self.shared.lock().map_err(|_|invalid())?;
        shared.entries=self.state.entries.clone();shared.connection=Some(self.connection.clone());
        shared.outputs=self.state.outputs.values().filter_map(|(_,data)|data.name().map(str::to_owned)).collect();
        shared.displays=wayland_outputs::details(self.state.outputs.values().map(|(_,data)|data));
        shared.outputs.sort();shared.outputs.dedup();Ok(())
    }
}
impl Drop for Feed{fn drop(&mut self){if let Ok(mut shared)=self.shared.lock(){*shared=Shared::default();}}}
impl Read for Feed{
    fn read(&mut self,buf:&mut[u8])->io::Result<usize>{
        if buf.is_empty(){return Ok(0);}
        loop{
            let count=self.queue.blocking_dispatch(&mut self.state).map_err(transport)?;
            self.update()?;
            if count>0{buf[0]=b'\n';return Ok(1);}
        }
    }
}
impl WindowBackend for KwinBackend{
    fn name(&self)->&'static str{"kwin"}
    fn subscribe(&self)->io::Result<Box<dyn BufRead>>{
        let connection=Connection::connect_to_env().map_err(transport)?;
        let mut queue=connection.new_event_queue::<State>();
        let registry=connection.display().get_registry(&queue.handle(),());
        let mut state=State::default();
        // Registry, window announcements, then per-window initial state.
        queue.roundtrip(&mut state).map_err(transport)?;
        if state.manager.is_none(){return Err(denied());}
        queue.roundtrip(&mut state).map_err(transport)?;
        queue.roundtrip(&mut state).map_err(transport)?;
        let feed=Feed{queue,state,connection,shared:self.shared.clone(),_registry:registry};
        feed.update()?;Ok(Box::new(BufReader::new(feed)))
    }
    fn next_change(&self,reader:&mut dyn BufRead)->io::Result<()>{reader.read_exact(&mut[0u8;1])}
    fn snapshot(&self)->io::Result<Value>{
        let shared=self.shared.lock().map_err(|_|invalid())?;
        if shared.connection.is_none(){return Err(denied());}
        let active=shared.entries.iter().find(|(_,e)|e.visible()&&e.flags&ACTIVE!=0).map(|(id,_)|id);
        let rows:Vec<_>=shared.entries.iter().filter(|(_,e)|e.visible()).map(|(id,e)|e.row(id,active==Some(id))).collect();
        let mut result=json!({"version":1,"backend":"kwin","ok":true,"appIdExact":true,"windows":rows,"outputs":shared.outputs,
            "capabilities":["window-list","active-window","output-list","window-focus","window-close","window-minimize","window-maximize","window-fullscreen"]});
        if let Some(displays)=&shared.displays {
            result["displays"]=json!(displays);
            result["capabilities"].as_array_mut().unwrap().push(json!("display-details"));
        }
        Ok(result)
    }
    fn validate_action(&self,verb:&str,id:&str,workspace:Option<i64>)->io::Result<()>{
        if workspace.is_none() && ["activate","close","minimize","restore","maximize","unmaximize","fullscreen","unfullscreen"].contains(&verb) && id.strip_prefix("kwin:").is_some_and(uuid_valid){Ok(())}else{Err(invalid())}
    }
    fn dispatch(&self,verb:&str,id:&str,workspace:Option<i64>)->io::Result<()>{
        self.validate_action(verb,id,workspace)?;
        let shared=self.shared.lock().map_err(|_|invalid())?;
        let entry=shared.entries.get(id.strip_prefix("kwin:").ok_or_else(invalid)?).filter(|e|e.visible()&&e.proxy.is_alive()).ok_or_else(invalid)?;
        match verb{
            "activate"=>entry.proxy.set_state(ACTIVE,ACTIVE),
            "minimize" if entry.flags&MINIMIZABLE!=0=>entry.proxy.set_state(MINIMIZED,MINIMIZED),
            "restore" if entry.flags&MINIMIZABLE!=0=>entry.proxy.set_state(MINIMIZED,0),
            "maximize" if entry.flags&MAXIMIZABLE!=0=>entry.proxy.set_state(MAXIMIZED,MAXIMIZED),
            "unmaximize" if entry.flags&MAXIMIZABLE!=0=>entry.proxy.set_state(MAXIMIZED,0),
            "fullscreen" if entry.flags&FULLSCREENABLE!=0=>entry.proxy.set_state(FULLSCREEN,FULLSCREEN),
            "unfullscreen" if entry.flags&FULLSCREENABLE!=0=>entry.proxy.set_state(FULLSCREEN,0),
            "close" if entry.flags&CLOSEABLE!=0=>entry.proxy.close(),
            _=>return Err(invalid())
        }
        // Delivery acknowledgement, not proof the target app has closed.
        shared.connection.as_ref().ok_or_else(invalid)?.flush().map_err(transport)
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn uuid_and_action_contract(){
        let id="kwin:{aabbccdd-1234-1234-1234-1234567890ab}";
        let b=KwinBackend::new();
        assert!(b.validate_action("activate",id,None).is_ok());
        assert!(b.validate_action("close",id,None).is_ok());
        assert!(b.validate_action("maximize",id,None).is_ok());
        assert!(b.validate_action("unfullscreen",id,None).is_ok());
        assert!(b.validate_action("snap-left",id,None).is_err());
        assert!(b.validate_action("close","kwin:bad",None).is_err());
        assert!(b.validate_action("close","wayfire:1",None).is_err());
        assert!(b.validate_action("move-workspace",id,Some(1)).is_err());
        assert!(b.snapshot().is_err());
        assert!(b.dispatch("close",id,None).is_err());
    }
}
