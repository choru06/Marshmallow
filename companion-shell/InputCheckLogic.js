// SPDX-License-Identifier: MIT
.pragma library

// Fixed test targets only. No text, timestamps, event history or device IDs.
var keys = ["a","left","right","up","down","space","enter","backspace","shift","ctrl","alt","delete","home","end","page-up","page-down"];
// Basic mode preserves the compact original test. Other groups are opt-in.
var letters = "abcdefghijklmnopqrstuvwxyz".split("");
var numbers = "0123456789".split("").concat("0123456789".split("").map(digit => "num-" + digit));
var functions = Array.from({length:12}, (_, index) => "f" + (index + 1));
var allKeys = keys.concat(letters.filter(key => !keys.includes(key)), numbers, functions);
var pointer = ["left-click","right-click","middle-click","wheel-up","wheel-down","wheel-left","wheel-right","back-click","forward-click","double-click"];
function keyTargets(group) {
    switch (group) {
    case "basic": return keys;
    case "letters": return letters;
    case "numbers": return numbers;
    case "functions": return functions;
    default: return [];
    }
}
function seenCount(state, group) {
    return keyTargets(group).filter(key => state.seen.includes(key)).length;
}
// Counts only: never export key identities, ordering or held states.
function summaryCounts(state) {
    const result = {};
    for (const group of ["basic","letters","numbers","functions"])
        result[group] = {seen:seenCount(state,group),total:keyTargets(group).length};
    result.keyboard = {seen:state.seen.length,total:allKeys.length};
    result.pointer = {seen:state.pointer.length,total:pointer.length};
    return result;
}
function fresh() { return {seen:[], held:[], pointer:[]}; }
function keyDown(state,id,repeat,group="basic") {
    if (!keyTargets(group).includes(id) || repeat || state.held.includes(id)) return state;
    return {seen:allKeys.filter(key=>key===id || state.seen.includes(key)),
        held:allKeys.filter(key=>key===id || state.held.includes(key)),pointer:state.pointer};
}
function keyUp(state,id,repeat) {
    if (repeat || !state.held.includes(id)) return state;
    return {seen:state.seen,held:state.held.filter(key=>key!==id),pointer:state.pointer};
}
function releaseKeys(state) {
    return state.held.length ? {seen:state.seen,held:[],pointer:state.pointer} : state;
}
function observePointer(state,id) {
    if (!pointer.includes(id) || state.pointer.includes(id)) return state;
    return {seen:state.seen,held:state.held,pointer:pointer.filter(target=>target===id || state.pointer.includes(target))};
}
function wheelDirections(angleX,angleY,pixelX,pixelY) {
    if (![angleX,angleY,pixelX,pixelY].every(Number.isFinite)) return [];
    // Pixel motion is the more precise Qt scrolling channel. Angle deltas
    // may be synthesized or quantized; fall back independently per axis.
    const x = pixelX || angleX, y = pixelY || angleY;
    return [y>0?"wheel-up":y<0?"wheel-down":"", x>0?"wheel-left":x<0?"wheel-right":""].filter(Boolean);
}

// One immutable state publication per wheel event, even when both axes move.
// Never retain an event, sequence, position or timestamp.
function observePointers(state, ids) {
    const targets = pointer.filter(id => state.pointer.includes(id) || ids.includes(id));
    if (targets.length === state.pointer.length) return state;
    return {seen:state.seen, held:state.held, pointer:targets};
}
// The keyboard track is next to the selected group's grid, not the
// session-wide summary. Both paint and speech use the same counts.
function coverage(state, group="basic") {
    const targets = keyTargets(group);
    const seen = seenCount(state,group);
    return {keys:targets.length ? seen / targets.length : 0,
        pointer:pointer.filter(id => state.pointer.includes(id)).length / pointer.length,
        keySeen:seen,keyTotal:targets.length};
}
// Only live numeric pressure is displayed; zero does not establish
// hardware capability, and invalid values are not fabricated.
function penPressure(value) {
    return Number.isFinite(value) && value >= 0 && value <= 1 ? Math.round(value * 100) : null;
}
function contactValid(start, current, testing, sameButton) {
    return testing === true && sameButton === true && Number.isSafeInteger(start)
        && start >= 0 && start === current;
}


