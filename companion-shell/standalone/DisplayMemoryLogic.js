// SPDX-License-Identifier: MIT
.pragma library
.import "StandaloneLogic.js" as Standalone

// Display settings remembered per monitor (Marshmallow compositor only).
//
// A monitor is known by what its EDID reports: make, model and serial; when
// it reports no serial, make, model, the connector it was confirmed on and a
// digest of the modes it advertises (another monitor on the same connector
// almost always advertises another list). The Marshmallow compositor does not
// pass EDID make, model or serial on yet (it names its backend instead and
// sends an empty serial), so today the connector and the mode list decide.
// Two connected monitors with the same identity are told apart by nothing,
// so their settings are neither remembered nor restored. Each entry keeps
// what the user confirmed with "변경 유지": mode, scale, rotation and the
// side of another (remembered by identity, not connector) monitor it sat on.
// Pure: the settings file stores the list, the state object runs the helper.

var limit = 16;
var scales = [1, 1.25, 1.5, 1.75, 2, 2.5, 3];
var rotations = ["normal", "90", "180", "270"];
var sides = ["left", "right", "above", "below"];
var connectorPattern = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/;

function text(value) {
    return Standalone.displayLabelText(value);
}

// FNV-1a over the advertised modes, in the order they were advertised.
function modesDigest(modes) {
    const textValue = Array.isArray(modes) ? modes.filter(mode => typeof mode === "string").join(",") : "";
    let hash = 0x811c9dc5;
    for (let index = 0; index < textValue.length; index++) {
        hash ^= textValue.charCodeAt(index);
        hash = Math.imul(hash, 0x01000193) >>> 0;
    }
    return ("0000000" + hash.toString(16)).slice(-8);
}

// {make, model, serial} or {make, model, connector, modes}, or null when the
// monitor does not say what it is.
function identity(row) {
    if (!row || typeof row.name !== "string" || !connectorPattern.test(row.name)) return null;
    const make = text(row.make), model = text(row.model), serial = text(row.serial);
    if (!make || !model) return null;
    return serial ? {make: make, model: model, serial: serial}
        : {make: make, model: model, connector: row.name, modes: modesDigest(row.modes)};
}

// One string per identity; entries and rows compare by it.
function identityKey(value) {
    if (!value || typeof value !== "object") return "";
    const make = text(value.make), model = text(value.model);
    if (!make || !model) return "";
    const serial = text(value.serial);
    if (serial) return JSON.stringify(["serial", make, model, serial]);
    const connector = typeof value.connector === "string" && connectorPattern.test(value.connector) ? value.connector : "";
    const modes = typeof value.modes === "string" && /^[0-9a-f]{8}$/.test(value.modes) ? value.modes : "";
    return connector && modes ? JSON.stringify(["connector", make, model, connector, modes]) : "";
}

function rowKey(row) {
    return identityKey(identity(row));
}

// More than one connected monitor answers to `key`.
function ambiguous(rows, key) {
    return !key || !Array.isArray(rows) || rows.filter(row => rowKey(row) === key).length !== 1;
}

function normalizeEntry(value) {
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    const key = identityKey(value);
    if (!key) return null;
    const mode = value.mode === null || value.mode === undefined ? null
        : Standalone.displayModeText(value.mode) ? value.mode : undefined;
    const scale = value.scale === null || value.scale === undefined ? null
        : scales.includes(value.scale) ? value.scale : undefined;
    if (mode === undefined || scale === undefined || !rotations.includes(value.rotation)) return null;
    let place = null;
    if (value.place !== null && value.place !== undefined) {
        const anchor = value.place && typeof value.place.anchor === "string" && value.place.anchor.length <= 1024
            ? value.place.anchor : "";
        let parsed = null;
        try { parsed = JSON.parse(anchor); } catch (_) { parsed = null; }
        const anchorKey = !Array.isArray(parsed) ? ""
            : parsed.length === 4 && parsed[0] === "serial" ? identityKey({make: parsed[1], model: parsed[2], serial: parsed[3]})
            : parsed.length === 5 && parsed[0] === "connector"
            ? identityKey({make: parsed[1], model: parsed[2], connector: parsed[3], modes: parsed[4]}) : "";
        if (!value.place || !sides.includes(value.place.side) || !anchorKey || anchorKey !== anchor || anchorKey === key) return null;
        place = {side: value.place.side, anchor: anchorKey};
    }
    const entry = {make: text(value.make), model: text(value.model)};
    if (text(value.serial)) entry.serial = text(value.serial);
    else {
        entry.connector = value.connector;
        entry.modes = value.modes;
    }
    entry.mode = mode;
    entry.scale = scale;
    entry.rotation = value.rotation;
    entry.place = place;
    return entry;
}

// Newest first, one entry per monitor, at most `limit`.
function normalizeMemory(values) {
    if (!Array.isArray(values)) return [];
    const result = [], keys = [];
    for (let index = 0; index < values.length && result.length < limit; index++) {
        const entry = normalizeEntry(values[index]);
        const key = entry ? identityKey(entry) : "";
        if (!key || keys.includes(key)) continue;
        keys.push(key);
        result.push(entry);
    }
    return result;
}

