// SPDX-License-Identifier: MIT
.pragma library

// Reads `marshmallow-daemon --auto-rotate` records and decides what the
// rotation lock tile says. The daemon owns the sensor and the rotation; the
// shell only tells it `lock` or `unlock`.

const states = ["locked", "watching", "unavailable", "rotated", "skipped", "failed"];
const rotations = ["normal", "90", "180", "270"];
const reasons = ["several-outputs", "external-output", "unmanaged", "unsupported-session"];
const outputPattern = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/;

// One stdout line to a record, or null for anything unexpected.
function parseRecord(line) {
    if (typeof line !== "string" || line.length > 4096) return null;
    let value;
    try { value = JSON.parse(line); } catch (error) { return null; }
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    if (value.version !== 1 || value.kind !== "auto-rotate" || states.indexOf(value.state) < 0) return null;
    const record = {state: value.state};
    if (value.state === "rotated") {
        if (typeof value.output !== "string" || !outputPattern.test(value.output)
                || rotations.indexOf(value.rotation) < 0) return null;
        record.output = value.output;
        record.rotation = value.rotation;
    } else if (value.state === "skipped") {
        if (reasons.indexOf(value.reason) < 0) return null;
        record.reason = value.reason;
    } else if (value.state === "failed") {
        if (rotations.indexOf(value.rotation) < 0) return null;
        record.rotation = value.rotation;
    }
    return record;
}

// The helper's view after one record. `sensor` is "unknown", "none" or
// "present"; `note` explains why the last turn did not happen.
function apply(view, record) {
    const next = {sensor: view ? view.sensor : "unknown", note: view ? view.note : ""};
    if (!record) return next;
    if (record.state === "unavailable") return {sensor: "none", note: ""};
    if (record.state === "locked" || record.state === "watching") return {sensor: "present", note: ""};
    if (record.state === "rotated") return {sensor: "present", note: ""};
    if (record.state === "skipped") return {sensor: "present", note: record.reason};
    if (record.state === "failed") return {sensor: "present", note: "failed"};
    return next;
}

// The line written to the helper for a lock choice.
function command(locked) {
    return locked === false ? "unlock\n" : "lock\n";
}

// The tile shows only where there is a sensor to follow.
function tileVisible(view) {
    return !!view && view.sensor === "present";
}

function statusText(locked, view) {
    if (locked) return "현재 방향 고정";
    const note = view ? view.note : "";
    if (note === "several-outputs" || note === "external-output") return "외부 화면 연결 중에는 멈춤";
    if (note === "unmanaged" || note === "unsupported-session") return "이 세션에서는 회전 불가";
    if (note === "failed") return "회전하지 못함";
    return "기기 방향을 따름";
}
