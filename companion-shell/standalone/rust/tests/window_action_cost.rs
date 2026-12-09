// SPDX-License-Identifier: MIT
//! Real Unix IPC roundtrip counts for ordinary window mutations.
use marshmallow_daemon::{action_reply, WindowBackend, HyprlandBackend, niri::NiriBackend, wayfire::WayfireBackend};
use serde_json::{json, Value};
use std::{io::{self, BufRead, BufReader, Read, Write}, os::unix::net::{UnixListener, UnixStream},
    path::PathBuf, sync::{Arc, atomic::{AtomicBool, AtomicUsize, Ordering}}, thread, time::{Duration, Instant}};

// Force the old full snapshot path through the same action guard and transport.
struct Full<'a>(&'a dyn WindowBackend);
impl WindowBackend for Full<'_> {
    fn name(&self) -> &'static str { self.0.name() }
    fn snapshot(&self) -> io::Result<Value> { self.0.snapshot() }
    fn subscribe(&self) -> io::Result<Box<dyn BufRead>> { self.0.subscribe() }
    fn validate_action(&self, v:&str, id:&str, w:Option<i64>) -> io::Result<()> { self.0.validate_action(v,id,w) }
    fn dispatch(&self, v:&str, id:&str, w:Option<i64>) -> io::Result<()> { self.0.dispatch(v,id,w) }
}

struct Fixture {
    dir: PathBuf,
    stop: Arc<AtomicBool>,
    count: Arc<AtomicUsize>,
    writes: Arc<AtomicUsize>,
    duplicate: Arc<AtomicBool>,
    worker: Option<thread::JoinHandle<()>>,
}
impl Drop for Fixture {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::SeqCst);
        if let Some(worker) = self.worker.take() { let _ = worker.join(); }
        let _ = std::fs::remove_dir_all(&self.dir);
    }
}
impl Fixture {
    fn start(name: &'static str) -> (Self, Box<dyn WindowBackend>) {
        let dir = std::env::temp_dir().join(format!("mm-authority-{}-{name}",std::process::id()));
        std::fs::create_dir(&dir).unwrap();
        let path=dir.join(if name=="hyprland" {".socket.sock"} else {"ipc"});
        let listener=UnixListener::bind(&path).unwrap();
        listener.set_nonblocking(true).unwrap();
        let stop=Arc::new(AtomicBool::new(false));
        let count=Arc::new(AtomicUsize::new(0));
        let writes=Arc::new(AtomicUsize::new(0));
        let duplicate=Arc::new(AtomicBool::new(false));
        let (quit,c,w,d)=(stop.clone(),count.clone(),writes.clone(),duplicate.clone());
        let worker=thread::spawn(move || {
            while !quit.load(Ordering::SeqCst) {
                let (mut s,_)=match listener.accept() {
                    Ok(p)=>p,
                    Err(e) if e.kind()==io::ErrorKind::WouldBlock => {thread::sleep(Duration::from_millis(1));continue;}
                    Err(e)=>panic!("{e}"),
                };
                s.set_read_timeout(Some(Duration::from_secs(3))).unwrap();
                if name=="hyprland" {
                    let mut buf=[0;128];
                    let n=s.read(&mut buf).unwrap();
                    c.fetch_add(1,Ordering::SeqCst);
                    let response=match std::str::from_utf8(&buf[..n]).unwrap() {
                        "j/clients" => rows(name,d.load(Ordering::SeqCst)).to_string(),
                        "j/monitors" => json!([{"id":1,"name":"DP-1"}]).to_string(),
                        "j/activewindow" => json!({}).to_string(),
                        "j/workspaces" => json!([]).to_string(),
                        v if v.starts_with("dispatch closewindow address:") => {w.fetch_add(1,Ordering::SeqCst);"ok".into()},
                        v=>panic!("{v}"),
                    };
                    s.write_all(response.as_bytes()).unwrap();
                } else if name=="niri" {
                    let mut reader=BufReader::new(s);
                    let mut line=String::new();
                    reader.read_line(&mut line).unwrap();
                    let req:Value=serde_json::from_str(&line).unwrap();
                    c.fetch_add(1,Ordering::SeqCst);
                    let response=match req.as_str() {
                        Some("Windows")=>json!({"Windows":rows(name,d.load(Ordering::SeqCst))}),
                        Some("Workspaces")=>json!({"Workspaces":[]}),
                        Some("Outputs")=>json!({"Outputs":{}}),
                        _ if req["Action"]["CloseWindow"].is_object()=>{w.fetch_add(1,Ordering::SeqCst);json!("Handled")},
                        _=>panic!("{req}"),
                    };
                    writeln!(reader.get_mut(),"{}",json!({"Ok":response})).unwrap();
                } else {
                    while let Some(req)=read_frame(&mut s) {
                        c.fetch_add(1,Ordering::SeqCst);
                        let response=match req["method"].as_str().unwrap() {
                            "list-methods"=>json!({"methods":["window-rules/close-view"]}),
                            "window-rules/list-views"=>rows(name,d.load(Ordering::SeqCst)),
                            "window-rules/list-outputs"=>json!([]),
                            "window-rules/get-focused-view"=>json!({"info":null}),
                            "window-rules/close-view"=>{w.fetch_add(1,Ordering::SeqCst);json!({"result":"ok"})},
                            v=>panic!("{v}"),
                        };
                        let data=serde_json::to_vec(&response).unwrap();
                        s.write_all(&(data.len() as u32).to_le_bytes()).unwrap();
                        s.write_all(&data).unwrap();
                    }
                }
            }
        });
        let backend:Box<dyn WindowBackend>=match name {
            "hyprland"=>Box::new(HyprlandBackend::new(dir.clone())),
            "niri"=>Box::new(NiriBackend::new(path).unwrap()),
            _=>Box::new(WayfireBackend::new(path).unwrap()),
        };
        (Self{dir,stop,count,writes,duplicate,worker:Some(worker)},backend)
    }
}
fn read_frame(s:&mut UnixStream)->Option<Value> {
    let mut h=[0;4];
    match s.read_exact(&mut h) {
        Ok(())=>(),
        Err(e) if e.kind()==io::ErrorKind::UnexpectedEof=>return None,
        Err(e)=>panic!("{e}"),
    }
    let len=u32::from_le_bytes(h) as usize;
    assert!(len<=65536);
    let mut buf=vec![0;len];s.read_exact(&mut buf).unwrap();
    Some(serde_json::from_slice(&buf).unwrap())
}
fn id(name:&str,i:u32)->String {
    match name {"hyprland"=>format!("0x{i:x}"),_=>format!("{name}:{i}")}
}
fn rows(name:&str,duplicate:bool)->Value {
    let mut values:Vec<_>=(1..=16).map(|i|match name {
        "hyprland"=>json!({"address":id(name,i),"mapped":true,"class":"Browser.desktop","monitor":1}),
        "niri"=>json!({"id":i,"app_id":"Browser.desktop","is_focused":false}),
        _=>json!({"id":i,"role":"toplevel","mapped":true,"app-id":"Browser.desktop"}),
    }).collect();
    if duplicate {values.push(values[0].clone());}
    json!(values)
}

