// SPDX-License-Identifier: MIT
.pragma library
.import "WindowSearchLogic.js" as Search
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
    return !!s&&Search.validQuery(s.query)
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
// Retain the navigator's own delimiter and ranking contract.
function prepareTerms(query) {
    return Search.queryTokens(query.toLowerCase()).map(text=>({
        text, compact:text.replace(/[\s._-]/g,""), initial:/^[ㄱ-ㅎ]+$/.test(text)
    }));
}
function scoreTerms(terms,fields) {
    if (!terms.length) return 0;
    const values=fields.map(v=>String(v).toLowerCase());
    const compact=[], initial=[];
    let score=0;
    for (const term of terms) {
        const t=term.text;
        let best=0;
        for (let i=0;i<values.length;i++) {
            const v=values[i];
            if (v===t) { best=100; break; }
            let value=0;
            if (v.startsWith(t)) value=85;
            else if (v.includes(t)) value=65;
            else if (best<50 && term.compact) {
                if (compact[i]===undefined) compact[i]=v.replace(/[\s._-]/g,"");
                if (compact[i].includes(term.compact)) value=50;
            }
            if (value===0 && best<45 && term.initial) {
                if (initial[i]===undefined) initial[i]=initials(v);
                if (initial[i].includes(t)) value=45;
            }
            if (value>best) best=value;
        }
        if (!best) return -1;
        score+=best;
    }
    return score;
}
function localScore(query,fields) { return scoreTerms(prepareTerms(query),fields); }
function localRows(s,profiles) {
    if (!validSpec(s)) return [];
    const rows=[];
    const terms=prepareTerms(s.query);
    if (s.kind==="all"||s.kind==="profiles") {
        for (const p of profiles) {
            if (p.status!=="saved") continue;
            const title=p.name||"기본 슬롯";
            const apps=p.members.map(m=>m.appId);
            const rank=scoreTerms(terms,[title,"프로필 작업 환경 profile",String(p.workspace),...apps]);
            if (rank>=0) {
                rows.push({kind:"profile",key:p.name,title,rank,detail:apps.slice(0,3).map(a=>a.slice(0,40)).join(" / "),
                    workspace:p.workspace,count:p.members.length,hidden:0,target:""});
            }
        }
    }
    if (s.kind==="all"||s.kind==="tools") {
        for (const t of tools) {
            const rank=scoreTerms(terms,[t.title,t.detail,t.key]);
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
