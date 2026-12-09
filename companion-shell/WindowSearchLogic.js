// SPDX-License-Identifier: MIT
.pragma library
const filters=["all","visible","minimized","grouped","ungrouped"];
function integer(n,min,max) { return Number.isInteger(n)&&n>=min&&n<=max; }
function marker(s) { return typeof s==="string"&&/^[0-9a-f]{16}$/.test(s); }
// Match Rust str::split_whitespace and char::is_control. ECMAScript \s
// additionally includes FEFF, which is a real search character in Rust.
function queryTokens(query) {
    return query.split(/[\u0009-\u000d\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/).filter(Boolean);
}
function validQuery(query) {
    if (typeof query!=="string" || query.length>256 || /[\u0000-\u001f\u007f-\u009f]/.test(query)) return false;
    let count=0;
    for (const ch of query) {
        const scalar=ch.codePointAt(0);
        if (++count>128 || (scalar>=0xd800&&scalar<=0xdfff)) return false;
    }
    return queryTokens(query).length<=8;
}
function validSpec(s) {
    return !!s&&validQuery(s.query)
        && integer(s.scope,0,9)&&filters.includes(s.filter)&&integer(s.page,0,65535);
}
function command(s) {
    return validSpec(s)?["marshmallow-compositor","--group-control","search",s.query,String(s.scope),s.filter,String(s.page)]:null;
}
function validReply(r,s) {
    if (!validSpec(s)||!r||r.ok!==true||!marker(r.epoch)||!integer(r.active,1,9)
        ||r.query!==s.query||r.scope!==s.scope||r.filter!==s.filter||!integer(r.total,0,524288)
        ||r.page!==Math.min(s.page,Math.max(0,Math.ceil(r.total/8)-1))
        ||!Array.isArray(r.windows)||r.windows.length!==Math.min(8,r.total-r.page*8)) return false;
    const seen=new Set(),groups=new Map();
    for (const w of r.windows) {
        if (!w||!(w.id===""||marker(w.id))||(w.id!==""&&seen.has(w.id))
            ||!integer(w.workspace,1,9)||(s.scope!==0&&w.workspace!==s.scope)
            ||typeof w.title!=="string"||w.title.length>160||typeof w.app!=="string"||w.app.length>128
            ||typeof w.hidden!=="boolean"||!(w.group===""||marker(w.group))||typeof w.groupVisible!=="boolean"
            ||!integer(w.groupSize,0,32)||(w.group===""?(w.groupSize!==0||w.groupVisible):w.groupSize<2)
            ||(!w.hidden&&w.group&&!w.groupVisible)||(s.filter==="visible"&&w.hidden)||(s.filter==="minimized"&&!w.hidden)
            ||(s.filter==="grouped"&&!w.group)||(s.filter==="ungrouped"&&w.group)) return false;
        if (w.id) seen.add(w.id);
        if (w.group) {
            const prior=groups.get(w.group);
            if (prior&&(prior.workspace!==w.workspace||prior.groupSize!==w.groupSize||prior.groupVisible!==w.groupVisible)) return false;
            const count=prior?prior.count+1:1;
            const hasVisible=!w.hidden||!!(prior&&prior.hasVisible);
            if (count>w.groupSize || (count===w.groupSize && w.groupVisible!==hasVisible)) return false;
            groups.set(w.group,{workspace:w.workspace,groupSize:w.groupSize,groupVisible:w.groupVisible,count,hasVisible});
        }
    }
    return true;
}
function nextIndex(rows,index,delta) {
    if (!rows.length) return -1;
    return index<0?(delta<0?rows.length-1:0):Math.max(0,Math.min(rows.length-1,index+delta));
}
function selectedIndex(rows,previousId) {
    const i=previousId?rows.findIndex(w=>w.id===previousId):-1;
    return i>=0?i:rows.length?0:-1;
}
function actionCommand(r,s,index,operation,destination) {
    if (!validReply(r,s)||!integer(index,0,r.windows.length-1)) return null;
    const w=r.windows[index];
    if (operation==="workspace") {
        if (w.workspace===r.active) return null;
        return ["marshmallow-compositor","--group-control","navigate","workspace",String(r.active),String(w.workspace),"",r.epoch];
    }
    if (!marker(w.id)) return null;
    if (operation==="window"||(operation==="group"&&w.group&&w.groupVisible))
        return ["marshmallow-compositor","--group-control","navigate",operation,String(r.active),String(w.workspace),w.id,r.epoch];
    if (operation==="move-window"||(operation==="move-group"&&w.group)) {
        if (!integer(destination,1,9)||destination===w.workspace) return null;
        return ["marshmallow-compositor","--group-control","relocate",operation.slice(5),String(r.active),
            String(w.workspace),String(destination),w.id,r.epoch];
    }
    return null;
}
// The displayed row and exact argv belong to a particular selection and
// interaction stage. A move chooser has not selected its destination yet;
// validate against a legal placeholder, never dispatch that placeholder.
function actionIntent(r,s,index,operation,destination,generation,confirming) {
    if (!Number.isSafeInteger(generation)||!validReply(r,s)||!integer(index,0,r.windows.length-1)) return "";
    const row=r.windows[index];
    const moving=operation==="move-window"||operation==="move-group";
    const target=moving&&!confirming?(row.workspace===1?2:1):destination;
    const args=actionCommand(r,s,index,operation,target);
    if (!args) return "";
    return JSON.stringify([generation,confirming===true,index,s.query,s.scope,s.filter,r.page,
        row.id,row.workspace,row.title,row.app,row.hidden,row.group,row.groupVisible,row.groupSize,args]);
}
function beginAction(intent) { return {intent,invalidated:!intent}; }
function observeAction(held,intent) {
    if (!held||held.invalidated||held.intent===intent) return held;
    return {intent:held.intent,invalidated:true};
}
function acceptsAction(held,intent) {
    return !!intent&&(!held||(!held.invalidated&&held.intent===intent));
}
function matchesAction(r,action) {
    return !!r&&r.ok===true&&!!action&&r.operation===action.operation
        &&r.workspace===action.workspace&&(action.destination===0||r.destination===action.destination);
}
function safeLabel(text) {
    return text.replace(/[\u0000-\u001f\u007f-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g,"\ufffd");
}
