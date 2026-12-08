// SPDX-License-Identifier: GPL-3.0-or-later
//! Ranked search of the current window stack. No disk access or mutations.
use std::collections::HashMap;
use smithay::desktop::Window;
use crate::{group_inventory::quoted,group_overview::{group_marker,label,page_range,window_marker},
    handlers::group_control::{epoch,error},shell::title_and_app_id,state::State,wm::stack::WORKSPACE_COUNT};

const MAX_QUERY:usize=128;
const MAX_TOKENS:usize=8;
const INITIALS:[char;19]=['ㄱ','ㄲ','ㄴ','ㄷ','ㄸ','ㄹ','ㅁ','ㅂ','ㅃ','ㅅ','ㅆ','ㅇ','ㅈ','ㅉ','ㅊ','ㅋ','ㅌ','ㅍ','ㅎ'];

pub fn valid_query(q:&str)->bool {
    q.len()<=MAX_QUERY*4 && q.chars().count()<=MAX_QUERY
        && !q.chars().any(char::is_control) && q.split_whitespace().count()<=MAX_TOKENS
}
pub fn valid_filter(f:&str)->bool { matches!(f,"all"|"visible"|"minimized"|"grouped"|"ungrouped") }
fn eligible(filter:&str,hidden:bool,grouped:bool)->bool {
    match filter {
        "all"=>true,"visible"=>!hidden,"minimized"=>hidden,
        "grouped"=>grouped,"ungrouped"=>!grouped,_=>false,
    }
}
fn initials(s:&str)->String {
    s.chars().filter_map(|c| {
        let u=c as u32;
        if (0xac00..=0xd7a3).contains(&u) {
            Some(INITIALS[((u-0xac00)/588) as usize])
        } else if INITIALS.contains(&c) { Some(c) }
        else if c.is_whitespace() { Some(' ') } else { Some(c) }
    }).collect()
}
fn compact(s:&str)->String { s.chars().filter(|c|c.is_alphanumeric()).collect() }

#[derive(Clone)]
pub(crate) struct Field { text:String, compact:String, initials:String }
impl Field {
    pub(crate) fn new(s:&str)->Self {
        // Bound processing of arbitrary client-supplied titles.
        let text:String=s.chars().take(256).flat_map(char::to_lowercase).collect();
        Self { compact:compact(&text),initials:initials(&text),text }
    }
    pub(crate) fn score(&self,t:&str)->u32 {
        if self.text==t { return 100; }
        if self.text.starts_with(t) { return 85; }
        if self.text.split(|c:char|!c.is_alphanumeric()).any(|word|word==t) { return 75; }
        if self.text.contains(t) { return 65; }
        let folded=compact(t);
        if !folded.is_empty()&&self.compact.contains(&folded) { return 50; }
        if t.chars().all(|c|INITIALS.contains(&c))&&self.initials.contains(t) { return 45; }
        // Abbreviations, not edit-distance guesses. Require at least three
        // ASCII letters/digits and limit skipped characters.
        if t.len()>=3&&t.bytes().all(|b|b.is_ascii_alphanumeric()) {
            for (start,ch) in self.compact.char_indices() {
                if ch as u32!=u32::from(t.as_bytes()[0]) { continue; }
                let mut rest=t.bytes();
                let mut next=rest.next();
                for c in self.compact[start..].chars().take(t.len()+6) {
                    if next.is_some_and(|b|c as u32==u32::from(b)) {
                        next=rest.next();
                        if next.is_none() { return 20; }
                    }
                }
            }
        }
        0
    }
}
struct Fields { title:Field, app:Field }
impl Fields {
    fn new(title:&str,app:&str)->Self { Self{title:Field::new(title),app:Field::new(app)} }
    fn score(&self,t:&str)->u32 { self.title.score(t).max(self.app.score(t)) }
}
pub(crate) fn tokens(q:&str)->Vec<String> {
    q.split_whitespace().map(str::to_lowercase).collect()
}
/// Every token must match. A direct title/app match always outranks the
/// same token matched via a peer in the window's snap group.
fn rank(query:&[String],direct:&Fields,peers:&[Fields])->Option<u32> {
    let mut total=0;
    for token in query {
        let score=direct.score(token);
        let best=if score>0 { 110+score } else {
            peers.iter().map(|p|p.score(token)).max().unwrap_or(0)
        };
        if best==0 { return None; }
        total+=best;
    }
    Some(total)
}

