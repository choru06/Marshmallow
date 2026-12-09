// SPDX-License-Identifier: MIT
//! Wayfire 0.9+ native IPC. Requires ipc and ipc-rules plugins.
use crate::{invalid, publish_changes, WindowBackend, EVENT_BATCH_LIMIT, LIMIT, TIMEOUT};
use serde_json::{json, Value};
use std::{collections::{BTreeMap,BTreeSet},io::{self,BufRead,BufReader,Read,Write},
          os::unix::net::UnixStream,path::PathBuf,time::Instant};

pub struct WayfireBackend { path: PathBuf }

fn read_frame<R: Read + ?Sized>(reader: &mut R) -> io::Result<Value> {
    let mut header=[0u8;4];
    reader.read_exact(&mut header)?;
    let size=u32::from_le_bytes(header) as usize;
    if size==0 || size>LIMIT {return Err(invalid());}
    let mut data=vec![0;size];
    reader.read_exact(&mut data)?;
    serde_json::from_slice(&data).map_err(|_| invalid())
}
fn relevant(event: &Value) -> io::Result<bool> {
    let name=event["event"].as_str().ok_or_else(invalid)?;
    // Geometry is not published by this backend.
    Ok(name != "view-geometry-changed" && name != "keyboard-modifier-state-changed"
        && (name.starts_with("view-") || name.starts_with("output-")
            || name.starts_with("workspace-") || name.starts_with("wset-")))
}

fn next_change(reader: &mut dyn BufRead) -> io::Result<()> {
    loop {
        if relevant(&read_frame(reader)?)? { return Ok(()); }
    }
}

fn next_buffered_batch<R: Read>(reader: &mut BufReader<R>) -> io::Result<usize> {
    next_change(reader)?;
    let mut count = 1;
    // A buffered header does not imply a complete payload. Do not refill the
    // buffer here: the next snapshot must not wait for another event.
    while count < EVENT_BATCH_LIMIT {
        let bytes = reader.buffer();
        if bytes.len() < 4 { break; }
        let size = u32::from_le_bytes(bytes[..4].try_into().map_err(|_| invalid())?) as usize;
        if size == 0 || size > LIMIT { return Err(invalid()); }
        if bytes.len() - 4 < size { break; }
        let event = serde_json::from_slice(&bytes[4..4 + size]).map_err(|_| invalid())?;
        relevant(&event)?;
        reader.consume(4 + size);
        count += 1;
    }
    Ok(count)
}

fn write_frame(writer: &mut dyn Write, request: &Value) -> io::Result<()> {
    let data=serde_json::to_vec(request).map_err(|_| invalid())?;
    if data.len()>LIMIT {return Err(invalid());}
    writer.write_all(&(data.len() as u32).to_le_bytes())?;
    writer.write_all(&data)
}
struct TimedRead<'a> {socket:&'a mut UnixStream,start:Instant}
impl Read for TimedRead<'_> {
    fn read(&mut self, buf:&mut [u8])->io::Result<usize>{
        let remaining=TIMEOUT.checked_sub(self.start.elapsed()).filter(|d|!d.is_zero())
            .ok_or_else(||io::Error::new(io::ErrorKind::TimedOut,"Wayfire IPC deadline"))?;
        self.socket.set_read_timeout(Some(remaining))?;
        self.socket.read(buf)
    }
}
fn request_on(socket:&mut UnixStream,method:&str,data:Value)->io::Result<Value>{
    let start=Instant::now();
    socket.set_write_timeout(Some(TIMEOUT))?;
    write_frame(socket,&json!({"method":method,"data":data}))?;
    let reply=read_frame(&mut TimedRead{socket,start})?;
    if reply.get("error").is_some() || reply.get("event").is_some(){return Err(invalid());}
    Ok(reply)
}
impl WayfireBackend {
    pub fn new(path:PathBuf)->io::Result<Self>{
        if !path.is_absolute(){return Err(invalid());} Ok(Self{path})
    }
    fn request(&self,method:&str,data:Value)->io::Result<Value>{
        request_on(&mut crate::unix_connect::connect(&self.path)?,method,data)
    }
    fn event_reader(&self) -> io::Result<BufReader<UnixStream>> {
        let mut socket=crate::unix_connect::connect(&self.path)?;
        let reply=request_on(&mut socket,"window-rules/events/watch",json!({}))?;
        if !success(&reply){return Err(invalid());}
        socket.set_read_timeout(None)?;
        Ok(BufReader::new(socket))
    }
}
fn view_identity(view: &Value) -> io::Result<Option<(u64, String)>> {
    if !view.is_object(){return Err(invalid());}
    if view["role"].as_str()!=Some("toplevel") || view["mapped"].as_bool()!=Some(true){return Ok(None);}
    let id=view["id"].as_u64().filter(|n|*n<=u32::MAX as u64).ok_or_else(invalid)?;
    let app=view["app-id"].as_str().unwrap_or("");
    Ok(Some((id,app.strip_suffix(".desktop").unwrap_or(app).to_owned())))
}