function entryFor(memory, row) {
    const key = rowKey(row);
    return key ? normalizeMemory(memory).find(entry => identityKey(entry) === key) || null : null;
}

// What remembering `name` from a fresh preview would store:
// {ok, reason, memory, entry}. Reasons: "missing", "unknown", "ambiguous".
function remember(memory, rows, name) {
    const list = normalizeMemory(memory);
    const row = Array.isArray(rows) ? rows.find(item => item && item.name === name) : null;
    if (!row) return {ok: false, reason: "missing", memory: list, entry: null};
    const key = rowKey(row);
    if (!key) return {ok: false, reason: "unknown", memory: list, entry: null};
    if (ambiguous(rows, key)) return {ok: false, reason: "ambiguous", memory: list, entry: null};
    let place = null;
    const relation = Standalone.displayRelation(rows, name);
    if (relation) {
        const anchor = rows.find(item => item && item.name === relation.anchor);
        const anchorKey = rowKey(anchor);
        if (anchorKey && !ambiguous(rows, anchorKey)) place = {side: relation.side, anchor: anchorKey};
    }
    const entry = normalizeEntry(Object.assign(identity(row), {
        mode: Standalone.displayModeText(row.mode) ? row.mode : null,
        scale: scales.includes(row.scale) ? row.scale : null,
        rotation: row.rotation, place: place}));
    if (!entry) return {ok: false, reason: "unknown", memory: list, entry: null};
    return {ok: true, reason: "", entry: entry,
        memory: [entry].concat(list.filter(item => identityKey(item) !== key)).slice(0, limit)};
}

// The list without the monitor of `row` (unchanged when it was not there).
function forget(memory, row) {
    const key = rowKey(row);
    return normalizeMemory(memory).filter(item => identityKey(item) !== key);
}

// The user-facing line for a remember result.
function rememberMessage(result) {
    if (result && result.ok) return "이 모니터의 화면 설정을 기억했습니다. 다시 연결하면 그대로 적용합니다.";
    if (result && result.reason === "ambiguous") return "같은 모니터가 둘 이상 연결되어 있어 이 설정은 기억하지 않았습니다.";
    if (result && result.reason === "unknown") return "모니터 정보를 확인할 수 없어 이 설정은 기억하지 않았습니다.";
    return "";
}

// Whether the layout would be acceptable with `row` taking `change` where it
// is now. One screen needs no layout; several need every position known.
function layoutAccepts(rows, row, change) {
    if (rows.length < 2) return true;
    const rects = rows.map(item => item === row ? Standalone.displayLogicalRect(item, change) : Standalone.displayLogicalRect(item));
    return rects.every(rect => !!rect) && !Standalone.displayLayoutProblem(rects);
}

// The restore for one monitor that just appeared, or {skip: reason}.
// Reasons: "unknown", "ambiguous", "none" (nothing remembered), "mode" (the
// remembered mode is no longer advertised), "layout", "same" (already so).
function restoreFor(rows, memory, row) {
    const key = rowKey(row);
    if (!key) return {skip: "unknown"};
    if (ambiguous(rows, key)) return {skip: "ambiguous"};
    const entry = normalizeMemory(memory).find(item => identityKey(item) === key);
    if (!entry) return {skip: "none"};
    const mode = entry.mode;
    if (mode !== null && mode !== row.mode && (typeof row.mode !== "string" || !Array.isArray(row.modes) || !row.modes.includes(mode)))
        return {skip: "mode"};
    const scale = entry.scale === null ? row.scale : entry.scale;
    let place = null;
    if (entry.place) {
        const anchors = rows.filter(item => item !== row && rowKey(item) === entry.place.anchor);
        if (anchors.length === 1) place = entry.place.side + ":" + anchors[0].name;
    }
    const placed = place ? Standalone.displayChange(row, scale, entry.rotation, mode, place, rows) : null;
    if (placed) return {output: row.name, key: key, change: placed, args: placed.args};
    // The remembered place may be impossible now, or already true. Either way
    // the screen keeps its position, which must still give a valid layout.
    const plain = Standalone.displayChange(row, scale, entry.rotation, mode, null, rows);
    if (!plain) {
        const sameSettings = scale === row.scale && entry.rotation === row.rotation && (mode === null || mode === row.mode);
        return {skip: sameSettings ? "same" : "layout"};
    }
    const target = {scale: scale, rotation: entry.rotation, mode: plain.mode || row.mode};
    if (!layoutAccepts(rows, row, target)) return {skip: "layout"};
    return {output: row.name, key: key, change: plain, args: plain.args};
}

// Restores for the monitors named in `appeared`, in preview order.
function restorePlan(rows, memory, appeared) {
    if (!Array.isArray(rows) || !Array.isArray(appeared)) return [];
    return rows.filter(row => row && appeared.includes(row.name))
        .map(row => restoreFor(rows, memory, row)).filter(item => !item.skip);
}

// The helper's pending event names exactly this restore.
function pendingMatches(event, request) {
    return !!event && !!request && event.event === "pending" && event.restore === true && event.seconds === 15
        && event.output === request.output && event.transform === request.change.rotation
        && event.scale === request.change.scale
        && (request.change.mode ? event.mode === request.change.mode : event.mode === undefined)
        && (request.change.place ? event.place === request.change.place : event.place === undefined);
}
