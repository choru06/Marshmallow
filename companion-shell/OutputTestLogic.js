// SPDX-License-Identifier: MIT
.pragma library

// Only a live, bound hardware output, never a recyclable node id.
function target(ready, outputs, sink, pending) {
    if (ready !== true || pending || !sink || sink.ready !== true || !sink.audio
            || sink.audio.muted !== false || sink.isSink !== true || sink.isStream !== false
            || !outputs || !outputs.includes(sink)) return "";
    const p = sink.properties || {};
    if (p["media.class"] !== "Audio/Sink" || !p["device.api"]) return "";
    const raw = p["object.serial"];
    if (typeof raw !== "string" && !(Number.isSafeInteger(raw) && raw > 0)) return "";
    const serial = String(raw);
    return /^[1-9][0-9]{0,19}$/.test(serial)
        && (serial.length < 20 || serial <= "18446744073709551615") ? serial : "";
}
// Do not infer channels from a product name or two volume values.
function stereo(sink) {
    const p = sink && sink.properties || {};
    const positions = p["audio.position"];
    const count = p["audio.channels"];
    if (count !== undefined && count !== 2 && count !== "2") return false;
    return Array.isArray(positions)
        ? positions.length === 2 && positions[0] === "FL" && positions[1] === "FR"
        : typeof positions === "string" && /^\[\s*FL(?:\s*,\s*|\s+)FR\s*\]$/.test(positions);
}
function allowedMode(mode, isStereo) {
    return mode === "both" || (isStereo === true && (mode === "left" || mode === "right"));
}
