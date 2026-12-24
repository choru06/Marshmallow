// SPDX-License-Identifier: MIT
.pragma library

// What the sticky keys indicator says. The compositor reports which modifiers
// sticky keys is holding (CompositorInputFacts.js, `sticky`): "latched" until
// the next key, or "locked" until the modifier is pressed again. Only those
// names arrive here; which ordinary key was pressed is never reported.
//
// Pure: no QML. StickyKeysIndicator.qml draws what this returns.

// The compositor's names in its own order, with the key cap shown for each.
var modifiers = [["shift", "Shift"], ["ctrl", "Ctrl"], ["alt", "Alt"], ["super", "Super"],
                 ["altgr", "AltGr"], ["meta", "Meta"], ["hyper", "Hyper"]];
var lockedWord = "고정";

// A list of names. It may arrive as a JavaScript array or, after a trip
// through a QML property, as a list value that is not one; both are walked
// by index. A string is not a list of names.
function holds(list, name) {
    if (list === null || typeof list !== "object" || typeof list.length !== "number") return false;
    for (var i = 0; i < list.length; i++)
        if (list[i] === name) return true;
    return false;
}

// One entry per held modifier, in the fixed order:
// {name, label, locked, text}. `text` is what the pill shows: "Shift" for a
// modifier that lasts until the next key, "Ctrl 고정" for a locked one.
// Empty while sticky keys is off, nothing is held or the reading is unknown.
function entries(sticky) {
    var found = [];
    if (sticky === null || typeof sticky !== "object" || sticky.enabled !== true) return found;
    for (var i = 0; i < modifiers.length; i++) {
        var name = modifiers[i][0];
        var label = modifiers[i][1];
        if (holds(sticky.locked, name))
            found.push({name: name, label: label, locked: true, text: label + " " + lockedWord});
        else if (holds(sticky.latched, name))
            found.push({name: name, label: label, locked: false, text: label});
    }
    return found;
}

function shown(sticky) {
    return entries(sticky).length > 0;
}

// For a screen reader: "고정 키: Shift 눌림, Ctrl 고정". Empty when nothing is held.
function summary(sticky) {
    var held = entries(sticky);
    if (held.length === 0) return "";
    var parts = [];
    for (var i = 0; i < held.length; i++)
        parts.push(held[i].locked ? held[i].text : held[i].label + " 눌림");
    return "고정 키: " + parts.join(", ");
}

// Changes when the set of held modifiers changes, so the pill can draw the
// eye once for a new one and stay still for a repeat of the same reading.
function signature(sticky) {
    var held = entries(sticky);
    var parts = [];
    for (var i = 0; i < held.length; i++) parts.push(held[i].name + (held[i].locked ? "!" : ""));
    return parts.join("+");
}
