// SPDX-License-Identifier: MIT
.pragma library

// Read-only operating-system and firmware update status (marshmallow-daemon
// --helper system-updates). The Marshmallow bundle's own updates are separate.

// Dedicated updaters first, then software centres that have an updates page.
var updateToolIds = ["update-manager", "mintupdate", "org.gnome.Software", "org.kde.discover",
    "io.elementary.appcenter", "org.manjaro.pamac.manager", "pamac-manager"];

function count(value) {
    return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 && value <= 1000000;
}

// Seconds, as PackageKit keeps them in an unsigned 32-bit field.
function seconds(value) {
    return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 && value < 4294967295;
}

function reason(value) {
    return ["absent", "timeout", "failed"].indexOf(value) >= 0;
}

// The daemon's reply, or null for anything it would not send.
function validStatus(value) {
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    const packages = value.packages, firmware = value.firmware;
    if (!packages || typeof packages !== "object" || !firmware || typeof firmware !== "object") return null;
    if (packages.state === "ok") {
        if (!count(packages.count) || !count(packages.security) || packages.security > packages.count
                || !(packages.refreshedAgo === null || seconds(packages.refreshedAgo)))
            return null;
    } else if (!reason(packages.state)) return null;
    if (firmware.state === "ok") {
        if (!count(firmware.count) || typeof firmware.rebootPending !== "boolean") return null;
    } else if (!reason(firmware.state)) return null;
    return value;
}

function packageText(packages) {
    if (!packages) return "시스템 업데이트: 확인되지 않음";
    switch (packages.state) {
    case "ok":
        if (packages.count === 0) return "시스템 업데이트 없음";
        return packages.security > 0
            ? "시스템 업데이트 " + packages.count + "개(보안 " + packages.security + "개)"
            : "시스템 업데이트 " + packages.count + "개";
    case "absent": return "PackageKit이 없어 시스템 업데이트를 확인할 수 없습니다.";
    case "timeout": return "PackageKit이 제때 응답하지 않았습니다. 잠시 후 다시 확인하세요.";
    default: return "시스템 업데이트를 확인하지 못했습니다.";
    }
}

function firmwareText(firmware) {
    if (!firmware) return "펌웨어 업데이트: 확인되지 않음";
    switch (firmware.state) {
    case "ok":
        return firmware.count === 0 ? "펌웨어 업데이트 없음"
            : "펌웨어 업데이트 " + firmware.count + "개";
    case "absent": return "fwupd가 없어 펌웨어 업데이트를 확인할 수 없습니다.";
    case "timeout": return "fwupd가 제때 응답하지 않았습니다. 잠시 후 다시 확인하세요.";
    default: return "펌웨어 업데이트를 확인하지 못했습니다.";
    }
}

function rebootText(firmware) {
    return firmware && firmware.state === "ok" && firmware.rebootPending
        ? "재시작해야 적용되는 펌웨어 작업이 있습니다." : "";
}

// How long ago PackageKit last refreshed its package lists.
function ageText(value) {
    if (!seconds(value)) return "알 수 없음";
    if (value < 60) return "방금";
    if (value < 3600) return Math.floor(value / 60) + "분 전";
    if (value < 86400) return Math.floor(value / 3600) + "시간 전";
    return Math.floor(value / 86400) + "일 전";
}

function refreshedText(packages) {
    if (!packages || packages.state !== "ok") return "";
    return "패키지 목록 갱신: " + ageText(packages.refreshedAgo);
}

// Local wall-clock time of the read, as "14:05".
function checkedText(date) {
    if (!date || typeof date.getTime !== "function" || isNaN(date.getTime())) return "";
    const pad = number => (number < 10 ? "0" : "") + number;
    return "확인 시각 " + pad(date.getHours()) + ":" + pad(date.getMinutes());
}

// The first installed update tool, by preference, or null.
function updateTool(entries) {
    if (!entries || typeof entries.length !== "number") return null;
    let best = null, rank = updateToolIds.length;
    for (let i = 0; i < entries.length && i < 10000; ++i) {
        const entry = entries[i];
        if (!entry || entry.noDisplay === true) continue;
        const at = updateToolIds.indexOf(String(entry.id));
        if (at >= 0 && at < rank) {
            best = entry;
            rank = at;
        }
    }
    return best;
}

function toolName(entry) {
    const name = entry ? String(entry.name || entry.id || "") : "";
    return name.length > 64 || /[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/.test(name) ? "" : name;
}

function toolText(entry) {
    if (!entry) return "설치된 업데이트 도구를 찾지 못했습니다. 배포판의 업데이트 방법을 확인하세요.";
    const name = toolName(entry);
    return name ? name + " 열기" : "업데이트 도구 열기";
}
