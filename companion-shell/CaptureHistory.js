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

// Forgetting is a projection of the in-memory list; no filesystem operation.
function forget(history, path) {
    return find(history,path) ? history.filter(row=>row.path !== path) : history;
}

// The same path may be replaced, and the implicit latest selection can move.
// Never retarget a press to a new record.
function sameTarget(history, selected, target) {
    return !!target && selected === target && find(history,target.path) === target;
}

// capture.py names files with the local time of the capture.
function capturedAt(file) {
    const match = typeof file === "string" && /^marshmallow-(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})-/.exec(file);
    if (!match) return null;
    const [y, mo, d, h, mi, s] = match.slice(1).map(Number);
    const value = new Date(y, mo - 1, d, h, mi, s);
    if (value.getFullYear() !== y || value.getMonth() !== mo - 1 || value.getDate() !== d
            || value.getHours() !== h || value.getMinutes() !== mi || value.getSeconds() !== s) return null;
    return value;
}

function pad(n) { return (n < 10 ? "0" : "") + n; }

// "방금", "5분 전", "2시간 전"; after a day, or when the clock is unknown or
// behind the capture, the absolute local time instead of a made-up age.
function relativeTime(file, now) {
    const taken = capturedAt(file);
    if (!taken) return "";
    const absolute = (taken.getMonth() + 1) + "월 " + taken.getDate() + "일 "
        + pad(taken.getHours()) + ":" + pad(taken.getMinutes());
    if (!now || typeof now.getTime !== "function" || isNaN(now.getTime())) return absolute;
    const seconds = (now.getTime() - taken.getTime()) / 1000;
    // A minute clock can lag the capture by up to a minute.
    if (seconds < -60 || seconds >= 24 * 3600) return absolute;
    if (seconds < 60) return "방금";
    if (seconds < 3600) return Math.floor(seconds / 60) + "분 전";
    return Math.floor(seconds / 3600) + "시간 전";
}

// Announce the delay once at the start, every ten seconds and each of the
// last five, not on every tick of the visible count.
function countdownNotice(seconds, total) {
    if (!Number.isInteger(seconds) || seconds <= 0) return "";
    if (seconds !== total && seconds > 5 && seconds % 10 !== 0) return "";
    return seconds + "초 뒤 캡처합니다.";
}
