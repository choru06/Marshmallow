// SPDX-License-Identifier: GPL-3.0-or-later
//! Bounded overview pages over the live stack, not a screenshot or window cache.
use std::{collections::{BTreeSet,HashMap},hash::{Hash,Hasher},time::{Duration,Instant}};
use smithay::{desktop::Window,utils::{Logical,Rectangle}};
use crate::{group_inventory::quoted,group_session,handlers::group_control::{epoch,error},shell::title_and_app_id,state::State,wm::{snap_groups::{Group,Groups},stack::WORKSPACE_COUNT}};
const PAGE:usize=8;
type Rect=Rectangle<i32,Logical>;

fn marker<T:Hash>(value:&T)->String {
    let mut h=std::collections::hash_map::DefaultHasher::new();
    value.hash(&mut h);
    format!("{:016x}",h.finish())
}

pub(crate) struct GroupObservation {
    pub(crate) marker:String,
    pub(crate) visible:bool,
}

// A query borrows a single immutable state. Keep raw membership separate
// from complete foreign identities: an incomplete group is not ungrouped.
pub(crate) struct QueryGroups<'a,T> {
    index:HashMap<&'a T,usize>,
    observations:Vec<(&'a Group<T>,Option<GroupObservation>)>,
}
impl<'a,T:Clone+Eq+Hash> QueryGroups<'a,T> {
    fn from_groups(groups:&'a Groups<T>,mut identifier:impl FnMut(&T)->Option<String>,
        mut minimized:impl FnMut(&T)->bool)->Self {
        let mut result=Self{index:HashMap::new(),observations:Vec::new()};
        for group in groups.iter() {
            let index=result.observations.len();
            let observation=observe_group(group,&mut identifier,&mut minimized);
            result.observations.push((group,observation));
            for member in &group.members {
                result.index.entry(member).or_insert(index);
            }
        }
        result
    }
    pub(crate) fn group(&self,member:&T)->Option<&'a Group<T>> {
        self.index.get(member).map(|&i|self.observations[i].0)
    }
    pub(crate) fn observation(&self,member:&T)->Option<&GroupObservation> {
        self.index.get(member).and_then(|&i|self.observations[i].1.as_ref())
    }
}
impl<'a> QueryGroups<'a,Window> {
    pub(crate) fn new(state:&'a State)->Self {
        let hidden:HashMap<_,_>=if state.snap_groups.iter().len()==0 { HashMap::new() }
            else { state.stack.overview_entries().map(|(w,_,hidden)|(w,hidden)).collect() };
        Self::from_groups(&state.snap_groups,State::foreign_identifier,|w|hidden.get(w).copied().unwrap_or(false))
    }
    pub(crate) fn window_id(&self,window:&Window,workspace:u8,hidden:bool,title:&str,app:&str)->Option<String> {
        Some(marker(&(State::foreign_identifier(window)?,workspace,hidden,
            self.observation(window).map(|g|g.marker.as_str()),(title,app))))
    }
}

fn observe_group<T>(group:&Group<T>,mut identifier:impl FnMut(&T)->Option<String>,
    mut minimized:impl FnMut(&T)->bool)->Option<GroupObservation> {
    let mut members=group.members.iter().map(|w| {
        Some((identifier(w)?,minimized(w)))
    }).collect::<Option<Vec<_>>>()?;
    let visible=members.iter().any(|(_,hidden)| !hidden);
    members.sort();
    Some(GroupObservation { marker:marker(&(group.workspace,members)),visible })
}

#[cfg_attr(not(test), allow(dead_code))]
pub(crate) fn group_marker(state:&State,window:&Window)->Option<String> {
    observe_group(state.snap_groups.group_of(window)?,State::foreign_identifier,
        |w|state.stack.is_minimized(w)).map(|group|group.marker)
}

// Index only complete group observations for this synchronous inventory.
// The index borrows group membership and never outlives the immutable state.
fn group_inventory<'a,T:Clone+Eq+Hash>(groups:&'a Groups<T>,
    mut identifier:impl FnMut(&T)->Option<String>,mut minimized:impl FnMut(&T)->bool)
    ->(HashMap<&'a T,usize>,Vec<GroupObservation>) {
    let mut index=HashMap::new();
    let mut observations=Vec::new();
    for group in groups.iter() {
        let Some(observation)=observe_group(group,&mut identifier,&mut minimized) else { continue; };
        let next=observations.len();
        observations.push(observation);
        for member in &group.members { index.insert(member,next); }
    }
    (index,observations)
}

