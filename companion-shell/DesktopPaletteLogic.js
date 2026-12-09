// SPDX-License-Identifier: MIT
.pragma library

// A closed catalog of internal shell routes. Never derive argv or a tab
// identifier from a window title, saved app ID or a search string.
const tools=[
    ["overview","작업 공간 Overview","workspace overview mission control task view 작업 공간 오버뷰 창 배치"],
    ["window-search","고급 창 검색","window search 창 검색 필터 실행 중 앱"],
    ["profiles","작업 환경 관리자","profile session restore 작업 환경 프로필 복원 저장"],
    ["zones","스냅 영역 편집기","snap zone fancyzones 창 배치 영역 프리셋"],
    ["units","단위 변환","unit converter 길이 무게 온도 변환"],
    ["ratio","비율 계산기","ratio aspect 비율 화면 해상도"],
    ["color","색상 도구","color rgb hex 색상 컬러"],
    ["date","날짜 계산기","date calendar 날짜 기간 계산"],
    ["text","글자 수 계산","text count 글자 단어 문자"],
    ["world","세계 시계","world clock time 세계 시간 시계"],
    ["split","정산 도구","split bill 정산 비용 나누기"],
    ["random","랜덤 뽑기","random pick 무작위 추첨 뽑기"]
];
const categories=["all","window","profile","workspace","tool"];
const initials="ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ";
function fold(s) {
    return s.toLowerCase();
}
function koreanInitials(s) {
    return Array.from(s).map(c=>{
        const n=c.charCodeAt(0)-0xac00;
        return n>=0&&n<11172?initials[Math.floor(n/588)]:c;
    }).join("");
}
function tokenScore(field,token) {
    if (field===token) return 100;
    if (field.startsWith(token)) return 85;
    if (field.split(/[\s._\-\/]+/).includes(token)) return 75;
    if (field.includes(token)) return 65;
    const compact=s=>s.replace(/[\s._\-\/]+/g,"");
    const t=compact(token);
    if (t&&compact(field).includes(t)) return 50;
    if (Array.from(token).every(c=>initials.includes(c))&&koreanInitials(field).includes(token)) return 45;
    return 0;
}
function rank(query,fields) {
    const terms=fold(query).trim().split(/\s+/).filter(Boolean);
    const prepared=fields.map(fold);
    let score=0;
    for (const t of terms) {
        const best=Math.max(0,...prepared.map(field=>tokenScore(field,t)));
        if (!best) return -1;
        score+=best;
    }
    return score;
}
function validQuery(query) {
    return typeof query==="string"&&Array.from(query).length<=128
        &&!/[\x00-\x1f\x7f-\x9f]/.test(query)
        &&(!query.trim()||query.trim().split(/\s+/).length<=8);
}
function safeLabel(s) {
    return s.replace(/[\u0000-\u001f\u007f-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g,"\ufffd");
}
function localRows(query,category,profiles) {
    if (!validQuery(query)||!categories.includes(category)) return [];
    const results=[];
    function add(row,fields) {
        const score=rank(query,fields);
        if (score>=0) results.push(Object.assign({},row,{score:score}));
    }
    if (category==="all"||category==="tool") for (const [tab,title,keywords] of tools) {
        add({key:"tool:"+tab,kind:"tool",tab,title,detail:"셸 도구 열기"},[title,keywords,tab]);
    }
    if (category==="all"||category==="workspace") for (let n=1;n<=9;n++) {
        const title="작업 공간 "+n;
        add({key:"workspace:"+n,kind:"workspace",workspace:n,title,detail:"Overview에서 공간 확인"},
            [title,"workspace "+n,"space "+n,"공간 "+n,String(n)]);
    }
    if (category==="all"||category==="profile") for (const p of profiles) {
        const title=p.name||"기본 슬롯";
        const status=p.status==="saved"?"저장됨":p.status==="missing"?"비어 있음":"파일 확인 필요";
        const detail="작업 환경 · "+status+(p.status==="saved"?" · 공간 "+p.workspace+" · 앱 "+p.members.length+"개":"");
        add({key:"profile:"+p.name,kind:"profile",name:p.name,title,detail},
            [title,p.name,"profile 작업 환경 프로필 "+status,p.status==="saved"?"workspace "+p.workspace+" 작업 공간 "+p.workspace:"",
             ...p.members.map(m=>m.appId)]);
    }
    // Preserve catalog order on ties rather than locale-dependent sorting.
    return results.map((r,i)=>(Object.assign({},r,{order:i}))).sort((a,b)=>b.score-a.score||a.order-b.order);
}
function windowRows(reply) {
    if (!reply) return [];
    return reply.windows.map((w,i)=>({
        key:w.id?"window:"+w.id:"unavailable:"+i,kind:"window",index:i,
        title:safeLabel(w.title||w.app||"제목 없는 창"),
        detail:safeLabel(w.app)+" · 공간 "+w.workspace+(w.hidden?" · 최소화":"")+(w.group?" · 그룹 "+w.groupSize+"개":"")
    }));
}
function combinedRows(query,category,profiles,reply) {
    if (!validQuery(query)||!categories.includes(category)) return [];
    const local=localRows(query,category,profiles);
    const windows=(category==="all"||category==="window")&&reply&&reply.query===query.trim()?windowRows(reply):[];
    // The remote search has its own relevance order. Do not pretend that
    // scores from different engines are comparable.
    return query.trim()?[...windows,...local]:[...local,...windows];
}
function selection(rows,key) {
    return rows.some(r=>r.key===key)?key:rows.length?rows[0].key:"";
}
function moveSelection(rows,key,delta) {
    if (!rows.length) return "";
    const index=rows.findIndex(r=>r.key===key);
    return rows[index<0?(delta<0?rows.length-1:0):Math.max(0,Math.min(rows.length-1,index+delta))].key;
}
function route(row,query) {
    if (!row) return null;
    if (row.kind==="tool"&&tools.some(t=>t[0]===row.tab)) {
        return row.tab==="window-search"?{kind:"search",query:""}:{kind:"tool",tab:row.tab};
    }
    if (row.kind==="workspace"&&Number.isInteger(row.workspace)&&row.workspace>=1&&row.workspace<=9)
        return {kind:"workspace",workspace:row.workspace};
    if (row.kind==="profile"&&typeof row.name==="string"&&(row.name===""||/^[a-z0-9_-]{1,32}$/.test(row.name)))
        return {kind:"profile",name:row.name};
    return null;
}
