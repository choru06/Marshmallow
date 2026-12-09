// SPDX-License-Identifier: MIT
.pragma library

// Pure helpers for the control center's audio device and per-app volume lists.
// Nodes are Quickshell PwNode objects (or plain test objects with the same
// fields). `properties` is only filled once a node is bound, so every rule
// that reads it also works while it is still empty.

function props(node) {
    const value = node && node.properties;
    return value && typeof value === "object" ? value : {};
}

function hasProps(node) {
    return Object.keys(props(node)).length > 0;
}

function prop(node, keys) {
    const values = props(node);
    for (const key of keys) {
        const value = values[key];
        if (value !== undefined && value !== null && String(value) !== "") return String(value);
    }
    return "";
}

function truthy(value) {
    return value === true || value === "true" || value === 1 || value === "1";
}

// Monitors, null sinks, filter chains and other virtual nodes are not devices
// a person plugs in. Bound hardware nodes always carry `device.api` (alsa,
// bluez5, ...); before binding only the name and media class can tell.
function isVirtual(node) {
    const name = String((node && node.name) || "");
    if (/\.monitor$/i.test(name)) return true;
    const values = props(node);
    const mediaClass = prop(node, ["media.class"]);
    if (mediaClass && mediaClass !== "Audio/Sink" && mediaClass !== "Audio/Source") return true;
    if (truthy(values["node.virtual"]) || truthy(values["stream.monitor"])) return true;
    if (hasProps(node) && !prop(node, ["device.api"])) return true;
    return false;
}

// Non-stream audio nodes, before any virtual-device filtering.
function deviceCandidates(nodes) {
    const result = [];
    if (!nodes) return result;
    for (let i = 0; i < nodes.length; ++i) {
        const node = nodes[i];
        if (node && node.audio && node.isStream === false && Number.isInteger(node.id) && node.id > 0)
            result.push(node);
    }
    return result;
}

// Real output (`sink === true`) or input devices, in PipeWire's order.
function hardwareDevices(nodes, sink) {
    const result = [];
    if (!nodes) return result;
    for (let i = 0; i < nodes.length; ++i) {
        const node = nodes[i];
        if (!node || !node.audio || node.isStream !== false || node.isSink !== sink) continue;
        if (!Number.isInteger(node.id) || node.id <= 0 || isVirtual(node)) continue;
        result.push(node);
    }
    return result;
}

// Playback streams of applications: a stream that sends audio towards a sink.
function playbackStreams(nodes) {
    const result = [];
    if (!nodes) return result;
    for (let i = 0; i < nodes.length; ++i) {
        const node = nodes[i];
        if (!node || !node.audio || node.isStream !== true || node.isSink !== false) continue;
        if (!Number.isInteger(node.id) || node.id <= 0) continue;
        const mediaClass = prop(node, ["media.class"]);
        if (mediaClass && mediaClass !== "Stream/Output/Audio") continue;
        if (truthy(props(node)["stream.monitor"])) continue;
        result.push(node);
    }
    return result;
}

