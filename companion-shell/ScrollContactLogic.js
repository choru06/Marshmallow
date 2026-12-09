// SPDX-License-Identifier: MIT
.pragma library

// Each acquisition has a unique lease. Clearing a presentation invalidates
// all leases, without reusing IDs that a late release might still carry.
function fresh() { return {next:1, leases:[]}; }
function acquire(state) {
    if (!Number.isSafeInteger(state.next) || state.next >= Number.MAX_SAFE_INTEGER)
        return {state, token:0};
    const token=state.next;
    return {state:{next:token+1,leases:state.leases.concat([token])},token};
}
function release(state, token) {
    if (!Number.isSafeInteger(token) || !state.leases.includes(token)) return state;
    return {next:state.next,leases:state.leases.filter(id=>id!==token)};
}
function clear(state) {
    return state.leases.length ? {next:state.next,leases:[]} : state;
}
