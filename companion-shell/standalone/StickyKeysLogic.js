// SPDX-License-Identifier: MIT
.pragma library

// What the sticky keys indicator says. The compositor reports which modifiers
// sticky keys is holding (CompositorInputFacts.js, `sticky`): "latched" until
// the next key, or "locked" until the modifier is pressed again. Only those
// names arrive here; which ordinary key was pressed is never reported.
//
// The same pill also tells the two things about mouse keys that cannot be
// seen otherwise (`mouse`): a button the keypad keeps down until it is let
// go, and a button other than the left one that the keypad now clicks.
//
// Pure: no QML. StickyKeysIndicator.qml draws what this returns.

// The compositor's names in its own order, with the key cap shown for each.
var modifiers = [["shift", "Shift"], ["ctrl", "Ctrl"], ["alt", "Alt"], ["super", "Super"],
                 ["altgr", "AltGr"], ["meta", "Meta"], ["hyper", "Hyper"]];
var lockedWord = "고정";
// The compositor's button names in its own order, with the words shown.
var buttons = [["left", "왼쪽 버튼"], ["middle", "가운데 버튼"], ["right", "오른쪽 버튼"]];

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
function stickyEntries(sticky) {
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

// The same for mouse keys, in the buttons' fixed order: "왼쪽 버튼 고정" for a
// button the keypad keeps down, and "오른쪽 버튼" when the keypad clicks a
// button other than the left one. A chosen button that is also kept down is
// told once, as kept down. Entries carry `mouse: true` and a name that
// starts with "mouse-". Empty while mouse keys are off, the left button is
// chosen and nothing is kept down, or the reading is unknown.
function mouseEntries(mouse) {
    var found = [];
    if (mouse === null || typeof mouse !== "object" || mouse.enabled !== true) return found;
    for (var i = 0; i < buttons.length; i++) {
        var name = buttons[i][0];
        var label = buttons[i][1];
        if (holds(mouse.held, name))
            found.push({name: "mouse-" + name, label: label, locked: true, mouse: true, text: label + " " + lockedWord});
        else if (mouse.button === name && name !== "left")
            found.push({name: "mouse-" + name, label: label, locked: false, mouse: true, text: label});
    }
    return found;
}

// Everything the pill shows: held modifiers first, then mouse keys.
function entries(sticky, mouse) {
    return stickyEntries(sticky).concat(mouseEntries(mouse));
}

function shown(sticky, mouse) {
    return entries(sticky, mouse).length > 0;
}

// For a screen reader: "고정 키: Shift 눌림, Ctrl 고정", "마우스 키: 오른쪽 버튼
// 선택, 왼쪽 버튼 고정", or both with a full stop between them. Empty when
// there is nothing to tell.
function summary(sticky, mouse) {
    var sentences = [];
    var held = stickyEntries(sticky);
    var parts = [];
    for (var i = 0; i < held.length; i++)
        parts.push(held[i].locked ? held[i].text : held[i].label + " 눌림");
    if (parts.length > 0) sentences.push("고정 키: " + parts.join(", "));
    var chosen = mouseEntries(mouse);
    parts = [];
    for (var j = 0; j < chosen.length; j++)
        parts.push(chosen[j].locked ? chosen[j].text : chosen[j].label + " 선택");
    if (parts.length > 0) sentences.push("마우스 키: " + parts.join(", "));
    return sentences.join(". ");
}

// Changes when what the pill shows changes, so the pill can draw the eye
// once for something new and stay still for a repeat of the same reading.
function signature(sticky, mouse) {
    var held = entries(sticky, mouse);
    var parts = [];
    for (var i = 0; i < held.length; i++) parts.push(held[i].name + (held[i].locked ? "!" : ""));
    return parts.join("+");
}