// Touch diagnostics: only a fresh down owns a live point. Position and ID
// exist solely during that contact; the retained result is fixed flags/count.
var touchTargets = ["contact","motion","release","multi"];
var penTargets = ["hover","contact","pressure"];
function freshTouch() { return {contacts:[], seen:[], peak:0}; }
function clearTouch(state) {
    return state.contacts.length ? {contacts:[],seen:state.seen,peak:state.peak} : state;
}
function fixedFlags(targets, seen, added) {
    const next=targets.filter(id=>seen.includes(id)||added.includes(id));
    return next.length===seen.length ? seen : next;
}
function touchPhase(state, phase, points) {
    if (phase==="cancel") return clearTouch(state);
    if (!["down","move","up"].includes(phase) || !points) return state;
    let contacts=state.contacts.slice(), seen=state.seen, peak=state.peak;
    for (const p of points) {
        if (!p || !Number.isSafeInteger(p.pointId) || p.pointId<0) continue;
        const index=contacts.findIndex(c=>c.id===p.pointId);
        if (phase==="up") {
            if (index<0) continue;
            contacts.splice(index,1);
            seen=fixedFlags(touchTargets,seen,["release"]);
            continue;
        }
        if (!Number.isFinite(p.x)||!Number.isFinite(p.y)) continue;
        if (phase==="down") {
            if (index>=0 || contacts.length>=10) continue;
            contacts.push({id:p.pointId,x:p.x,y:p.y,startX:p.x,startY:p.y});
            peak=Math.max(peak,contacts.length);
            seen=fixedFlags(touchTargets,seen,peak>=2?["contact","multi"]:["contact"]);
        } else if (index>=0) {
            const old=contacts[index];
            if (old.x===p.x && old.y===p.y) continue;
            contacts[index]={id:old.id,x:p.x,y:p.y,startX:old.startX,startY:old.startY};
            if (Math.hypot(p.x-old.startX,p.y-old.startY)>=8)
                seen=fixedFlags(touchTargets,seen,["motion"]);
        }
    }
    if (contacts.length===state.contacts.length && contacts.every((c,i)=>c===state.contacts[i])
            && seen===state.seen && peak===state.peak) return state;
    return {contacts,seen,peak};
}
function observePen(seen, kind, pressure) {
    if (kind==="hover") return fixedFlags(penTargets,seen,["hover"]);
    if (kind!=="contact") return seen;
    // A numeric sample, including zero, does not establish sensor support.
    return fixedFlags(penTargets,seen,penPressure(pressure)===null?["contact"]:["contact","pressure"]);
}
function deviceSummary(touch, pen) {
    return {touch:{seen:touchTargets.filter(id=>touch.seen.includes(id)).length,total:touchTargets.length,
        peak:touch.peak},pen:{seen:penTargets.filter(id=>pen.includes(id)).length,total:penTargets.length}};
}


// Scan codes are used only as a volatile identity for an accepted, held
// test key. The fixed observation and copied report never contain them.
// Qt may omit a native code; then use the semantic key and keypad bit.
function keySource(scan, key, keypad) {
    if (Number.isInteger(scan) && scan>0 && scan<=0xffffffff) return "s:"+scan;
    if (!Number.isInteger(key) || key<=0 || key>0x7fffffff) return "";
    return "k:"+key+":"+(keypad===true?1:0);
}
function keyContact(observation, sources, source, id, down, repeat, group) {
    if (!source) return {observation,sources,accepted:false};
    const held=sources.find(entry=>entry.source===source);
    if (down) {
        if (held) return {observation,sources,accepted:true};
        if (!keyTargets(group).includes(id)) return {observation,sources,accepted:false};
        if (repeat) return {observation,sources,accepted:true};
        if (sources.length>=128) return {observation,sources,accepted:true};
        return {observation:keyDown(observation,id,false,group),
            sources:sources.concat([{source,id}]),accepted:true};
    }
    if (!held) return {observation,sources,accepted:false};
    if (repeat) return {observation,sources,accepted:true};
    const remaining=sources.filter(entry=>entry.source!==source);
    return {observation:remaining.some(entry=>entry.id===held.id)
            ? observation : keyUp(observation,held.id,false),
        sources:remaining,accepted:true};
}
