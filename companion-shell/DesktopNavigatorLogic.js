// SPDX-License-Identifier: MIT
.pragma library
const kinds=["all","apps","groups","workspaces","profiles","tools"];
const tools=[
    {key:"overview",title:"작업 공간 Overview",detail:"workspace task view 미션 컨트롤"},
    {key:"window-search",title:"창 검색",detail:"window search 앱 창 제목"},
    {key:"profiles",title:"작업 환경 관리자",detail:"profile 복원 세션 저장"},
    {key:"zones",title:"창 배치 편집기",detail:"snap zone 스냅 영역"},
    {key:"units",title:"단위 변환",detail:"unit converter"},
    {key:"ratio",title:"비율 계산",detail:"ratio"},
    {key:"color",title:"색상 변환",detail:"color hex rgb"},
    {key:"date",title:"날짜 계산",detail:"date"},
    {key:"text",title:"글자 수",detail:"text count"},
    {key:"world",title:"세계 시간",detail:"world clock"},
    {key:"split",title:"정산",detail:"split bill"},
    {key:"random",title:"뽑기",detail:"random"}
];
function marker(s) { return typeof s==="string"&&/^[0-9a-f]{16}$/.test(s); }
function integer(n,a,b) { return Number.isInteger(n)&&n>=a&&n<=b; }
function validSpec(s) {
    return !!s&&typeof s.query==="string"&&Array.from(s.query).length<=128
        &&!(/[\u0000-\u001f\u007f-\u009f]/.test(s.query))
        &&(s.query.trim()===""||s.query.trim().split(/\s+/).length<=8)
        &&kinds.includes(s.kind)&&integer(s.page,0,65535);
}
function liveKind(kind) { return ["all","apps","groups","workspaces"].includes(kind); }
function command(s) {
    return validSpec(s)&&liveKind(s.kind)?["marshmallow-compositor","--group-control","catalog",s.query,s.kind,String(s.page)]:null;
}
function validReply(r,s) {
    if (!command(s)||!r||r.ok!==true||!marker(r.epoch)||!integer(r.active,1,9)
        ||r.query!==s.query||r.kind!==s.kind||!integer(r.total,0,524288)
        ||r.page!==Math.min(s.page,Math.max(0,Math.ceil(r.total/8)-1))
        ||!Array.isArray(r.entries)||r.entries.length!==Math.min(8,r.total-r.page*8)) return false;
    const seen=new Set();
    for (const e of r.entries) {
        if (!e||!["app","group","workspace"].includes(e.kind)||typeof e.key!=="string"
            ||!e.key.length||e.key.length>256||seen.has(e.kind+":"+e.key)
            ||typeof e.title!=="string"||e.title.length>160||typeof e.detail!=="string"||e.detail.length>160
            ||!integer(e.workspace,1,9)||!integer(e.count,0,524288)||!integer(e.hidden,0,e.count)
            ||(s.kind!=="all"&&s.kind!==e.kind+"s")) return false;
        if (e.kind==="workspace"&&(e.key!==String(e.workspace)||e.target!=="")) return false;
        if (e.kind==="app"&&(!marker(e.target)||e.count<1)) return false;
        if (e.kind==="group"&&(!marker(e.key)||!integer(e.count,2,32)
            ||!(e.target===""||marker(e.target))||(e.hidden===e.count&&e.target!==""))) return false;
        seen.add(e.kind+":"+e.key);
    }
    return true;
}
function initials(s) {
    const letters="ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ";
    return Array.from(s,c=>{const n=c.charCodeAt(0);return n>=0xac00&&n<=0xd7a3?letters[Math.floor((n-0xac00)/588)]:c;}).join("");
}
// Compile query terms once for all local candidates. Compute punctuation
// folding and Hangul initials only when lower-ranked matches need them.
function localTerms(query) {
    return query.trim().toLowerCase().split(/\s+/).filter(Boolean).map(text => ({
        text, needle: text.replace(/[\s._-]/g, ""), fuzzy: /^[ㄱ-ㅎ]+$/.test(text)
    }));
}
function scoreLocalTerms(tokens, fields) {
    if (!tokens.length) return 0;
    const values=fields.map(v=>({text:String(v).toLowerCase()}));
    let score=0;
    for (const {text:t, needle, fuzzy} of tokens) {
        let best=0;
        for (const value of values) {
            const v=value.text;
            if (v===t) { best=100; break; }
            if (best<85 && v.startsWith(t)) { best=85; continue; }
            if (best<65 && v.includes(t)) { best=65; continue; }
            if (best<50 && needle) {
                if (value.compact===undefined) value.compact=v.replace(/[\s._-]/g,"");
                if (value.compact.includes(needle)) { best=50; continue; }
            }
            if (best<45 && fuzzy) {
                if (value.leading===undefined) value.leading=initials(v);
                if (value.leading.includes(t)) best=45;
            }
        }
        if (!best) return -1;
        score+=best;
    }
    return score;
}
function localScore(query,fields) {
    return scoreLocalTerms(localTerms(query),fields);
}
function localRows(s,profiles) {
    if (!validSpec(s)) return [];
    const rows=[], terms=localTerms(s.query);
    if (s.kind==="all"||s.kind==="profiles") {
        for (const p of profiles) {
            if (p.status!=="saved") continue;
            const title=p.name||"기본 슬롯";
            const apps=p.members.map(m=>m.appId);
            const rank=scoreLocalTerms(terms,[title,"프로필 작업 환경 profile",String(p.workspace),...apps]);
            if (rank>=0) {
                rows.push({kind:"profile",key:p.name,title,rank,detail:apps.slice(0,3).map(a=>a.slice(0,40)).join(" / "),
                    workspace:p.workspace,count:p.members.length,hidden:0,target:""});
            }
        }
    }
    if (s.kind==="all"||s.kind==="tools") {
        for (const t of tools) {
            const rank=scoreLocalTerms(terms,[t.title,t.detail,t.key]);
            if (rank>=0) rows.push(Object.assign({},t,{rank:rank,kind:"tool",workspace:0,count:0,hidden:0,target:""}));
        }
    }
    return rows.sort((a,b)=>b.rank-a.rank);
}
function action(r,s,e) {
    if (!validReply(r,s)||!e||!r.entries.includes(e)) return null;
    let operation=e.kind==="app"?"window":e.kind;
    if (operation==="workspace"?e.workspace===r.active:!marker(e.target)) return null;
    return ["marshmallow-compositor","--group-control","navigate",operation,String(r.active),String(e.workspace),e.target,r.epoch];
}
function restoreIndex(rows,previous) {
    const i=previous?rows.findIndex(e=>e.kind===previous.kind&&e.key===previous.key):-1;
    return i>=0?i:rows.length?0:-1;
}
function nextIndex(rows,index,delta) {
    if (!rows.length) return -1;
    return Math.max(0,Math.min(rows.length-1,index<0?(delta<0?rows.length-1:0):index+delta));
}
function safeLabel(s) { return s.replace(/[\u0000-\u001f\u007f-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g,"\ufffd"); }
function typeLabel(kind) { return ({app:"실행 중 앱",group:"스냅 그룹",workspace:"작업 공간",profile:"저장 프로필",tool:"셸 도구"})[kind]||""; }
