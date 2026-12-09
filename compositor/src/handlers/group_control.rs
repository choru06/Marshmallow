// SPDX-License-Identifier: GPL-3.0-or-later
//! Opt-in, one-shot profile control; no caller-supplied argv.
use std::{sync::atomic::{AtomicBool,Ordering},time::{Duration,Instant}};
use smithay::reexports::wayland_server::{Client,DataInit,Dispatch,DisplayHandle,GlobalDispatch,New};
use crate::{group_auto_restore::{Job,Observation,RestoreClock},group_inventory::{quoted,read_snapshot},group_session,state::{ClientState,State}};
mod protocol {
    use wayland_server;
    pub mod __interfaces {
        wayland_scanner::generate_interfaces!("../protocols/marshmallow-group-control-v1.xml");
    }
    use self::__interfaces::*;
    wayland_scanner::generate_server_code!("../protocols/marshmallow-group-control-v1.xml");
}
pub use protocol::marshmallow_group_control_v1::MarshmallowGroupControlV1 as Manager;
use protocol::marshmallow_group_control_v1::Request;

pub(crate) fn error(code:&str)->String { format!("{{\"ok\":false,\"error\":{}}}",quoted(code)) }
fn permitted(state:&State,client:&Client)->bool {
    state.config.snap_group_control && state.config.snap_group_session && state.group_session_path.is_some()
        && client.get_data::<ClientState>().is_some_and(|data|data.security_context.is_none())
}
/// Per-process freshness marker, not a client authentication token.
pub(crate) fn epoch()->&'static str {
    use std::{hash::{Hash,Hasher},sync::OnceLock,time::SystemTime};
    static EPOCH:OnceLock<String>=OnceLock::new();
    EPOCH.get_or_init(|| {
        let mut hash=std::collections::hash_map::DefaultHasher::new();
        std::process::id().hash(&mut hash);
        SystemTime::now().hash(&mut hash);
        format!("{:016x}",hash.finish())
    })
}
fn marker(value:&str)->bool {
    value.len()==16 && value.bytes().all(|b|b.is_ascii_hexdigit())
}
fn name(value:&str)->Option<Option<&str>> {
    if value.is_empty() { Some(None) } else { group_session::valid_profile_name(value).then_some(Some(value)) }
}
fn inspect(state:&State,profile:&str)->String {
    if !state.group_control_safe() { return error("busy"); }
    let Some(name)=name(profile) else { return error("invalid-profile"); };
    let Some(path)=state.session_path(name) else { return error("unknown-profile"); };
    let (status,snapshot)=read_snapshot(&path);
    let revision=snapshot.as_ref().map_or_else(||status.to_owned(),group_session::revision);
    let workspace=state.stack.active_workspace();
    let (target,summary,count)=state.group_control_target().map_or((String::new(),String::new(),0),|(token,snapshot)| {
        // Bound the reply even for many long app IDs.
        let summary=snapshot.members.iter().take(3).map(|m|m.app_id.chars().take(48).collect::<String>())
            .collect::<Vec<_>>().join(" / ");
        (token,summary,snapshot.members.len())
    });
    format!("{{\"ok\":true,\"profile\":{},\"workspace\":{workspace},\"target\":{},\"summary\":{},\"count\":{count},\"revision\":{},\"canLaunch\":{},\"epoch\":{}}}",
        quoted(profile),quoted(&target),quoted(&summary),quoted(&revision),name.is_some_and(|n|state.config.snap_group_launch.contains_key(n)),quoted(epoch()))
}
fn execute(state:&mut State,operation:&str,profile:&str,workspace:u32,target:&str,revision:&str,expected_epoch:&str)->String {
    if matches!(operation,"auto-poll"|"auto-cancel") {
        return advance(state,operation,profile,workspace,target,revision,expected_epoch);
    }
    if !state.group_control_safe() { return error("busy"); }
    if !matches!(operation,"save"|"launch"|"restore"|"auto-start") || !(1..=9).contains(&workspace)
        || !(marker(revision)||revision=="missing") || (operation=="save"&&!marker(target)) {
        return error("invalid-request");
    }
    if expected_epoch!=epoch() { return error("stale-session"); }
    if workspace!=u32::from(state.stack.active_workspace()) { return error("stale-workspace"); }
    let Some(name)=name(profile) else { return error("invalid-profile"); };
    let Some(path)=state.session_path(name) else { return error("unknown-profile"); };
    let now=Instant::now();
    if state.auto_restore.as_ref().is_some_and(|job| !job.expired(RestoreClock::now())) {
        return error("auto-in-progress");
    }
    state.auto_restore=None;
    if state.last_group_control.is_some_and(|last|now.saturating_duration_since(last)<Duration::from_millis(250)) {
        return error("rate-limited");
    }
    state.last_group_control=Some(now);
    let (status,snapshot)=read_snapshot(&path);
    let current=snapshot.as_ref().map_or_else(||status.to_owned(),group_session::revision);
    if current!=revision { return error("stale-profile"); }
    if operation=="auto-start" {
        let (Some(name),Some(snapshot))=(name,snapshot) else { return error("missing-profile"); };
        let (ready,_)=match state.auto_restore_readiness(&snapshot) { Ok(value)=>value,Err(code)=>return error(code) };
        let count=match state.control_launch_group(name,snapshot.clone()) { Ok(value)=>value,Err(code)=>return error(code) };
        let job=Job::new(name,snapshot,revision,count,RestoreClock::now());
        let reply=progress(&job,ready,"waiting");
        state.auto_restore=Some(job);
        return reply;
    }
    let result=match operation {
        "save"=>state.control_save_group(&path,target),
        "restore"=>match snapshot { Some(snapshot)=>state.control_restore_group(snapshot,true),None=>Err("missing-profile") },
        "launch"=>match (name,snapshot) {
            (Some(name),Some(snapshot))=>state.control_launch_group(name,snapshot),
            _=>Err("missing-profile"),
        },
        _=>Err("invalid-request"),
    };
    match result {
        Ok(count)=>format!("{{\"ok\":true,\"operation\":{},\"count\":{count}}}",quoted(operation)),
        Err(code)=>error(code),
    }
}

