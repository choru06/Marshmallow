// SPDX-License-Identifier: GPL-3.0-or-later
//! Read-only, paged catalog of running applications, snap groups and spaces.
use std::collections::BTreeMap;
use smithay::desktop::Window;
use crate::{group_inventory::quoted,group_overview::{group_marker,label,page_range,window_marker},
    group_session,handlers::group_control::{epoch,error},shell::title_and_app_id,state::State,
    window_search::{self,Field},wm::stack::WORKSPACE_COUNT};

pub fn valid_kind(kind:&str)->bool { matches!(kind,"all"|"apps"|"groups"|"workspaces") }
fn score(tokens:&[String],fields:&[Field])->Option<u32> {
    let mut total=0;
    for token in tokens {
        let best=fields.iter().map(|f|f.score(token)).max().unwrap_or(0);
        if best==0 { return None; }
        total+=best;
    }
    Some(total)
}

#[derive(Clone,Copy,PartialEq,Eq,PartialOrd,Ord)]
enum Kind { Workspace, Group, App }
impl Kind {
    fn name(self)->&'static str { match self { Self::Workspace=>"workspace",Self::Group=>"group",Self::App=>"app" } }
}
struct Entry {
    kind:Kind,key:String,title:String,detail:String,workspace:u8,count:usize,hidden:usize,target:String,score:u32,
}
impl Entry {
    fn json(&self)->String {
        format!("{{\"kind\":{},\"key\":{},\"title\":{},\"detail\":{},\"workspace\":{},\"count\":{},\"hidden\":{},\"target\":{}}}",
            quoted(self.kind.name()),quoted(&self.key),quoted(&self.title),quoted(&self.detail),
            self.workspace,self.count,self.hidden,quoted(&self.target))
    }
}

#[derive(Default)]
struct Bucket<'a> {
    hidden:usize,
    members:Vec<(&'a Window,u8,usize,bool)>,
}
impl<'a> Bucket<'a> {
    fn push(&mut self,window:&'a Window,workspace:u8,z:usize,hidden:bool) {
        self.hidden+=usize::from(hidden as u8);
        self.members.push((window,workspace,z,hidden));
    }
    fn representative(&self,state:&State,visible_only:bool)->Option<(String,u8,String)> {
        let active=state.stack.active_workspace();
        self.members.iter().filter(|(_,_,_,hidden)|!visible_only||!*hidden)
            .filter_map(|(w,ws,z,hidden)|Some(((!*hidden,*ws==active,*z),window_marker(state,w)?,*ws,*w)))
            .max_by_key(|(rank,_,_,_)|*rank).map(|(_,id,ws,w)|(id,ws,label(&title_and_app_id(w).0,80)))
    }
}