pub fn search(state:&State,query:&str,workspace:u32,filter:&str,page:u32)->String {
    if !state.group_control_safe() { return error("busy"); }
    if !valid_query(query)||!valid_filter(filter)||workspace>u32::from(WORKSPACE_COUNT)||page>65535 {
        return error("invalid-search");
    }
    let query_tokens=tokens(query);
    let active=state.stack.active_workspace();
    let mut hits=Vec::new();
    let mut peer_cache:HashMap<String,Vec<Fields>>=HashMap::new();
    for (z,(window,number)) in state.stack.all_with_workspace().enumerate() {
        if workspace!=0&&u32::from(number)!=workspace { continue; }
        let hidden=state.stack.is_minimized(window);
        let group=state.snap_groups.group_of(window);
        if !eligible(filter,hidden,group.is_some()) { continue; }
        // An incomplete foreign identity must not produce an actionable
        // grouped row with a missing group marker.
        if filter=="grouped"&&group_marker(state,window).is_none() { continue; }
        let (title,app)=title_and_app_id(window);
        let fields=Fields::new(&title,&app);
        let peers=if query_tokens.is_empty() { &[][..] } else if let (Some(group),Some(key))=(group,group_marker(state,window)) {
            peer_cache.entry(key).or_insert_with(|| group.members.iter().map(|member| {
                let (title,app)=title_and_app_id(member);
                Fields::new(&title,&app)
            }).collect()).as_slice()
        } else { &[][..] };
        let Some(score)=rank(&query_tokens,&fields,peers) else { continue; };
        hits.push((score,number==active,!hidden,z,window,number));
    }
    // Score first, then active workspace, non-minimized, topmost. z is
    // unique within a snapshot, so repeated queries have deterministic order.
    hits.sort_unstable_by(|a,b| (b.0,b.1,b.2,b.3).cmp(&(a.0,a.1,a.2,a.3)));
    let total=hits.len();
    let (page,start,end)=page_range(total,page);
    let rows:Vec<_>=hits[start..end].iter().map(|(_,_,_,_,window,number)|row(state,window,*number)).collect();
    format!("{{\"ok\":true,\"epoch\":{},\"active\":{active},\"query\":{},\"scope\":{workspace},\"filter\":{},\"page\":{page},\"total\":{total},\"windows\":[{}]}}",
        quoted(epoch()),quoted(query),quoted(filter),rows.join(","))
}
fn row(state:&State,window:&Window,workspace:u8)->String {
    let (title,app)=title_and_app_id(window);
    let group=group_marker(state,window).unwrap_or_default();
    let size=if group.is_empty() {0} else {state.snap_groups.group_of(window).map_or(0,|g|g.members.len())};
    let visible=size>0&&state.snap_groups.group_of(window).is_some_and(|g|g.members.iter().any(|w|!state.stack.is_minimized(w)));
    format!("{{\"id\":{},\"workspace\":{workspace},\"title\":{},\"app\":{},\"hidden\":{},\"group\":{},\"groupVisible\":{visible},\"groupSize\":{size}}}",
        quoted(&window_marker(state,window).unwrap_or_default()),quoted(&label(&title,80)),quoted(&label(&app,64)),
        state.stack.is_minimized(window),quoted(&group))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exact_prefix_compact_and_abbreviation_rank() {
        let f=Field::new("Blender");
        assert!(f.score("blender")>f.score("blend"));
        assert!(f.score("blend")>f.score("lend"));
        assert!(f.score("lend")>f.score("bldr"));
        assert!(f.score("bldr")>0);
        assert_eq!(f.score("zz"),0);
        assert!(Field::new("org.kde.Krita").score("orgkde")>0);
    }
    #[test]
    fn hangul_initials_unicode_case_and_multi_token_matching() {
        let f=Fields::new("블렌더 프로젝트","org.Blender.Blender");
        assert!(rank(&tokens("ㅂㄹㄷ PROJECT"),&f,&[]).is_none());
        assert!(rank(&tokens("ㅂㄹㄷ 프로젝트 BLENDER"),&f,&[]).is_some());
        assert!(rank(&tokens("프로젝트 없는"),&f,&[]).is_none());
        assert!(Field::new("Éditeur").score("éditeur")>0);
    }
    #[test]
    fn group_peer_matches_rank_below_direct_and_tokens_can_cross_members() {
        let a=Fields::new("Model","blender");
        let b=Fields::new("Paint","krita");
        let direct=rank(&tokens("krita"),&b,&[]).unwrap();
        let peer=rank(&tokens("krita"),&a,&[b]).unwrap();
        assert!(direct>peer);
        assert!(rank(&tokens("model paint"),&a,&[Fields::new("Paint","krita")]).is_some());
        assert!(rank(&tokens("model paint"),&a,&[]).is_none());
    }
    #[test]
    fn filters_and_queries_are_bounded() {
        assert!(valid_query(""));
        assert!(valid_query(&"한".repeat(128)));
        assert!(!valid_query(&"한".repeat(129)));
        assert!(!valid_query("one two three four five six seven eight nine"));
        assert!(!valid_query("a\nb"));
        assert!(eligible("minimized",true,true));
        assert!(!eligible("visible",true,false));
        assert!(eligible("grouped",true,true));
        assert!(!eligible("ungrouped",false,true));
        assert!(!valid_filter("unknown"));
    }
}