fn normalize(views:&Value,outputs:&Value,focused:&Value,methods:&Value)->io::Result<Value>{
    let mut names=BTreeMap::new();
    for output in outputs.as_array().ok_or_else(invalid)?{
        let id=output["id"].as_u64().ok_or_else(invalid)?;
        let name=output["name"].as_str().filter(|s|!s.is_empty()).ok_or_else(invalid)?;
        if names.insert(id,name).is_some(){return Err(invalid());}
    }
    let active=focused.get("info").ok_or_else(invalid)?;
    if !active.is_null() && !active.is_object(){return Err(invalid());}
    let active_id=active["id"].as_u64();
    let mut rows=BTreeMap::new();
    for view in views.as_array().ok_or_else(invalid)?{
        let Some((id,app))=view_identity(view)? else {continue;};
        let title=view["title"].as_str().unwrap_or("").chars().filter(|c|!c.is_control()).take(512).collect::<String>();
        let output=view["output-id"].as_u64().and_then(|id|names.get(&id));
        let mut row=json!({"id":format!("wayfire:{id}"),"appId":app,"title":title,"output":output,"workspace":null,"active":active_id==Some(id)});
        if let Some(minimized)=view["minimized"].as_bool(){row["minimized"]=json!(minimized);}
        if let Some(fullscreen)=view["fullscreen"].as_bool(){row["fullscreen"]=json!(fullscreen);}
        if let Some(edges)=view["tiled-edges"].as_u64().filter(|n|*n<=15){row["maximized"]=json!(edges==15);}
        if rows.insert(id,row).is_some(){return Err(invalid());}
    }
    let caps=capabilities(methods)?;
    let outputs:BTreeSet<_>=names.values().copied().collect();
    Ok(json!({"version":1,"backend":"wayfire","ok":true,"appIdExact":true,"windows":rows.into_values().collect::<Vec<_>>(),"outputs":outputs,"capabilities":caps}))
}
fn capabilities(methods: &Value) -> io::Result<Vec<&'static str>> {
    let mut caps=vec!["window-list","active-window","output-list"];
    // Upstream list-methods wraps the array in a methods object.
    let methods=methods["methods"].as_array().ok_or_else(invalid)?;
    for (method,cap) in [("window-rules/focus-view","window-focus"),("window-rules/close-view","window-close"),("wm-actions/set-minimized","window-minimize"),("wm-actions/set-fullscreen","window-fullscreen"),("grid/slot_l","window-snap-left"),("grid/slot_r","window-snap-right")]{
        if methods.iter().any(|m|m.as_str()==Some(method)){caps.push(cap);}
    }
    if ["grid/slot_c","grid/restore"].iter().all(|method|methods.iter().any(|m|m.as_str()==Some(*method))){caps.push("window-maximize");}
    Ok(caps)
}
fn action(verb:&str,id:&str,workspace:Option<i64>)->io::Result<(&'static str,Value)>{
    let id=id.strip_prefix("wayfire:").filter(|s|!s.is_empty()&&s.bytes().all(|b|b.is_ascii_digit()))
        .and_then(|s|s.parse::<u32>().ok()).ok_or_else(invalid)?;
    if workspace.is_none() && ["minimize","restore"].contains(&verb){return Ok(("wm-actions/set-minimized",json!({"id":id,"state":verb=="minimize"})));}
    if workspace.is_none() && ["fullscreen","unfullscreen"].contains(&verb){return Ok(("wm-actions/set-fullscreen",json!({"id":id,"state":verb=="fullscreen"})));}
    let method=match (verb,workspace){("maximize",None)=>"grid/slot_c",("unmaximize",None)=>"grid/restore",("snap-left",None)=>"grid/slot_l",("snap-right",None)=>"grid/slot_r",("activate",None)=>"window-rules/focus-view",("close",None)=>"window-rules/close-view",_=>return Err(invalid())};
    Ok((method,json!({"id":id})))
}
fn success(reply:&Value)->bool{reply["result"]=="ok"}
impl WindowBackend for WayfireBackend {
    fn name(&self)->&'static str{"wayfire"}
    fn window_authority(&self)->io::Result<Value>{
        let mut socket=crate::unix_connect::connect(&self.path)?;
        let methods=request_on(&mut socket,"list-methods",json!({}))?;
        let views=request_on(&mut socket,"window-rules/list-views",json!({}))?;
        crate::identity_authority(views.as_array().ok_or_else(invalid)?.iter().map(|view| {
            Ok(view_identity(view)?.map(|(id, app)| (format!("wayfire:{id}"), app)))
        }), &capabilities(&methods)?)
    }
    fn snapshot(&self)->io::Result<Value>{
        let mut socket=crate::unix_connect::connect(&self.path)?;
        let methods=request_on(&mut socket,"list-methods",json!({}))?;
        let views=request_on(&mut socket,"window-rules/list-views",json!({}))?;
        let outputs=request_on(&mut socket,"window-rules/list-outputs",json!({}))?;
        let focused=request_on(&mut socket,"window-rules/get-focused-view",json!({}))?;
        normalize(&views,&outputs,&focused,&methods)
    }
    fn subscribe(&self)->io::Result<Box<dyn BufRead>>{
        Ok(Box::new(self.event_reader()?))
    }
    fn next_change(&self,reader:&mut dyn BufRead)->io::Result<()>{
        next_change(reader)
    }
    fn stream_records(&self, publish: &mut dyn FnMut(&Value) -> io::Result<()>) -> io::Result<()> {
        let mut events = self.event_reader()?;
        publish_changes(|| self.snapshot(), || next_buffered_batch(&mut events).map(|_| ()), publish)
    }
    fn validate_action(&self,verb:&str,id:&str,workspace:Option<i64>)->io::Result<()>{action(verb,id,workspace).map(|_|())}
    fn dispatch(&self,verb:&str,id:&str,workspace:Option<i64>)->io::Result<()>{
        let(method,data)=action(verb,id,workspace)?;
        if success(&self.request(method,data)?){Ok(())}else{Err(invalid())}
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    #[test]
    fn buffered_burst_reduces_snapshot_requests_without_losing_a_partial_frame() {
        let mut frame = Vec::new();
        write_frame(&mut frame, &json!({"event":"view-focused"})).unwrap();
        let bytes = frame.repeat(EVENT_BATCH_LIMIT + 2);
        let mut baseline = BufReader::with_capacity(frame.len() * (EVENT_BATCH_LIMIT + 1) + 5, io::Cursor::new(bytes.clone()));
        let mut baseline_snapshots = 0;
        let mut baseline_records = Vec::new();
        let err = publish_changes(|| { baseline_snapshots += 1; Ok(json!({"ok":true})) },
            || next_change(&mut baseline), &mut |record| { baseline_records.push(record.clone()); Ok(()) }).unwrap_err();
        assert_eq!(err.kind(), io::ErrorKind::UnexpectedEof);
        assert_eq!(baseline_snapshots, EVENT_BATCH_LIMIT + 3);
        let mut reader = BufReader::with_capacity(frame.len() * (EVENT_BATCH_LIMIT + 1) + 5, io::Cursor::new(bytes));
        let mut snapshots = 0;
        let mut records = Vec::new();
        let err = publish_changes(|| { snapshots += 1; Ok(json!({"ok":true})) },
            || next_buffered_batch(&mut reader).map(|_| ()), &mut |record| { records.push(record.clone()); Ok(()) }).unwrap_err();
        assert_eq!(records, baseline_records);
        assert_eq!(err.kind(), io::ErrorKind::UnexpectedEof);
        assert_eq!(snapshots, 4);
    }

    #[test]
    fn buffered_frame_validation_and_no_wait_for_partial_payload() {
        let mut frame = Vec::new();
        write_frame(&mut frame, &json!({"event":"view-focused"})).unwrap();
        let mut bytes = frame.clone();
        bytes.extend_from_slice(&frame[..5]);
        let mut reader = BufReader::new(io::Cursor::new(bytes));
        assert_eq!(next_buffered_batch(&mut reader).unwrap(), 1);
        assert_eq!(reader.buffer(), &frame[..5]);
        assert_eq!(next_buffered_batch(&mut reader).unwrap_err().kind(), io::ErrorKind::UnexpectedEof);
        let mut invalid_size = frame.clone();
        invalid_size.extend_from_slice(&0u32.to_le_bytes());
        assert_eq!(next_buffered_batch(&mut BufReader::new(io::Cursor::new(invalid_size))).unwrap_err().kind(), io::ErrorKind::InvalidData);
        write_frame(&mut frame, &json!({})).unwrap();
        assert_eq!(next_buffered_batch(&mut BufReader::new(io::Cursor::new(frame))).unwrap_err().kind(), io::ErrorKind::InvalidData);
    }

    #[test]fn frames_and_limits(){
        let mut bytes=Vec::new();
        let value=json!({"event":"view-focused"});
        write_frame(&mut bytes,&value).unwrap();
        assert_eq!(read_frame(&mut io::Cursor::new(bytes)).unwrap(),value);
        assert!(read_frame(&mut io::Cursor::new(((LIMIT+1)as u32).to_le_bytes())).is_err());
        assert!(read_frame(&mut io::Cursor::new([8,0,0,0,b'{'])).is_err());
    }
    #[test]fn fragmented_frames_and_little_endian_header(){
        struct Fragmented<R>(R);
        impl<R:Read> Read for Fragmented<R>{
            fn read(&mut self,b:&mut[u8])->io::Result<usize>{
                let n=b.len().min(1);self.0.read(&mut b[..n])
            }
        }
        let value=json!({"event":"view-focused","title":"한글"});
        let mut bytes=Vec::new();write_frame(&mut bytes,&value).unwrap();
        assert_eq!(u32::from_le_bytes(bytes[..4].try_into().unwrap()) as usize,bytes.len()-4);
        assert_eq!(read_frame(&mut Fragmented(io::Cursor::new(bytes))).unwrap(),value);
    }
    #[test]fn snapshot_filters_shell_and_advertises_available_actions(){
        let views=json!([{"id":9,"role":"toplevel","mapped":true,"app-id":"Firefox.desktop","title":"Browser","output-id":1},
            {"id":10,"role":"desktop-environment","mapped":true},{"id":11,"role":"toplevel","mapped":false}]);
        let outputs=json!([{"id":1,"name":"DP-1"}]);
        let v=normalize(&views,&outputs,&json!({"info":{"id":9}}),&json!({"methods":["window-rules/focus-view"]})).unwrap();
        assert_eq!(v["windows"],json!([{"id":"wayfire:9","appId":"Firefox","title":"Browser","output":"DP-1","workspace":null,"active":true}]));
        assert_eq!(v["capabilities"],json!(["window-list","active-window","output-list","window-focus"]));
        assert!(normalize(&json!([views[0],views[0]]),&outputs,&json!({"info":null}),&json!({"methods":[]})).is_err());
        assert!(normalize(&views,&outputs,&json!({"info":null}),&json!([])).is_err());
    }
    #[test]fn typed_window_actions(){
        assert_eq!(action("close","wayfire:9",None).unwrap(),("window-rules/close-view",json!({"id":9})));
        assert_eq!(action("activate","wayfire:9",None).unwrap().0,"window-rules/focus-view");
        assert_eq!(action("minimize","wayfire:9",None).unwrap(),("wm-actions/set-minimized",json!({"id":9,"state":true})));
        assert_eq!(action("restore","wayfire:9",None).unwrap(),("wm-actions/set-minimized",json!({"id":9,"state":false})));
        assert_eq!(action("snap-left","wayfire:9",None).unwrap(),("grid/slot_l",json!({"id":9})));
        assert_eq!(action("snap-right","wayfire:9",None).unwrap(),("grid/slot_r",json!({"id":9})));
        assert_eq!(action("unfullscreen","wayfire:9",None).unwrap(),("wm-actions/set-fullscreen",json!({"id":9,"state":false})));
        assert!(action("close","wayfire:9;exec",None).is_err());
        assert!(action("close","niri:9",None).is_err());
    }
    #[test]fn mock_socket_snapshot_uses_upstream_method_envelope(){
        use std::{os::unix::net::UnixListener,thread};
        let dir=std::env::temp_dir().join(format!("mm-wayfire-snapshot-{}",std::process::id()));
        std::fs::create_dir(&dir).unwrap();
        struct Cleanup(PathBuf);
        impl Drop for Cleanup{fn drop(&mut self){let _=std::fs::remove_dir_all(&self.0);}}
        let _cleanup=Cleanup(dir.clone());let path=dir.join("ipc");let listener=UnixListener::bind(&path).unwrap();
        let worker=thread::spawn(move||{
            let(mut s,_)=listener.accept().unwrap();
            s.set_read_timeout(Some(TIMEOUT)).unwrap();
            for (method,response) in [
                ("list-methods",json!({"methods":["window-rules/focus-view","window-rules/close-view","wm-actions/set-minimized"]})),
                ("window-rules/list-views",json!([{"id":9,"role":"toplevel","mapped":true,"app-id":"Browser","output-id":1,"minimized":false,"fullscreen":true,"tiled-edges":15}])),
                ("window-rules/list-outputs",json!([{"id":1,"name":"DP-1"}])),
                ("window-rules/get-focused-view",json!({"result":"ok","info":{"id":9}})),
            ]{
                assert_eq!(read_frame(&mut s).unwrap(),json!({"method":method,"data":{}}));
                write_frame(&mut s,&response).unwrap();
            }
        });
        let b=WayfireBackend::new(path).unwrap();
        let v=b.snapshot().unwrap();worker.join().unwrap();
        assert_eq!(v["windows"][0]["fullscreen"],true);
        assert_eq!(v["windows"][0]["maximized"],true);
        assert_eq!(v["windows"][0]["active"],true);
        assert_eq!(v["outputs"],json!(["DP-1"]));
        assert!(v["capabilities"].as_array().unwrap().contains(&json!("window-minimize")));
    }
    #[test]fn mock_socket_event_and_dispatch(){
        use std::{os::unix::net::UnixListener,thread};
        let dir=std::env::temp_dir().join(format!("mm-wayfire-{}",std::process::id()));
        std::fs::create_dir(&dir).unwrap();
        struct Cleanup(PathBuf);
        impl Drop for Cleanup{fn drop(&mut self){let _=std::fs::remove_dir_all(&self.0);}}
        let _cleanup=Cleanup(dir.clone());let path=dir.join("ipc");let listener=UnixListener::bind(&path).unwrap();
        let worker=thread::spawn(move||{
            let(mut s,_)=listener.accept().unwrap();
            assert_eq!(read_frame(&mut s).unwrap()["method"],"window-rules/events/watch");
            write_frame(&mut s,&json!({"result":"ok"})).unwrap();
            write_frame(&mut s,&json!({"event":"view-geometry-changed"})).unwrap();
            write_frame(&mut s,&json!({"event":"view-focused"})).unwrap();
            let(mut a,_)=listener.accept().unwrap();
            assert_eq!(read_frame(&mut a).unwrap(),json!({"method":"window-rules/close-view","data":{"id":9}}));
            write_frame(&mut a,&json!({"result":"ok"})).unwrap();
        });
        let b=WayfireBackend::new(path).unwrap();let mut events=b.subscribe().unwrap();
        b.next_change(events.as_mut()).unwrap();b.dispatch("close","wayfire:9",None).unwrap();worker.join().unwrap();
    }
}
