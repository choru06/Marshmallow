// SPDX-License-Identifier: MIT
.pragma library

// What the top-bar privacy indicator shows: the microphone, camera and screen
// sharing that are in use now, and which app uses each. A kind that cannot be
// observed is reported as unknown, never as idle, and an app is never guessed.

const KINDS = [["microphone", "마이크"], ["camera", "카메라"], ["screen", "화면 공유"]];
const MAX_PER_KIND = 8;
const MAX_LABEL = 48;
const UNKNOWN_APP = "확인할 수 없는 앱";

// Control, format and bidi characters can hide or reorder an app's name.
function cleanLabel(value) {
    if (typeof value !== "string") return "";
    const words = value.replace(/[\u0000-\u001f\u007f-\u009f\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]/g, " ")
        .split(/\s+/).filter(word => word.length > 0);
    const chars = Array.from(words.join(" "));
    return chars.length > MAX_LABEL ? chars.slice(0, MAX_LABEL).join("") + "…" : chars.join("");
}

function validApps(list) {
    if (!Array.isArray(list) || list.length > 16) return null;
    const apps = [];
    for (const entry of list) {
        if (!entry || typeof entry !== "object") return null;
        if (entry.app !== null && typeof entry.app !== "string") return null;
        if (entry.pid !== null && !(Number.isSafeInteger(entry.pid) && entry.pid > 0)) return null;
        apps.push({app: entry.app, pid: entry.pid});
    }
    return apps;
}

// One daemon reply ({ok, value}) from `--helper media-privacy`, or null.
function decodeSnapshot(result) {
    if (!result || result.ok !== true || !result.value || typeof result.value !== "object") return null;
    const value = result.value;
    if (value.schema !== 1 || typeof value.available !== "boolean") return null;
    const camera = validApps(value.camera), screen = validApps(value.screen);
    if (!camera || !screen) return null;
    if (!value.available) {
        const reason = ["pw-dump-missing", "pw-dump-failed", "invalid-output"].includes(value.reason) ? value.reason : "unknown";
        return {available: false, reason: reason, camera: [], screen: []};
    }
    return {available: true, reason: "", camera: camera, screen: screen};
}

// Rows for the list: one per kind and app name, microphone first.
function entries(microphone, camera, screen) {
    const sources = {microphone: microphone, camera: camera, screen: screen};
    const rows = [];
    for (const [kind, label] of KINDS) {
        const seen = new Set();
        for (const entry of Array.isArray(sources[kind]) ? sources[kind] : []) {
            const app = cleanLabel(entry && entry.app) || UNKNOWN_APP;
            if (seen.has(app) || seen.size >= MAX_PER_KIND) continue;
            seen.add(app);
            rows.push({key: kind + ":" + app, kind: kind, kindLabel: label, app: app, text: label + " · " + app});
        }
    }
    return rows;
}

function kinds(rows) {
    const found = {microphone: false, camera: false, screen: false};
    for (const row of Array.isArray(rows) ? rows : [])
        if (row && Object.prototype.hasOwnProperty.call(found, row.kind)) found[row.kind] = true;
    return found;
}

// The chip's spoken name: what is in use, then what pressing it does.
function chipName(rows, expanded) {
    const inUse = kinds(rows);
    const names = KINDS.filter(([kind]) => inUse[kind]).map(([, label]) => label);
    if (!names.length) return "";
    return names.join("·") + " 사용 중, " + (expanded ? "앱 목록 닫기" : "앱 목록 열기");
}

// A note when part of the picture cannot be seen. Empty when all is known.
function unknownNote(supported, snapshot) {
    if (supported !== true) return "카메라와 화면 공유는 이 세션에서 확인할 수 없습니다";
    if (snapshot && snapshot.available === false) return "카메라와 화면 공유 사용 여부를 확인할 수 없습니다";
    return "";
}

// Links whose ends both carry no audio: video (or MIDI) in the PipeWire graph.
// Only a cheap signal that a camera or a screen cast may have started.
function videoLinkCount(ready, links) {
    if (ready !== true || !links) return 0;
    let count = 0;
    for (let i = 0; i < links.length; ++i) {
        const link = links[i];
        if (link && link.source && link.target && !link.source.audio && !link.target.audio) ++count;
    }
    return count;
}

// Milliseconds between snapshots; 0 stops polling. Quick only while something
// is in use or video is flowing, slow otherwise, never while locked.
function pollInterval(watching, videoActive, videoLinks) {
    if (watching !== true) return 0;
    if (videoActive === true) return 5000;
    if (videoLinks > 0) return 10000;
    return 30000;
}
