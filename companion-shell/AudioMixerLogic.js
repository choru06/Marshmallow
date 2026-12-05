// SPDX-License-Identifier: MIT
.pragma library

"use strict";

function playbackNodes(ready, nodes) {
    if (ready !== true || !nodes) return [];
    const candidates = Array.from(nodes).filter(node => node && node.isSink === false
        && node.isStream === true && !!node.audio && Number.isInteger(node.id) && node.id > 0);
    const counts = new Map();
    for (const node of candidates) counts.set(node.id, (counts.get(node.id) || 0) + 1);
    return candidates.filter(node => counts.get(node.id) === 1);
}

// Identity is the live PwNode object, not its reusable PipeWire numeric id.
// Keep the current order on graph updates; only newly seen objects get tokens.
function reconcile(previous, candidates, nextToken) {
    const entries = previous.filter(entry => entry.node && candidates.includes(entry.node));
    const retained = new Set(entries.map(entry => entry.node));
    for (const node of candidates) {
        if (!retained.has(node)) entries.push({token: nextToken++, node: node});
    }
    return {entries: entries, nextToken: nextToken};
}

function resolve(entries, candidates, token) {
    const entry = entries.find(row => row.token === token);
    return entry && entry.node && candidates.includes(entry.node) ? entry.node : null;
}

function level(node) {
    const value = node && node.ready === true && node.audio ? node.audio.volume : NaN;
    return Number.isFinite(value) && value >= 0 && Number.isSafeInteger(Math.round(value * 100))
        ? Math.round(value * 100) : -1;
}

function name(node) {
    if (!node || node.ready !== true) return "재생 앱";
    const props = node.properties || {};
    const raw = props["application.name"] || node.nickname || node.description || node.name || "";
    return String(raw).replace(/[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, " ")
        .replace(/\s+/g, " ").trim().slice(0, 160) || "재생 앱";
}

function label(entries, token) {
    const row = entries.find(entry => entry.token === token);
    if (!row) return "재생 앱";
    const text = name(row.node);
    const same = entries.filter(entry => name(entry.node) === text);
    return same.length > 1 ? text + " · 재생 " + (same.indexOf(row) + 1) : text;
}

// Return whether the native property assignment was requested, not an ACK.
// No other stream, master sink, default device or microphone is changed.
function apply(shown, ready, nodes, entries, token, verb, argument) {
    if (shown !== true || ready !== true) return false;
    const node = resolve(entries, playbackNodes(ready, nodes), token);
    if (!node || node.ready !== true || !node.audio) return false;
    try {
        if (verb === "volume" && Number.isInteger(argument) && argument >= 0 && argument <= 100
                && level(node) >= 0) {
            node.audio.volume = argument / 100;
        } else if (verb === "mute" && typeof argument === "boolean" && typeof node.audio.muted === "boolean") {
            node.audio.muted = argument;
        } else return false;
    } catch (_) { return false; }
    return true;
}
