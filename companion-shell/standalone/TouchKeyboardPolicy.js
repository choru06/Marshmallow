// SPDX-License-Identifier: MIT
.pragma library

// When the on-screen keyboard for apps is on, when it opens and closes by
// itself, and when its corner button shows. Pure: no QML, no timers and no
// processes; TouchKeyboardControl.qml feeds it and carries out what it says.
//
// The setting has three modes:
// - "auto": on exactly while the compositor reports a touch screen.
// - "on":   always on, also with a mouse or a switch device.
// - "off":  never.
//
// Opening by itself needs the compositor's input report: it opens when a text
// field gains focus while the user is using touch (or the device is folded
// into a tablet), and when touch use begins while a field already has focus.
// Only a keyboard that opened by itself closes by itself, a short while after
// the field loses focus. One the user opened stays until the user closes it,
// and one the user closed stays closed until a field gains focus anew.

var modes = ["auto", "on", "off"];
// How long a text field may be without focus before a keyboard that opened by
// itself closes. Moving between two fields is shorter than this.
var hideGraceMs = 400;

// Anything that is not a known mode is "off": nothing is shown on a guess.
function mode(value) {
    return modes.indexOf(value) >= 0 ? value : "off";
}

// A checked copy of the inputs. Without the compositor's report its four
// values are unknown and count as "no touch, no text field".
function facts(source) {
    var given = source !== null && typeof source === "object" ? source : {};
    var available = given.available === true;
    return {
        mode: mode(given.mode),
        autoShow: given.autoShow === true,
        available: available,
        tabletMode: available && given.tabletMode === true,
        touchPresent: available && given.touchPresent === true,
        pointing: available && (given.pointing === "touch" || given.pointing === "pen") ? given.pointing : "pointer",
        textInputActive: available && given.textInputActive === true,
        locked: given.locked === true,
        helperReady: given.helperReady === true
    };
}

// The setting's effective state: whether there is an app keyboard at all.
function enabled(source) {
    var f = facts(source);
    return f.mode === "on" || (f.mode === "auto" && f.touchPresent);
}

// The user is using the touch screen right now.
function touching(source) {
    var f = facts(source);
    return f.tabletMode || f.pointing === "touch";
}

// Whether the compositor's report is worth asking for.
function needsInput(modeValue, autoShow) {
    var m = mode(modeValue);
    return m === "auto" || (m === "on" && autoShow === true);
}

// The corner button that opens the keyboard. With "on" it is there whenever
// the keyboard can be opened. With "auto" it shows only during touch use, so
// a mouse user on a touch-screen laptop is not left with a floating button.
function buttonVisible(source, shown) {
    var f = facts(source);
    if (!enabled(f) || !f.helperReady || f.locked || shown === true) return false;
    return f.mode === "on" || touching(f);
}

// - shownBy: "" (hidden), "auto" (opened by itself) or "manual".
// - owed: it should open by itself as soon as it can (locked, or the helper
//   is still starting).
// - suppressed: closed by hand while a field has focus; stay closed for it.
// - grace: the field lost focus; the hide timer should be running.
// - active, touching: the last text-field and touch-use values, for edges.
function initial() {
    return {shownBy: "", owed: false, suppressed: false, grace: false, active: false, touching: false};
}

function state(source) {
    var given = source !== null && typeof source === "object" ? source : {};
    return {
        shownBy: given.shownBy === "auto" || given.shownBy === "manual" ? given.shownBy : "",
        owed: given.owed === true,
        suppressed: given.suppressed === true,
        grace: given.grace === true,
        active: given.active === true,
        touching: given.touching === true
    };
}

// One step. `event` says what just happened besides the inputs changing:
// - "":       only the inputs changed (or nothing did).
// - "shown":  the keyboard was opened by something other than this policy:
//             the corner button or an IPC request.
// - "hidden": it was closed by something other than this policy: its own
//             close key, an IPC request, the lock screen or a helper that left.
// - "grace":  the hide timer ran out.
//
// Returns the next state and what to do now: `show` or `hide` the keyboard,
// and `commit` to end a Hangul syllable still being composed, so that it is
// not carried into another field.
function step(previous, source, event) {
    var s = state(previous);
    var f = facts(source);
    var effects = {show: false, hide: false, commit: false};
    var on = enabled(f);
    // A keyboard can be on screen at all.
    var usable = on && f.helperReady && !f.locked;
    // The automatic behaviour applies. Locking and a helper that is still
    // starting only delay it (see `owed`).
    var automatic = on && f.autoShow && f.available;
    var touch = touching(f);
    var active = f.textInputActive;

    if (event === "shown") {
        s.shownBy = "manual";
        s.owed = false;
        s.suppressed = false;
        s.grace = false;
    } else if (event === "hidden") {
        // Whoever closed it, it stays closed while this field has focus.
        if (s.shownBy !== "") s.suppressed = active;
        s.shownBy = "";
        s.owed = false;
        s.grace = false;
    }

    var activated = active && !s.active;
    var deactivated = !active && s.active;
    var touchBegan = touch && !s.touching;
    if (activated || deactivated) effects.commit = true;
    // A new focus is a new decision; without a field there is nothing to hold back.
    if (activated || !active) s.suppressed = false;

    if (!automatic) {
        // Nothing happens by itself. A keyboard that is already up stays as
        // if the user had opened it.
        if (s.shownBy === "auto") s.shownBy = "manual";
        s.owed = false;
        s.grace = false;
    } else if (s.shownBy === "") {
        if ((activated && touch) || (touchBegan && active && !s.suppressed)) s.owed = true;
        // The moment has passed: the field is gone or the user took the mouse.
        if (!active || !touch) s.owed = false;
        if (s.owed && usable) {
            effects.show = true;
            s.shownBy = "auto";
            s.owed = false;
        }
        s.grace = false;
    } else if (s.shownBy === "auto") {
        s.owed = false;
        if (active) {
            s.grace = false;
        } else if (event === "grace" && s.grace) {
            effects.hide = true;
            s.shownBy = "";
            s.grace = false;
        } else {
            s.grace = true;
        }
    } else {
        // Opened by hand: never closed from here.
        s.owed = false;
        s.grace = false;
    }

    s.active = active;
    s.touching = touch;
    return {state: s, effects: effects};
}

// What the outside sees: whether the feature is on, whether the keyboard
// should be up and who opened it, and whether the corner button shows.
function view(current, source) {
    var s = state(current);
    var f = facts(source);
    var visible = s.shownBy !== "";
    return {enabled: enabled(f), visible: visible, shownBy: s.shownBy, buttonVisible: buttonVisible(f, visible)};
}