#[test]
fn close_batch_revalidates_without_topology_queries() {
    for (name, before, after) in [("hyprland",80,32),("niri",64,32),("wayfire",80,48)] {
        let (fixture,backend)=Fixture::start(name);
        let full=Full(backend.as_ref());
        let request=json!({"version":1,"requestId":1,"verb":"close","targets":
            (1..=16).map(|i|json!({"id":id(name,i),"appId":"Browser"})).collect::<Vec<_>>()});
        let mut samples=[Vec::new(),Vec::new()];
        for run in 0..5 {
            for index in if run%2==0 {[0,1]} else {[1,0]} {
                fixture.count.store(0,Ordering::SeqCst);
                fixture.writes.store(0,Ordering::SeqCst);
                let target: &dyn WindowBackend=if index==0 {&full} else {backend.as_ref()};
                let start=Instant::now();
                let reply=action_reply(target,&request);
                samples[index].push(start.elapsed().as_secs_f64()*1000.0);
                assert_eq!(reply["completed"],16,"{name}: {reply}");
                assert_eq!(reply["ok"],true);
                assert_eq!(fixture.writes.load(Ordering::SeqCst),16);
                assert_eq!(fixture.count.load(Ordering::SeqCst),if index==0 {before} else {after});
            }
        }
        println!("{name}: IPC {before}->{after}, samples_ms={samples:?}");
        fixture.duplicate.store(true,Ordering::SeqCst);
        fixture.writes.store(0,Ordering::SeqCst);
        assert_eq!(action_reply(backend.as_ref(),&request)["ok"],false);
        assert_eq!(fixture.writes.load(Ordering::SeqCst),0);
    }
}
