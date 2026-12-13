// SPDX-License-Identifier: MIT
.pragma library
.import "TouchHangul.js" as Hangul

// Turns on-screen key presses into requests for the daemon's
// --virtual-keyboard helper. The receiving app owns the text, so a growing
// Hangul syllable is replaced with "BackSpace, then retype". Only the
// character still being composed is remembered; no other typed text is kept.

var navigationKeys = {tab: "Tab", escape: "Escape", left: "Left", right: "Right", up: "Up", down: "Down"};
// Sent with Ctrl held.
var editingKeys = {selectAll: "a", copy: "c", paste: "v", undo: "z"};
// Waits before the helper is started again, in milliseconds.
var retryDelays = [2000, 10000, 30000];

function initial() {
    return {composing: ""};
}
function own(object, key) {
    return typeof key === "string" && Object.prototype.hasOwnProperty.call(object, key);
}
// Hangul compatibility jamo, as the dubeolsik layout sends them.
function isJamo(key) {
    return typeof key === "string" && key.length === 1 && key >= "ㄱ" && key <= "ㅣ";
}
function edit(backspaces, text) {
    return {kind: "edit", backspaces: backspaces, text: text};
}
function tap(name, modifiers) {
    return modifiers ? {kind: "key", name: name, modifiers: modifiers} : {kind: "key", name: name};
}
function result(composing, requests) {
    return {state: {composing: composing}, requests: requests};
}

// One key of the on-screen keyboard: the requests to send and the next state.
function press(state, key) {
    var composing = state && typeof state.composing === "string" ? state.composing : "";
    // Shift only chooses the next character (ㅆ in 있), so the syllable goes on.
    if (key === "shift") return result(composing, []);
    if (key === "delete") {
        var shorter = composing ? Hangul.edit(composing, "") : "";
        return shorter ? result(shorter, [edit(1, shorter)]) : result("", [tap("BackSpace")]);
    }
    if (isJamo(key)) {
        if (!composing) return result(key, [edit(0, key)]);
        var next = Hangul.edit(composing, key);
        // Nothing joined: the composed character stays as it is in the app.
        if (next === composing + key) return result(key, [edit(0, key)]);
        return result(next.charAt(next.length - 1), [edit(1, next)]);
    }
    // Every other key ends the composition. The syllable is already in the app.
    if (key === "space") return result("", [tap("space")]);
    if (key === "accept") return result("", [tap("Return")]);
    if (own(navigationKeys, key)) return result("", [tap(navigationKeys[key])]);
    if (own(editingKeys, key)) return result("", [tap(editingKeys[key], ["ctrl"])]);
    if (typeof key === "string" && Array.from(key).length === 1) return result("", [edit(0, key)]);
    // Layout switches, hiding and anything unknown send nothing.
    return result("", []);
}

function line(request) {
    return JSON.stringify(request) + "\n";
}

// Classifies one line of helper output. Anything that is not a short
// virtual-keyboard record is "foreign" and is never parsed further or kept:
// an older daemon ignores the flag and prints window records instead.
function reply(text) {
    var foreign = {kind: "foreign"};
    if (typeof text !== "string" || text.length === 0 || text.length > 512) return foreign;
    var value;
    try { value = JSON.parse(text); } catch (_) { return foreign; }
    if (value === null || typeof value !== "object" || Array.isArray(value)
            || value.version !== 1 || value.kind !== "virtual-keyboard") return foreign;
    if (value.ok === true) return {kind: value.ready === true ? "ready" : "ok"};
    if (value.ok !== false) return foreign;
    var code = value.error;
    return {kind: "error", error: typeof code === "string" && /^[a-z0-9-]{1,48}$/.test(code) ? code : "failed"};
}

// Milliseconds before start number `attempt` + 1, or -1 when it is time to stop.
function retryDelay(attempt) {
    return Number.isInteger(attempt) && attempt >= 0 && attempt < retryDelays.length ? retryDelays[attempt] : -1;
}
