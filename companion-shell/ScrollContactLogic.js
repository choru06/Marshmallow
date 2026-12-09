// SPDX-License-Identifier: MIT
.pragma library

// Leases and lock state publish atomically. Reset does not reuse IDs.
// An episode identifies a continuous locked interval, including reentrant
// lease additions/removals. A later begin must not announce an old episode.
function fresh() { return {next:1,leases:[],locked:false,episode:0}; }
function acquire(state) {
    if (!Number.isSafeInteger(state.next) || state.next >= Number.MAX_SAFE_INTEGER)
        return {state,token:0};
    const token=state.next;
    return {state:{next:token+1,leases:state.leases.concat([token]),locked:state.locked,episode:state.episode},token};
}
function begin(state) {
    return state.leases.length && !state.locked
        ? {next:state.next,leases:state.leases,locked:true,episode:state.next} : state;
}
function release(state,token) {
    if (!Number.isSafeInteger(token) || !state.leases.includes(token)) return state;
    const leases=state.leases.filter(id=>id!==token);
    const locked=leases.length>0 && state.locked;
    return {next:state.next,leases,locked,episode:locked?state.episode:0};
}
function clear(state) {
    return state.leases.length ? {next:state.next,leases:[],locked:false,episode:0} : state;
}