pub fn catalog(state:&State,query:&str,kind:&str,page:u32)->String {
    if !state.group_control_safe() { return error("busy"); }
    if !window_search::valid_query(query)||!valid_kind(kind)||page>65535 { return error("invalid-search"); }
    let tokens=window_search::tokens(query);
    let active=state.stack.active_workspace();
    let mut apps:BTreeMap<String,Bucket<'_>>=BTreeMap::new();
    let mut groups:BTreeMap<String,Bucket<'_>>=BTreeMap::new();
    let mut counts=[(0usize,0usize);WORKSPACE_COUNT as usize];
    for (z,(window,workspace,hidden)) in state.stack.overview_entries().enumerate() {
        let count=&mut counts[usize::from(workspace-1)];
        count.0+=1;count.1+=usize::from(hidden as u8);
        if matches!(kind,"all"|"apps") {
            let (_,app)=title_and_app_id(window);
            if group_session::valid_id(&app) { apps.entry(app).or_default().push(window,workspace,z,hidden); }
        }
        if matches!(kind,"all"|"groups") {
            if let Some(id)=group_marker(state,window) { groups.entry(id).or_default().push(window,workspace,z,hidden); }
        }
    }
    let mut rows=Vec::new();
    for (app,bucket) in apps {
        let mut fields=vec![Field::new(&app)];
        for (w,_,_,_) in &bucket.members { fields.push(Field::new(&title_and_app_id(w).0)); }
        let Some(rank)=score(&tokens,&fields) else { continue; };
        let Some((target,workspace,detail))=bucket.representative(state,false) else { continue; };
        rows.push(Entry{kind:Kind::App,key:app.clone(),title:label(&app,80),detail,
            workspace,count:bucket.members.len(),hidden:bucket.hidden,target,score:rank});
    }
    for (id,bucket) in groups {
        if !(2..=32).contains(&bucket.members.len()) { continue; }
        let mut fields=vec![Field::new("스냅 그룹 snap group")];
        let mut names=Vec::new();
        for (window,_,_,_) in &bucket.members {
            let (title,app)=title_and_app_id(window);
            fields.push(Field::new(&title));fields.push(Field::new(&app));
            if names.len()<3 { names.push(label(if app.is_empty(){&title}else{&app},24)); }
        }
        let Some(rank)=score(&tokens,&fields) else { continue; };
        let workspace=bucket.members[0].1;
        let target=bucket.representative(state,true).map_or_else(String::new,|(id,_,_)|id);
        rows.push(Entry{kind:Kind::Group,key:id,title:format!("스냅 그룹 {}",bucket.members.len()),
            detail:names.join(" / "),workspace,count:bucket.members.len(),hidden:bucket.hidden,target,score:rank});
    }
    if matches!(kind,"all"|"workspaces") {
        for number in 1..=WORKSPACE_COUNT {
            let aliases=Field::new(&format!("작업 공간 {number} workspace {number} ws{number}"));
            let digit=Field::new(&number.to_string());
            let Some(rank)=score(&tokens,&[aliases,digit]) else { continue; };
            let (count,hidden)=counts[usize::from(number-1)];
            rows.push(Entry{kind:Kind::Workspace,key:number.to_string(),title:format!("작업 공간 {number}"),
                detail:String::new(),workspace:number,count,hidden,target:String::new(),score:rank});
        }
    }
    rows.sort_unstable_by(|a,b| (b.score,b.workspace==active,b.kind).cmp(&(a.score,a.workspace==active,a.kind))
        .then_with(||a.key.cmp(&b.key)));
    let total=rows.len();
    let (page,start,end)=page_range(total,page);
    let entries:Vec<_>=rows[start..end].iter().map(Entry::json).collect();
    format!("{{\"ok\":true,\"epoch\":{},\"active\":{active},\"query\":{},\"kind\":{},\"page\":{page},\"total\":{total},\"entries\":[{}]}}",
        quoted(epoch()),quoted(query),quoted(kind),entries.join(","))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn catalog_workspace_counts_include_hidden_windows_without_switching() {
        use crate::test_support::TestServer;
        let mut server=TestServer::new();
        let mut client=server.connect();
        let first=server.window(&mut client,160,120);
        let second=server.window(&mut client,180,140);
        assert!(server.state.stack.minimize(&first.window));
        assert!(server.state.move_window_to_workspace(&second.window,2));
        let first_page=catalog(&server.state,"","workspaces",0);
        assert!(first_page.contains("\"workspace\":1,\"count\":1,\"hidden\":1,\"target\":\"\""));
        assert!(first_page.contains("\"workspace\":2,\"count\":1,\"hidden\":0,\"target\":\"\""));
        assert_eq!(server.state.stack.active_workspace(),1);
        assert!(server.state.stack.is_minimized(&first.window));
        assert_eq!(server.state.stack.workspace_of(&second.window),Some(2));
    }

    #[test]
    fn catalog_rank_is_and_across_group_members() {
        let fields=[Field::new("Blender"),Field::new("Krita"),Field::new("블렌더")];
        assert!(score(&window_search::tokens("bldr krita"),&fields).is_some());
        assert!(score(&window_search::tokens("ㅂㄹㄷ"),&fields).is_some());
        assert!(score(&window_search::tokens("krita missing"),&fields).is_none());
        assert_eq!(score(&[],&fields),Some(0));
    }
    #[test]
    fn workspace_aliases_and_categories_are_explicit() {
        let aliases=[Field::new("작업 공간 3 workspace 3 ws3"),Field::new("3")];
        assert!(score(&window_search::tokens("workspace 3"),&aliases).is_some());
        assert!(score(&window_search::tokens("ㅈㅇ ㄱㄱ"),&aliases).is_some());
        assert!(score(&window_search::tokens("workspace 7"),&aliases).is_none());
        for kind in ["all","apps","groups","workspaces"] { assert!(valid_kind(kind)); }
        assert!(!valid_kind("execute"));
    }
}
