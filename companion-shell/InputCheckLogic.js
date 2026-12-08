// SPDX-License-Identifier: MIT
.pragma library

// Fixed test targets only. No text, timestamps, event history or device IDs.
var keys = ["a","left","right","up","down","space","enter","backspace","shift","ctrl","alt","delete","home","end","page-up","page-down"];
var pointer = ["left-click","right-click","middle-click","wheel-up","wheel-down","wheel-left","wheel-right","back-click","forward-click"];
function fresh() { return {seen:[], held:[], pointer:[]}; }
function keyDown(state,id,repeat) {
    if (!keys.includes(id) || repeat || state.held.includes(id)) return state;
    return {seen:keys.filter(key=>key===id || state.seen.includes(key)),
        held:keys.filter(key=>key===id || state.held.includes(key)),pointer:state.pointer};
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
    // Some touchpads provide only pixels; do not count the same axis twice.
    const x = angleX || pixelX, y = angleY || pixelY;
    return [y>0?"wheel-up":y<0?"wheel-down":"", x>0?"wheel-left":x<0?"wheel-right":""].filter(Boolean);
}

// One immutable state publication per wheel event, even when both axes move.
// Never retain an event, sequence, position or timestamp.
function observePointers(state, ids) {
    const targets = pointer.filter(id => state.pointer.includes(id) || ids.includes(id));
    if (targets.length === state.pointer.length) return state;
    return {seen:state.seen, held:state.held, pointer:targets};
}
function coverage(state) {
    return {keys:state.seen.length / keys.length, pointer:state.pointer.length / pointer.length};
}
function contactValid(start, current, testing, sameButton) {
    return testing === true && sameButton === true && Number.isSafeInteger(start)
        && start >= 0 && start === current;
}