#[cfg_attr(not(test), allow(dead_code))]
pub(crate) fn window_marker(state:&State,window:&Window)->Option<String> {
    Some(marker(&(State::foreign_identifier(window)?,state.stack.workspace_of(window)?,
        state.stack.is_minimized(window),group_marker(state,window),title_and_app_id(window))))
}

// Resolve the opaque target from a single immutable stack/group observation.
// No persistent index: markers must be recomputed after any client or group
// change. A collision remains ambiguous even if the first row already matches.
fn unique_match<T>(mut matches:impl Iterator<Item=T>)->Option<T> {
    let first=matches.next()?;
    matches.next().is_none().then_some(first)
}

fn resolve_window_marker(state:&State,workspace:u8,target:&str)->Option<Window> {
    let minimized:HashMap<_,_>=if state.snap_groups.iter().len()==0 { HashMap::new() }
        else { state.stack.overview_entries().map(|(w,_,hidden)|(w,hidden)).collect() };
    let (group_index,observations)=group_inventory(&state.snap_groups,State::foreign_identifier,
        |w|minimized.get(w).copied().unwrap_or(false));
    let matches=state.stack.overview_entries().filter_map(|(window,number,is_hidden)| {
        if number!=workspace { return None; }
        let id=State::foreign_identifier(window)?;
        let group=group_index.get(window).map(|&index|observations[index].marker.as_str());
        let (title,app)=title_and_app_id(window);
        (marker(&(id,number,is_hidden,group,(&title,&app)))==target).then_some(window)
    });
    unique_match(matches).cloned()
}

/// Clip offscreen rectangles and normalize against the current usable area.
/// Unknown or completely offscreen locations have no preview tile.
fn normalized(rect:Rect,area:Rect)->Option<[i64;4]> {
    let axis=|start:i32,size:i32,origin:i32,extent:i32| {
        if size<=0||extent<=0 { return None; }
        let x=i64::from(start)-i64::from(origin);
        let n=i64::from(extent);
        let a=x.clamp(0,n)*10000/n;
        let b=(x+i64::from(size)).clamp(0,n)*10000/n;
        (a<b).then_some((a,b))
    };
    let (l,r)=axis(rect.loc.x,rect.size.w,area.loc.x,area.size.w)?;
    let (t,b)=axis(rect.loc.y,rect.size.h,area.loc.y,area.size.h)?;
    Some([l,t,r,b])
}

pub(crate) fn page_range(total:usize,page:u32)->(usize,usize,usize) {
    let pages=total.div_ceil(PAGE).max(1);
    let index=(page as usize).min(pages-1);
    (index,index*PAGE,((index+1)*PAGE).min(total))
}

pub(crate) fn label(value:&str,max:usize)->String {
    value.chars().take(max).map(|c|if c.is_control()||matches!(c,'\u{061c}'|'\u{200e}'|'\u{200f}'|'\u{202a}'..='\u{202e}'|'\u{2066}'..='\u{2069}') {'\u{fffd}'}else{c}).collect()
}

