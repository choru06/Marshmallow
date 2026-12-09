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
    // Capture runs on every window snapshot to expose canSave. Index a
    // larger topology once per call; keep small sessions on the cheap scan.
    const lookup=s.windows.length>=4 && s.workspaces.length>=16 ? indexedLookup() : unique;
    for (const row of s.windows) {
        if (!row || typeof row.id!=="string" || !row.id || seen.has(row.id)) return null;
        seen.add(row.id);
        if (typeof row.appId!=="string" || !row.appId) continue;
        const ws=lookup(s.workspaces,row.workspaceRef);
        if (!ws || typeof ws.id!=="string" || !ws.id || typeof ws.output!=="string"
                || !ws.output) continue;
        entries.push({id:row.id,appId:row.appId,workspaceRef:ws.id,output:ws.output});
        if (entries.length>16) return null;
    }
    return entries.length ? {backend:s.backend,sessionEpoch:s.sessionEpoch,entries:entries} : null;
}
// Build each index lazily for this validation only. Duplicates stay
// ambiguous, even when they refer to the same object. Never retain indexes
// across snapshots: IDs can disappear, move or be reused.
function indexedLookup() {
    const indexes=new Map();
    return (rows,id)=>{
        if (!indexes.has(rows)) {
            const index=new Map();
            for (const row of rows) {
                if (!row) continue;
                const key=row.id;
                index.set(key,index.has(key) ? null : row);
            }
            indexes.set(rows,index);
        }
        // Map treats NaN as equal to itself, unlike the original strict lookup.
        return id===id ? indexes.get(rows).get(id) || null : null;
    };
}
function planWithLookup(p,s,lookup, captureSource = false) {
    if (!p || !supported(s) || p.backend!==s.backend || p.sessionEpoch!==s.sessionEpoch) return null;
    const changes=[];
    for (const entry of p.entries) {
        const row=lookup(s.windows,entry.id), dest=lookup(s.workspaces,entry.workspaceRef);
        const source=row && lookup(s.workspaces,row.workspaceRef);
        if (!row || row.appId!==entry.appId || !source
                || !dest || dest.output!==entry.output) return null;
        if (row.workspaceRef!==entry.workspaceRef)
            changes.push(captureSource ? Object.assign({},entry,{sourceWorkspaceRef:row.workspaceRef,
                sourceOutput:source.output}) : entry);
    }
    return changes;
}
function plan(p,s) {
    return planWithLookup(p,s,p && Array.isArray(p.entries) && p.entries.length>=4 ? indexedLookup() : unique);
}
// Freeze the membership of every queued move at restore initiation, not
// when a later command happens to be dispatched.
function restoreQueue(p,s) {
    return planWithLookup(p,s,p && Array.isArray(p.entries) && p.entries.length>=4 ? indexedLookup() : unique,true);
}
function restoreStepWithLookup(entry,s,lookup) {
    if (!entry || !supported(s)) return "stale";
    const row=lookup(s.windows,entry.id), dest=lookup(s.workspaces,entry.workspaceRef);
    if (!row || row.appId!==entry.appId || !dest || dest.output!==entry.output) return "stale";
    if (row.workspaceRef===entry.workspaceRef) return "done";
    const source=lookup(s.workspaces,row.workspaceRef);
    return entry.arrived!==true && row.workspaceRef===entry.sourceWorkspaceRef && !!source && source.output===entry.sourceOutput
        ? "move" : "stale";
}
function restoreStep(entry,s) {
    return restoreStepWithLookup(entry,s,unique);
}
// Once a queued or in-flight window has reached its destination, never
// claim the original source again. A subsequent move belongs to the user.
function observeRestoreEntryWithLookup(entry,s,lookup) {
    const step=restoreStepWithLookup(entry,s,lookup);
    if (step==="stale") return null;
    return step==="done" && entry.arrived!==true ? Object.assign({},entry,{arrived:true}) : entry;
}
function observeRestoreEntry(entry,s) {
    return observeRestoreEntryWithLookup(entry,s,unique);
}
function observeRestoreQueueWithLookup(entries,s,lookup) {
    let next=entries;
    for (let i=0;i<entries.length;i++) {
        const entry=observeRestoreEntryWithLookup(entries[i],s,lookup);
        if (!entry) return null;
        if (entry!==entries[i]) {
            if (next===entries) next=entries.slice();
            next[i]=entry;
        }
    }
    return next;
}
function observeRestoreQueue(entries,s) {
    return observeRestoreQueueWithLookup(entries,s,entries.length>=4 ? indexedLookup() : unique);
}
// One snapshot, one validation transaction. Share the lazy, duplicate-aware
// indexes with the pending move; never cache identity across observations.
function observeRestoreTransaction(entries,pending,s) {
    const lookup=entries.length+(pending ? 1 : 0)>=4 ? indexedLookup() : unique;
    const next=observeRestoreQueueWithLookup(entries,s,lookup);
    if (!next) return null;
    const current=pending ? observeRestoreEntryWithLookup(pending,s,lookup) : null;
    return pending && !current ? null : {remaining:next,pending:current};
}
function observed(entry,s) {
    if (!entry || !supported(s)) return false;
    const row=unique(s.windows,entry.id),dest=unique(s.workspaces,entry.workspaceRef);
    return !!row && row.appId===entry.appId && row.workspaceRef===entry.workspaceRef
        && !!dest && dest.output===entry.output;
}

// Names belong to the live checkpoint, never a workspace ID or a saved file.
function normalizedName(value) {
    if (typeof value!=="string" || /[\u0000-\u001f\u007f-\u009f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069]/.test(value)) return null;
    const name=value.trim();
    return name.length<=32 ? name : null;
}
function slotName(preset) {
    return preset && typeof preset.name==="string" ? preset.name : "";
}
function renameSlot(slots,index,expected,value) {
    if (!validSlot(index) || !expected || slots[index]!==expected) return slots;
    const name=normalizedName(value);
    if (name===null || slotName(expected)===name) return slots;
    return replaceSlot(slots,index,Object.assign({},expected,{name:name}));
}
function slotLabel(preset,index) {
    const name=slotName(preset);
    return "배치 " + (index+1) + (name ? " · " + name : "")
        + " · " + (preset ? "창 " + preset.entries.length + "개" : "비어 있음");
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
    // Small checkpoints are cheaper to scan directly than to index.
    let count=0;
    for (const preset of slots) if (preset && Array.isArray(preset.entries)) count+=preset.entries.length;
    const lookup=count>=4 ? indexedLookup() : unique;
    for (let index=0;index<slots.length;index++) {
        if (slots[index] && planWithLookup(slots[index],snapshot,lookup)===null)
            next=replaceSlot(next,index,null);
    }
    return next;
}
function slotSummary(preset,snapshot) {
    if (!preset) return {saved:0,changed:0};
    const changes=plan(preset,snapshot);
    return {saved:preset.entries.length,changed:changes===null ? null : changes.length};
}
