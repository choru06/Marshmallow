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

// A single short-lived undo snapshot for the most recent explicit removal.
var forgetUndoMilliseconds = 30000;
function forgetSnapshot(history, path, now) {
    if (!Number.isSafeInteger(now) || now < 0) return null;
    const after = forget(history,path);
    return after === history ? null : {before:history, after:after, path:path, startedAt:now};
}
function restoreForgotten(history, snapshot, now) {
    if (!snapshot || !Number.isSafeInteger(now) || now < snapshot.startedAt
            || now - snapshot.startedAt >= forgetUndoMilliseconds
            || history.length !== snapshot.after.length
            || !history.every((row,index) => row === snapshot.after[index])) return null;
    return snapshot.before;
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

function validMarkDimensions(value) {
    return !!value && Number.isSafeInteger(value.width) && Number.isSafeInteger(value.height)
        && value.width > 0 && value.height > 0 && value.width * value.height <= 16000000;
}

function validMarkPreview(value) {
    return validMarkDimensions(value)
        && typeof value.token === "string" && /^[0-9a-f]{64}$/.test(value.token) && value.token.length === 64
        && typeof value.png === "string" && value.png.length <= 699052 && value.png.length % 4 === 0
        && value.png.startsWith("iVBORw0KGgo") && /^[A-Za-z0-9+/]+={0,2}$/.test(value.png)
        && !/\s/.test(value.png);
}

function markRect(values, preview) {
    if (!validMarkDimensions(preview) || !Array.isArray(values) || values.length !== 4
            || !values.every(v => typeof v === "string" && /^(0|[1-9][0-9]{0,7})$/.test(v) && !/\s/.test(v))) return null;
    const [left, top, right, bottom] = values.map(Number);
    return left < right && top < bottom && right <= preview.width && bottom <= preview.height
        ? {left, top, right, bottom} : null;
}

// Work in original pixel coordinates; cover every intersected pixel.
function dragMark(x1, y1, x2, y2, width, height, preview) {
    if (!validMarkDimensions(preview) || ![x1,y1,x2,y2,width,height].every(Number.isFinite)
            || width <= 0 || height <= 0) return null;
    const bound = (n, max) => Math.max(0, Math.min(max, n));
    const l = bound(Math.min(x1,x2),width), r = bound(Math.max(x1,x2),width);
    const t = bound(Math.min(y1,y2),height), b = bound(Math.max(y1,y2),height);
    if (r <= l || b <= t) return null;
    return [Math.floor(l/width*preview.width), Math.floor(t/height*preview.height),
        Math.ceil(r/width*preview.width), Math.ceil(b/height*preview.height)].map(String);
}

// A drag belongs to the original preview lease and painted coordinate plane.
// Do not reinterpret its origin after a resize, scroll, transform or new image.
function sameMarkDrag(snapshot, owner, preview, kind, plane) {
    return !!snapshot && !!owner && !!preview && snapshot.owner === owner
        && snapshot.preview === preview && snapshot.kind === kind
        && Array.isArray(snapshot.plane) && Array.isArray(plane)
        && snapshot.plane.length === 8 && plane.length === 8
        && snapshot.plane.every((value,index) => Number.isFinite(value)
            && Number.isFinite(plane[index]) && Math.abs(value-plane[index]) <= 0.000001);
}
