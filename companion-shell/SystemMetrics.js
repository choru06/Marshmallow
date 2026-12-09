// SPDX-License-Identifier: MIT
.pragma library
// CPU and memory use from /proc text, shared by every session type.

// The aggregate "cpu" line. Guest time is already inside user/nice, so only
// the first eight counters make up the total; idle and iowait count as idle.
function parseCpu(text) {
    // /proc/stat also contains every CPU and interrupt counter. Only the
    // aggregate first line is needed; do not split the remaining text.
    var source = String(text || ""), end = source.indexOf("\n");
    var fields = (end < 0 ? source : source.slice(0, end)).trim().split(/\s+/);
    if (fields[0] !== "cpu" || fields.length < 5) return null;
    var total = 0, idle = 0, counters = [];
    for (var index = 1; index <= 8 && index < fields.length; index++) {
        if (!/^\d+$/.test(fields[index])) return null;
        var value = Number(fields[index]);
        if (!Number.isSafeInteger(value)) return null;
        total += value;
        if (!Number.isSafeInteger(total)) return null;
        counters.push(value);
        if (index === 4 || index === 5) idle += value;
    }
    return {total: total, idle: idle, counters: counters};
}
// A delayed frame, suspend or wall-clock correction must not average CPU
// activity over a gap and present it as a current observation. Keep the new
// counters for the next interval, but skip this one. Allow ordinary jitter.
function continuousCpuBaseline(previous, previousAt, now, interval) {
    if (!previous || !Number.isFinite(previousAt) || !Number.isFinite(now)
            || previousAt < 0 || !Number.isFinite(interval) || interval <= 0) return null;
    const elapsed = now - previousAt;
    return elapsed > 0 && elapsed <= Math.max(4500, interval * 1.5) ? previous : null;
}

// Whole percent between two samples; null for a reset, a wrap or no elapsed time.
function cpuPercent(previous, current) {
    if (!previous || !current || previous.counters.length !== current.counters.length) return null;
    // A counter can move backwards (e.g. iowait or CPU hotplug) while the
    // aggregate still increases. Use the new sample as the next baseline,
    // but do not display a percentage for this inconsistent interval.
    for (var index = 0; index < current.counters.length; index++) {
        if (current.counters[index] < previous.counters[index]) return null;
    }
    var total = current.total - previous.total, idle = current.idle - previous.idle;
    if (!(total > 0) || idle < 0 || idle > total) return null;
    return Math.floor((total - idle) * 100 / total);
}
function parseMemory(text) {
    var found = {};
    var lines = String(text || "").split("\n");
    for (var index = 0; index < lines.length; index++) {
        var match = /^(MemTotal|MemAvailable):\s+(\d+) kB\s*$/.exec(lines[index]);
        if (!match) {
            if (/^(MemTotal|MemAvailable):/.test(lines[index])) return null;
            continue;
        }
        if (found[match[1]] !== undefined) return null;
        var value = Number(match[2]);
        if (!Number.isSafeInteger(value)) return null;
        found[match[1]] = value;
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
// Recent samples for the sparkline: a copy capped at limit entries. Invalid
// values (null, NaN, negative) are skipped and values over 100 are clamped.
function pushSample(history, value, limit) {
    var size = Math.max(1, Math.floor(Number(limit) || 60));
    var list = Array.isArray(history) ? history.slice(-size) : [];
    if (value === null || value === undefined || typeof value === "boolean") return list;
    var number = Number(value);
    if (!Number.isFinite(number) || number < 0) return list;
    list.push(Math.min(100, number));
    return list.length > size ? list.slice(list.length - size) : list;
}
// "CPU 최근 1분 최저 x%, 최고 y%" for screen readers; empty below two samples.
function trendSummary(history, label) {
    if (!Array.isArray(history) || history.length < 2) return "";
    return label + " 최근 1분 최저 " + Math.round(Math.min.apply(null, history)) + "%, 최고 "
        + Math.round(Math.max.apply(null, history)) + "%";
}

// Timed graph observations, independently cleared on invalid samples.
// Same-timestamp updates replace the last sample, never invent a duration.
function timedSample(history, value, at, windowMs, limit) {
    if (!Number.isFinite(value) || value < 0 || value > 100
            || !Number.isFinite(at) || at < 0 || !(windowMs > 0) || !(limit > 0)) return [];
    var list = Array.isArray(history) ? history.filter(sample =>
        sample.at >= at - windowMs && sample.at < at) : [];
    if (history && history.length && history[history.length - 1].at > at) list = [];
    list.push({at: at, value: value});
    return list.slice(-Math.max(1, Math.floor(limit)));
}
function sparkPoints(history, end, windowMs, width, height) {
    if (!Array.isArray(history) || !Number.isFinite(end) || !(windowMs > 0)
            || !Number.isFinite(width) || !Number.isFinite(height) || width < 2 || height < 2) return [];
    return history.map(sample => ({
        x: 1 + (width - 2) * Math.max(0, Math.min(1, 1 - (end - sample.at) / windowMs)),
        y: 1 + (height - 2) * (1 - sample.value / 100)
    }));
}

// Describe the observed interval, not the maximum configured window.
function timedTrendSummary(points, label) {
    if (!Array.isArray(points) || points.length < 2) return "";
    var elapsed = points[points.length - 1].at - points[0].at;
    if (!Number.isFinite(elapsed) || elapsed <= 0) return "";
    var values = points.map(point => point.value);
    if (!values.every(value => Number.isFinite(value) && value >= 0 && value <= 100)) return "";
    return label + " 관측 " + (elapsed < 1000 ? elapsed + "밀리초" : elapsed / 1000 + "초")
        + " 최저 " + Math.round(Math.min.apply(null, values)) + "%, 최고 "
        + Math.round(Math.max.apply(null, values)) + "%";
}

// The graph is supplemental; reserve its slot before the first sample so
// observations cannot cause the readings to reflow. Never steal label space.
function sparklineWidth(available,labelWidth,spacing,allowed) {
    if (allowed !== true || ![available,labelWidth,spacing].every(Number.isFinite)
            || available <= 0 || labelWidth < 0 || spacing < 0) return 0;
    const width=Math.min(40,Math.max(0,available-labelWidth-spacing));
    return width >= 16 ? width : 0;
}

// Reserve the graph slot before its first valid sample. If it does not fit,
// the number wins. Neither a missing graph nor a new observation reflows Flow.
function metricLayout(available, measuredLabel, graphWidth, gap, mirrored) {
    const safe = value => Number.isFinite(value) ? Math.max(0, value) : 0;
    const viewport = safe(available);
    const text = Math.ceil(safe(measuredLabel));
    const graph = safe(graphWidth);
    const spacing = safe(gap);
    const hasGraph = graph > 0 && viewport >= text + spacing + graph;
    const labelWidth = Math.min(viewport, text);
    const width = labelWidth + (hasGraph ? spacing + graph : 0);
    return {width: width, labelWidth: labelWidth,
        labelX: hasGraph && mirrored ? graph + spacing : 0,
        graphWidth: hasGraph ? graph : 0,
        graphX: hasGraph && !mirrored ? labelWidth + spacing : 0};
}