pub fn inventory(state:&State,workspace:u32,page:u32)->String {
    if !state.group_control_safe() { return error("busy"); }
    let active=state.stack.active_workspace();
    let selected=if workspace==0 { active } else if (1..=u32::from(WORKSPACE_COUNT)).contains(&workspace) { workspace as u8 } else { return error("invalid-workspace"); };
    let mut counts=[0usize;WORKSPACE_COUNT as usize];
    let mut hidden=[0usize;WORKSPACE_COUNT as usize];
    let mut selected_windows=Vec::new();
    // No hash table for the common ungrouped desktop. Group members use the
    // same minimized observation as the stack entries (unknown => false,
    // matching Stack::is_minimized).
    let minimized:HashMap<_,_>=if state.snap_groups.iter().len()==0 { HashMap::new() }
        else { state.stack.overview_entries().map(|(w,_,hidden)|(w,hidden)).collect() };
    let (group_index,observations)=group_inventory(&state.snap_groups,State::foreign_identifier,
        |w|minimized.get(w).copied().unwrap_or(false));
    let observation=|window:&Window|group_index.get(window).map(|&index|&observations[index]);
    let mut groups:[BTreeSet<&str>;WORKSPACE_COUNT as usize]=std::array::from_fn(|_|BTreeSet::new());
    for (window,number,is_hidden) in state.stack.overview_entries() {
        let index=usize::from(number-1);
        counts[index]+=1;
        hidden[index]+=usize::from(is_hidden as u8);
        if let Some(group)=observation(window) { groups[index].insert(group.marker.as_str()); }
        if number==selected { selected_windows.push((window,is_hidden)); }
    }
    // Topmost first; page changes do not mutate the stack.
    selected_windows.reverse();
    let total=selected_windows.len();
    let (page,start,end)=page_range(total,page);
    let area=state.usable_area();
    let rows:Vec<_>=selected_windows[start..end].iter().map(|&(window,is_hidden)| {
        let (title,app)=title_and_app_id(window);
        let bounds=state.overview_geometry(window).and_then(|r|normalized(r,area))
            .map_or("null".into(),|[l,t,r,b]|format!("[{l},{t},{r},{b}]"));
        let group=observation(window);
        let group_visible=group.is_some_and(|g|g.visible);
        // Hash the identical tuple as window_marker; references hash their
        // referents. Mutation requests still recompute the live marker.
        let id=State::foreign_identifier(window).map(|id|
            marker(&(id,selected,is_hidden,group.map(|g|g.marker.as_str()),(&title,&app))))
            .unwrap_or_default();
        format!("{{\"id\":{},\"title\":{},\"app\":{},\"hidden\":{},\"group\":{},\"groupVisible\":{},\"bounds\":{bounds}}}",
            quoted(&id),quoted(&label(&title,80)),quoted(&label(&app,64)),
            is_hidden,quoted(group.map_or("",|g|g.marker.as_str())),group_visible)
    }).collect();
    let workspaces:Vec<_>=(1..=WORKSPACE_COUNT).map(|n| {
        let i=usize::from(n-1);
        format!("{{\"number\":{n},\"windows\":{},\"hidden\":{},\"groups\":{}}}",counts[i],hidden[i],groups[i].len())
    }).collect();
    let mut profiles=Vec::new();
    for name in std::iter::once(None).chain(state.config.snap_group_profiles.iter().map(|name|Some(name.as_str()))) {
        if let Some(path)=state.session_path(name) {
            if group_session::load(&path).is_ok_and(|snapshot|snapshot.workspace==selected) {
                profiles.push(quoted(name.unwrap_or("")));
            }
        }
    }
    format!("{{\"ok\":true,\"epoch\":{},\"canRelocate\":true,\"canSearch\":true,\"active\":{active},\"selected\":{selected},\"page\":{page},\"total\":{total},\"workspaces\":[{}],\"windows\":[{}],\"profiles\":[{}]}}",
        quoted(epoch()),workspaces.join(","),rows.join(","),profiles.join(","))
}

pub fn navigate(state:&mut State,operation:&str,source:u32,destination:u32,target:&str,expected_epoch:&str)->String {
    if expected_epoch!=epoch() { return error("stale-session"); }
    if !state.group_control_safe() { return error("busy"); }
    if source!=u32::from(state.stack.active_workspace()) { return error("stale-workspace"); }
    if !(1..=u32::from(WORKSPACE_COUNT)).contains(&destination) { return error("invalid-workspace"); }
    let dest=destination as u8;
    if !matches!(operation,"workspace"|"window"|"group") { return error("invalid-request"); }
    if state.auto_restore.is_some() { return error("auto-in-progress"); }
    let now=Instant::now();
    if state.last_group_control.is_some_and(|last|now.saturating_duration_since(last)<Duration::from_millis(250)) { return error("rate-limited"); }
    if operation=="workspace" {
        if !target.is_empty() { return error("invalid-request"); }
        if dest!=state.stack.active_workspace()&&!state.switch_workspace(dest) { return error("busy"); }
    } else {
        if target.len()!=16||!target.bytes().all(|b|b.is_ascii_hexdigit()) { return error("invalid-request"); }
        let Some(window)=resolve_window_marker(state,dest,target) else { return error("stale-target"); };
        if operation=="group" {
            if !state.overview_activate_group(&window,dest) { return error("stale-target"); }
        } else {
            state.activate_window(&window);
        }
    }
    state.last_group_control=Some(now);
    format!("{{\"ok\":true,\"operation\":{},\"workspace\":{}}}",quoted(operation),state.stack.active_workspace())
}

fn valid_move(operation:&str,origin:u32,destination:u32,target:&str)->bool {
    matches!(operation,"window"|"group")
        && (1..=u32::from(WORKSPACE_COUNT)).contains(&origin)
        && (1..=u32::from(WORKSPACE_COUNT)).contains(&destination)
        && origin!=destination && target.len()==16 && target.bytes().all(|b|b.is_ascii_hexdigit())
}

