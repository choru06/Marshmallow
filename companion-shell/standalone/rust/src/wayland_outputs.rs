// SPDX-License-Identifier: MIT
//! wl_output v4 read-only telemetry. Publish only complete done batches.
use crate::{display_detail,invalid};
use serde_json::{json,Value};
use std::{collections::{BTreeMap,BTreeSet},io};
use wayland_client::{Connection,Dispatch,QueueHandle,WEnum,protocol::{wl_output,wl_registry}};

#[derive(Clone,Default)]
struct Data {
    name: String,
    mode: Option<(u64,u64,f64)>,
    scale: Option<f64>,
    transform: Option<&'static str>,
}

#[derive(Default)]
pub(crate) struct OutputState {
    pending: Data,
    current: Option<Data>,
}
fn transform(raw: u32) -> Option<&'static str> {
    ["normal","90","180","270","flipped","flipped-90","flipped-180","flipped-270"].get(raw as usize).copied()
}
impl OutputState {
    pub(crate) fn event(&mut self,event:wl_output::Event) {
        match event {
            wl_output::Event::Name{name} => self.pending.name=name,
            wl_output::Event::Mode{flags,width,height,refresh} => {
                if let WEnum::Value(flags)=flags {
                    if flags.contains(wl_output::Mode::Current) {
                        self.pending.mode=if width>0 && height>0 && refresh>0 {
                            Some((width as u64,height as u64,refresh as f64 / 1000.0))
                        } else {None};
                    }
                }
            }
            wl_output::Event::Scale{factor} => self.pending.scale=Some(factor as f64),
            wl_output::Event::Geometry{transform:orientation,..} => {
                self.pending.transform=match orientation {WEnum::Value(v)=>transform(v as u32),WEnum::Unknown(_)=>None};
            }
            wl_output::Event::Done => self.current=Some(self.pending.clone()),
            _=>()
        }
    }
    pub(crate) fn name(&self)->Option<&str> {
        self.current.as_ref().map(|data|data.name.as_str()).filter(|name|!name.is_empty())
    }
    pub(crate) fn detail(&self)->Option<Value> {
        let current=self.current.as_ref()?;
        let (width,height,hz)=current.mode?;
        // wl_output scale is an integer buffer scale, not necessarily the
        // compositor's fractional UI scale. Make this distinction explicit.
        let mut row=display_detail(&current.name,width,height,current.scale?,hz,current.transform?).ok()?;
        row["scaleKind"]=serde_json::json!("integer-buffer");
        Some(row)
    }
}
pub(crate) fn details<'a>(outputs:impl Iterator<Item=&'a OutputState>)->Option<Vec<Value>> {
    let mut names=BTreeSet::new();
    let mut rows=Vec::new();
    for output in outputs {
        let row=output.detail()?;
        if !names.insert(row["name"].as_str()?.to_owned()) || rows.len()>=128 {return None;}
        rows.push(row);
    }
    rows.sort_by(|a,b|a["name"].as_str().cmp(&b["name"].as_str()));
    Some(rows)
}
#[derive(Default)]
struct Feed {
    outputs:BTreeMap<u32,(wl_output::WlOutput,OutputState)>,
    legacy:BTreeSet<u32>,
    idle_managers:BTreeSet<u32>,
    idle_notifiers:BTreeSet<u32>,
    seen_v4:bool,
    failed:bool,
}
impl Dispatch<wl_registry::WlRegistry,()> for Feed {
    fn event(s:&mut Self,r:&wl_registry::WlRegistry,event:wl_registry::Event,_:&(),_:&Connection,q:&QueueHandle<Self>) {
        match event {
            wl_registry::Event::Global{name,interface,version} if interface=="wl_output" && version>=4 => {
                if s.outputs.len()>=128 || s.outputs.contains_key(&name) {s.failed=true;return;}
                s.seen_v4=true;
                s.outputs.insert(name,(r.bind::<wl_output::WlOutput,_,_>(name,4,q,name),OutputState::default()));
            }
            wl_registry::Event::Global{name,interface,..} if interface=="wl_output" => {
                if s.legacy.len()>=128 {s.failed=true;return;}
                s.legacy.insert(name);
            }
            wl_registry::Event::Global{name,interface,version} if interface=="zwp_idle_inhibit_manager_v1" && version>=1 => {
                if s.idle_managers.len()>=128 {s.failed=true;return;}
                s.idle_managers.insert(name);
            }
            wl_registry::Event::Global{name,interface,version} if interface=="ext_idle_notifier_v1" && version>=1 => {
                if s.idle_notifiers.len()>=128 {s.failed=true;return;}
                s.idle_notifiers.insert(name);
            }
            wl_registry::Event::GlobalRemove{name} => {
                s.idle_notifiers.remove(&name);
                s.idle_managers.remove(&name);
                s.legacy.remove(&name);
                if let Some((output,_))=s.outputs.remove(&name) {output.release();}
            }
            _=>()
        }
    }
}
impl Dispatch<wl_output::WlOutput,u32> for Feed {
    fn event(s:&mut Self,_:&wl_output::WlOutput,event:wl_output::Event,name:&u32,_:&Connection,_:&QueueHandle<Self>) {
        if let Some((_,output))=s.outputs.get_mut(name){output.event(event);}
    }
}
fn display_record<'a>(outputs:impl Iterator<Item=&'a OutputState>,authoritative:bool)->Value {
    // Before seeing v4, while older outputs coexist, or until every
    // announced v4 output has its initial done, the inventory is incomplete.
    // Never publish a subset (or false empty list) as the live topology.
    // Existing outputs retain their last done batch during later updates.
    let rows=if authoritative {details(outputs)} else {None};
    match rows {
        Some(rows)=>json!({"version":1,"kind":"display","ok":true,"displays":rows}),
        None=>json!({"version":1,"kind":"display","ok":false,"displays":[]})
    }
}
/// Event-driven display service, independent of any privileged window protocol.
/// A separate connection is necessary to keep output telemetry alive even if
/// a window-management adapter disconnects or is denied permission.
pub fn stream_displays(mut emit:impl FnMut(&Value)->io::Result<()>)->io::Result<()> {
    let transport=|error:wayland_client::DispatchError|io::Error::other(error.to_string());
    let connection=Connection::connect_to_env().map_err(|e|io::Error::other(e.to_string()))?;
    let mut queue=connection.new_event_queue::<Feed>();
    let _registry=connection.display().get_registry(&queue.handle(),());
    let mut state=Feed::default();
    queue.roundtrip(&mut state).map_err(transport)?;
    queue.roundtrip(&mut state).map_err(transport)?;
    let mut last=None;
    loop {
        if state.failed{return Err(invalid());}
        let mut next=display_record(state.outputs.values().map(|(_,output)|output),state.seen_v4 && state.legacy.is_empty());
        next["idleInhibitAvailable"]=json!(!state.idle_managers.is_empty());
        next["idleNotifyAvailable"]=json!(!state.idle_notifiers.is_empty());
        if last.as_ref()!=Some(&next) {
            emit(&next)?;
            last=Some(next);
        }
        queue.blocking_dispatch(&mut state).map_err(transport)?;
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn initial_hotplug_batch_must_complete_before_the_inventory_is_authoritative() {
        fn announced(name: &str) -> OutputState {
            let mut output=OutputState::default();
            output.event(wl_output::Event::Name{name:name.into()});
            output.event(wl_output::Event::Scale{factor:1});
            output.pending.transform=transform(0);
            output.event(wl_output::Event::Mode{flags:WEnum::Value(wl_output::Mode::Current),
                width:1920,height:1080,refresh:60000});
            output
        }
        let mut first=announced("DP-1");
        first.event(wl_output::Event::Done);
        let mut next=announced("DP-2");
        // The registry announced DP-2, but its initial properties are not
        // committed. A partial inventory must not hide it as disconnected.
        assert_eq!(display_record([&first,&next].into_iter(),true)["ok"],false);
        next.event(wl_output::Event::Done);
        let ready=display_record([&first,&next].into_iter(),true);
        assert_eq!(ready["ok"],true);
        assert_eq!(ready["displays"].as_array().unwrap().len(),2);
        assert_eq!(ready["displays"][1]["name"],"DP-2");
        // Later partial property changes do not invalidate a complete
        // inventory: the previously committed state remains authoritative.
        next.event(wl_output::Event::Scale{factor:2});
        assert_eq!(display_record([&first,&next].into_iter(),true),ready);
        next.event(wl_output::Event::Done);
        assert_eq!(display_record([&first,&next].into_iter(),true)["displays"][1]["scale"],2.0);
        // Removing the newly announced output before its first done also
        // recovers the confirmed inventory; no global needs to wait forever.
        let pending=announced("DP-3");
        assert_eq!(display_record([&first,&pending].into_iter(),true)["ok"],false);
        assert_eq!(display_record([&first].into_iter(),true)["ok"],true);
        assert_eq!(display_record(std::iter::empty(),true)["ok"],true);
    }
    #[test]
    fn commits_only_on_done_and_preserves_current_mode() {
        let mut output=OutputState::default();
        output.event(wl_output::Event::Name{name:"DP-1".into()});
        output.event(wl_output::Event::Scale{factor:2});
        output.pending.transform=transform(1);
        output.event(wl_output::Event::Mode{flags:WEnum::Value(wl_output::Mode::Current),width:2560,height:1440,refresh:119880});
        assert!(output.detail().is_none()); assert!(output.name().is_none());
        output.event(wl_output::Event::Done);
        assert_eq!(output.name(),Some("DP-1"));
        let first=output.detail().unwrap();
        assert_eq!(first["refreshHz"],119.88); assert_eq!(first["transform"],"90");
        assert_eq!(first["scaleKind"],"integer-buffer");
        output.event(wl_output::Event::Mode{flags:WEnum::Value(wl_output::Mode::Preferred),width:1920,height:1080,refresh:60000});
        output.event(wl_output::Event::Scale{factor:1});
        assert_eq!(output.detail().unwrap(),first);
        output.event(wl_output::Event::Done);
        assert_eq!(output.detail().unwrap()["scale"],1.0);
        assert_eq!(output.detail().unwrap()["width"],2560);
        assert!(details([&output,&output].into_iter()).is_none());
        let pending=OutputState::default();
        assert_eq!(display_record([&output,&pending].into_iter(),true)["ok"],false);
        assert_eq!(display_record([&pending].into_iter(),true)["ok"],false);
        assert_eq!(display_record([&pending].into_iter(),true)["displays"],json!([]));
        assert_eq!(display_record([&output,&output].into_iter(),true)["ok"],false);
        assert_eq!(display_record(std::iter::empty(),false)["ok"],false);
        assert_eq!(display_record([&output].into_iter(),false)["ok"],false);
        assert_eq!(display_record(std::iter::empty(),true)["ok"],true);
        output.event(wl_output::Event::Mode{flags:WEnum::Value(wl_output::Mode::Current),width:0,height:0,refresh:0});
        output.event(wl_output::Event::Done);
        assert!(output.detail().is_none());
    }
}
