// SPDX-License-Identifier: MIT
.pragma library
// CPU and memory use from /proc text, shared by every session type.

// The aggregate "cpu" line. Guest time is already inside user/nice, so only
// the first eight counters make up the total; idle and iowait count as idle.
function parseCpu(text) {
    var fields = String(text || "").split("\n")[0].trim().split(/\s+/);
    if (fields[0] !== "cpu" || fields.length < 5) return null;
    var total = 0, idle = 0;
    for (var index = 1; index <= 8 && index < fields.length; index++) {
        if (!/^\d+$/.test(fields[index])) return null;
        var value = Number(fields[index]);
        total += value;
        if (index === 4 || index === 5) idle += value;
    }
    return {total: total, idle: idle};
}
// Whole percent between two samples; null for a reset, a wrap or no elapsed time.
function cpuPercent(previous, current) {
    if (!previous || !current) return null;
    var total = current.total - previous.total, idle = current.idle - previous.idle;
    if (!(total > 0) || idle < 0 || idle > total) return null;
    return Math.floor((total - idle) * 100 / total);
}
function parseMemory(text) {
    var found = {};
    var lines = String(text || "").split("\n");
    for (var index = 0; index < lines.length; index++) {
        var match = /^(MemTotal|MemAvailable):\s+(\d+) kB\s*$/.exec(lines[index]);
        if (!match) continue;
        if (found[match[1]] !== undefined) return null;
        found[match[1]] = Number(match[2]);
    }
    var total = found.MemTotal, available = found.MemAvailable;
    if (!(total > 0) || available === undefined || available > total) return null;
    var used = total - available;
    return {memUsedMb: Math.floor(used / 1024), memTotalMb: Math.floor(total / 1024),
            memPercent: Math.floor(used * 100 / total)};
}
// The shape DeviceState and SystemWidget expect, or null when nothing was read.
function reading(previousCpu, currentCpu, memoryText) {
    var cpu = cpuPercent(previousCpu, currentCpu), memory = parseMemory(memoryText);
    if (cpu === null && memory === null) return null;
    return {cpuPercent: cpu, memPercent: memory ? memory.memPercent : null,
            memUsedMb: memory ? memory.memUsedMb : null, memTotalMb: memory ? memory.memTotalMb : null};
}
