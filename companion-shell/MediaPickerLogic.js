// SPDX-License-Identifier: MIT
.pragma library

// Identity is the actual live instance, never its recycled D-Bus name.
function validChoice(expected, current, live, available) {
    return available === true && !!expected && !!current && expected.epoch === current.epoch
        && expected.source === current.source && !!current.candidate
        && expected.candidate === current.candidate && live.includes(current.candidate);
}
function navigationIndex(index, count, command) {
    if (!Number.isInteger(count) || count <= 0) return -1;
    if (command === "home") return 0;
    if (command === "end") return count - 1;
    if (command !== "up" && command !== "down") return -1;
    if (!Number.isInteger(index) || index < 0 || index >= count)
        return command === "up" ? count - 1 : 0;
    return Math.max(0, Math.min(count - 1, index + (command === "up" ? -1 : 1)));
}
