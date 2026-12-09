// SPDX-License-Identifier: GPL-3.0-or-later
//! Ranked search of the current window stack. No disk access or mutations.
use std::{cmp::Ordering,collections::HashMap};
use smithay::desktop::Window;
use crate::{group_inventory::quoted,group_overview::{QueryGroups,label,page_range},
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

// Lowercase and prepare a token once per request, not once per window field.
pub(crate) struct QueryToken {
    text:String,
    compact:String,
    initial:bool,
    abbreviation:bool,
}
impl QueryToken {
    fn new(text:String)->Self {
        let compact=compact(&text);
        let initial=text.chars().all(|c|INITIALS.contains(&c));
        let abbreviation=text.len()>=3&&text.bytes().all(|b|b.is_ascii_alphanumeric());
        Self { text,compact,initial,abbreviation }
    }
}

// Every field has a fixed upper bound. Never evaluate another field once
// an exact match has reached it (including fields in the same snap group).
pub(crate) fn max_score(scores:impl IntoIterator<Item=u32>)->u32 {
    let mut best=0;
    for score in scores {
        if score==100 { return 100; }
        best=best.max(score);
    }
    best
}

#[derive(Clone)]
pub(crate) struct Field { text:String, compact:String, initials:String }
impl Field {
    pub(crate) fn new(s:&str)->Self {
        // Bound processing of arbitrary client-supplied titles.
        let text:String=s.chars().take(256).flat_map(char::to_lowercase).collect();
        Self { compact:compact(&text),initials:initials(&text),text }
    }
    pub(crate) fn score(&self,token:&QueryToken)->u32 {
        let t=token.text.as_str();
        if self.text==t { return 100; }
        if self.text.starts_with(t) { return 85; }
        if self.text.contains(t) {
            return if self.text.split(|c:char|!c.is_alphanumeric()).any(|word|word==t) {75} else {65};
        }
        if !token.compact.is_empty()&&self.compact.contains(token.compact.as_str()) { return 50; }
        if token.initial&&self.initials.contains(t) { return 45; }
        // Abbreviations, not edit-distance guesses. Require at least three
        // ASCII letters/digits and limit skipped characters.
        if token.abbreviation {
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
    fn score(&self,t:&QueryToken)->u32 {
        max_score([&self.title,&self.app].into_iter().map(|f|f.score(t)))
    }
}
pub(crate) fn tokens(q:&str)->Vec<QueryToken> {
    q.split_whitespace().map(|t|QueryToken::new(t.to_lowercase())).collect()
}
/// Every token must match. A direct title/app match always outranks the
/// same token matched via a peer in the window's snap group.
fn rank_with_peer(query:&[QueryToken],direct:&Fields,mut peer:impl FnMut(usize,&QueryToken)->u32)->Option<u32> {
    let mut total=0;
    for (index,token) in query.iter().enumerate() {
        let score=direct.score(token);
        let best=if score>0 { 110+score } else { peer(index,token) };
        if best==0 { return None; }
        total+=best;
    }
    Some(total)
}

#[cfg(test)]
fn rank(query:&[QueryToken],direct:&Fields,peers:&[Fields])->Option<u32> {
    rank_with_peer(query,direct,|_,token|max_score(peers.iter().map(|p|p.score(token))))
}

// None is uncomputed; Some(0) is a definitive miss. Both successful and
// unsuccessful peer lookups are reused across all members in this query.
fn memoized_score(scores:&mut [Option<u32>;MAX_TOKENS],index:usize,compute:impl FnOnce()->u32)->u32 {
    *scores[index].get_or_insert_with(compute)
}

struct PeerScores<'a> {
    members:&'a [Window],
    fields:Option<Vec<Fields>>,
    scores:[Option<u32>;MAX_TOKENS],
}
impl<'a> PeerScores<'a> {
    fn new(members:&'a [Window])->Self {
        Self {members,fields:None,scores:[None;MAX_TOKENS]}
    }
    fn score(&mut self,index:usize,token:&QueryToken)->u32 {
        let members=self.members;
        let fields=&mut self.fields;
        memoized_score(&mut self.scores,index,|| {
            let fields=fields.get_or_insert_with(||members.iter().map(|member| {
                let (title,app)=title_and_app_id(member);
                Fields::new(&title,&app)
            }).collect());
            max_score(fields.iter().map(|p|p.score(token)))
        })
    }
}

// The comparator includes unique stack position; no arbitrary tie can cross
// the requested page boundary. Partition around the two boundaries, then
// sort only the selected page rather than every matching window.
fn sorted_page<T>(hits:&mut [T], start:usize, end:usize, mut compare:impl FnMut(&T,&T)->Ordering)->&mut [T] {
    if start==end { return &mut hits[start..end]; }
    if start>0 { hits.select_nth_unstable_by(start-1,&mut compare); }
    let remaining=&mut hits[start..];
    let len=end-start;
    if len<remaining.len() { remaining.select_nth_unstable_by(len,&mut compare); }
    let page=&mut remaining[..len];
    page.sort_unstable_by(compare);
    page
}

pub fn search(state:&State,query:&str,workspace:u32,filter:&str,page:u32)->String {
    if !state.group_control_safe() { return error("busy"); }
    if !valid_query(query)||!valid_filter(filter)||workspace>u32::from(WORKSPACE_COUNT)||page>65535 {
        return error("invalid-search");
    }
    let query_tokens=tokens(query);
    let active=state.stack.active_workspace();
    let mut hits=Vec::new();
    let groups=QueryGroups::new(state);
    let mut peer_cache:HashMap<&str,PeerScores<'_>>=HashMap::new();
    for (z,(window,number,hidden)) in state.stack.overview_entries().enumerate() {
        if workspace!=0&&u32::from(number)!=workspace { continue; }
        let group=groups.group(window);
        if !eligible(filter,hidden,group.is_some()) { continue; }
        // An incomplete foreign identity must not produce an actionable
        // grouped row with a missing group marker.
        let observation=groups.observation(window);
        if filter=="grouped"&&observation.is_none() { continue; }
        let score=if query_tokens.is_empty() {
            // Browsing an unfiltered query needs no title normalization or
            // peer index. Only serialize titles for the final page.
            0
        } else {
            let (title,app)=title_and_app_id(window);
            let fields=Fields::new(&title,&app);
            // Reserve the same first observed marker as before, but do
            // not normalize peer fields until a direct token actually misses.
            let mut peers=if let (Some(group),Some(key))=(group,observation.map(|g|g.marker.as_str())) {
                Some(peer_cache.entry(key).or_insert_with(||PeerScores::new(&group.members)))
            } else { None };
            let Some(score)=rank_with_peer(&query_tokens,&fields,|index,token| {
                peers.as_deref_mut().map_or(0,|p|p.score(index,token))
            }) else { continue; };
            score
        };
        hits.push((score,number==active,!hidden,z,window,number));
    }
    // Score first, then active workspace, non-minimized, topmost. z is
    // unique within a snapshot, so repeated queries have deterministic order.
    let total=hits.len();
    let (page,start,end)=page_range(total,page);
    let rows:Vec<_>=sorted_page(&mut hits,start,end,|a,b| (b.0,b.1,b.2,b.3).cmp(&(a.0,a.1,a.2,a.3)))
        .iter().map(|(_,_,visible,_,window,number)|row(&groups,window,*number,!*visible)).collect();
    format!("{{\"ok\":true,\"epoch\":{},\"active\":{active},\"query\":{},\"scope\":{workspace},\"filter\":{},\"page\":{page},\"total\":{total},\"windows\":[{}]}}",
        quoted(epoch()),quoted(query),quoted(filter),rows.join(","))
}
fn row(groups:&QueryGroups<'_,Window>,window:&Window,workspace:u8,hidden:bool)->String {
    let (title,app)=title_and_app_id(window);
    let observation=groups.observation(window);
    let group=observation.map_or("",|g|g.marker.as_str());
    let size=if observation.is_none() {0} else {groups.group(window).map_or(0,|g|g.members.len())};
    let visible=observation.is_some_and(|g|g.visible);
    format!("{{\"id\":{},\"workspace\":{workspace},\"title\":{},\"app\":{},\"hidden\":{},\"group\":{},\"groupVisible\":{visible},\"groupSize\":{size}}}",
        quoted(&groups.window_id(window,workspace,hidden,&title,&app).unwrap_or_default()),quoted(&label(&title,80)),quoted(&label(&app,64)),
        hidden,quoted(group))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn partitioned_pages_match_full_rank_order_across_all_boundaries() {
        let mut seed=0x3918_2734_u32;
        for size in 0..=257 {
            let rows:Vec<_>=(0..size).map(|z| {
                seed=seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                (seed%13,seed&16!=0,seed&32!=0,z)
            }).collect();
            let compare=|a:&(u32,bool,bool,usize),b:&(u32,bool,bool,usize)|b.cmp(a);
            let mut expected=rows.clone();
            expected.sort_unstable_by(compare);
            for requested in 0..=(size.div_ceil(8)+2) as u32 {
                let (_,start,end)=page_range(size,requested);
                let mut actual=rows.clone();
                assert_eq!(&*sorted_page(&mut actual,start,end,compare),&expected[start..end]);
            }
        }
    }

    #[test]
    fn empty_query_has_the_same_zero_score_without_fields() {
        for (title,app) in [("",""),("Blender 프로젝트","org.blender.Blender"),("Éditeur","org.kde.krita")] {
            let fields=Fields::new(title,app);
            assert_eq!(rank(&tokens(""),&fields,&[]),Some(0));
            assert_eq!(rank(&tokens("  "),&fields,&[Fields::new("Paint","krita")]),Some(0));
        }
    }

    fn reference(field:&Field,t:&str)->u32 {
        if field.text==t { return 100; }
        if field.text.starts_with(t) { return 85; }
        if field.text.split(|c:char|!c.is_alphanumeric()).any(|word|word==t) { return 75; }
        if field.text.contains(t) { return 65; }
        let folded=compact(t);
        if !folded.is_empty()&&field.compact.contains(&folded) { return 50; }
        if t.chars().all(|c|INITIALS.contains(&c))&&field.initials.contains(t) { return 45; }
        // Abbreviations, not edit-distance guesses. Require at least three
        // ASCII letters/digits and limit skipped characters.
        if t.len()>=3&&t.bytes().all(|b|b.is_ascii_alphanumeric()) {
            for (start,ch) in field.compact.char_indices() {
                if ch as u32!=u32::from(t.as_bytes()[0]) { continue; }
                let mut rest=t.bytes();
                let mut next=rest.next();
                for c in field.compact[start..].chars().take(t.len()+6) {
                    if next.is_some_and(|b|c as u32==u32::from(b)) {
                        next=rest.next();
                        if next.is_none() { return 20; }
                    }
                }
            }
        }
        0
    }
    #[test]
    fn query_plan_preserves_reference_scores() {
        let fields=["","Blender","org.kde.Krita","a-b","a_b","a/b","a.b","a\u{feff}b",
            "a\u{2003}b","한글","작업환경","ㄱ","Éditeur","😀","İ","Σ","foo bar","xylophone"];
        let queries=["","blender","blend","lend","orgkde","krita","a-b","ab","a/b","bldr",
            "ㅈㅇㅎㄱ","ㄱ","ㄳ","é","😀","i","σ","bar","foo bar","---","notfound"];
        for value in fields {
            let f=Field::new(value);
            for q in queries {
                let token=QueryToken::new(q.to_lowercase());
                assert_eq!(f.score(&token),reference(&f,&token.text),"{value:?} {q:?}");
            }
        }
    }

    #[test]
    fn exact_score_stops_evaluating_remaining_fields() {
        let mut visits=0;
        let best=max_score([20,85,100,75,100].into_iter().map(|score| {
            visits+=1;
            score
        }));
        assert_eq!(best,100);
        assert_eq!(visits,3);
        assert_eq!(max_score([45,75,65]),75);
        assert_eq!(max_score(std::iter::empty()),0);
    }

    #[test]
    fn exact_prefix_compact_and_abbreviation_rank() {
        let f=Field::new("Blender");
        assert!(f.score(&QueryToken::new("blender".into()))>f.score(&QueryToken::new("blend".into())));
        assert!(f.score(&QueryToken::new("blend".into()))>f.score(&QueryToken::new("lend".into())));
        assert!(f.score(&QueryToken::new("lend".into()))>f.score(&QueryToken::new("bldr".into())));
        assert!(f.score(&QueryToken::new("bldr".into()))>0);
        assert_eq!(f.score(&QueryToken::new("zz".into())),0);
        assert!(Field::new("org.kde.Krita").score(&QueryToken::new("orgkde".into()))>0);
    }
    #[test]
    fn hangul_initials_unicode_case_and_multi_token_matching() {
        let f=Fields::new("블렌더 프로젝트","org.Blender.Blender");
        assert!(rank(&tokens("ㅂㄹㄷ PROJECT"),&f,&[]).is_none());
        assert!(rank(&tokens("ㅂㄹㄷ 프로젝트 BLENDER"),&f,&[]).is_some());
        assert!(rank(&tokens("프로젝트 없는"),&f,&[]).is_none());
        assert!(Field::new("Éditeur").score(&QueryToken::new("éditeur".into()))>0);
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

    #[test]
    fn group_peer_cache_matches_reference_and_memoizes_zero() {
        let names=["Blender","Krita","작업 공간","Éditeur","a-b-c","alpha beta","한글","Model paint",
            "b l d r","xylophone","프로젝트","org.kde.Krita","foo bar",""];
        let queries=["","krita","bldr","ㅈㅇ","없는","krita blender","model paint","foo bar",
            "é a-b","workspace","one two three four five six seven eight","한글 프로젝트"];
        let mut seed=0x8162_4971u32;
        for size in 2..=32 {
            for _ in 0..24 {
                let fields:Vec<_>=(0..size).map(|_| {
                    seed=seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                    let title=names[(seed as usize)%names.len()];
                    seed=seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                    Fields::new(title,names[(seed as usize)%names.len()])
                }).collect();
                for query in queries {
                    let tokens=tokens(query);
                    let mut cache=[None;MAX_TOKENS];
                    let mut computations=0;
                    for direct in &fields {
                        let expected=rank(&tokens,direct,&fields);
                        let actual=rank_with_peer(&tokens,direct,|index,token| {
                            memoized_score(&mut cache,index,|| {
                                computations+=1;
                                max_score(fields.iter().map(|p|p.score(token)))
                            })
                        });
                        assert_eq!(actual,expected,"size={size}, query={query:?}");
                    }
                    assert!(computations<=tokens.len());
                }
            }
        }
        let mut scores=[None;MAX_TOKENS];
        assert_eq!(memoized_score(&mut scores,0,||0),0);
        assert_eq!(memoized_score(&mut scores,0,||panic!("cached miss recomputed")),0);
        let direct=Fields::new("Blender","krita");
        assert_eq!(rank_with_peer(&tokens("blender krita"),&direct,|_,_|panic!("direct should not visit peers")),Some(420));
    }

    #[test]
    #[ignore = "manual release-mode group score benchmark"]
    fn benchmark_group_token_cache() {
        use std::{hint::black_box,time::Instant};
        let groups:Vec<_>=(0..32).map(|group| (0..32).map(|member|
            Fields::new(&format!("프로젝트 {group} 문서 {member}"),&format!("app.editor{member}")))
            .collect::<Vec<_>>()).collect();
        let queries=["프로젝트 editor31","editor29 editor30","missing","ㅍㄹㅈㅌ editor28","editor0"];
        let run=|cached:bool| {
            let start=Instant::now();
            for query in queries {
                let query=tokens(query);
                for group in &groups {
                    let mut cache=[None;MAX_TOKENS];
                    for direct in group {
                        let result=if cached {
                            rank_with_peer(&query,direct,|i,t|memoized_score(&mut cache,i,||
                                max_score(group.iter().map(|p|p.score(t)))))
                        } else {rank(&query,direct,group)};
                        let _=black_box(result);
                    }
                }
            }
            start.elapsed()
        };
        for _ in 0..3 {let _=black_box(run(false));let _=black_box(run(true));}
        let mut old=Vec::new();let mut new=Vec::new();
        for i in 0..15 {
            if i%2==0 {old.push(run(false));new.push(run(true));}
            else {new.push(run(true));old.push(run(false));}
        }
        old.sort_unstable();new.sort_unstable();
        eprintln!("5120 ranked windows/sample: old p50={:?} p95={:?}, new p50={:?} p95={:?}",old[7],old[14],new[7],new[14]);
    }
}
