// SPDX-License-Identifier: MIT
.pragma library

// Settings → 키 저장소 (marshmallow-daemon --helper keyring-status and
// keyring-lock ID --confirm). Only whether a Secret Service answers and which
// collections are locked: no item, attribute or secret is ever listed, and
// nothing is unlocked from the shell.

var states = ["absent", "locked", "unlocked", "no-default"];

function collectionId(value) {
    return typeof value === "string" && /^[A-Za-z0-9_]{1,255}$/.test(value);
}

// The status value, or null for anything the daemon would not send.
function observed(value) {
    if (!value || typeof value !== "object" || Array.isArray(value) || states.indexOf(value.state) < 0) return null;
    if (!Array.isArray(value.collections) || value.collections.length > 64) return null;
    if (value.state === "absent") {
        if (value.collections.length || value.default !== null) return null;
        return {state: "absent", activatable: value.activatable === true, collections: [], defaultId: null};
    }
    const rows = [], seen = {};
    for (const row of value.collections) {
        if (!row || typeof row !== "object" || !collectionId(row.id) || seen[row.id]
                || typeof row.label !== "string" || row.label.length < 1 || row.label.length > 256
                || /[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]/.test(row.label)
                || typeof row.locked !== "boolean" || typeof row.default !== "boolean") return null;
        seen[row.id] = true;
        rows.push({id: row.id, label: row.label, locked: row.locked, isDefault: row.default});
    }
    const defaults = rows.filter(row => row.isDefault);
    if (defaults.length > 1) return null;
    const chosen = defaults.length ? defaults[0] : null;
    if (value.default !== (chosen ? chosen.id : null)) return null;
    const expected = !chosen ? "no-default" : chosen.locked ? "locked" : "unlocked";
    if (value.state !== expected) return null;
    return {state: value.state, activatable: false, collections: rows, defaultId: chosen ? chosen.id : null};
}

function summaryText(snapshot) {
    if (!snapshot) return "";
    switch (snapshot.state) {
    case "absent":
        return snapshot.activatable
            ? "키 저장소 서비스가 아직 실행 중이 아닙니다. 암호를 저장하는 앱이 요청하면 시작됩니다."
            : "키 저장소 서비스(Secret Service)가 없어 상태를 표시할 수 없습니다.";
    case "locked": return "기본 키 저장소: 잠김";
    case "unlocked": return "기본 키 저장소: 열림";
    default:
        return snapshot.collections.length ? "기본 키 저장소가 지정되어 있지 않습니다." : "만들어진 키 저장소가 없습니다.";
    }
}

function stateText(row) {
    return row.locked ? "잠김" : "열림";
}

function rowName(row) {
    return row.isDefault ? row.label + " · 기본" : row.label;
}

// The collection the user confirmed, only if it is still listed and open.
function lockable(snapshot, id) {
    if (!snapshot || !collectionId(id)) return null;
    return snapshot.collections.find(row => row.id === id && !row.locked) || null;
}

function lockedText(snapshot, id, label) {
    const row = snapshot ? snapshot.collections.find(item => item.id === id) : null;
    if (row && row.locked)
        return "‘" + label + "’ 키 저장소를 잠갔습니다. 다시 열 때는 키 저장소가 직접 암호를 묻습니다.";
    return "잠금 결과를 확인하지 못했습니다. 다시 확인하세요.";
}

function failureText(error, message) {
    if (["keyring-unavailable", "keyring-unconfirmed", "keyring-lock-unconfirmed", "keyring-lock-prompt",
         "keyring-lock-failed", "keyring-changed", "keyring-collection"].indexOf(error) >= 0
            && typeof message === "string" && message.length > 0 && message.length <= 200
            && !/[\x00-\x1f\x7f-\x9f]/.test(message)) return message;
    if (error === "timeout") return "키 저장소가 제때 응답하지 않았습니다. 다시 확인하세요.";
    return "키 저장소 상태를 확인하지 못했습니다. 다시 확인하세요.";
}
