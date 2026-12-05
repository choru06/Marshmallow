// SPDX-License-Identifier: MIT
.pragma library

function object(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
}
function owns(value, key) {
    return object(value) && Object.prototype.hasOwnProperty.call(value, key);
}
function validPercent(value) {
    return Number.isInteger(value) && value >= 0 && value <= 100;
}
function validReading(value) {
    if (value === null) return true;
    if (!object(value) || !(value.cpuPercent === null || validPercent(value.cpuPercent))) return false;
    const memory = [value.memPercent, value.memUsedMb, value.memTotalMb];
    return memory.every(item => item === null) || (validPercent(value.memPercent)
        && Number.isSafeInteger(value.memUsedMb) && value.memUsedMb >= 0
        && Number.isSafeInteger(value.memTotalMb) && value.memTotalMb >= value.memUsedMb);
}
function decodeRecord(record) {
    if (!object(record) || record.version !== 1 || record.kind !== "device"
            || record.service !== "system-metrics" || record.ok !== true || !object(record.value)) return null;
    const value = record.value.systemMetrics;
    if (!validReading(value) || value === null) return null;
    return {cpuPercent: value.cpuPercent, memPercent: value.memPercent,
            memUsedMb: value.memUsedMb, memTotalMb: value.memTotalMb};
}
function selectReading(fields, fallback) {
    // A failed dedicated observation must not resurrect an older diagnostic.
    if (owns(fields, "systemMetrics")) return validReading(fields.systemMetrics) ? fields.systemMetrics : null;
    const diagnostics = object(fields) ? fields.serviceDiagnostics : null;
    if (owns(diagnostics, "systemMetrics") && validReading(diagnostics.systemMetrics)) return diagnostics.systemMetrics;
    return validReading(fallback) ? fallback : null;
}
