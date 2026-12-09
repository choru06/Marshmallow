// SPDX-License-Identifier: MIT
.pragma library

// Leases and lock state publish atomically. Reset does not reuse IDs.
function fresh() { return {next:1,leases:[],locked:false}; }
function acquire(state) {
    if (!Number.isSafeInteger(state.next) || state.next >= Number.MAX_SAFE_INTEGER)
        return {state,token:0};
    const token=state.next;
    return {state:{next:token+1,leases:state.leases.concat([token]),locked:state.locked},token};
}
function begin(state) {
    return state.leases.length && !state.locked
        ? {next:state.next,leases:state.leases,locked:true} : state;
}
function release(state,token) {
    if (!Number.isSafeInteger(token) || !state.leases.includes(token)) return state;
    const leases=state.leases.filter(id=>id!==token);
    return {next:state.next,leases,locked:leases.length>0 && state.locked};
}
function clear(state) {
    return state.leases.length ? {next:state.next,leases:[],locked:false} : state;
}
