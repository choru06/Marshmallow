// SPDX-License-Identifier: MIT
.pragma library

// Never preserve stale compositor state after a failed or malformed record.
function decode(line) {
    try {
        const v = JSON.parse(String(line));
        if (!v || v.version !== 1 || !["hyprland", "niri", "wayfire", "kwin", "labwc", "ext-toplevel"].includes(v.backend) || v.ok !== true ||
                !Array.isArray(v.windows) || !Array.isArray(v.outputs) ||
                !Array.isArray(v.capabilities) || !v.capabilities.includes("window-list"))
            return null;
        if (v.backend === "ext-toplevel" && (v.capabilities.length !== 1 || v.capabilities[0] !== "window-list" || v.outputs.length !== 0)) return null;
        const counts = Object.create(null), seen = Object.create(null);
        let active = null;
        const windows = [];
        for (const row of v.windows) {
            if (!row || typeof row.id !== "string" || !(v.backend === "hyprland" ? /^0x[0-9a-fA-F]+$/ : v.backend === "niri" ? /^niri:[0-9]+$/ : v.backend === "wayfire" ? /^wayfire:[0-9]+$/ : v.backend === "labwc" ? /^labwc:[1-9][0-9]*$/ : v.backend === "ext-toplevel" ? /^ext-toplevel:[1-9][0-9]{0,19}$/ : /^kwin:(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|\{[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\})$/).test(row.id) ||
                    seen[row.id] || typeof row.appId !== "string" ||
                    !(row.output === null || typeof row.output === "string") ||
                    typeof row.active !== "boolean") return null;
            if (v.backend === "ext-toplevel" && (row.active || row.output !== null || (row.workspace !== undefined && row.workspace !== null) || ["minimized","minimizable","maximized","fullscreen","maximizable","fullscreenable","closeable","geometry"].some(key => key in row))) return null;
            seen[row.id] = true;
            // Qt's QML JavaScript parser does not accept object spread,
            // even though the same module works under Node.js.
            const window = {id: row.id, appId: row.appId, output: row.output,
                            active: row.active, title: typeof row.title === "string" && row.title ? row.title : row.appId || "창",
                            icon: row.appId};
            for (const flag of ["minimized", "minimizable", "maximized", "fullscreen", "maximizable", "fullscreenable"])
                if (typeof row[flag] === "boolean") window[flag] = row[flag];
            if (v.backend === "kwin") {
                window.geometry = validGeometry(row.geometry);
                window.closeable = row.closeable === true;
            }
            windows.push(window);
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

// A malformed reply for a known service invalidates that service only;
// never display stale radio or battery state as though it were confirmed.
function updateDeviceRecords(records, value) {
    if (!value || value.kind !== "device" ||
            !["network", "bluetooth", "power"].includes(value.service)) return records;
    const record = decodeDevice(value);
    return Object.assign({}, records, {[value.service]: record ? record.value : null});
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
        const addresses = value.btDevices.map(row => row.address.toUpperCase());
        if (new Set(addresses).size !== addresses.length) return null;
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

function validGeometry(g) {
    if (!g || !["x","y","width","height"].every(k => Number.isFinite(g[k])) || g.width <= 0 || g.height <= 0) return null;
    return {x:g.x,y:g.y,width:g.width,height:g.height};
}
function outputForGeometry(g, screens) {
    if (!g) return "";
    let best="", area=0;
    for (const s of screens) {
        const w=Math.max(0, Math.min(g.x+g.width,s.x+s.width)-Math.max(g.x,s.x));
        const h=Math.max(0, Math.min(g.y+g.height,s.y+s.height)-Math.max(g.y,s.y));
        if (w*h>area) {best=s.name;area=w*h;}
    }
    return best;
}

// Dock semantics: only a single currently active, explicitly minimizable window
// may be minimized. Multi-window apps cycle; unsupported backends just focus.
function dockAction(windows, appId, output, capabilities) {
    const row = chooseWindow(windows, appId, output);
    if (!row) return null;
    const matches = windows.filter(w => w.appId === appId);
    if (matches.length === 1 && row.active && row.minimized === false && row.minimizable !== false && capabilities.includes("window-minimize"))
        return {verb: "minimize", row: row};
    return capabilities.includes("window-focus") ? {verb: "activate", row: row} : null;
}

// Only the active application can establish current output expansion. A window
// on another workspace, a minimized window or an unknown state cannot hide UI.
function activeWindowState(windows, output) {
    const row = windows.find(w => w.active === true && w.minimized !== true && w.output === output);
    if (!row || !output) return {expanded:false, fullscreen:false};
    return {expanded:row.maximized === true || row.fullscreen === true, fullscreen:row.fullscreen === true};
}

function actionCapability(verb) {
    const caps = {activate:"window-focus",close:"window-close",minimize:"window-minimize",restore:"window-minimize",maximize:"window-maximize",unmaximize:"window-maximize",fullscreen:"window-fullscreen",unfullscreen:"window-fullscreen","snap-left":"window-snap-left","snap-right":"window-snap-right","move-workspace":"window-move-workspace"};
    return Object.prototype.hasOwnProperty.call(caps,verb) ? caps[verb] : "";
}
function canWindowAction(row, verb, caps) {
    if (!row || !actionCapability(verb) || !caps.includes(actionCapability(verb))) return false;
    const flags={close:"closeable",minimize:"minimizable",restore:"minimizable",maximize:"maximizable",unmaximize:"maximizable",fullscreen:"fullscreenable",unfullscreen:"fullscreenable"};
    return !flags[verb] || row[flags[verb]] !== false;
}
function layoutActions(row,caps) {
    if (!row) return [];
    const choices=[];
    if (typeof row.maximized === "boolean" && row.fullscreen !== true) choices.push([row.maximized?"unmaximize":"maximize",row.maximized?"크기 복원":"최대화"]);
    if (typeof row.fullscreen === "boolean") choices.push([row.fullscreen?"unfullscreen":"fullscreen",row.fullscreen?"전체화면 해제":"전체화면"]);
    if (row.fullscreen !== true && row.minimized !== true) choices.push(["snap-left","왼쪽 절반"],["snap-right","오른쪽 절반"]);
    return choices.filter(choice=>canWindowAction(row,choice[0],caps));
}

// Semantic actions are idempotent (show, never toggle). The compositor owns
// recognition, lock-screen policy and gesture cancellation.
function gesturePlan(action) {
    switch (action) {
    case "apps": case "windows": case "controls": return {kind:"page",page:action};
    case "dock": return {kind:"dock"};
    case "dismiss": return {kind:"close"};
    default: return null;
    }
}
