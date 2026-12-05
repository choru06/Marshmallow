// SPDX-License-Identifier: MIT
.pragma library

// The shell remembers only validated results of its own explicit captures.
var limit = 8;

function remember(history, value) {
    return [value].concat(history.filter(row => row.path !== value.path)).slice(0, limit);
}

function find(history, key) {
    if (typeof key !== "string" || !key) return null;
    return history.find(row => row.path === key) || null;
}
