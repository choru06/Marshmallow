// SPDX-License-Identifier: MIT
.pragma library

// Keep serials opaque, including the full unsigned 64-bit range.
function outputSerial(node) {
    const raw = node && node.properties && node.properties["object.serial"];
    if (typeof raw !== "string" && !(Number.isSafeInteger(raw) && raw > 0)) return "";
    const serial = String(raw);
    return /^[1-9][0-9]{0,19}$/.test(serial)
        && (serial.length < 20 || serial <= "18446744073709551615") ? serial : "";
}

// Only a unique live, bound hardware output, never a recyclable node id.
function target(ready, outputs, sink, pending) {
    if (ready !== true || pending || !sink || sink.ready !== true || !sink.audio
            || sink.audio.muted !== false || sink.isSink !== true || sink.isStream !== false
            || !outputs || !outputs.includes(sink)) return "";
    const p = sink.properties || {};
    if (p["media.class"] !== "Audio/Sink" || !p["device.api"]) return "";
    const serial = outputSerial(sink);
    if (!serial) return "";
    let matches = 0;
    for (const node of outputs) {
        if (outputSerial(node) === serial && ++matches > 1) return "";
    }
    return matches === 1 ? serial : "";
}

// A serial alone cannot identify a replacement node after reconnection.
function playbackTargetMatches(captured, serial, current, currentSerial) {
    return !!captured && captured === current && !!serial && serial === currentSerial;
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

// Listening feedback is user-observed, not evidence from the playback helper.
function freshResults() {
    return {left:"untested",right:"untested",both:"untested"};
}
function recordResult(results,mode,outcome,isStereo) {
    if (!allowedMode(mode,isStereo) || !["heard","not-heard"].includes(outcome)) return results;
    return Object.assign({},results,{[mode]:outcome});
}
function clearResult(results,mode,isStereo) {
    if (!allowedMode(mode,isStereo)) return results;
    return Object.assign({},results,{[mode]:"untested"});
}
