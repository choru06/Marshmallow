// SPDX-License-Identifier: MIT
.pragma library

// Bounded checkpoints per connection, never reinterpret opaque IDs as numbers.
function supported(s) {
    return !!s && ["hyprland","niri"].includes(s.backend)
        && Number.isInteger(s.sessionEpoch) && s.sessionEpoch>0
        && Array.isArray(s.capabilities) && s.capabilities.includes("workspace-list")
        && s.capabilities.includes("window-move-workspace-ref")
        && Array.isArray(s.windows) && Array.isArray(s.workspaces);
}
function unique(rows,id) {
    const matches=rows.filter(row=>row && row.id===id);
    return matches.length===1 ? matches[0] : null;
}
function capture(s) {
    if (!supported(s)) return null;
    const entries=[],seen=new Set();
    for (const row of s.windows) {
        if (!row || typeof row.id!=="string" || !row.id || seen.has(row.id)) return null;
        seen.add(row.id);
        const ws=unique(s.workspaces,row.workspaceRef);
        if (!ws || typeof ws.id!=="string" || !ws.id || typeof ws.output!=="string"
                || !ws.output || typeof row.appId!=="string" || !row.appId) continue;
        entries.push({id:row.id,appId:row.appId,workspaceRef:ws.id,output:ws.output});
        if (entries.length>16) return null;
    }
    return entries.length ? {backend:s.backend,sessionEpoch:s.sessionEpoch,entries:entries} : null;
}
function plan(p,s) {
    if (!p || !supported(s) || p.backend!==s.backend || p.sessionEpoch!==s.sessionEpoch) return null;
    const changes=[];
    for (const entry of p.entries) {
        const row=unique(s.windows,entry.id), dest=unique(s.workspaces,entry.workspaceRef);
        if (!row || row.appId!==entry.appId || !unique(s.workspaces,row.workspaceRef)
                || !dest || dest.output!==entry.output) return null;
        if (row.workspaceRef!==entry.workspaceRef) changes.push(entry);
    }
    return changes;
}
function observed(entry,s) {
    if (!entry || !supported(s)) return false;
    const row=unique(s.windows,entry.id),dest=unique(s.workspaces,entry.workspaceRef);
    return !!row && row.appId===entry.appId && row.workspaceRef===entry.workspaceRef
        && !!dest && dest.output===entry.output;
}

function validSlot(index) {
    return Number.isInteger(index) && index>=0 && index<3;
}
function replaceSlot(slots,index,preset) {
    if (!validSlot(index) || slots[index]===preset) return slots;
    const next=slots.slice();
    next[index]=preset;
    return next;
}
function retainSlots(slots,snapshot) {
    let next=slots;
    for (let index=0;index<slots.length;index++) {
        if (slots[index] && plan(slots[index],snapshot)===null)
            next=replaceSlot(next,index,null);
    }
    return next;
}
function slotSummary(preset,snapshot) {
    if (!preset) return {saved:0,changed:0};
    const changes=plan(preset,snapshot);
    return {saved:preset.entries.length,changed:changes===null ? null : changes.length};
}
