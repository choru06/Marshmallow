// SPDX-License-Identifier: MIT
.pragma library

// What the Marshmallow compositor reports about input over its IPC: whether
// the device is folded into a tablet, whether a touch screen is connected,
// what the user last pointed with, and whether a text field has focus. The
// same four members end the `msg status` reply and fill the `input` event of
// `msg subscribe`.
//
// The same two sources also say which modifiers sticky keys is holding: the
// `sticky_keys` member of the status reply and the `sticky_keys` event. That
// reading is kept apart from the four values above (stickyOff, sticky,
// stickyStatus), and a compositor that does not send it reads as "off".
// Mouse keys are read the same way from the `mouse_keys` member and event
// (mouseOff, mouse, mouseStatus).
//
// Pure: no QML and no processes; CompositorInputState.qml runs the client.
// Only these values are read. Whatever else is on a line (window titles,
// app ids) is never kept or passed on.

var pointingKinds = ["pointer", "touch", "pen"];
// The compositor's own limit for one reply; a longer line is not its output.
var maxLineLength = 262144;
// Waits before the subscription is started again, in milliseconds. The last
// one repeats for a report that has worked before.
var retryDelays = [1000, 3000, 10000, 30000];
// The modifiers sticky keys can hold, as the compositor names them and in the
// order it lists them (a11y_keys.rs).
var modifierNames = ["shift", "ctrl", "alt", "super", "altgr", "meta", "hyper"];
// The buttons mouse keys can choose and hold, named and ordered as the
// compositor does (a11y_mouse_keys.rs).
var buttonNames = ["left", "middle", "right"];

function initial() {
    return {available: false, tabletMode: false, touchPresent: false, pointing: "pointer", textInputActive: false};
}

// Only the Marshmallow compositor has this report.
function supported(standalone, compositor) {
    return standalone === true && compositor === "marshmallow";
}

// argv for the compositor's own `msg` client; null when it must not be run.
function command(program, request) {
    if (typeof program !== "string" || !program || program.indexOf("\0") >= 0) return null;
    if (request !== "status" && request !== "subscribe") return null;
    return [program, "msg", request];
}

// A kind this shell does not know is an ordinary pointer.
function pointing(value) {
    return pointingKinds.indexOf(value) >= 0 ? value : "pointer";
}

function plainObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
}
function own(object, key) {
    return Object.prototype.hasOwnProperty.call(object, key);
}

// The input members of one parsed line. `count` is how many of the four were
// there with the right type; a member of the wrong type is left out.
function read(object) {
    var values = {};
    var count = 0;
    if (!plainObject(object)) return {values: values, count: 0, complete: false};
    if (own(object, "tablet_mode") && typeof object.tablet_mode === "boolean") {
        values.tabletMode = object.tablet_mode;
        count += 1;
    }
    if (own(object, "touch_present") && typeof object.touch_present === "boolean") {
        values.touchPresent = object.touch_present;
        count += 1;
    }
    if (own(object, "pointing") && typeof object.pointing === "string") {
        values.pointing = pointing(object.pointing);
        count += 1;
    }
    if (own(object, "text_input_active") && typeof object.text_input_active === "boolean") {
        values.textInputActive = object.text_input_active;
        count += 1;
    }
    return {values: values, count: count, complete: count === 4};
}

// One JSON object per line, or null.
function parse(text) {
    if (typeof text !== "string" || text.length === 0 || text.length > maxLineLength) return null;
    var value;
    try { value = JSON.parse(text); } catch (_) { return null; }
    return plainObject(value) ? value : null;
}

// Sticky keys off: the reading before the compositor has said anything, and
// for a compositor that never does.
function stickyOff() {
    return {enabled: false, latched: [], locked: []};
}

// The known modifier names in `value`, each once and in the fixed order.
function modifiers(value) {
    var found = [];
    if (!Array.isArray(value)) return found;
    for (var i = 0; i < modifierNames.length; i++)
        if (value.indexOf(modifierNames[i]) >= 0) found.push(modifierNames[i]);
    return found;
}

// A checked sticky keys reading from an event, the `sticky_keys` member of
// the status reply, or an earlier reading. Whatever is missing or of the
// wrong type means "off" or "not held": while the setting is off nothing is
// held, and a modifier is latched or locked, never both.
function sticky(object) {
    if (!plainObject(object) || !own(object, "enabled") || object.enabled !== true) return stickyOff();
    var locked = own(object, "locked") ? modifiers(object.locked) : [];
    var latched = [];
    var named = own(object, "latched") ? modifiers(object.latched) : [];
    for (var i = 0; i < named.length; i++)
        if (locked.indexOf(named[i]) < 0) latched.push(named[i]);
    return {enabled: true, latched: latched, locked: locked};
}

// The sticky keys reading of a `msg status` reply. An older compositor
// answers without the member: off.
function stickyStatus(line) {
    var value = parse(line);
    if (!value || value.ok !== true || !own(value, "sticky_keys")) return stickyOff();
    return sticky(value.sticky_keys);
}

function sameSticky(a, b) {
    var left = sticky(a);
    var right = sticky(b);
    return left.enabled === right.enabled && left.latched.join(",") === right.latched.join(",")
        && left.locked.join(",") === right.locked.join(",");
}

