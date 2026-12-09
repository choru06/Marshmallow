// SPDX-License-Identifier: MIT
.pragma library
function integer(n,min,max) { return Number.isInteger(n)&&n>=min&&n<=max; }
function marker(s) { return typeof s==="string"&&/^[0-9a-f]{16}$/.test(s); }
function validBounds(b) {
    return b===null||(Array.isArray(b)&&b.length===4&&b.every(n=>integer(n,0,10000))&&b[0]<b[2]&&b[1]<b[3]);
}
function validReply(r) {
    if (!r||r.ok!==true||!marker(r.epoch)||!integer(r.active,1,9)||!integer(r.selected,1,9)
        ||!integer(r.total,0,1000000)||!integer(r.page,0,Math.max(0,Math.ceil(r.total/8)-1))
        ||!Array.isArray(r.workspaces)||r.workspaces.length!==9
        ||!Array.isArray(r.windows)||r.windows.length!==Math.min(8,r.total-r.page*8)
        ||!Array.isArray(r.profiles)||r.profiles.length>17) return false;
    for (let i=0;i<9;i++) {
        const w=r.workspaces[i];
        if (!w||w.number!==i+1||!integer(w.windows,0,1000000)||!integer(w.hidden,0,w.windows)
            ||!integer(w.groups,0,Math.floor(w.windows/2))) return false;
    }
    if (r.workspaces[r.selected-1].windows!==r.total || (r.canRelocate!==undefined&&typeof r.canRelocate!=="boolean")) return false;
    const seen=new Set(),groups=new Map();
    const summary=r.workspaces[r.selected-1];
    let hidden=0;
    for (const w of r.windows) {
        if (!w||!(w.id===""||marker(w.id))||(w.id!==""&&seen.has(w.id))||
            typeof w.title!=="string"||w.title.length>160||typeof w.app!=="string"||w.app.length>128
            ||typeof w.hidden!=="boolean"||!(w.group===""||marker(w.group))||typeof w.groupVisible!=="boolean"
            ||(w.group===""&&w.groupVisible)||(!w.hidden&&w.group&&!w.groupVisible)||!validBounds(w.bounds)) return false;
        if (w.id) seen.add(w.id);
        if (w.hidden) hidden++;
        if (w.group) {
            const prior=groups.get(w.group);
            if (prior && prior.visible!==w.groupVisible) return false;
            groups.set(w.group,{visible:w.groupVisible,count:prior?prior.count+1:1,
                hasVisible:!w.hidden||!!(prior&&prior.hasVisible)});
        }
    }
    // A page is a subset of the same immutable stack observation.
    // Missing members may live on another page; never infer their state.
    if (hidden>summary.hidden || r.windows.length-hidden>summary.windows-summary.hidden
        || groups.size>summary.groups) return false;
    if (r.windows.length===r.total) {
        if (groups.size!==summary.groups) return false;
        for (const g of groups.values())
            if (g.count<2 || g.visible!==g.hasVisible) return false;
    }
    return r.profiles.every(n=>typeof n==="string"&&(n===""||/^[a-z0-9_-]{1,32}$/.test(n)))
        &&new Set(r.profiles).size===r.profiles.length;
}
// Bind the inventory to the exact requested page. Workspace zero means
// the compositor's observed active workspace, not an arbitrary selection.
// Shrinking inventories may legitimately clamp an out-of-range page.
function matchesInventory(r,workspace,page) {
    return integer(workspace,0,9)&&integer(page,0,65535)&&validReply(r)
        &&r.selected===(workspace===0?r.active:workspace)
        &&r.page===Math.min(page,Math.max(0,Math.ceil(r.total/8)-1));
}
function command(r,operation,target) {
    if (!validReply(r)) return null;
    if (operation==="workspace") {
        if (target!==""||r.selected===r.active) return null;
    } else {
        const row=r.windows.find(w=>w.id!==""&&w.id===target);
        if (!row||!["window","group"].includes(operation)||(operation==="group"&&(!row.group||!row.groupVisible))) return null;
    }
    return ["marshmallow-compositor","--group-control","navigate",operation,String(r.active),String(r.selected),target,r.epoch];
}
function movable(r,operation,target) {
    if (!validReply(r)||r.canRelocate!==true||!["window","group"].includes(operation)) return false;
    const row=r.windows.find(w=>w.id!==""&&w.id===target);
    return !!row&&(operation==="window"||!!row.group);
}
function destinations(r) {
    return validReply(r)?r.workspaces.filter(w=>w.number!==r.selected).map(w=>w.number):[];
}
function relocationCommand(r,operation,target,destination) {
    if (!movable(r,operation,target)||!destinations(r).includes(destination)) return null;
    return ["marshmallow-compositor","--group-control","relocate",operation,String(r.active),
        String(r.selected),String(destination),target,r.epoch];
}
function matchesRelocation(r,operation,active,destination) {
    return matchesOutcome(r,operation,active)&&r.destination===destination;
}
function matchesOutcome(r,operation,workspace) {
    return !!r&&r.ok===true&&r.operation===operation&&r.workspace===workspace;
}
function groupNumber(rows,id) {
    const ids=Array.from(new Set(rows.map(w=>w.group).filter(Boolean)));
    return ids.indexOf(id)+1;
}
function safeLabel(text) {
    return text.replace(/[\u0000-\u001f\u007f-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g,"\ufffd");
}

// Edge acceleration in logical pixels per 16ms tick. Outside the viewport
// never scrolls, and short viewports split the edge bands evenly.
function dragScrollDelta(y,height) {
    if (!Number.isFinite(y)||!Number.isFinite(height)||height<=0||y<0||y>=height) return 0;
    const edge=Math.min(56,height/3);
    if (y<edge) return -Math.ceil(16*(edge-y)/edge);
    if (y>height-edge) return Math.ceil(16*(y-height+edge)/edge);
    return 0;
}