pub fn relocate(state:&mut State,operation:&str,active:u32,origin:u32,destination:u32,target:&str,expected_epoch:&str)->String {
    if expected_epoch!=epoch() { return error("stale-session"); }
    if !state.group_control_safe() { return error("busy"); }
    if active!=u32::from(state.stack.active_workspace()) { return error("stale-workspace"); }
    if !valid_move(operation,origin,destination,target) { return error("invalid-request"); }
    if state.auto_restore.is_some() { return error("auto-in-progress"); }
    let now=Instant::now();
    if state.last_group_control.is_some_and(|last|now.saturating_duration_since(last)<Duration::from_millis(250)) { return error("rate-limited"); }
    let Some(window)=resolve_window_marker(state,origin as u8,target) else { return error("stale-target"); };
    let moved=if operation=="group" {
        state.overview_move_group(&window,origin as u8,destination as u8)
    } else {
        state.move_window_to_workspace(&window,destination as u8)
    };
    if !moved { return error("stale-target"); }
    state.last_group_control=Some(now);
    format!("{{\"ok\":true,\"operation\":{},\"workspace\":{},\"destination\":{destination}}}",quoted(operation),state.stack.active_workspace())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn r(x:i32,y:i32,w:i32,h:i32)->Rect { Rect::new((x,y).into(),(w,h).into()) }
    #[test]
    fn query_group_index_preserves_incomplete_membership_and_observes_once() {
        let mut groups=Groups::default();
        for g in 0..32 {
            assert!(groups.create((g%9+1) as u8,(g*32..(g+1)*32).collect::<Vec<i32>>()));
        }
        let mut ids=0;
        let mut hidden_reads=0;
        let indexed=QueryGroups::from_groups(&groups,|w|{ids+=1;(*w!=1023).then(||format!("window-{w}"))},
            |w|{hidden_reads+=1;w%5==0});
        assert_eq!((ids,hidden_reads),(1024,1023));
        for w in 0..1026 {
            assert_eq!(indexed.group(&w).map(|g|g.workspace),groups.group_of(&w).map(|g|g.workspace));
            let expected=groups.group_of(&w).and_then(|g|observe_group(g,
                |w|(*w!=1023).then(||format!("window-{w}")),|w|w%5==0));
            assert_eq!(indexed.observation(&w).map(|g|(&g.marker,g.visible)),expected.as_ref().map(|g|(&g.marker,g.visible)));
        }
        assert!(indexed.group(&1023).is_some());
        assert!(indexed.observation(&1023).is_none());
        assert!(indexed.group(&1024).is_none());
    }

    #[test]
    fn inventory_group_observations_match_original_markers_once_per_member() {
        let mut groups=Groups::default();
        for g in 0..32 {
            assert!(groups.create((g%9+1) as u8,(g*32..(g+1)*32).collect::<Vec<i32>>()));
        }
        let mut ids=0;
        let mut states=0;
        let (index,observed)=group_inventory(&groups,|w|{ids+=1;Some(format!("window-{w}"))},
            |w|{states+=1;w%5==0});
        assert_eq!((ids,states),(1024,1024));
        assert_eq!(observed.len(),32);
        for w in 0..1024 {
            let group=groups.group_of(&w).unwrap();
            let mut members=group.members.iter().map(|w|(format!("window-{w}"),w%5==0)).collect::<Vec<_>>();
            members.sort();
            let info=&observed[index[&w]];
            assert_eq!(info.marker,marker(&(group.workspace,members)));
            assert_eq!(info.visible,group.members.iter().any(|w|w%5!=0));
            let id=format!("window-{w}");
            let title=format!("title-{w}");
            let app="app".to_owned();
            assert_eq!(marker(&(id.clone(),group.workspace,w%5==0,Some(info.marker.clone()),(title.clone(),app.clone()))),
                marker(&(id,group.workspace,w%5==0,Some(info.marker.as_str()),(&title,&app))));
        }
        let (index,observed)=group_inventory(&groups,|w|(*w!=0).then(||format!("window-{w}")),|_|true);
        assert_eq!(observed.len(),31);
        assert!(observed.iter().all(|g|!g.visible));
        assert!((0..32).all(|w|!index.contains_key(&w)));
        assert_eq!(index.len(),992);
    }

    #[test]
    fn inventory_markers_match_live_wayland_windows_after_group_state_changes() {
        use crate::test_support::TestServer;
        let mut server=TestServer::new();
        let mut client=server.connect();
        let first=server.window(&mut client,160,120);
        let second=server.window(&mut client,180,140);
        assert!(server.state.snap_groups.create(1,vec![first.window.clone(),second.window.clone()]));
        let check=|state:&State,visible:bool,hidden:usize| {
            let reply=inventory(state,1,0);
            assert!(reply.contains(&format!("{{\"number\":1,\"windows\":2,\"hidden\":{hidden},\"groups\":1}}")));
            let group=group_marker(state,&first.window).unwrap();
            for window in [&first.window,&second.window] {
                let id=window_marker(state,window).unwrap();
                assert!(reply.contains(&format!("\"id\":{}",quoted(&id))));
            }
            assert_eq!(reply.matches(&format!("\"group\":{},\"groupVisible\":{visible}",quoted(&group))).count(),2);
        };
        check(&server.state,true,0);
        assert!(server.state.stack.minimize(&first.window));
        check(&server.state,true,1);
        assert!(server.state.stack.minimize(&second.window));
        check(&server.state,false,2);
        assert!(server.state.stack.restore(&first.window));
        check(&server.state,true,1);
    }

    #[test]
    fn geometry_is_clipped_with_negative_origins() {
        let area=r(-100,40,1000,800);
        assert_eq!(normalized(r(-200,40,600,400),area),Some([0,0,5000,5000]));
        assert_eq!(normalized(r(900,40,100,100),area),None);
        assert_eq!(normalized(r(-100,40,1000,800),area),Some([0,0,10000,10000]));
        assert_eq!(normalized(r(0,0,0,100),area),None);
    }
    #[test]
    fn relocation_requires_distinct_valid_workspaces_and_exact_marker() {
        let id="0123456789abcdef";
        assert!(valid_move("window",1,9,id));
        assert!(valid_move("group",9,1,id));
        for (op,from,to,target) in [("group",1,1,id),("window",0,2,id),("group",1,10,id),("close",1,2,id),("window",1,2,"")] {
            assert!(!valid_move(op,from,to,target));
        }
    }
    #[test]
    fn pages_are_bounded_and_clamp_after_window_removal() {
        assert_eq!(page_range(0,100),(0,0,0));
        assert_eq!(page_range(9,100),(1,8,9));
        assert_eq!(page_range(16,0),(0,0,8));
        assert_eq!(page_range(16,1),(1,8,16));
        assert_eq!(page_range(8,1),(0,0,8));
    }

    #[test]
    fn target_resolution_rejects_collisions_and_preserves_exact_identity() {
        assert_eq!(unique_match([1,2,3].into_iter().filter(|v|*v==2)),Some(2));
        assert_eq!(unique_match([1,2,2].into_iter().filter(|v|*v==2)),None);
        assert_eq!(unique_match([1,2,3].into_iter().filter(|v|*v==4)),None);
        use crate::test_support::TestServer;
        let mut server=TestServer::new();
        let mut client=server.connect();
        let first=server.window(&mut client,160,120);
        let second=server.window(&mut client,180,140);
        let third=server.window(&mut client,200,160);
        let check=|state:&State| {
            for (window,workspace,_) in state.stack.overview_entries() {
                let id=window_marker(state,window).unwrap();
                assert_eq!(resolve_window_marker(state,workspace,&id).as_ref(),Some(window));
                let other=if workspace==1 {2} else {1};
                assert!(resolve_window_marker(state,other,&id).is_none());
            }
            assert!(resolve_window_marker(state,1,"not-a-marker").is_none());
        };
        check(&server.state);
        let ungrouped=window_marker(&server.state,&first.window).unwrap();
        assert!(server.state.snap_groups.create(1,vec![first.window.clone(),second.window.clone()]));
        assert!(resolve_window_marker(&server.state,1,&ungrouped).is_none());
        check(&server.state);
        let grouped=window_marker(&server.state,&second.window).unwrap();
        assert!(server.state.stack.minimize(&first.window));
        assert!(resolve_window_marker(&server.state,1,&grouped).is_none());
        check(&server.state);
        assert!(server.state.stack.restore(&first.window));
        check(&server.state);
        assert!(server.state.stack.move_to_workspace(&third.window,2));
        check(&server.state);
        server.state.snap_groups.dissolve(&first.window);
        check(&server.state);
    }
}
