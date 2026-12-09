// SPDX-License-Identifier: MIT
.pragma library
.import "AudioDeviceLogic.js" as Device

// Only a unique live, bound hardware output, never a recyclable node id.
function target(ready, outputs, sink, pending, nodes = outputs) {
    if (ready !== true || pending || !sink || sink.ready !== true || !sink.audio
            || sink.audio.muted !== false || sink.isSink !== true || sink.isStream !== false
            || !outputs || !outputs.includes(sink)) return "";
    const p = sink.properties || {};
    if (p["media.class"] !== "Audio/Sink" || !p["device.api"]) return "";
    return Device.uniqueObjectSerial(nodes, sink);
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