// Mouse keys off: the reading before the compositor has said anything, and
// for a compositor that never does.
function mouseOff() {
    return {enabled: false, button: "left", held: []};
}

// A checked mouse keys reading from an event, the `mouse_keys` member of the
// status reply, or an earlier reading: the setting, the button the keypad
// acts on and the buttons that stay down, each once and in the fixed order.
// Whatever is missing or of the wrong type means "off", "left" or "not held".
function mouse(object) {
    if (!plainObject(object) || !own(object, "enabled") || object.enabled !== true) return mouseOff();
    var button = own(object, "button") && buttonNames.indexOf(object.button) >= 0 ? object.button : "left";
    var held = [];
    if (own(object, "held") && Array.isArray(object.held)) {
        for (var i = 0; i < buttonNames.length; i++)
            if (object.held.indexOf(buttonNames[i]) >= 0) held.push(buttonNames[i]);
    }
    return {enabled: true, button: button, held: held};
}

// The mouse keys reading of a `msg status` reply. An older compositor
// answers without the member: off.
function mouseStatus(line) {
    var value = parse(line);
    if (!value || value.ok !== true || !own(value, "mouse_keys")) return mouseOff();
    return mouse(value.mouse_keys);
}

function sameMouse(a, b) {
    var left = mouse(a);
    var right = mouse(b);
    return left.enabled === right.enabled && left.button === right.button && left.held.join(",") === right.held.join(",");
}

// One line of `msg subscribe`:
// - "subscribed": the acknowledgement; events follow.
// - "refused": the compositor answered with an error instead (too many subscribers).
// - "input": the input facts changed. `values` holds the members that were
//   readable and `complete` says whether all four were.
// - "sticky": what sticky keys holds changed; `sticky` is the whole reading.
// - "mouse": what mouse keys are set to or hold changed; `mouse` is the whole reading.
// - "ignored": another event (focus, workspace, ...) or not a record at all.
function event(line) {
    var value = parse(line);
    if (!value) return {kind: "ignored"};
    if (own(value, "event")) {
        if (value.event === "sticky_keys") return {kind: "sticky", sticky: sticky(value)};
        if (value.event === "mouse_keys") return {kind: "mouse", mouse: mouse(value)};
        if (value.event !== "input") return {kind: "ignored"};
        var found = read(value);
        return found.count > 0 ? {kind: "input", values: found.values, complete: found.complete} : {kind: "ignored"};
    }
    if (value.ok === true && value.subscribed === true) return {kind: "subscribed"};
    if (value.ok === false) return {kind: "refused"};
    return {kind: "ignored"};
}

// The reply of `msg status`:
// - "facts": all four members are there.
// - "unsupported": the compositor answered, but without (all of) them. It is
//   an older one, and asking again cannot change that.
// - "failed": no usable reply; worth asking again.
function status(line) {
    var value = parse(line);
    if (!value || value.ok !== true) return {kind: "failed"};
    var found = read(value);
    return found.complete ? {kind: "facts", values: found.values} : {kind: "unsupported"};
}

// A checked copy: every member has its type whatever was handed in.
function sanitize(facts) {
    var source = plainObject(facts) ? facts : {};
    return {
        available: source.available === true,
        tabletMode: source.tabletMode === true,
        touchPresent: source.touchPresent === true,
        pointing: pointing(source.pointing),
        textInputActive: source.textInputActive === true
    };
}

// `values` (from read) on top of what is known. All four make the report
// available. Fewer only refresh a report that already is: the missing members
// cannot be guessed.
function merge(current, values) {
    var next = sanitize(current);
    var source = plainObject(values) ? values : {};
    var patch = {};
    var count = 0;
    if (typeof source.tabletMode === "boolean") {
        patch.tabletMode = source.tabletMode;
        count += 1;
    }
    if (typeof source.touchPresent === "boolean") {
        patch.touchPresent = source.touchPresent;
        count += 1;
    }
    if (typeof source.pointing === "string") {
        patch.pointing = pointing(source.pointing);
        count += 1;
    }
    if (typeof source.textInputActive === "boolean") {
        patch.textInputActive = source.textInputActive;
        count += 1;
    }
    if (count === 0 || (count < 4 && !next.available)) return next;
    for (var key in patch) next[key] = patch[key];
    next.available = true;
    return next;
}

function same(a, b) {
    var left = sanitize(a);
    var right = sanitize(b);
    return left.available === right.available && left.tabletMode === right.tabletMode
        && left.touchPresent === right.touchPresent && left.pointing === right.pointing
        && left.textInputActive === right.textInputActive;
}

// Milliseconds before start number `attempt` + 1, or -1 when it is time to
// stop. A report that has never worked here is given up after a few starts
// (no compositor to ask). One that has worked is asked for as long as it
// takes: the keyboard of a touch-only device depends on it.
function retryDelay(attempt, reached) {
    if (!Number.isInteger(attempt) || attempt < 0) return -1;
    if (attempt < retryDelays.length) return retryDelays[attempt];
    return reached === true ? retryDelays[retryDelays.length - 1] : -1;
}
