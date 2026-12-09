// SPDX-License-Identifier: GPL-3.0-or-later
//! Read-only, paged catalog of running applications, snap groups and spaces.
use std::{cmp::Ordering,collections::BTreeMap};
use smithay::desktop::Window;
use crate::{group_inventory::quoted,group_overview::{QueryGroups,label,page_range},
    group_session,handlers::group_control::{epoch,error},shell::title_and_app_id,state::State,
    window_search::{self,Field,QueryToken,max_score},wm::stack::WORKSPACE_COUNT};

pub fn valid_kind(kind:&str)->bool { matches!(kind,"all"|"apps"|"groups"|"workspaces") }
fn score(tokens:&[QueryToken],fields:&[Field])->Option<u32> {
    let mut total=0;
    for token in tokens {
        let best=max_score(fields.iter().map(|f|f.score(token)));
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

// Candidates are visited in reverse snapshot order. Once a valid
// representative exists, a lower/equal rank cannot replace it. Resolve
// expensive state markers only for candidates that can actually win.
fn best_ranked<T,K:Ord,R>(ranked:impl IntoIterator<Item=(K,T)>,mut resolve:impl FnMut(T)->Option<R>)->Option<R> {
    let mut best:Option<(K,R)>=None;
    for (rank,item) in ranked {
        if best.as_ref().is_some_and(|(prior,_)| &rank<=prior) { continue; }
        if let Some(value)=resolve(item) { best=Some((rank,value)); }
    }
    best.map(|(_,value)|value)
}

fn entry_order(a:&Entry,b:&Entry,active:u8)->Ordering {
    (b.score,b.workspace==active,b.kind).cmp(&(a.score,a.workspace==active,a.kind))
        .then_with(||a.key.cmp(&b.key))
}

// Preserve the complete count and the same total ordering. Partition at
// the page edges; at most eight entries need a comparison sort.
fn ordered_page(rows:&mut [Entry],page:u32,active:u8)->(usize,usize,usize) {
    let (page,start,end)=page_range(rows.len(),page);
    let compare=|a:&Entry,b:&Entry|entry_order(a,b,active);
    if start>0 { rows.select_nth_unstable_by(start,compare); }
    if end<rows.len() { rows[start..].select_nth_unstable_by(end-start,compare); }
    rows[start..end].sort_unstable_by(compare);
    (page,start,end)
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
    fn representative(&self,active:u8,groups:&QueryGroups<'_,Window>,visible_only:bool)->Option<(String,u8,String)> {
        let ranked=self.members.iter().rev().filter(|(_,_,_,hidden)|!visible_only||!*hidden)
            .map(|(w,ws,z,hidden)|((!*hidden,*ws==active,*z),(*w,*ws,*hidden)));
        best_ranked(ranked,|(w,ws,hidden)|{
            let (title,app)=title_and_app_id(w);
            Some((groups.window_id(w,ws,hidden,&title,&app)?,ws,title))
        }).map(|(id,ws,title)|(id,ws,label(&title,80)))
    }
}

pub fn catalog(state:&State,query:&str,kind:&str,page:u32)->String {
    if !state.group_control_safe() { return error("busy"); }
    if !window_search::valid_query(query)||!valid_kind(kind)||page>65535 { return error("invalid-search"); }
    let tokens=window_search::tokens(query);
    let active=state.stack.active_workspace();
    let observed=if kind=="workspaces" {None} else {Some(QueryGroups::new(state))};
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
            if let Some(group)=observed.as_ref().and_then(|g|g.observation(window)) {
                groups.entry(group.marker.clone()).or_default().push(window,workspace,z,hidden);
            }
        }
    }
    let mut rows=Vec::new();
    for (app,bucket) in apps {
        let rank=if tokens.is_empty() { 0 } else {
            let mut fields=vec![Field::new(&app)];
            for (w,_,_,_) in &bucket.members { fields.push(Field::new(&title_and_app_id(w).0)); }
            let Some(rank)=score(&tokens,&fields) else { continue; };
            rank
        };
        let Some((target,workspace,detail))=bucket.representative(active,observed.as_ref().expect("app query has group observation"),false) else { continue; };
        rows.push(Entry{kind:Kind::App,key:app.clone(),title:label(&app,80),detail,
            workspace,count:bucket.members.len(),hidden:bucket.hidden,target,score:rank});
    }
    for (id,bucket) in groups {
        if !(2..=32).contains(&bucket.members.len()) { continue; }
        let mut fields=Vec::new();
        if !tokens.is_empty() { fields.push(Field::new("스냅 그룹 snap group")); }
        let mut names=Vec::new();
        for (window,_,_,_) in &bucket.members {
            if tokens.is_empty()&&names.len()==3 { break; }
            let (title,app)=title_and_app_id(window);
            if !tokens.is_empty() {
                fields.push(Field::new(&title));fields.push(Field::new(&app));
            }
            if names.len()<3 { names.push(label(if app.is_empty(){&title}else{&app},24)); }
        }
        let Some(rank)=score(&tokens,&fields) else { continue; };
        let workspace=bucket.members[0].1;
        let target=bucket.representative(active,observed.as_ref().expect("group query has group observation"),true).map_or_else(String::new,|(id,_,_)|id);
        rows.push(Entry{kind:Kind::Group,key:id,title:format!("스냅 그룹 {}",bucket.members.len()),
            detail:names.join(" / "),workspace,count:bucket.members.len(),hidden:bucket.hidden,target,score:rank});
    }
    if matches!(kind,"all"|"workspaces") {
        for number in 1..=WORKSPACE_COUNT {
            let rank=if tokens.is_empty() { 0 } else {
                let aliases=Field::new(&format!("작업 공간 {number} workspace {number} ws{number}"));
                let digit=Field::new(&number.to_string());
                let Some(rank)=score(&tokens,&[aliases,digit]) else { continue; };
                rank
            };
            let (count,hidden)=counts[usize::from(number-1)];
            rows.push(Entry{kind:Kind::Workspace,key:number.to_string(),title:format!("작업 공간 {number}"),
                detail:String::new(),workspace:number,count,hidden,target:String::new(),score:rank});
        }
    }
    let total=rows.len();
    let (page,start,end)=ordered_page(&mut rows,page,active);
    let entries:Vec<_>=rows[start..end].iter().map(Entry::json).collect();
    format!("{{\"ok\":true,\"epoch\":{},\"active\":{active},\"query\":{},\"kind\":{},\"page\":{page},\"total\":{total},\"entries\":[{}]}}",
        quoted(epoch()),quoted(query),quoted(kind),entries.join(","))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn representative_skips_dominated_markers_and_falls_back_on_missing_identity() {
        for count in 0usize..=64 {
            for mask in 0usize..16 {
                let entries:Vec<_>=(0..count).map(|z| {
                    let rank=(z%3!=0,z%5==0,z);
                    (rank,z)
                }).collect();
                let valid=|z:usize| (mask & (1<<(z%4)))!=0;
                let expected=entries.iter().copied().filter(|(_,z)|valid(*z))
                    .max_by_key(|(rank,_)|*rank).map(|(_,z)|z);
                let mut calls=0;
                let actual=best_ranked(entries.iter().rev().copied(),|z| {
                    calls+=1;
                    valid(z).then_some(z)
                });
                assert_eq!(actual,expected);
                assert!(calls<=count);
            }
        }
        let mut calls=0;
        let result=best_ranked((0..1000).rev().map(|z|(z,z)),|z| {
            calls+=1;
            Some(z)
        });
        assert_eq!(result,Some(999));
        assert_eq!(calls,1);
    }

    #[test]
    fn catalog_page_partition_matches_full_sort_for_every_page() {
        let make=|n:usize| (0..n).rev().map(|i| Entry {
            kind:[Kind::App,Kind::Group,Kind::Workspace][i%3],
            key:format!("key-{i:04}"), title:String::new(),detail:String::new(),
            workspace:(i%9+1) as u8,count:1,hidden:0,target:String::new(),
            score:(i%7) as u32,
        }).collect::<Vec<_>>();
        for count in 0..=130 {
            for active in [1,5,9] {
                let mut expected=make(count);
                expected.sort_unstable_by(|a,b|entry_order(a,b,active));
                for page in 0..=(count.div_ceil(8)+2) as u32 {
                    let mut actual=make(count);
                    let (p,start,end)=ordered_page(&mut actual,page,active);
                    assert_eq!((p,start,end),page_range(count,page));
                    assert_eq!(actual[start..end].iter().map(Entry::json).collect::<Vec<_>>(),
                        expected[start..end].iter().map(Entry::json).collect::<Vec<_>>());
                }
            }
        }
    }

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