fn progress(job:&Job,ready:usize,status:&str)->String {
    format!("{{\"ok\":true,\"status\":{},\"job\":{},\"profile\":{},\"ready\":{ready},\"total\":{},\"launched\":{}}}",
        quoted(status),quoted(&job.token),quoted(&job.profile),job.snapshot.members.len(),job.launched)
}

fn advance(state:&mut State,operation:&str,profile:&str,workspace:u32,target:&str,revision:&str,expected_epoch:&str)->String {
    if expected_epoch!=epoch() { return error("stale-session"); }
    let Some(job)=state.auto_restore.as_ref() else { return error("auto-ended"); };
    // A stale or unrelated request cannot cancel someone else's active job.
    if !job.matches(profile,workspace,target,revision) { return error("stale-job"); }
    let Some(mut job)=state.auto_restore.take() else { return error("auto-ended"); };
    if operation=="auto-cancel" { return progress(&job,0,"cancelled"); }
    let now=RestoreClock::now();
    if job.expired(now) { return error("auto-timeout"); }
    if !state.group_control_safe() { return error("busy"); }
    if workspace!=u32::from(state.stack.active_workspace()) { return error("stale-workspace"); }
    if !job.poll_due(now) {
        state.auto_restore=Some(job);
        return error("rate-limited");
    }
    let Some(path)=state.session_path(Some(profile)) else { return error("unknown-profile"); };
    // Exact snapshot comparison, not just the UI's optimistic hash.
    if group_session::load(&path).ok().as_ref()!=Some(&job.snapshot) { return error("stale-profile"); }
    let (ready,ids)=match state.auto_restore_readiness(&job.snapshot) {
        Ok(value)=>value, Err(code)=>return error(code),
    };
    // Loading the profile and checking windows may take time. A request
    // that expired during those reads cannot authorize a restore.
    let observed=RestoreClock::now();
    if job.expired(observed) { return error("auto-timeout"); }
    match job.observe(observed,ids) {
        Observation::Waiting=>{
            let reply=progress(&job,ready,"waiting");
            state.auto_restore=Some(job);
            reply
        }
        Observation::Ready=>match state.control_restore_group(job.snapshot.clone(),true) {
            Ok(count)=>progress(&job,count,"restored"),
            Err(code)=>error(code),
        }
    }
}

impl GlobalDispatch<Manager,()> for State {
    fn bind(_: &mut Self,_:&DisplayHandle,_:&Client,resource:New<Manager>,_:&(),init:&mut DataInit<'_,Self>) {
        init.init(resource,AtomicBool::new(false));
    }
}
impl Dispatch<Manager,AtomicBool> for State {
    fn request(state:&mut Self,client:&Client,resource:&Manager,request:Request,used:&AtomicBool,
        _:&DisplayHandle,_:&mut DataInit<'_,Self>) {
        if matches!(request,Request::Destroy) { return; }
        if used.swap(true,Ordering::Relaxed) { resource.reply(error("used")); return; }
        if !permitted(state,client) { resource.reply(error("denied")); return; }
        let reply=match request {
            Request::Inspect{profile}=>inspect(state,&profile),
            Request::Overview{workspace,page}=>crate::group_overview::inventory(state,workspace,page),
            Request::Search{query,workspace,filter,page}=>crate::window_search::search(state,&query,workspace,&filter,page),
            Request::Catalog{query,kind,page}=>crate::desktop_catalog::catalog(state,&query,&kind,page),
            Request::Navigate{operation,source,destination,target,epoch}=>crate::group_overview::navigate(state,&operation,source,destination,&target,&epoch),
            Request::Relocate{operation,active,origin,destination,target,epoch}=>crate::group_overview::relocate(state,&operation,active,origin,destination,&target,&epoch),
            Request::Execute{operation,profile,workspace,target,revision,epoch}=>execute(state,&operation,&profile,workspace,&target,&revision,&epoch),
            Request::Destroy=>return,
        };
        resource.reply(reply);
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn wire_names_and_markers_are_bounded() {
        assert_eq!(name(""),Some(None));
        assert_eq!(name("creative"),Some(Some("creative")));
        assert_eq!(name("../escape"),None);
        assert!(marker("0123456789abcdef"));
        assert!(!marker("missing"));
        assert!(!marker("0123456789abcdef0"));
    }
}
