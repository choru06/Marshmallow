// SPDX-License-Identifier: MIT
.pragma library

// Project only fields needed by Settings. In particular a model, firmware
// string, device path, warning token or service error is never UI text.
function count(n, limit = Number.MAX_SAFE_INTEGER) {
    return Number.isSafeInteger(n) && n >= 0 && n <= limit ? n : null;
}
function driveRow(drive, ordinal, nowMs) {
    const smart = drive?.smart;
    if (!Number.isSafeInteger(drive?.size) || drive.size <= 0 || !smart
            || !["ata", "nvme", null].includes(smart.source)
            || !["ok", "warning", "failing", "unknown", "unsupported", "disabled",
                 "not-collected", "not-reported"].includes(smart.state)
            || (smart.source === null) !== (smart.state === "not-reported")) return null;
    const ata = smart.source === "ata", nvme = smart.source === "nvme";
    const node = Array.isArray(drive.devices) ? drive.devices[0] : null;
    const named = typeof node === "string" && node.length <= 24
        && /^(?:[shv]d[a-z]{1,3}|xvd[a-z]{1,3}|nvme\d+n\d+|mmcblk\d+)$/.test(node);
    const hasRecord = ["ok", "warning", "failing", "unknown"].includes(smart.state);
    const updatedMs = hasRecord && Number.isSafeInteger(smart.updatedAt) && smart.updatedAt > 0
        && smart.updatedAt * 1000 <= nowMs ? smart.updatedAt * 1000 : null;
    const temperatureC = hasRecord && Number.isInteger(smart.temperatureC)
        && smart.temperatureC >= -40 && smart.temperatureC <= 150 ? smart.temperatureC : null;
    const log = !nvme ? "" : ["read", "skipped", "denied"].includes(smart.log) ? smart.log : "unavailable";
    const read = hasRecord && log === "read";
    const badSectors = hasRecord && ata ? count(smart.badSectors) : null;
    const mediaErrors = read ? count(smart.mediaErrors) : null;
    const percentUsed = read ? count(smart.percentUsed, 255) : null;
    const spare = read ? count(smart.availableSpare, 100) : null;
    const threshold = read ? count(smart.spareThreshold, 100) : null;
    // Rust owns the warning policy. Never promote a row or suppress a
    // warning; an incomplete or contradictory success cannot clear a disk.
    const complete = updatedMs !== null && temperatureC !== null
        && (smart.missing === undefined || (Array.isArray(smart.missing) && !smart.missing.length))
        && (ata ? smart.log === undefined && badSectors !== null && count(smart.failingAttributes) !== null
                : read && Array.isArray(smart.criticalWarnings) && percentUsed !== null
                    && spare !== null && threshold !== null && mediaErrors !== null);
    const clear = complete && (ata ? badSectors === 0 && smart.failingAttributes === 0
        : !smart.criticalWarnings.length && percentUsed < 100 && spare >= threshold && mediaErrors === 0);
    const state = smart.state === "ok" && !clear ? "unknown" : smart.state;
    return {ordinal, source: smart.source || "", size: drive.size, node: named ? node : "",
            state, log, updatedMs, temperatureC, badSectors, mediaErrors, percentUsed,
            powerOnHours: hasRecord ? count(smart.powerOnHours) || null : null,
            partial: !complete || state === "unknown"};
}

function observed(value, nowMs = Date.now()) {
    if (!Array.isArray(value?.drives) || value.drives.length > 32
            || typeof value.partial !== "boolean" || typeof value.truncated !== "boolean") return null;
    const failing = [], warning = [], other = [];
    let partial = value.partial || value.truncated;
    for (let i = 0; i < value.drives.length; ++i) {
        const row = driveRow(value.drives[i], i + 1, nowMs);
        if (!row) {
            partial = true;
            continue;
        }
        partial = partial || row.partial;
        const group = row.state === "failing" ? failing : row.state === "warning" ? warning : other;
        group.push(row);
    }
    return {rows: failing.concat(warning, other), warnings: failing.length + warning.length,
            partial, truncated: value.truncated};
}
