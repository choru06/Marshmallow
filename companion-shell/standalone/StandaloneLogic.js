// SPDX-License-Identifier: MIT
.pragma library

// Never preserve stale compositor state after a failed or malformed record.
function decode(line) {
    try {
        const v = JSON.parse(String(line));
        if (!v || v.version !== 1 || !["hyprland", "niri", "wayfire"].includes(v.backend) || v.ok !== true ||
                !Array.isArray(v.windows) || !Array.isArray(v.outputs) ||
                !Array.isArray(v.capabilities) || !v.capabilities.includes("window-list"))
            return null;
        const counts = Object.create(null), seen = Object.create(null);
        let active = null;
        const windows = [];
        for (const row of v.windows) {
            if (!row || typeof row.id !== "string" || !(v.backend === "hyprland" ? /^0x[0-9a-fA-F]+$/ : v.backend === "niri" ? /^niri:[0-9]+$/ : /^wayfire:[0-9]+$/).test(row.id) ||
                    seen[row.id] || typeof row.appId !== "string" ||
                    !(row.output === null || typeof row.output === "string") ||
                    typeof row.active !== "boolean") return null;
            seen[row.id] = true;
            windows.push({id: row.id, appId: row.appId, output: row.output, active: row.active, title: typeof row.title === "string" && row.title ? row.title : row.appId || "창", icon: row.appId});
            if (row.appId) counts[row.appId] = (counts[row.appId] || 0) + 1;
            if (row.active) {
                if (active !== null) return null;
                active = row;
            }
        }
        return {appIds: Object.keys(counts).sort(), appCounts: counts,
                activeAppId: active ? active.appId : "", activeOutput: active ? active.output || "" : "", backend: v.backend, windows: windows, capabilities: v.capabilities.filter(cap => typeof cap === "string")};
    } catch (_) { return null; }
}

function chooseWindow(windows, appId, output) {
    const matches = windows.filter(row => row.appId === appId);
    const local = matches.filter(row => row.output === output);
    const rows = local.length ? local : matches;
    if (!rows.length) return null;
    const active = rows.findIndex(row => row.active);
    return rows[(active + 1) % rows.length];
}

function decodeDevice(record) {
    if (!record || record.version !== 1 || record.kind !== "device" ||
            !["network", "bluetooth", "power"].includes(record.service) || typeof record.ok !== "boolean") return null;
    const value = record.value;
    if (!record.ok) return {service: record.service, value: null};
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    if (record.service === "network") {
        const wifi = value.wifi;
        if (!(wifi === null || (wifi && typeof wifi.enabled === "boolean" && typeof wifi.name === "string" &&
            (wifi.blocked === undefined || typeof wifi.blocked === "boolean")))) return null;
        return {service: "network", value: {wifi: wifi}};
    }
    if (record.service === "bluetooth") {
        const bt = value.bluetooth;
        if (!(bt === null || (bt && typeof bt.enabled === "boolean")) || !Array.isArray(value.btDevices) ||
            !value.btDevices.every(row => row && typeof row.address === "string" && /^(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$/.test(row.address)
                && typeof row.name === "string" && typeof row.connected === "boolean")) return null;
        return {service: "bluetooth", value: {bluetooth: bt, btDevices: value.btDevices}};
    }
    const b = value.battery;
    if (!(b === null || (b && b.present === true && typeof b.plugged === "boolean" &&
        Number.isInteger(b.percent) && b.percent >= 0 && b.percent <= 100))) return null;
    return {service: "power", value: {battery: b}};
}

function deviceFields(records) {
    return Object.assign({}, records.network || {}, records.bluetooth || {}, records.power || {});
}