// PipeWire labels are untrusted display metadata, not node identities.
// Reject invisible formatting/control characters and unbounded labels;
// choose the first usable candidate rather than truncating an identity.
function readableLabel(raw) {
    if (typeof raw !== "string" || raw.length > 160
            || /[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/.test(raw)) return "";
    return raw.trim().replace(/\s+/g, " ");
}

function deviceLabel(node) {
    if (!node) return "";
    const values = props(node);
    return readableLabel(node.description) || readableLabel(node.nickname)
        || readableLabel(values["node.nick"]) || readableLabel(values["device.description"])
        || readableLabel(node.name) || "장치 " + (node.id !== undefined ? node.id : "");
}

// Icon ids that exist in icons/Fluent.js. Unknown kinds fall back to the
// generic speaker or microphone glyph.
function deviceKind(node, sink) {
    const name = String((node && node.name) || "").toLowerCase();
    const label = deviceLabel(node).toLowerCase();
    const bus = prop(node, ["device.bus"]).toLowerCase();
    const api = prop(node, ["device.api"]).toLowerCase();
    const form = prop(node, ["device.form-factor", "device.form_factor"]).toLowerCase();
    if (bus === "bluetooth" || api === "bluez5" || name.startsWith("bluez_")) return "bluetooth";
    if (sink && (/hdmi|displayport|\bdp\b/.test(name) || /hdmi|displayport/.test(label) || form === "tv"))
        return "display";
    if (["headphone", "headset", "handset", "hands-free"].includes(form)
            || /headphone|headset|헤드폰|헤드셋/.test(label))
        return "headphones";
    return sink ? "speaker" : "microphone";
}

function kindText(kind, sink) {
    switch (kind) {
    case "bluetooth": return "블루투스";
    case "display": return "디스플레이";
    case "headphones": return sink ? "헤드폰" : "헤드셋";
    default: return sink ? "스피커" : "마이크";
    }
}

// The glyph for a kind. Headphones have no own glyph in the shell's set.
function kindSymbol(kind, sink) {
    if (kind === "bluetooth") return "bluetooth";
    if (kind === "display") return "display";
    return sink ? "speaker" : "microphone";
}

function streamLabel(node) {
    if (!node) return "";
    return readableLabel(props(node)["application.name"]) || readableLabel(node.description)
        || readableLabel(node.nickname) || readableLabel(node.name) || "알 수 없는 앱";
}

// Media titles are untrusted local metadata. They are display text only and
// never identify the node to adjust. Avoid control/bidi characters and huge
// labels; an absent or ambiguous title gets a short stream-ID label instead.
function streamMediaLabel(node) {
    const label = readableLabel(props(node)["media.name"]);
    return label && labelKey(label) !== labelKey(streamLabel(node)) ? label : "";
}
function labelKey(text) {
    return text.normalize("NFKC").trim().replace(/\s+/g, " ").toLowerCase();
}

// Keep the familiar app name for a lone stream. When the displayed names
// collide, put the distinguishing part first so narrow layouts retain it.
// The ID is a display fallback, never an action key (PipeWire can recycle it).
function streamDisplayLabel(node, streams) {
    const name = streamLabel(node);
    const peers = (streams || []).filter(other => other !== node
        && labelKey(streamLabel(other)) === labelKey(name));
    if (!peers.length) return name;
    const media = streamMediaLabel(node);
    if (media && !peers.some(other => labelKey(streamMediaLabel(other)) === labelKey(media)))
        return media + " · " + name;
    return "스트림 " + node.id + " · " + name;
}

// Search the same readable metadata used by the mixer, not technical IDs.
function filterStreams(streams, query) {
    const terms = labelKey(String(query || "")).split(" ").filter(Boolean);
    const rows = Array.isArray(streams) ? streams : [];
    if (!terms.length) return rows;
    return rows.filter(node => {
        const index = labelKey(streamLabel(node) + " " + streamMediaLabel(node));
        return terms.every(term => index.includes(term));
    });
}

// Build labels once for one live stream snapshot, keyed by object identity.
// Duplicate references are not distinct peers; numeric IDs can be recycled.
function streamDisplayLabels(streams) {
    const labels = new Map(), groups = new Map();
    for (const node of streams || []) {
        if (!node || labels.has(node)) continue;
        const name = streamLabel(node), key = labelKey(name);
        labels.set(node, name);
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(node);
    }
    for (const group of groups.values()) {
        if (group.length < 2) continue;
        const counts = new Map();
        const media = group.map(node => {
            const title = streamMediaLabel(node), key = labelKey(title);
            if (key) counts.set(key, (counts.get(key) || 0) + 1);
            return {node, title, key};
        });
        for (const {node, title, key} of media) {
            const name = labels.get(node);
            labels.set(node, key && counts.get(key) === 1
                ? title + " · " + name : "스트림 " + node.id + " · " + name);
        }
    }
    return labels;
}

// Candidate desktop-entry identities for the shared app-icon lookup, most
// specific first. Lowercased, since AppIcons.entries is keyed that way.
function streamIconKeys(node) {
    const keys = [];
    for (const key of ["pipewire.access.portal.app_id", "application.id", "application.icon-name",
                       "application.icon_name", "application.process.binary", "application.name"]) {
        let value = prop(node, [key]).trim();
        if (!value || value.includes("/")) continue;
        value = value.replace(/\.desktop$/i, "").toLowerCase();
        if (!keys.includes(value)) keys.push(value);
    }
    return keys;
}

// Nonnegative percent (including amplification), -1 for unknown volume.
// Do not coerce null, booleans or strings into a real level. The result
// must also fit the QML int properties that consume it.
function percentValue(value) {
    if (!Number.isFinite(value) || value < 0) return -1;
    const level = Math.round(value);
    return Number.isSafeInteger(level) && level <= 2147483647 ? level : -1;
}
function percent(node) {
    if (!node || node.ready !== true || !node.audio) return -1;
    const volume = node.audio.volume;
    return Number.isFinite(volume) && volume >= 0 ? percentValue(volume * 100) : -1;
}

// A numeric PipeWire id can be reused after hot-unplug. Keep the actual object.
function liveNode(nodes, node) {
    if (!node || !nodes) return false;
    for (let i = 0; i < nodes.length; ++i)
        if (nodes[i] === node) return true;
    return false;
}

// The detailed panel edits only its observed default input (including a
// virtual default) or a live playback stream, never a recording stream.
function adjustableNode(ready, nodes, defaultSource, node) {
    if (ready !== true || !liveNode(nodes, node) || node.ready !== true || !node.audio)
        return false;
    return (node === defaultSource && node.isSink === false && node.isStream === false)
        || playbackStreams([node]).length === 1;
}

// PipeWire object.serial is a global, opaque u64 identity, not the
// recyclable node id. A numeric observation may only be a safe integer.
function objectSerial(node) {
    const raw = props(node)["object.serial"];
    if (typeof raw !== "string" && !(Number.isSafeInteger(raw) && raw > 0)) return "";
    const serial = String(raw);
    return /^[1-9][0-9]{0,19}$/.test(serial)
        && (serial.length < 20 || serial <= "18446744073709551615") ? serial : "";
}

// Check the entire live inventory, including virtual and unready nodes.
// A duplicate serial (even on an ineligible node) cannot authorize capture
// or playback. Require the selected instance to be present as well.
function uniqueObjectSerial(nodes, selected) {
    const serial = objectSerial(selected);
    if (!serial || !nodes) return "";
    let count = 0, found = false;
    for (const node of nodes) {
        if (node === selected) found = true;
        if (objectSerial(node) === serial && ++count > 1) return "";
    }
    return found && count === 1 ? serial : "";
}

// The capture helper accepts only a bound hardware source's object.serial,
// never a recyclable node ID, label, monitor, or the automatic target.
function microphoneTestSerial(ready, nodes, source, pending) {
    if (ready !== true || pending || !source || source.ready !== true || !source.audio
            || source.audio.muted !== false || !liveNode(hardwareDevices(nodes,false),source)) return "";
    if (props(source)["media.class"] !== "Audio/Source") return "";
    return uniqueObjectSerial(nodes, source);
}
function microphoneTestLevel(record) {
    return record && record.event === "level" && Number.isInteger(record.peak)
        && record.peak >= 0 && record.peak <= 100 ? record.peak : null;
}

// The status slot is independent of the current/pending state. At narrow
// widths the shape and accessible description take precedence over text.
function deviceStatusSlot(available, labelWidth, markWidth, gap, nameMinimum) {
    const safe = v => Number.isFinite(v) ? Math.max(0, v) : 0;
    const w = safe(available), mark = Math.min(w, safe(markWidth));
    const room = safe(labelWidth) + safe(gap) + mark;
    const showText = room > mark && w >= room + safe(nameMinimum) + safe(gap);
    return {width: showText ? room : mark, showText};
}
function sameDeviceIntent(a, b) {
    return !!a && !!b && a.node === b.node && a.node != null
        && a.sink === b.sink && a.current === b.current && a.pending === b.pending
        && a.label === b.label && a.kind === b.kind;
}
